"""Read-only catalogue, aligned feedback, bounded history pages and offline recomputation."""

import math
import re
from collections import Counter
from hashlib import sha256
from statistics import mean

import numpy as np

from mb.control import feedback
from mb.demo import TAMPER_FRAME, verify_replay
from mb.diagnostics import feetech, trace
from mb.joints import FEEDBACK_TOLERANCE, JOINTS
from mb.records import metadata

from .files import document, lines, listed, local

PAGE = 1200
IDS = tuple(j.id for j in JOINTS)
CODES = {
    "imu_stale",
    "imu_timeout",
    "bus_error",
    "bus_snapshot",
    "feedback_limit",
    "invalid_timestamp",
    "non_monotonic_clock",
    "attitude",
    "policy_failure",
    "control_timeout",
    "log_error",
    "bad_packet",
    "recovered",
    "invalid_sample",
}
STATES = {
    "DISARMED",
    "HOLD",
    "NEUTRAL",
    "STAND",
    "SQUAT",
    "STOPPING",
    "WALK",
    "FAULT",
    "SHADOW",
    "CAPTURED",
}


def key(root, path, identity=None):
    # A CLI run may replace an earlier recording at the same path.
    value = str(path.relative_to(root))
    if isinstance(identity, str):
        value += "\0" + identity
    return sha256(value.encode()).hexdigest()[:24]


def number(x):
    if type(x) is int and x.bit_length() > 64:
        return None
    return x if type(x) in (int, float) and math.isfinite(x) else None


def brief(report):
    return {
        k: report.get(k) if isinstance(report.get(k), str) else None
        for k in (
            "run_id",
            "scenario",
            "backend",
            "result",
            "version",
            "policy",
            "timebase",
            "asset_sha256",
            "joint_sha256",
            "cad_sha256",
            "reason",
        )
    } | {k: number(report.get(k)) for k in ("period_ms", "dropped")}


def catalogue(root):
    for pattern in ("**/ticks.jsonl", "diagnostics/*.jsonl"):
        for path in listed(root, pattern):
            diagnostic = path.parent == root / "diagnostics"
            if diagnostic and pattern.startswith("**"):
                continue
            info = (
                path.with_suffix(".jsonl.summary.json")
                if diagnostic
                else path.with_name("summary.json")
            )
            error = None
            report = {}
            try:
                report = document(local(root, info.relative_to(root)))
            except FileNotFoundError:
                error = "缺少摘要文件，无法复算"
            except (ValueError, TypeError, OSError) as exc:
                error = f"摘要不可用 · {exc}"
            if report.get("scenario") == "imu_freeze":
                current = metadata("", "")
                if any(
                    report.get(k) != current[k]
                    for k in ("version", "joint_sha256", "cad_sha256", "asset_sha256")
                ):
                    error = "版本、关节表或资产摘要不符，仅供回看"
            try:
                changed = path.stat().st_mtime
            except OSError:
                continue
            yield (
                path,
                info,
                dict(
                    brief(report),
                    id=key(root, path, report.get("run_id")),
                    name=str((path if diagnostic else path.parent).relative_to(root)),
                    changed=changed,
                    error=error,
                    diagnostic=diagnostic,
                ),
            )


def runs(root):
    return sorted(
        (item for _, _, item in catalogue(root)), key=lambda r: r["changed"], reverse=True
    )


def resolve(root, run):
    for path, info, item in catalogue(root):
        if item["id"] == run:
            return path, info, item
    raise ValueError("记录不存在，请刷新运行列表")


