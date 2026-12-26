"""Offline review of operator checklists, electrical measurements and monotonic tick logs."""

import argparse
import csv
import json
import math
from pathlib import Path

from mb.records import metadata, save

CHECKLISTS = {
    "boots": (10, ("logic_only", "boot_ok", "imu_ok", "uart_clean")),
    "ankle": (100, ("pitch_cycle_ok", "roll_cycle_ok", "no_pinch", "no_looseness")),
}
P99_LIMITS = {"work_ms": 15, "infer_ms": 4, "imu_age_ms": 20}


def number(value):
    if isinstance(value, bool) or not math.isfinite(float(value)):
        raise ValueError(f"非有限测量值 {value!r}")
    return float(value)


def counter(value):
    if type(value) is not int or value < 0:
        raise ValueError(f"预期非负整数，收到 {value!r}")
    return value


def checklist(rows, stage):
    minimum, fields = CHECKLISTS[stage]
    seen, failed = set(), []
    for row in rows:
        index = counter(int(row["number"]))
        if index in seen:
            raise ValueError(f"重复编号 {index}")
        seen.add(index)
        flags = [int(row[key]) for key in fields]
        if not set(flags) <= {0, 1}:
            raise ValueError("检查项须为 0 或 1")
        errors = counter(int(row["errors"]))
        if not all(flags) or errors:
            failed.append(index)
    return {
        "result": "FAIL" if failed else "PASS" if len(seen) >= minimum else "BLOCKED",
        "expected_min": minimum,
        "records": len(seen),
        "failed": failed,
    }


def power(rows):
    """Electrical limits depend on the actual board, supply and connector ratings."""
    previous = -1.0
    ranges = {}
    for row in rows:
        at = number(row["time_ms"])
        if at < 0 or at <= previous:
            raise ValueError("电气记录时间须严格递增")
        previous = at
        values = {
            key: number(row[key])
            for key in (
                "logic_v",
                "source_v",
                "far_v",
                "brake_peak_v",
                "connector_before_c",
                "connector_c",
                "servo_c",
            )
        }
        if any(v < 0 for k, v in values.items() if k.endswith("_v")):
            raise ValueError("电压读数为负，请核对极性和量程")
        values["drop_v"] = values["source_v"] - values["far_v"]
        values["brake_rise_v"] = values["brake_peak_v"] - values["source_v"]
        values["connector_rise_c"] = values["connector_c"] - values["connector_before_c"]
        for key, value in values.items():
            lo, hi = ranges.get(key, (value, value))
            ranges[key] = [min(lo, value), max(hi, value)]
    return {
        "result": "BLOCKED",
        "ranges_min_max": ranges,
        "reason": "需按本批额定值与示波器波形人工复核" if ranges else "无数据",
    }


