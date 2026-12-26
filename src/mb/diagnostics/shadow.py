"""Observe a disarmed robot. No actuator write or simulated fallback."""

import math
import time

import numpy as np

from mb.joints import JOINTS, decode, encode
from mb.policy import observation, targets

from .calibration import audit
from .feetech import FEEDBACK, feedback
from .imu import Gravity, prepare, require_identity, sample


def check_profile(record, policy, *, directory="."):
    result = audit(record, directory=directory)
    if not result["whole_body_audit"]:
        raise ValueError("整机标定未通过，先运行 mb calibrate audit")
    if policy.kind != "PPO":
        raise ValueError("仅允许已训练的兼容策略执行 shadow")


def preflight(bus, axes):
    limits = {}
    for joint, row in zip(JOINTS, axes, strict=True):
        info = bus.inspect(joint.id)
        if any(info.get(k) != row[k] for k in ("firmware", "model_code", "mode", "offset")):
            raise ValueError(f"{joint.name} 型号、固件、偏移或模式与实测配置不符")
        if info["torque"] or info["endian"] or info["resolution"] != 1 or info["baud_code"]:
            raise ValueError(f"{joint.name} 扭矩、字节序、分辨率或波特率异常")
        limits[joint.id] = info
        if not (
            0 < info["min_v"] < info["max_v"]
            and 0 < info["max_temp_c"] <= 100
            and 0 < info["protect_ma"] <= 2047 * 6.5
        ):
            raise ValueError(f"{joint.name} 内存表保护阈值缺失或异常")
        for key in ("lower_rad", "upper_rad"):
            tick = encode(row[key], row["zero_tick"], row["sign"])
            if not info["lower_tick"] <= tick <= info["upper_tick"]:
                raise ValueError(f"{joint.name} 标定范围超出舵机角域")

    return limits


def state(bus, axes, limits):
    frames = bus.read([j.id for j in JOINTS], FEEDBACK)
    q, dq = [], []
    for joint, row in zip(JOINTS, axes, strict=True):
        fb = feedback(frames[joint.id])
        if fb["status"] or fb["pending"]:
            raise ValueError(f"{joint.name} 舵机报警或存在待执行指令")
        threshold = limits[joint.id]
        if (
            not threshold["min_v"] <= fb["voltage_v"] <= threshold["max_v"]
            or fb["temperature_c"] >= threshold["max_temp_c"]
            or abs(fb["current_ma"]) >= threshold["protect_ma"]
        ):
            raise ValueError(f"{joint.name} 电压、温度或电流反馈超限")
        angle = decode(fb["tick"], row["zero_tick"], row["sign"])
        if not row["lower_rad"] <= angle <= row["upper_rad"]:
            raise ValueError(f"{joint.name} 反馈越界")
        q.append(angle)
        dq.append(row["sign"] * fb["speed_raw"] * 0.732 * math.tau / 60)
    return np.array(q), np.array(dq)


def run(record, policy, bus, i2c, frames, emit, *, directory="."):
    check_profile(record, policy, directory=directory)
    require_identity(i2c)  # Reject a live mismatch before sending even a servo read.
    axes = [record["joints"][j.name] for j in JOINTS]
    limits = preflight(bus, axes)
    prepare(i2c)  # Check only; FIFO already enabled by a separate, explicit bench session.
    filter_ = Gravity(record["imu"])
    slew = np.array([r["max_rate_rad_s"] for r in axes]) / 50
    previous = np.zeros(18)
    last = None
    zero = time.monotonic()
    deadline = zero + 0.020
    seq = frame = 0
    while frame < frames:
        # Sample continuously between absolute control deadlines. Never issue catch-up commands.
        reading = None
        while time.monotonic() < deadline:
            paired = sample(i2c)
            if paired is not None:
                seq += 1
                reading = paired
                gyro, gravity = filter_.update(reading)
            time.sleep(max(0, min(0.002, deadline - time.monotonic())))
        if reading is None:
            raise TimeoutError("没有新 IMU 样本，shadow 已停止")
        start = time.monotonic()
        q, dq = state(bus, axes, limits)
        if last is None:
            last = q.copy()
        obs = observation(gyro, gravity, q, dq, previous, [0.0, 0.0, 0.0], policy.reference)
        before = time.monotonic()
        previous = policy(obs)
        elapsed = (time.monotonic() - before) * 1e3
        desired = targets(policy, previous, last, head=q[-1])
        last = np.clip(desired, last - slew, last + slew)
        ticks = []
        for angle, row in zip(last, axes, strict=True):
            if not row["lower_rad"] <= angle <= row["upper_rad"]:
                raise ValueError("影子目标越界")
            ticks.append(encode(angle, row["zero_tick"], row["sign"]))
        end = time.monotonic()
        age = (end - reading["received_ns"] / 1e9) * 1000
        if age >= 40 or end >= deadline + 0.020:
            raise TimeoutError("影子控制过期，检查采集和推理耗时")
        emit(
            {
                "frame": frame,
                "start_ms": (start - zero) * 1e3,
                "work_ms": (end - start) * 1e3,
                "infer_ms": elapsed,
                "imu_age_ms": age,
                "age_source": "receive",
                "imu_fresh": True,
                "bus_errors": 0,
                "imu": dict(reading, seq=seq, calibration=record["calibration_version"]),
                "observation": obs.tolist(),
                "raw_action": previous.tolist(),
                "q": q.tolist(),
                "dq": dq.tolist(),
                "target_rad": last.tolist(),
                "target_ticks": ticks,
                "mode": "SHADOW",
                "motion_enabled": False,
            }
        )
        frame += 1
        deadline += 0.020
