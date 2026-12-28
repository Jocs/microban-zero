"""The immutable 19-axis clip contract, sampled at the same rate as the controller."""

import math
import time
import uuid
from hashlib import sha256

import numpy as np

from mb.console.files import local
from mb.joints import JOINTS, LOWER, NAMES, RATE, ROOT, UPPER
from mb.policy import digest, physics_identity

from .storage import decode, encode, identifier, integer, locked, read, write

TEMPLATE = ROOT / "docs/examples/lab/shallow-squat.json"
FIELDS = {"schema", "name", "physics", "joint_order", "hz", "end_frame", "interpolation", "keys"}


def shape(clip):
    if not isinstance(clip, dict) or clip.keys() != FIELDS or clip["schema"] != "mb.lab.clip.v1":
        raise ValueError("动作格式须为 mb.lab.clip.v1，不能增删字段")
    name = clip["name"]
    if (
        not isinstance(name, str)
        or not 1 <= len(name.strip()) <= 48
        or not name.strip().isprintable()
    ):
        raise ValueError("请输入 1–48 个可显示字符的动作名称")
    if type(clip["hz"]) is not int or clip["hz"] != 50 or clip["interpolation"] != "linear":
        raise ValueError("仅支持 50 Hz 线性插值")
    if clip["joint_order"] != list(NAMES):
        raise ValueError("19 轴顺序不符，头部必须为独立末轴")
    if not isinstance(clip["physics"], dict) or not all(
        isinstance(v, str) for v in clip["physics"].values()
    ):
        raise ValueError("物理身份结构有误")
    end = integer(clip["end_frame"], 25, 500, "结束帧")
    keys = clip["keys"]
    if not isinstance(keys, list) or not 2 <= len(keys) <= 48:
        raise ValueError("动作需要 2–48 个整身关键帧")
    last = -1
    for key in keys:
        if not isinstance(key, dict) or key.keys() != {"frame", "q_rad"}:
            raise ValueError("关键帧只能含 frame 和 q_rad")
        frame = integer(key["frame"], 0, end, "关键帧")
        if frame <= last:
            raise ValueError(f"第 {frame} 帧重复或乱序，关键帧须严格递增")
        last = frame
        angles = key["q_rad"]
        if not isinstance(angles, list) or len(angles) != len(JOINTS):
            raise ValueError(f"第 {frame} 帧需要完整的 19 轴")
        for j, q in zip(JOINTS, angles, strict=True):
            if type(q) not in (float, int) or not -1e6 <= q <= 1e6 or not math.isfinite(q):
                raise ValueError(f"第 {frame} 帧 ID {j.id} 需要有限弧度数值")
    if keys[0]["frame"] or last != end:
        raise ValueError(f"必须包含第 0 帧和第 {end} 帧")
    if len(encode(clip)) > 32_000:
        raise ValueError("动作过大，请精简关键帧")
    return dict(clip, name=name.strip())


def interpolate(clip):
    keys = clip["keys"]
    times = [k["frame"] for k in keys]
    values = np.asarray([k["q_rad"] for k in keys], dtype=np.float64)
    ticks = np.arange(clip["end_frame"] + 1)
    return np.stack([np.interp(ticks, times, a) for a in values.T], axis=1)


def active_mask(ref):
    return np.ptp(ref[:, :-1], axis=0) > 0.01


def inspect(clip, physics):
    clip = shape(clip)
    if clip["physics"] != physics:
        raise ValueError("动作物理模型与当前 CAD、关节表或场景摘要不匹配，仅可查看原始数据")
    ref = interpolate(clip)
    if np.any(ref[0]):
        j = JOINTS[np.flatnonzero(ref[0])[0]]
        raise ValueError(f"第 0 帧 ID {j.id} 必须从中立位 0 rad 开始")
    outside = (ref < LOWER - 1e-9) | (ref > UPPER + 1e-9)
    speed = np.abs(np.diff(ref, axis=0, prepend=ref[:1])) * 50
    errors = np.argwhere(outside | (speed > RATE + 1e-6))
    if len(errors):
        frame, i = errors[0]
        j = JOINTS[i]
        where = f"第 {frame} 帧（{frame / 50:.2f} s）ID {j.id} 目标 {ref[frame, i]:.5g} rad"
        if outside[frame, i]:
            raise ValueError(f"{where} 越界，允许 {j.lower} 至 {j.upper} rad")
        raise ValueError(
            f"{where} 过快，{speed[frame, i]:.4g} rad/s 超过 {j.rate} rad/s，请延长本段"
        )
    return ref


def checked(clip, physics=None, *, tracking=False):
    ref = inspect(clip, physics or physics_identity())
    if tracking and not active_mask(ref).any():
        raise ValueError("18 个策略轴均无有效变化，纯头部或静止动作仅可试跑")
    return ref