def align(rows, expected=IDS):
    """Never present a partial or ambiguous bus transaction as a valid pose."""
    counts = Counter(r.get("id") for r in rows if type(r.get("id")) is int)
    bad = {i for i in expected if counts[i] != 1}
    bad.update(i for i in counts if i not in expected)
    bad.update(
        r["id"]
        for r in rows
        if type(r.get("id")) is int and (r.get("error") or r.get("valid") is False)
    )
    error = None
    if bad or len(rows) != len(expected) or sum(counts.values()) != len(rows):
        error = "bus_snapshot"
    elif tuple(expected) == IDS:
        try:
            if any(number(r.get(k)) is None for r in rows for k in ("q", "dq")):
                raise ValueError("bus_snapshot")
            feedback(rows)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            error = "feedback_limit" if str(exc) == "feedback_limit" else "bus_snapshot"
            bad.update(
                r["id"] for r in rows if number(r.get("q")) is None or number(r.get("dq")) is None
            )
            if error == "feedback_limit":
                by_id = {r["id"]: r["q"] for r in rows}
                bad.update(
                    j.id
                    for j in JOINTS
                    if not j.lower - FEEDBACK_TOLERANCE
                    <= by_id[j.id]
                    <= j.upper + FEEDBACK_TOLERANCE
                )
    return (
        {r["id"]: r for r in rows if type(r.get("id")) is int and counts[r["id"]] == 1},
        sorted(bad),
        error,
    )


def vector(value):
    if (
        isinstance(value, list)
        and len(value) == len(IDS)
        and all(number(x) is not None for x in value)
    ):
        return value
    return None


def snapshot(row):
    """Normalize simulation and SHADOW without manufacturing missing measurements."""
    sample = row.get("input", {})
    shadow = row.get("mode") == "SHADOW"
    imu = row.get("imu", {}) if shadow else sample.get("imu", {})
    state = "SHADOW" if shadow else row.get("state")
    reason = row.get("reason")
    if (
        type(row["frame"]) is not int
        or state not in STATES
        or (reason is not None and not isinstance(reason, str))
    ):
        raise ValueError("帧号、控制器状态或原因无效")
    for k in ("dropped", "bus_errors"):
        if k in row and (type(row[k]) is not int or number(row[k]) is None or row[k] < 0):
            raise ValueError(f"{k} 计数无效")
    for k in ("start_ms", "work_ms", "inference_ms", "infer_ms", "imu_age_ms", "wall_ms"):
        if row.get(k) is not None and number(row[k]) is None:
            raise ValueError(f"{k} 数值无效")
    bad = []
    error = None
    if shadow:
        q, dq = vector(row.get("q")), vector(row.get("dq"))
        target, ticks = vector(row.get("target_rad")), vector(row.get("target_ticks"))
        obs = row.get("observation", [])
        imu = {**imu, "gravity": obs[3:6], "gyro": obs[:3]}
        if (
            q is None
            or dq is None
            or row.get("motion_enabled") is not False
            or row.get("bus_errors")
        ):
            reason = "bus_snapshot"
            q = dq = target = ticks = None
    else:
        by_id, bad, error = align(sample.get("rows", []))
        if error or row.get("bus_errors"):
            q = dq = None
            reason = reason or error or "bus_error"
        else:
            q, dq = ([by_id[i][k] for i in IDS] for k in ("q", "dq"))
        target = vector(row.get("target"))
        out = {x["id"]: x["tick"] for x in row.get("ticks") or []}
        ticks = [out.get(i) for i in IDS] if out else None
    return dict(
        frame=row["frame"],
        ms=row.get("start_ms"),
        wall=row.get("wall_ms"),
        q=q,
        dq=dq,
        target=target,
        ticks=ticks,
        state=state,
        reason=reason,
        feedback_error=error,
        imu={
            k: imu.get(k)
            for k in ("gravity", "gyro", "seq", "valid", "sample_ms", "receive_ms", "received_ns")
        },
        age=row.get("imu_age_ms"),
        fresh=row.get("imu_fresh"),
        source="receive" if shadow else "sample",
        bad=bad,
        bus=row.get("bus_errors"),
        work=row.get("work_ms"),
        infer=row.get("infer_ms" if shadow else "inference_ms"),
        velocity=row.get("velocity"),
        req=sample.get("req"),
        enabled=row.get("actuation_enabled"),
        contacts=row.get("contacts"),
        accepted_seq=row.get("accepted_seq"),
        dropped=row.get("dropped", 0),
    )


