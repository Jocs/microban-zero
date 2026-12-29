"""Offline installer check. No device paths, user models or motion commands."""

import json
import sys

import numpy as np

from . import board
from .joints import ROOT
from .policy import OnnxPolicy


def check():
    # Import the native extensions that the daemon will need before activation.
    import serial
    import smbus2
    from PIL import Image

    if not (serial.Serial and smbus2.SMBus and Image.core):
        raise RuntimeError("板端诊断依赖不完整")
    policy = OnnxPolicy(ROOT / "checks/onnx")
    if policy.kind != "MOCK":
        raise ValueError("仅允许随程序安装的自检网络")
    # The build-time graph projects all 63 inputs onto 18 channels. Check
    # every input separately, including the previous action and velocity tail.
    inputs = np.eye(63, dtype=np.float32)
    outputs = np.stack([policy(obs) for obs in inputs])
    expected = np.arange(63)[:, None] % 18 == np.arange(18)
    error = float(np.max(np.abs(outputs - expected)))
    if error >= 1e-4 or "mujoco" in sys.modules:
        raise RuntimeError("ONNX 向量复算失败或误加载仿真环境")
    return dict(
        result="PASS",
        motion_enabled=False,
        kind="SELFTEST",
        count=len(inputs),
        max_error=error,
        packages=board.doctor()["packages"],
    )


if __name__ == "__main__":
    print(json.dumps(check(), allow_nan=False))