def template():
    clip = read(TEMPLATE, 32768)
    return dict(
        id="sample",
        version=1,
        revision="sample",
        clip=clip,
        sha256=digest(clip),
        file_sha256=sha256(TEMPLATE.read_bytes()).hexdigest(),
        updated=TEMPLATE.stat().st_mtime,
        parent=None,
        draft=False,
    )


def validate_import(raw, physics):
    if not isinstance(raw, str) or len(raw.encode()) > 32768:
        raise ValueError("请选择不超过 32 KiB 的 UTF-8 JSON 动作")
    clip = shape(decode(raw.lstrip("\ufeff")))
    checked(clip, physics)
    return clip


class Library:
    def __init__(self, root):
        self.root = root
        self._physics = None

    def base(self, ident):
        return local(self.root, "local", "lab", "clips", identifier(ident))

    def get(self, id, version=None, *, draft=False):
        if type(draft) is not bool:
            raise ValueError("草稿参数无效")
        if draft and version is not None:
            raise ValueError("请单独选择草稿或已保存版本")
        if version is not None:
            integer(version, 1, 10000, "版本")
        if id == "sample":
            if version not in (1, None) or draft:
                raise ValueError("浅蹲示例只有一个只读版本")
            row = template()
            head = {"version": 1, "revision": "sample"}
        else:
            base = self.base(id)
            head = read(local(base, "index.json"))
            if draft and head["draft"]:
                row = head["draft"]
            else:
                v = version if version is not None else head["version"]
                if not 1 <= v <= head["version"]:
                    raise ValueError("找不到已保存版本，请先保存动作")
                stamp = identifier(head["versions"][v - 1])
                row = read(local(base, stamp + ".json"))
                if row["version"] != v or row["draft"] or row["revision"] != stamp:
                    raise ValueError("动作版本不一致")
            if row["id"] != id or row["sha256"] != digest(row["clip"]):
                raise ValueError("动作内容已变更，请检查本地文件")
        if self._physics is None:
            self._physics = physics_identity()
        # Opening a published revision does not acknowledge an unpublished draft.
        # Its writer alone can advance the draft's token until another editor loads it.
        unseen_draft = bool(head.get("draft")) and not row["draft"]
        return dict(
            row,
            latest=head["version"],
            expected=row["revision"] if unseen_draft else head["revision"],
            unseen_draft=unseen_draft,
            compatible=row["clip"]["physics"] == self._physics
            and row["clip"]["joint_order"] == list(NAMES),
        )

    def save(self, clip, id=None, expected=None, draft=False, parent=None):
        if type(draft) is not bool or id == "sample":
            raise ValueError("模板只读，请另存为新动作")
        clip = shape(clip)
        current = physics_identity()
        self._physics = current
        if clip["physics"] != current:
            raise ValueError("模型不匹配，请用当前版本重新编辑")
        if not draft:
            checked(clip, current)
        if parent is not None:
            if not isinstance(parent, dict) or parent.keys() != {"id", "version"}:
                raise ValueError("来源版本有误")
            integer(parent["version"], 1, 10000, "来源版本")
            self.get(**parent)
        ident = uuid.uuid4().hex if id is None else identifier(id)
        base = self.base(ident)
        if id is not None and not local(base, "index.json").is_file():
            raise ValueError("找不到动作，请重载或另存")
        with locked(local(base, ".lock"), blocking=True):
            path = local(base, "index.json")
            if id is None:
                head = dict(version=0, revision=None, versions=[], draft=None)
            else:
                head = read(path)
            if expected != head["revision"]:
                raise ValueError("版本冲突，另一窗口已修改，请重载或另存为新动作")
            version = head["version"] + int(not draft)
            integer(version, 0, 10000, "版本")
            stamp = uuid.uuid4().hex
            row = dict(
                id=ident,
                version=version,
                revision=stamp,
                updated=time.time(),
                parent=parent,
                clip=clip,
                sha256=digest(clip),
                draft=draft,
            )
            if not draft:
                write(local(base, stamp + ".json"), row)
                head["versions"].append(stamp)
            head.update(version=version, revision=stamp, draft=row if draft else None)
            write(path, head)
        return dict(row, latest=version, expected=stamp, compatible=True)

    def catalogue(self, *, published=False):
        """The editor opens drafts. A training selector must name the immutable version."""
        directory = local(self.root, "local", "lab", "clips")
        if not directory.is_dir():
            return []
        rows = []
        for base in directory.iterdir():
            if not base.is_dir() or base.is_symlink():
                continue
            try:
                row = self.get(base.name, draft=not published)
                clip = row.pop("clip")
                rows.append(dict(row, name=clip["name"], end_frame=clip["end_frame"]))
            except (OSError, ValueError, KeyError, TypeError, IndexError):
                continue
        return sorted(rows, key=lambda row: -row["updated"])
