"""Versioned per-robot drafts. Only the existing calibration audit can approve a scope."""

import json
import os
import re
import tempfile
import threading
from copy import deepcopy
from hashlib import sha256

from mb.diagnostics import calibration, hat
from mb.joints import JOINTS, NAMES

from .files import document, listed, local

POSES = [s + a for s in ("pos", "neg", "tilt", "turn") for a in ("xy" if s == "tilt" else "xyz")]
BOARD_FIELDS = {
    "hat_revision",
    "hat_unit",
    "hat_board",
    "hat_evidence",
    "hat_evidence_sha256",
    "bus",
}
IDENTITY = BOARD_FIELDS | {
    "source",
    "calibration_version",
    "port",
    "sync_read_verified",
}
UNIT = r"[\w-]{1,48}"
RESERVED = {"assets", "browser", "lab", "training"}
REVISION = r"[a-f0-9]{64}"


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(stream.name, path)
        finally:
            if os.path.exists(stream.name):
                os.unlink(stream.name)


def encode(record):
    return (
        json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2) + "\n"
    ).encode()


def revision(record):
    return sha256(encode(record)).hexdigest()


def pose_folder(base, record):
    binding = {k: record[k] for k in BOARD_FIELDS}
    return local(base, "poses", revision(binding))


def active_reviews(base, rev):
    path = local(base, "active-reviews.json")
    if not path.exists():
        return []
    active = document(path)
    scopes = active.get("scopes")
    if not isinstance(scopes, list) or not all(k in calibration.SCOPES for k in scopes):
        raise ValueError("当前复核范围无效")
    return scopes if active.get("revision") == rev else []


def validate_shape(record):
    template = calibration.template()
    if (
        record.keys() != template.keys()
        or record["motion_enabled"] is not False
        or record["schema"] != template["schema"]
        or record["table"] != template["table"]
        or not isinstance(record["joints"], dict)
        or set(record["joints"]) != set(NAMES)
        or not isinstance(record["imu"], dict)
        or record["imu"].keys() != template["imu"].keys()
        or record["source"] not in (None, "measured")
        or record["hat_revision"] != hat.C1
    ):
        raise ValueError("仅接受运动禁用的 C1 实测档案或空白 v2 草稿")

    def scalar(k, value):
        if k in ("sync_read_verified", "map_verified", "motion_enabled"):
            return type(value) is bool
        if value is None:
            return True
        if k in (
            "id",
            "mode",
            "offset",
            "zero_tick",
            "sign",
            "fixture_tick",
            "lower_rad",
            "upper_rad",
            "max_rate_rad_s",
            "fixture_rad",
        ):
            return calibration.finite(value)
        if k in ("gyro_bias_rad_s", "accel_offset_g", "accel_scale"):
            return calibration.vector(value)
        if k == "rotation_body_from_imu":
            return (
                isinstance(value, list)
                and len(value) == 3
                and all(calibration.vector(v) for v in value)
            )
        return isinstance(value, str) and len(value) <= 256

    fields = {k: v for k, v in record.items() if k not in ("imu", "joints")}
    if not all(scalar(k, v) for section in (fields, record["imu"]) for k, v in section.items()):
        raise ValueError("档案或 IMU 字段类型不符，请核对文本、数值及矩阵维度")
    for joint in JOINTS:
        axis = record["joints"][joint.name]
        if (
            not isinstance(axis, dict)
            or axis.keys() != template["joints"][joint.name].keys()
            or not all(scalar(k, v) for k, v in axis.items())
        ):
            raise ValueError("关节字段不符")
    for name in ("hat_board", "hat_evidence"):
        part = record[name]
        if part is not None and not re.fullmatch(r"(?:[\w-]+/)*[\w.-]+\.json", part):
            raise ValueError("板卡文件须为档案目录下的相对 JSON 路径")
    for name, pattern in (
        ("bus", r"/dev/i2c-[0-9]+"),
        ("port", r"/dev/tty(?:S|AMA|ACM|USB)[0-9]+"),
    ):
        if record[name] is not None and not re.fullmatch(pattern, record[name]):
            raise ValueError("请填写合法设备节点，或留空")
    encode(record)


def changes(before, after):
    result = []

    def walk(a, b, prefix):
        for k in a:
            key = f"{prefix}.{k}" if prefix else k
            if isinstance(a[k], dict):
                walk(a[k], b[k], key)
            elif a[k] != b[k] or type(a[k]) is not type(b[k]):
                result.append(dict(field=key, old=a[k], new=b[k]))

    walk(before, after, "")
    return result


