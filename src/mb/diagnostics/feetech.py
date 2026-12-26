"""Read-only FT-SCS transport. HLS fields are conditional on a verified memory map."""

import struct
import time

# Decimal offsets and byte counts. No arbitrary packet or register-write API.
IDENTITY = (0, 34)
POWER = (38, 3)
GAINS = (48, 5)
FEEDBACK = (56, 15)
TABLE = "HLS-HD1910-2026.12.02"


def read_request(ids, block):
    if not ids or len(set(ids)) != len(ids) or len(ids) > 19:
        raise ValueError("指定 1–19 个唯一 ID")
    if any(type(n) is not int or not 0 <= n <= 253 for n in ids):
        raise ValueError("ID 必须是 0–253 的整数")
    if block not in (IDENTITY, POWER, GAINS, FEEDBACK):
        raise ValueError("寄存器不在只读范围内")
    if len(ids) == 1:
        body = bytes([ids[0], 4, 2, *block])
    elif block == FEEDBACK:
        body = bytes([254, len(ids) + 4, 0x82, *block, *ids])
    else:
        raise ValueError("仅反馈块允许同步读")
    return b"\xff\xff" + body + bytes([~sum(body) & 255])


def replies(raw, ids, width):
    """Require a complete transaction, even when the device order differs."""
    size = width + 6
    if len(raw) < size * len(ids):
        raise TimeoutError(f"超时或残包，期望 {size * len(ids)} 字节，收到 {len(raw)}")
    if len(raw) > size * len(ids):
        raise ValueError("额外字节，检查回显或 ID 冲突")
    result = {}
    for i in range(0, len(raw), size):
        packet = raw[i : i + size]
        device, length, error = packet[2:5]
        if packet[:2] != b"\xff\xff" or length != width + 2:
            raise ValueError(f"包头或长度错误，offset={i}")
        if sum(packet[2:]) & 255 != 255:
            raise ValueError(f"ID {device} 校验和错误")
        if device not in ids or device in result:
            raise ValueError(f"意外或重复 ID {device}")
        if error:
            raise ValueError(f"ID {device} 应答错误位 0x{error:02x}")
        result[device] = packet[5:-1]
    return result


def signed(raw, bit=15):
    magnitude = raw & ((1 << bit) - 1)
    return -magnitude if raw & (1 << bit) else magnitude


def feedback(data):
    pos, speed, load, volts, temp, pending, status, moving, target, current = struct.unpack(
        "<HHHBBBBBHH", data
    )
    return {
        "tick": signed(pos),
        "speed_raw": signed(speed),
        "load_permille": signed(load, 10),
        "voltage_v": volts / 10,
        "temperature_c": temp,
        "pending": pending,
        "status": status,
        "moving": moving,
        "target_tick": signed(target),
        "current_ma": 6.5 * signed(current),
    }


class ReadBus:
    """One owner, one bounded transaction. Keep raw bytes even when validation fails."""

    def __init__(self, serial_port, trace):
        self._port = serial_port
        self.trace = trace
        self._failed = False

    def read(self, ids, block):
        packet = read_request(ids, block)
        # Discard delayed replies before any further request after a lost transaction.
        if self._failed:
            time.sleep(0.025)
        port = self._port
        port.reset_input_buffer()
        event = {"tx": packet.hex(), "start_ns": time.monotonic_ns(), "rx": ""}
        self._failed = True
        try:
            if port.write(packet) != len(packet):
                raise OSError("串口短写")
            expected = (block[1] + 6) * len(ids)
            raw = port.read(expected)
            # For one-device discovery include a quiet window to catch duplicate replies.
            if len(ids) == 1 or port.in_waiting:
                raw += port.read(1)
            event["rx"] = raw.hex()
            decoded = replies(raw, ids, block[1])
            self._failed = False
            return decoded
        finally:
            event.update(end_ns=time.monotonic_ns(), valid=not self._failed)
            self.trace(event)

    def inspect(self, device):
        raw = self.read([device], IDENTITY)[device]
        if raw[5] != device:
            raise ValueError(f"ID {device} 与只读主 ID {raw[5]} 不符")
        power = self.read([device], POWER)[device]
        gains = self.read([device], GAINS)[device]
        result = {
            "id": device,
            "firmware": f"{raw[0]}.{raw[1]}",
            "model_code": f"{raw[3]}.{raw[4]}",
            "endian": raw[2],
            "secondary_id": raw[7],
            "baud_code": raw[6],
            "resolution": raw[30],
            "mode": raw[33],
            "torque": power[2],
            "protection": raw[19],
            "current_protect_time": power[0],
            "max_temp_c": raw[13],
            "max_v": raw[14] / 10,
            "min_v": raw[15] / 10,
            "kp_kd_ki": list(gains[2:5]),
            "map_candidate": TABLE,
            "interpretation": "UNVERIFIED",
        }
        if raw[2] == 0:
            result.update(
                offset=signed(int.from_bytes(raw[31:33], "little")),
                lower_tick=int.from_bytes(raw[9:11], "little"),
                protect_ma=6.5 * int.from_bytes(raw[28:30], "little"),
                upper_tick=int.from_bytes(raw[11:13], "little"),
            )
        return result


def inspect(bus, ids, unique=False):
    read_request(ids, FEEDBACK)
    if len(ids) > 1 and not unique:
        raise ValueError("先逐颗单独核验 ID 和同步读支持，再加 --confirmed-unique")
    info = [bus.inspect(device) for device in ids]
    frames = bus.read(ids, FEEDBACK)
    for item in info:
        if item["endian"] == 0:
            item["candidate_feedback"] = feedback(frames[item["id"]])
    return info
