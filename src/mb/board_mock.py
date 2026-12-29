"""Synthetic wire endpoints for an explicitly simulated installation only."""

import struct

from .diagnostics import feetech, imu
from .joints import JOINTS


class IdentityBus:
    def __init__(self, scenario):
        self.scenario = scenario

    def read_byte_data(self, device, register):
        if register != 0 or device not in (imu.ACC, imu.GYRO):
            raise ValueError("模拟端只提供两颗芯片的身份寄存器")
        if self.scenario == "no-hat":
            raise OSError("HAT 未连接")
        if device == imu.GYRO:
            return 0 if self.scenario == "wrong-imu" else 0x0F
        return 0x1E


def reply(device, start, width):
    # Synthetic HLS response. Never use these values to populate a calibration.
    memory = bytearray(71)
    memory[:6] = bytes([3, 46, 0, 10, 1, device])
    memory[11:16] = bytes([255, 15, 70, 84, 40])
    memory[28] = 100
    memory[30:34] = bytes([1, 0, 0, 4])
    memory[56:] = struct.pack("<HHHBBBBBHH", 2048 + device, 0, 0, 74, 29, 0, 0, 0, 2048, 0)
    body = bytes([device, width + 2, 0]) + memory[start : start + width]
    return b"\xff\xff" + body + bytes([~sum(body) & 255])


class Serial:
    """Exercise the production framing and ID reorder path via a byte stream."""

    def __init__(self, scenario):
        self.scenario = scenario
        self.rx = b""

    @property
    def in_waiting(self):
        return len(self.rx)

    def reset_input_buffer(self):
        self.rx = b""

    def read(self, size):
        data, self.rx = self.rx[:size], self.rx[size:]
        return data

    def write(self, packet):
        ids = [packet[2]] if packet[4] == 2 else list(packet[7:-1])
        block = tuple(packet[5:7])
        if packet != feetech.read_request(ids, block):
            raise ValueError("模拟端拒绝非只读请求")
        if self.scenario != "no-hat":
            known = {joint.id for joint in JOINTS}
            self.rx = b"".join(reply(i, *block) for i in reversed(ids) if i in known)
            if self.scenario == "corrupt-bus" and self.rx:
                self.rx = self.rx[:-1] + bytes([self.rx[-1] ^ 1])
        return len(packet)