class Profiles:
    def __init__(self, root):
        self.root = root
        self.lock = threading.RLock()

    def base(self, unit):
        if not isinstance(unit, str) or not re.fullmatch(UNIT, unit):
            raise ValueError("档案名限 1–48 位文字、数字、下划线或短横线")
        if unit.casefold() in RESERVED:
            raise ValueError("该名称为系统目录保留，请更换档案名")
        return local(self.root, unit)

    def units(self):
        return sorted(
            {
                p.parent.name
                for mask in ("*/draft.json", "*/calibration.json")
                for p in listed(self.root, mask)
                if re.fullmatch(UNIT, p.parent.name) and p.parent.name.casefold() not in RESERVED
            }
        )

    def current(self, unit):
        base = self.base(unit)
        for name in ("draft.json", "calibration.json"):
            path = local(base, name)
            if path.exists():
                data = document(path)
                validate_shape(data)
                return data
        return calibration.template()

    def audit(self, unit, record):
        base = self.base(unit)
        return {
            scope: calibration.audit(record, scope, directory=base) for scope in calibration.SCOPES
        }

    def view(self, unit):
        with self.lock:
            base = self.base(unit)
            data = self.current(unit)
            rev = revision(data)
            history = []
            for path in listed(base, "revision-*.json"):
                old = path.stem.removeprefix("revision-")
                if re.fullmatch(REVISION, old) and old != rev:
                    history.append(dict(revision=old, changed=path.stat().st_mtime))
            audits = self.audit(unit, data)
            signed = []
            for scope in active_reviews(base, rev):
                path = local(base, f"reviewed-{scope}-{rev}.json")
                if (
                    not audits[scope]["issues"]
                    and path.is_file()
                    and revision(document(path)) == rev
                ):
                    signed.append(scope)
            valid = []
            for j in JOINTS:
                try:
                    calibration.validate_joint(j, data["joints"][j.name])
                    valid.append(j.id)
                except ValueError:
                    pass
            poses = pose_folder(base, data)
            return dict(
                unit=unit,
                record=data,
                revision=rev,
                audits=audits,
                verified=valid,
                saved=local(base, "draft.json").exists(),
                signed=signed,
                poses=[p for p in POSES if local(poses, p + ".jsonl").is_file()],
                history=sorted(history, key=lambda x: x["changed"], reverse=True),
            )

    def edit(self, unit, expected, section, fields=None, review=False, commit=False):
        with self.lock:
            base = self.base(unit)
            old = self.current(unit)
            if expected != revision(old):
                raise ValueError("草稿已被其他窗口更新，请重新打开后再修改")
            data = deepcopy(old)
            reset_imu = False
            if section == "restore":
                if not re.fullmatch(REVISION, fields):
                    raise ValueError("无效版本")
                data = document(local(base, f"revision-{fields}.json"))
                if revision(data) != fields:
                    raise ValueError("存档已变化，请检查原件")
            elif section == "identity":
                if not isinstance(fields, dict) or not fields.keys() <= IDENTITY:
                    raise ValueError("不允许修改这些档案字段")
                data.update(fields)
                reset_imu = any(old[k] != data[k] for k in BOARD_FIELDS)
                if reset_imu:
                    data["imu"] = calibration.template()["imu"]
                if old["port"] != data["port"]:
                    data["sync_read_verified"] = False
            elif section in NAMES or section == "imu":
                row = data["imu"] if section == "imu" else data["joints"][section]
                if not isinstance(fields, dict) or not fields.keys() <= row.keys():
                    raise ValueError("不允许修改这些测量字段")
                original = row.copy()
                row.update(fields)
                if row != original and review is not True:
                    row["verified_by"] = None
                if section != "imu" and any(
                    original[k] != row[k]
                    for k in ("id", "model", "firmware", "model_code", "offset", "mode")
                ):
                    data["sync_read_verified"] = False
            else:
                raise ValueError("未知标定项")
            validate_shape(data)
            diff = changes(old, data)
            rev = revision(data)
            if commit is not True:
                return dict(
                    diff=diff, revision=rev, audits=self.audit(unit, data), reset_imu=reset_imu
                )
            if diff or not local(base, "draft.json").exists():
                for record in (old, data):
                    path = local(base, f"revision-{revision(record)}.json")
                    if not path.exists():
                        atomic(path, encode(record))
                    elif revision(document(path)) != revision(record):
                        raise ValueError("档案版本冲突")
                # Returning to an archived revision must not reactivate its old approval.
                if diff and active_reviews(base, rev):
                    local(base, "active-reviews.json").unlink()
                atomic(local(base, "draft.json"), encode(data))
            return self.view(unit)

    def sign(self, unit, expected, scope):
        with self.lock:
            base = self.base(unit)
            record = self.current(unit)
            if expected != revision(record) or scope not in calibration.SCOPES:
                raise ValueError("档案版本或范围已变化")
            if self.audit(unit, record)[scope]["issues"]:
                raise ValueError("该范围审计未通过")
            path = local(base, f"reviewed-{scope}-{expected}.json")
            if not path.exists():
                atomic(path, encode(record))
            if revision(document(path)) != expected:
                raise ValueError("复核版本摘要不符")
            scopes = sorted(set(active_reviews(base, expected)) | {scope})
            atomic(
                local(base, "active-reviews.json"), encode(dict(revision=expected, scopes=scopes))
            )
            return self.view(unit)