def timing(stream, stage):
    values = {k: [] for k in P99_LIMITS}
    events = {
        k: [] for k in ("frame_gaps", "interval_ge_40ms", "work_ge_20ms", "stale", "bus_errors")
    }
    previous = first = last_frame = None
    sample_time = all_seq = True
    max_interval = 0.0
    seq_first = seq_last = None
    for line in stream:
        row = json.loads(line)
        if "raw" in row and "frame" not in row:
            if row["raw"].get("valid") is not True:
                raise ValueError("存在无效总线事务")
            continue
        if row.get("mode") == "SHADOW" and stage != "shadow":
            raise ValueError("禁止将影子日志用作带载记录")
        frame = counter(row["frame"])
        start = number(row["start_ms"])
        if start < 0 or (previous is not None and (start <= previous or frame <= last_frame)):
            raise ValueError("时序倒退或重启，请单独记录每段连续测试")
        if previous is None:
            first = start
        else:
            interval = start - previous
            max_interval = max(max_interval, interval)
            if interval >= 40:
                events["interval_ge_40ms"].append(frame)
            if frame != last_frame + 1:
                events["frame_gaps"].append([last_frame + 1, frame - 1])
        previous, last_frame = start, frame
        for key, series in values.items():
            val = number(row[key])
            if val < 0:
                raise ValueError(f"{key} 不得为负")
            series.append(val)
        if values["work_ms"][-1] >= 20:
            events["work_ge_20ms"].append(frame)
        if counter(row["bus_errors"]):
            events["bus_errors"].append(frame)
        sample_time &= row.get("age_source") == "sample"
        seq = row.get("imu", {}).get("seq")
        fresh = row["imu_fresh"] is True
        all_seq &= seq is not None
        if seq is not None:
            counter(seq)
            if seq_first is None:
                seq_first = seq
            elif seq <= seq_last:
                fresh = False
            seq_last = seq
        if not fresh or values["imu_age_ms"][-1] >= 40:
            events["stale"].append(frame)
    count = len(values["work_ms"])
    if count < 2:
        raise ValueError("至少需要两个控制周期")
    elapsed = previous - first
    stats = {}
    for name, series in values.items():
        series.sort()
        stats[name] = {"p99": series[math.ceil(0.99 * count) - 1], "max": series[-1]}
    failed = any(
        stats[name]["p99"] >= limit
        for name, limit in P99_LIMITS.items()
        if sample_time or name != "imu_age_ms"
    )
    hz = 1000 * (count - 1) / elapsed
    imu_hz = 1000 * (seq_last - seq_first) / elapsed if all_seq else None
    if failed or events["stale"]:
        result = "FAIL"
    elif (
        elapsed < 600000
        or not sample_time
        or any(events.values())
        or hz < 50
        or imu_hz is None
        or imu_hz < 100
    ):
        result = "BLOCKED"
    else:
        result = "PASS"
    return {
        "result": result,
        "expected_p99_lt_ms": P99_LIMITS,
        "expected_min_s": 600,
        "frames": count,
        "duration_s": elapsed / 1000,
        "target_hz": {"control": 50, "imu": 100},
        "control_hz": hz,
        "imu_seq_hz": imu_hz,
        "sample_age_verified": sample_time,
        "max_interval_ms": max_interval,
        "metrics": stats,
        "events": events,
    }


def review(paths, source):
    report = metadata("offline-evidence", "bench-review", seed=None)
    report.update(
        source=source,
        timebase="monotonic ms / checklist number",
        motion_enabled=False,
        hardware_acceptance="BLOCKED",
        evidence={},
        checks={},
    )
    for stage, path in paths.items():
        if not path:
            report["checks"][stage] = {"result": "NOT_RUN"}
            continue
        report["evidence"][stage] = str(path)
        with path.open(encoding="utf-8-sig", newline="") as stream:
            if stage in CHECKLISTS:
                check = checklist(csv.DictReader(stream), stage)
            elif stage == "power":
                check = power(csv.DictReader(stream))
            else:
                check = timing(stream, stage)
        report["checks"][stage] = check
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    files = (*CHECKLISTS, "power", "shadow", "loaded")
    for name in files:
        parser.add_argument(
            "--" + name, type=Path, metavar="JSONL" if name in ("shadow", "loaded") else "CSV"
        )
    parser.add_argument(
        "--source", choices=("unverified", "measured", "synthetic"), default="unverified"
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    paths = {k: getattr(args, k) for k in files}
    if not any(paths.values()):
        parser.print_help()
        return 2
    try:
        if args.shadow and args.loaded and args.shadow.samefile(args.loaded):
            parser.error("影子和带载须分别记录，不可共用文件")
        report = review(paths, args.source)
        if args.out:
            if args.out.exists() or args.out.is_symlink():
                parser.error("输出已存在，请另选路径")
            save(args.out, report)
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
        return (
            2 if any(c["result"] in ("BLOCKED", "FAIL") for c in report["checks"].values()) else 0
        )
    except (ValueError, TypeError, AttributeError, KeyError, OSError, csv.Error) as exc:
        parser.error(f"检查台架文件、单位和必填列。{exc}")


if __name__ == "__main__":
    raise SystemExit(main())
