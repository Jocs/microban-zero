"""BMI088 bench reader. Freshness uses accelerometer DRDY and gyro FIFO, never poll count."""

import math
import struct
import time

import numpy as np

ACC, GYRO = 0x19, 0x68
CHIP_IDS = {hex(ACC): "0x1e", hex(GYRO): "0xf"}
# Address, register, value, writable mask. 100 Hz, ±3 g, ±500 deg/s, XYZ stream, no tag.
SETTINGS = (
    (ACC, 0x7C, 0, 255),
    (ACC, 0x7D, 4, 255),
    (ACC, 0x40, 0xA8, 255),
    (ACC, 0x41, 0, 3),
    (GYRO, 0x11, 0, 0xA0),
    (GYRO, 0x0F, 2, 7),
    (GYRO, 0x10, 7, 7),
    (GYRO, 0x3D, 0, 128),
    (GYRO, 0x3E, 0x80, 0xC3),
)


def probe(bus):
    result = {}
    for device in (ACC, GYRO):
        try:
            result[hex(device)] = hex(bus.read_byte_data(device, 0))
        except OSError as exc:
            result[hex(device)] = f"read error: {exc}"
    return {"chip_ids": result, "matches_bmi088": result == CHIP_IDS}


def require_identity(bus):
    identity = probe(bus)
    if not identity["matches_bmi088"]:
        raise ValueError(f"BMI088 身份不符，已禁用驱动 {identity}")


def prepare(bus, *, initialize=False):
    require_identity(bus)
    if initialize:
        time.sleep(0.002)
        for device, reg, value, mask in SETTINGS:
            old = bus.read_byte_data(device, reg)
            bus.write_byte_data(device, reg, (old & ~mask) | value)
            time.sleep(0.035 if reg == 0x11 else 0.002)
        time.sleep(0.03)
    for device, reg, value, mask in SETTINGS:
        if bus.read_byte_data(device, reg) & mask != value:
            raise ValueError(f"BMI088 配置不符 {device:#x}/{reg:#x}，先核对板型并单独 bench")
    # Remove old FIFO data and any previously latched acceleration sample.
    count = bus.read_byte_data(GYRO, 0x0E) & 127
    if count > 100:
        raise ValueError("陀螺 FIFO 计数异常")
    drain(bus, count)
    bus.read_i2c_block_data(ACC, 0x12, 6)


def drain(bus, count):
    last = None
    while count:
        n = min(count, 5)
        raw = bytes(bus.read_i2c_block_data(GYRO, 0x3F, n * 6))
        if len(raw) != n * 6:
            raise OSError("陀螺 FIFO 短读")
        last = np.array(struct.unpack("<hhh", raw[-6:])) * (math.radians(500) / 32768)
        count -= n
    return last


def sample(bus):
    start = time.monotonic_ns()
    if not bus.read_byte_data(ACC, 0x03) & 0x80:
        return None
    counter = bus.read_byte_data(GYRO, 0x0E)
    count = counter & 127
    if count == 0:
        return None
    if count > 5:
        if count <= 100:
            drain(bus, count)
        raise OSError(f"陀螺 FIFO 堆积或溢出 0x{counter:02x}，丢弃本轮")
    gyro = drain(bus, count)
    raw = bytes(bus.read_i2c_block_data(ACC, 0x12, 6))
    temp = bytes(bus.read_i2c_block_data(ACC, 0x22, 2))
    if len(raw) != 6 or len(temp) != 2:
        raise OSError("加速度计短读")
    acc = np.array(struct.unpack("<hhh", raw)) * (3 / 32768)
    adc = int.from_bytes(temp, "big", signed=True) >> 5
    if adc == -1024:
        raise OSError("无效温度")
    return {
        "read_start_ns": start,
        "received_ns": time.monotonic_ns(),
        "valid": True,
        "accel_g": acc.tolist(),
        "gyro_rad_s": gyro.tolist(),
        "temperature_c": 23 + adc / 8,
        "skipped_gyro": count - 1,
        "overrun_latched": bool(counter & 128),
    }


def bench(bus, seconds, emit):
    """Acquire paired frames at ~100 Hz. Report receive timing, not physical sample age."""
    prepare(bus, initialize=True)
    start = time.monotonic()
    poll = start
    errors = repeats = skipped = overruns = 0
    samples = []
    while time.monotonic() - start < seconds:
        try:
            reading = sample(bus)
        except OSError as exc:
            errors += 1
            emit({"error": str(exc), "valid": False, "received_ns": time.monotonic_ns()})
        else:
            if reading is None:
                repeats += 1
            else:
                skipped += reading["skipped_gyro"]
                overruns += int(reading["overrun_latched"])
                samples.append(
                    [reading["received_ns"], *reading["gyro_rad_s"], reading["temperature_c"]]
                )
                emit(dict(reading, seq=len(samples)))
        poll += 0.004
        if poll < time.monotonic():
            poll = time.monotonic() + 0.004
        time.sleep(max(0, poll - time.monotonic()))
    elapsed = time.monotonic() - start
    result = {
        "samples": len(samples),
        "elapsed_s": elapsed,
        "fresh_hz": len(samples) / elapsed,
        "polls_without_new_pair": repeats,
        "read_errors": errors,
        "skipped_gyro": skipped,
        "overrun_flag_count": overruns,
        "timebase": "monotonic receive",
        "source": "device",
    }
    if len(samples) >= 2:
        data = np.asarray(samples)
        intervals = np.diff(data[:, 0]) / 1e6
        gyro = data[:, 1:4]
        window = min(100, len(samples) // 2)
        result.update(
            receive_interval_ms=dict(
                zip(
                    ("p50", "p95", "p99", "max"),
                    np.percentile(intervals, [50, 95, 99, 100]).tolist(),
                    strict=True,
                )
            ),
            stationary_bias_candidate_rad_s=gyro.mean(axis=0).tolist(),
            noise_std_rad_s=gyro.std(axis=0).tolist(),
            delta_temperature_c=float(data[-window:, 4].mean() - data[:window, 4].mean()),
            drift_rad_s=(gyro[-window:].mean(0) - gyro[:window].mean(0)).tolist(),
        )
    return result


class Gravity:
    """Estimate the projected gravity direction. Absolute yaw remains unobservable."""

    def __init__(self, calibration):
        self.r = np.array(calibration["rotation_body_from_imu"])
        self.offset = np.array(calibration["accel_offset_g"])
        self.scale = np.array(calibration["accel_scale"])
        self.bias = np.array(calibration["gyro_bias_rad_s"])
        self.last_ns = self.g = None

    def update(self, reading):
        now = reading["received_ns"]
        gyro = self.r @ (np.asarray(reading["gyro_rad_s"]) - self.bias)
        force = self.r @ ((np.asarray(reading["accel_g"]) - self.offset) * self.scale)
        norm = np.linalg.norm(force)
        if not reading["valid"] or not 0.5 < norm < 1.5 or not np.isfinite(gyro).all():
            raise ValueError("IMU 数据异常")
        measured = -force / norm
        if self.g is None:
            self.g = measured
        else:
            dt = (now - self.last_ns) * 1e-9
            if not 0 < dt < 0.04:
                raise ValueError("IMU 采样时序异常")
            self.g -= np.cross(gyro, self.g) * dt
            if abs(norm - 1) < 0.1:
                self.g += (measured - self.g) * (dt / (0.35 + dt))
            self.g /= np.linalg.norm(self.g)
        self.last_ns = now
        return gyro, self.g.copy()
