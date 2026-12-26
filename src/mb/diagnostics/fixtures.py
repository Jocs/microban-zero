"""Fit sensor calibration on six faces, cross-check two tilts and three rotations."""

import json
from pathlib import Path

import numpy as np


def capture(path):
    samples = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if (
                row.get("valid") is not True
                or row.get("skipped_gyro")
                or row.get("overrun_latched")
            ):
                raise ValueError(f"{path} 含无效或丢失样本，请复测")
            try:
                samples.append([row["received_ns"], *row["accel_g"], *row["gyro_rad_s"]])
            except (KeyError, TypeError) as exc:
                raise ValueError(f"{path} 样本不完整") from exc
    series = np.array(samples, dtype=float)
    if len(series) < 100 or series.shape[1] != 7 or not np.isfinite(series).all():
        raise ValueError(f"{path} 需要至少 100 帧有效数据")
    dt = np.diff(series[:, 0]) / 1e9
    if dt.min() <= 0 or dt.max() >= 0.04:
        raise ValueError(f"{path} 时序异常")
    return series


def verify(directory):
    """File labels denote the body direction of *specific force*, in g."""
    directory = Path(directory)
    poses = np.vstack([np.eye(3), -np.eye(3)])
    faces = [capture(directory / f"{s}{a}.jsonl") for s in ("pos", "neg") for a in "xyz"]
    readings = np.array([f[:, 1:4].mean(0) for f in faces])
    offset = readings.mean(0)
    # Columns of M are the responses of the sensor to +X,+Y,+Z in body coordinates.
    m = (readings[:3] - readings[3:]).T / 2
    gains = np.linalg.norm(m, axis=1)
    if not np.all((0.8 < gains) & (gains < 1.2)) or np.linalg.det(m) <= 0:
        raise ValueError("六面比例异常或方向反射，检查标记和安装")
    scale = 1 / gains
    u, _, v = np.linalg.svd((m * scale[:, None]).T)
    rotation = u @ v
    bias = np.vstack([f[:, 4:] for f in faces]).mean(0)
    tilts = [capture(directory / f"tilt{a}.jsonl") for a in "xy"]
    expected = np.vstack([poses, [[1, 0, 1], [0, 1, 1]] / np.sqrt(2)])
    deviations = []
    for series, truth in zip(faces + tilts, expected, strict=True):
        predicted = ((series[:, 1:4] - offset) * scale) @ rotation.T
        deviations.append(float(np.sqrt(np.mean(np.sum((predicted - truth) ** 2, axis=1)))))
    errors = []
    for axis, truth in zip("xyz", np.eye(3) * np.pi / 2, strict=True):
        series = capture(directory / f"turn{axis}.jsonl")
        gyro = (series[:, 4:] - bias) @ rotation.T
        angle = np.trapezoid(gyro, x=(series[:, 0] - series[0, 0]) / 1e9, axis=0)
        errors.append(float(np.rad2deg(np.linalg.norm(angle - truth))))
    return {
        "candidate": {
            "accel_offset_g": offset.tolist(),
            "accel_scale": scale.tolist(),
            "gyro_bias_rad_s": bias.tolist(),
            "rotation_body_from_imu": rotation.tolist(),
        },
        "pose_rms_g": deviations,
        "turn_error_deg": errors,
        "within_budget": max(deviations) <= 0.01 and max(errors) <= 5,
        "motion_enabled": False,
    }
