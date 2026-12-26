"""Offline acceptance of signed, per-assembly measurement records."""

import math
import re

import numpy as np

from mb.joints import JOINTS, NAMES, decode, encode

from . import hat
from .feetech import TABLE

SCOPES = {
    "left_ankle": ("left_ankle_",),
    "left_leg": ("left_hip_", "left_knee", "left_ankle_"),
    "legs": ("left_hip_", "left_knee", "left_ankle_", "right_hip_", "right_knee", "right_ankle_"),
    "all": ("",),
}
SCHEMA = "microban-zero.calibration.2"


def template():
    axis = {
        "id": None,
        "model": None,
        "firmware": None,
        "model_code": None,
        "map_verified": False,
        "mode": None,
        "offset": None,
        "zero_tick": None,
        "sign": None,
        "lower_rad": None,
        "upper_rad": None,
        "max_rate_rad_s": None,
        "fixture_rad": None,
        "fixture_tick": None,
        "verified_by": None,
    }
    return {
        "schema": SCHEMA,
        "calibration_version": None,
        "motion_enabled": False,
        "source": None,
        "hat_revision": hat.C1,
        "hat_unit": None,
        "hat_board": None,
        "hat_evidence": None,
        "hat_evidence_sha256": None,
        "table": TABLE,
        "sync_read_verified": False,
        "port": None,
        "bus": None,
        "imu": {
            "driver": None,
            "rotation_body_from_imu": None,
            "gyro_bias_rad_s": None,
            "accel_offset_g": None,
            "accel_scale": None,
            "verified_by": None,
        },
        "joints": {name: axis.copy() for name in NAMES},
    }


def finite(x):
    return type(x) in (int, float) and math.isfinite(x)


def string(x):
    return isinstance(x, str) and bool(x.strip())


def vector(x):
    return isinstance(x, list) and len(x) == 3 and all(map(finite, x))


def validate_imu(imu):
    if not isinstance(imu, dict) or imu.get("driver") != "bmi088":
        raise ValueError("仅支持已核实的 BMI088")
    rotation = imu.get("rotation_body_from_imu")
    if not isinstance(rotation, list) or len(rotation) != 3 or not all(map(vector, rotation)):
        raise ValueError("缺少 3×3 安装矩阵")
    r = np.array(rotation, dtype=float)
    if not np.allclose(r @ r.T, np.eye(3), atol=1e-4) or abs(np.linalg.det(r) - 1) > 1e-4:
        raise ValueError("安装矩阵非正交或含反射")
    for k in ("gyro_bias_rad_s", "accel_offset_g", "accel_scale"):
        if not vector(imu.get(k)):
            raise ValueError(f"请填写 {k}")
    if min(imu["accel_scale"]) <= 0 or not string(imu.get("verified_by")):
        raise ValueError("检查加速度比例与 IMU 人工签核")


def validate_joint(joint, row):
    if not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] != joint.id:
        raise ValueError(f"核对主 ID，预期 {joint.id}")
    if row.get("model") != "HD-1910-C001" or row.get("map_verified") is not True:
        raise ValueError("型号或内存表未确认")
    firmware = row.get("firmware")
    code = row.get("model_code")
    if not (
        string(firmware)
        and re.fullmatch(r"3\.[45][0-9]", firmware)
        and string(code)
        and re.fullmatch(r"10\.[0-9]{1,3}", code)
        and int(code.split(".")[1]) <= 255
    ):
        raise ValueError("固件或型号代码不在候选 HLS 系列")
    if type(row.get("mode")) is not int or row["mode"] not in (0, 4):
        raise ValueError("缺少已核对的位置模式 0 或 4")
    if type(row.get("offset")) is not int or not -4095 <= row["offset"] <= 4095:
        raise ValueError("须记录单圈位置偏移")
    lower, upper, rate, q = (
        row.get(k) for k in ("lower_rad", "upper_rad", "max_rate_rad_s", "fixture_rad")
    )
    if (
        not all(map(finite, (lower, upper, rate, q)))
        or not lower <= q <= upper
        or lower >= upper
        or rate <= 0
    ):
        raise ValueError("检查安全角域、夹具角及限速")
    zero, sign = row.get("zero_tick"), row.get("sign")
    for limit in (lower, upper):
        encode(limit, zero, sign)
    fixture = row.get("fixture_tick")
    delta = decode(fixture, zero, sign)
    if abs(fixture - zero) < 2 or abs(delta - q) > math.tau / 4096:
        raise ValueError("非零夹具读数与零位或方向不符（容差 1 tick）")
    if not string(row.get("verified_by")):
        raise ValueError("缺少人工签核")


def audit(record, scope="all", *, directory="."):
    if (
        not isinstance(record, dict)
        or record.get("schema") != SCHEMA
        or record.get("motion_enabled") is not False
    ):
        raise ValueError("校准格式不符或未明确禁用运动")
    axes = record.get("joints")
    if not isinstance(axes, dict) or set(axes) != set(NAMES):
        raise ValueError("保留全部 19 个关节，未装轴测量字段留空")
    if record.get("table") != TABLE:
        raise ValueError("未知内存表，仅允许执行只读 inspect")
    issues = []
    if not string(record.get("calibration_version")) or record.get("source") != "measured":
        issues.append("记录标定版本与实测来源 measured")
    try:
        hat.verify_profile(record, directory)
    except (ValueError, OSError) as exc:
        issues.append(f"hat: {exc}")
    if scope == "all" and record.get("sync_read_verified") is not True:
        issues.append("未逐颗核对唯一 ID 及全身同步读")
    try:
        validate_imu(record.get("imu"))
    except ValueError as exc:
        issues.append(f"imu: {exc}")
    selected = [j for j in JOINTS if j.name.startswith(SCOPES[scope])]
    for joint in selected:
        try:
            validate_joint(joint, axes[joint.name])
        except ValueError as exc:
            issues.append(f"{joint.name}: {exc}")
    return {
        "scope": scope,
        "checked": len(selected),
        "issues": issues,
        "whole_body_audit": (scope == "all" and not issues),
        "motion_enabled": False,
    }