def read_packet(row):
    """Recheck the raw read and every reply, including its ID and checksum."""
    ids = []
    try:
        request = bytes.fromhex(row["tx"])
        ids, width = trace.transaction(request)
        if not ids or row.get("valid") is not True:
            return ids, None
        replies = feetech.replies(bytes.fromhex(row["rx"]), ids, width)
        if tuple(request[5:7]) == feetech.FEEDBACK:
            return ids, {i: feetech.feedback(data) for i, data in replies.items()}
        return ids, {}
    except (KeyError, ValueError, TypeError, TimeoutError):
        return ids, None


def diagnostic(row, index, scenario, origin):
    stamp = row.get("received_ns", row.get("start_ns"))
    ms = (stamp - origin) / 1e6 if stamp is not None and origin is not None else None
    valid = row.get("valid") is True
    if scenario == "bus" or "tx" in row:
        ids, values = read_packet(row)
        valid = values is not None
        return dict(
            frame=index,
            ms=ms,
            state="CAPTURED",
            imu={},
            source="receive",
            reason=None if valid else "bad_packet",
            bad=[] if valid else ids,
            read_ids=ids,
            feedback=values,
            bus=int(not valid),
            packet=row,
        )
    imu = dict(
        seq=row.get("seq"),
        gyro=row.get("gyro_rad_s"),
        accel=row.get("accel_g"),
        valid=valid,
        received_ns=stamp,
        temperature=row.get("temperature_c"),
    )
    return dict(
        frame=index,
        ms=ms,
        state="CAPTURED",
        imu=imu,
        source="receive",
        reason=None if valid else "invalid_sample",
        fresh=valid,
    )


def event(frame, code, module="control", level="info", ids=()):
    return dict(
        frame=frame["frame"],
        ms=frame.get("ms"),
        code=code,
        module=module,
        level=level,
        ids=list(ids),
    )


def changes(frame, prev):
    if frame["state"] != prev.get("state"):
        yield event(frame, frame["state"], level="error" if frame["state"] == "FAULT" else "info")
    reason = frame.get("reason")
    if reason and reason != prev.get("reason"):
        yield event(
            frame,
            reason,
            "imu"
            if "imu" in reason
            else "bus"
            if frame.get("bus") or frame.get("bad")
            else "control",
            "warn" if reason == "imu_stale" else "error",
            frame.get("bad", []),
        )
    if frame.get("fresh") and prev.get("fresh") is False:
        yield event(frame, "recovered", "imu")
    if frame.get("dropped", 0) > prev.get("dropped", 0):
        yield event(frame, "control_timeout", "control", "warn")
    if frame.get("bad") and frame["bad"] != prev.get("bad") and reason == prev.get("reason"):
        yield event(
            frame, frame.get("feedback_error") or "bus_snapshot", "bus", "error", frame["bad"]
        )
    if frame.get("read_ids"):
        yield event(frame, "read_packet", "bus", "info", frame["read_ids"])


def stats(frames):
    result = {}
    for k in ("work", "infer", "age"):
        values = [f[k] for f in frames if number(f.get(k)) is not None]
        if values:
            result[k] = dict(
                p99=float(np.percentile(values, 99)), worst=max(values), avg=mean(values)
            )

    def rate(key, fresh=False):
        times = [
            f[key]
            for f in frames
            if number(f.get(key)) is not None and (not fresh or f.get("fresh"))
        ]
        if len(times) > 1 and times[-1] > times[0]:
            return 1000 * (len(times) - 1) / (times[-1] - times[0])

    clock = "wall" if frames and frames[0].get("wall") is not None else "ms"
    result.update(
        hz=rate(clock),
        new_hz=rate(clock, True),
        bus=sum(f.get("bus") or 0 for f in frames),
        overrun=sum((f.get("work") or 0) >= 20 for f in frames),
        missed=sum(f.get("fresh") is False for f in frames),
        dropped=frames[-1].get("dropped", 0) if frames else 0,
    )
    return result


