"""File boundaries for lab jobs. Only server-issued IDs enter this namespace."""

import gzip
import io
import math
import re
import time
import zlib
from hashlib import sha256

from mb.files import decode, encode, local, replace_bytes
from mb.locking import acquire as acquire
from mb.locking import locked as locked
from mb.policy import digest

MAX_TRAJECTORY = 16 * 1024 * 1024
TERMINAL = {"failed", "completed", "stopped", "interrupted"}


def identifier(value, pattern=r"[0-9a-f]{32}"):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError("编号无效，请刷新列表后重新选择")
    return value


def integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name}须为 {low}–{high} 的整数")
    return value


def read_bytes(path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError(f"{path.name} 缺失、类型不符或超出大小限制，请检查本地文件")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("文件过大")
    return data


def read(path, limit=2_000_000):
    data = decode(read_bytes(path, limit).decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("需要 JSON 对象")
    return data


def atomic(path, data, *, sync=True):
    if path.is_symlink():
        raise ValueError("禁止访问符号链接")
    replace_bytes(path, data, sync=sync)


def write(path, value, *, sync=True):
    atomic(path, encode(value), sync=sync)


def write_episode(folder, result, frames):
    ident = identifier(result["eval_id"], r"[a-z0-9-]{1,64}")
    raw = encode(frames)
    if len(raw) > MAX_TRAJECTORY or len(frames) > 2500:
        raise ValueError("本次轨迹过大，证据未写入")
    meta = dict(
        result,
        states=len(frames),
        recorded_at=time.time(),
        trajectory_sha256=sha256(raw).hexdigest(),
    )
    path = local(folder, "episodes", ident + ".json.gz")
    if path.exists():
        raise ValueError("该轨迹已保存，禁止覆盖")
    blob = gzip.compress(raw, compresslevel=1, mtime=0)
    meta.update(compressed_sha256=sha256(blob).hexdigest(), compressed_bytes=len(blob))
    atomic(path, blob)
    write(local(folder, "episodes", ident + ".json"), meta)
    return meta


def evidence_index(folder, row):
    """Bind the ordered set of saved episodes and their statistics to the final result."""
    records = {}
    for ident in row["evaluations"]:
        identifier(ident, r"[a-z0-9-]{1,64}")
        meta = read(local(folder, "episodes", ident + ".json"))
        if ident in records or meta["eval_id"] != ident or meta["run_id"] != folder.name:
            raise ValueError("评估索引重复或来源错误")
        records[ident] = digest(meta)
    return dict(
        schema="mb.lab.evidence.v1",
        run_id=folder.name,
        environment_sha256=digest(read(local(folder, "environment.json"))),
        evaluations=row["evaluations"],
        episode_sha256=records,
        checkpoints=row["checkpoints"],
    )


def receipt(folder, row):
    if not row.get("evidence_sha256"):
        return None
    index = read(local(folder, "evidence.json"))
    if (
        index.get("schema") != "mb.lab.evidence.v1"
        or index.get("run_id") != folder.name
        or digest(index) != row["evidence_sha256"]
        or row["evaluations"] != index["evaluations"]
        or row["checkpoints"] != index["checkpoints"]
    ):
        raise ValueError("评估索引被修改，证据不完整")
    return index


def episode_file(folder, ident, index=None):
    identifier(ident, r"[a-z0-9-]{1,64}")
    meta = read(local(folder, "episodes", ident + ".json"))
    data = read_bytes(local(folder, "episodes", ident + ".json.gz"), MAX_TRAJECTORY)
    if (
        meta.get("run_id") != folder.name
        or meta.get("eval_id") != ident
        or (index is not None and digest(meta) != index["episode_sha256"].get(ident))
        or len(data) != meta.get("compressed_bytes")
        or sha256(data).hexdigest() != meta.get("compressed_sha256")
    ):
        raise ValueError("评估来源、压缩文件大小或摘要不匹配，证据不完整")
    return meta, data


def frame_valid(row):
    def vector(name, n, optional=False):
        data = row.get(name)
        if data is None:
            return optional
        return (
            isinstance(data, list)
            and len(data) == n
            and all(
                type(x) in (int, float) and -1e100 < x < 1e100 and math.isfinite(x) for x in data
            )
        )

    if not isinstance(row, dict) or not vector("q_rad", 19):
        return False
    for field in ("dq_rad_s", "desired_rad", "ref_rad", "applied_rad", "target_rad"):
        if not vector(field, 19, optional=True):
            return False
    for field in ("gyro", "gravity", "command", "velocity_m_s", "root_xyz_m"):
        if not vector(field, 3, optional=True):
            return False
    if not vector("raw_action", 18, optional=True) or not vector(
        "root_quat_wxyz", 4, optional=True
    ):
        return False
    quat = row.get("root_quat_wxyz")
    if quat is not None and abs(sum(x * x for x in quat) - 1) > 1e-5:
        return False
    if "feet" in row and not (
        isinstance(row["feet"], list)
        and len(row["feet"]) == 2
        and all(type(x) is bool for x in row["feet"])
    ):
        return False
    return True


def episode(folder, ident, index=None):
    meta, data = episode_file(folder, ident, index)
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            raw = stream.read(MAX_TRAJECTORY + 1)
    except (OSError, EOFError, zlib.error) as exc:
        raise ValueError("轨迹压缩数据损坏，不能作为完整证据") from exc
    if len(raw) > MAX_TRAJECTORY or sha256(raw).hexdigest() != meta["trajectory_sha256"]:
        raise ValueError("轨迹大小或摘要不符，证据不完整")
    rows = decode(raw)
    if (
        not isinstance(rows, list)
        or not 0 < len(rows) == meta["states"] <= 2500
        or ("metrics" in meta and meta["metrics"]["frames"] + 1 != len(rows))
        or any(
            not frame_valid(r)
            or type(r["frame"]) is not int
            or r["frame"] != i
            or r["sim_ms"] != i * 20
            or r["eval_id"] != ident
            or r["run_id"] != folder.name
            for i, r in enumerate(rows)
        )
    ):
        raise ValueError("轨迹缺帧、向量损坏或编号不一致")
    return meta, rows