class _ShadowPackets:
    """Keep a bounded preview, but verify every raw read leading up to a shadow frame."""

    def __init__(self):
        self.preview = []
        self.count = 0
        self._invalid = False
        self._feedback = {}

    def add(self, packet, index, *, visible):
        if visible:
            self.count += 1
            if len(self.preview) < 200:
                self.preview.append(dict(before=index, **packet))
        _, values = read_packet(packet)
        if values is None:
            self._invalid = True
        elif values:
            self._feedback = values

    def consume(self, frame):
        invalid, values = self._invalid, self._feedback
        self._invalid, self._feedback = False, {}
        if frame["state"] != "SHADOW":
            return
        if invalid or values.keys() != set(IDS):
            frame.update(
                q=None,
                dq=None,
                target=None,
                ticks=None,
                bus=1,
                reason="bad_packet",
                bad=sorted(set(IDS) - values.keys()),
            )
        elif frame["q"] is not None:
            frame["devices"] = [dict(id=i, candidate_feedback=values[i]) for i in IDS]


def _session_events(frame, entries):
    for entry in entries:
        code = entry.get("code")
        level = entry.get("level", "info")
        if not isinstance(code, str) or level not in ("info", "warn", "error"):
            raise ValueError("操作事件无效")
        yield event(frame, code, "session", level)


def _bus_capture_matches(ids, actual, frames):
    """The final read must cover the requested IDs and agree with the reported feedback."""
    if not isinstance(ids, list) or not ids or not isinstance(actual, list):
        return False
    if len(set(ids)) != len(ids) or not all(isinstance(row, dict) for row in actual):
        return False
    if Counter(row.get("id") for row in actual) != Counter(ids):
        return False
    if not frames or frames[-1].get("read_ids") != ids:
        return False
    feedback = frames[-1].get("feedback")
    if not feedback or any(frame.get("bus") for frame in frames):
        return False
    return all(
        row.get("candidate_feedback") is None
        or feedback.get(row["id"]) == row["candidate_feedback"]
        for row in actual
    )


def _diagnostic_error(scenario, details, frames, total_frames):
    actual = details["actual"]
    if scenario == "bus" and not _bus_capture_matches(details["ids"], actual, frames):
        return "指定 ID、总线事务或反馈不完整，本轮无效"
    if scenario == "shadow":
        expected = (actual or {}).get("frames")
        if total_frames is not None and expected is not None and expected != total_frames:
            return "影子帧数与采集摘要不符"
        if any(frame.get("state") != "SHADOW" or frame.get("q") is None for frame in frames):
            return "影子回读不完整或运动未明确禁用"
    return None


def page(root, run, offset=0):
    if type(offset) is not int or offset < 0 or offset % PAGE:
        raise ValueError("无效的起始帧")
    path, info, item = resolve(root, run)
    frames, events = [], []
    packets = _ShadowPackets()
    index = 0
    origin = None
    prev = {}
    error = item["error"]
    try:
        for row in lines(path):
            # Decode one prior frame and its packets only to detect transitions at the boundary.
            if "raw" in row:
                if offset - 1 <= index < offset + PAGE:
                    packets.add(row["raw"], index, visible=index >= offset)
                continue
            if not index:
                origin = row.get("received_ns", row.get("start_ns"))
            if index >= offset + PAGE:
                break
            if index < offset - 1:
                index += 1
                continue

            if item["diagnostic"] and row.get("mode") != "SHADOW":
                frame = diagnostic(row, index, item["scenario"], origin)
            else:
                frame = snapshot(row)
                packets.consume(frame)
                if frame["frame"] != index or (
                    row.get("run_id") and row.get("run_id") != item["run_id"]
                ):
                    error = error or f"第 {index} 帧缺失、错序或运行编号不符"
            if index >= offset:
                frames.append(frame)
                events.extend(changes(frame, prev))
                events.extend(_session_events(frame, row.get("events", [])))
            prev = frame
            index += 1
        else:
            if item["scenario"] == "imu_freeze" and index != 600:
                error = error or f"记录截断或多帧 · {index}/600"
            if (
                item["scenario"] == "console"
                and not item["error"]
                and document(info).get("frames") != index
            ):
                error = error or "逐帧日志与摘要帧数不符"
            index = None
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError) as exc:
        error = f"第 {index} 帧附近记录损坏 · {exc}"
        index = None
    if item["result"] == "INCOMPLETE":
        error = "记录队列或磁盘写入失败，证据不完整"
    elif item["result"] == "FAIL":
        error = error or item.get("reason") or "原始任务失败，仅供排查"
    details = None
    if item["diagnostic"] and not item["error"]:
        report = document(info)
        details = dict(actual=report.get("actual"), ids=report.get("expected", {}).get("ids"))
        total_frames = offset + len(frames) if index is None else None
        diagnostic_error = _diagnostic_error(item["scenario"], details, frames, total_frames)
        error = error or diagnostic_error
    recompute = (
        not error
        and item["scenario"] == "imu_freeze"
        and item["backend"] in ("MuJoCo CPU", "MOCK")
        and item["result"] == "PASS"
        and len(frames) == 600
    )
    return dict(
        item=item,
        frames=frames,
        events=events,
        stats=stats(frames),
        error=error,
        recompute=recompute,
        offset=offset,
        next=index,
        page_size=PAGE,
        details=details,
        packets=packets.preview,
        raw_count=packets.count,
    )


def recalculate(root, run):
    path, info, item = resolve(root, run)
    if item["error"] or item["diagnostic"] or item["scenario"] != "imu_freeze":
        raise ValueError("仅支持有完整摘要的 600 帧演示")
    report = document(info)
    if report.get("run_id") != item["run_id"]:
        raise ValueError("记录已更新，请刷新运行列表")
    if report.get("version") != metadata("", "")["version"] or report.get("result") != "PASS":
        raise ValueError("版本不符或原始运行未通过")
    rows = []
    for row in lines(path):
        if len(rows) >= 600:
            raise ValueError("帧数超过 600")
        rows.append(row)
    if len(rows) != 600:
        raise ValueError(f"记录截断 · {len(rows)}/600")
    peak = verify_replay(rows, report, missed_tamper="负对照未检出改动")
    return dict(max_error=peak, detected=TAMPER_FRAME, frames=600, run_id=item["run_id"])


def sanitized(data):
    """Export only enumerated fields. Never include arbitrary log strings, paths or raw packets."""
    item = data["item"]

    def allowed(name, values):
        value = item.get(name)
        return value if value in values else "unknown"

    def checked(value, pattern):
        return value if isinstance(value, str) and re.fullmatch(pattern, value) else None

    out = dict(
        backend=allowed("backend", ("MOCK", "MuJoCo CPU", "hardware-diagnostic")),
        scenario=allowed("scenario", ("imu_freeze", "console", "bus", "imu", "shadow")),
        version=checked(item["version"], r"\d{1,3}\.\d{1,3}\.\d{1,3}"),
        run_id=checked(item["run_id"], "[0-9a-f]{32}"),
        hashes={
            k: checked(item.get(k + "_sha256"), "[0-9a-f]{64}") for k in ("asset", "cad", "joint")
        },
        offset=data["offset"],
        frames=len(data["frames"]),
        timings={
            k: number(data["stats"].get(k))
            for k in ("hz", "new_hz", "bus", "overrun", "missed", "dropped")
        },
        incomplete=bool(data["error"]),
        events=[],
    )
    for key in ("work", "infer", "age"):
        metric = data["stats"].get(key)
        if isinstance(metric, dict):
            out["timings"][key] = {k: number(metric.get(k)) for k in ("p99", "worst", "avg")}
    for e in data["events"]:
        if isinstance(e["code"], str) and e["code"] in STATES | CODES:
            out["events"].append(
                dict(
                    code=e["code"],
                    frame=number(e["frame"]),
                    ms=number(e["ms"]),
                    ids=[i for i in e["ids"] if type(i) is int and i in IDS],
                )
            )
    out["reproduce"] = (
        ("make simulate" if out["backend"] == "MuJoCo CPU" else "make demo")
        if out["scenario"] == "imu_freeze" and out["backend"] in ("MOCK", "MuJoCo CPU")
        else "打开同一运行的本地记录，按事件帧号定位。"
    )
    return out
