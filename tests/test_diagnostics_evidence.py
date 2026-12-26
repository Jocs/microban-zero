"""Synthetic records for the offline bench reviewer. No hardware evidence."""

import json

import pytest

from mb.diagnostics import evidence


@pytest.mark.parametrize("stage", ["boots", "ankle"])
def test_records_and_scopes(stage):
    minimum, fields = evidence.CHECKLISTS[stage]
    rows = [{"number": str(i), "errors": "0", **dict.fromkeys(fields, "1")} for i in range(minimum)]
    assert evidence.checklist(rows[:-1], stage)["result"] == "BLOCKED"
    assert evidence.checklist(rows, stage)["result"] == "PASS"
    rows[-1][fields[-1]] = "0"
    assert evidence.checklist(rows, stage)["failed"] == [minimum - 1]
    with pytest.raises(ValueError):
        evidence.checklist(rows + rows, stage)


def test_measurements_need_human_review(tmp_path, capsys):
    path = tmp_path / "power.csv"
    path.write_text(
        "time_ms,logic_v,source_v,far_v,brake_peak_v,connector_before_c,connector_c,servo_c\n"
        "0,5,7.4,7.2,7.9,22,28,30\n20,5,7.2,6.8,7.5,22,29,31\n"
    )
    out = tmp_path / "result.json"
    assert evidence.main(["--power", str(path), "--out", str(out), "--source", "synthetic"]) == 2
    report = json.loads(out.read_text())
    assert report == json.loads(capsys.readouterr().out)
    assert report["hardware_acceptance"] == "BLOCKED" and not report["motion_enabled"]
    assert report["checks"]["ankle"]["result"] == "NOT_RUN"
    ranges = report["checks"]["power"]["ranges_min_max"]
    assert ranges["drop_v"] == pytest.approx([0.2, 0.4])
    assert ranges["brake_rise_v"] == pytest.approx([0.3, 0.5])
    assert ranges["connector_rise_c"] == [6, 7]


def tick(frame, **updates):
    data = {
        "frame": frame,
        "start_ms": 20 * frame,
        "work_ms": 3,
        "infer_ms": 1,
        "imu_age_ms": 8,
        "imu_fresh": True,
        "imu": {"seq": frame * 2},
        "age_source": "sample",
        "bus_errors": 0,
    }
    data.update(updates)
    return json.dumps(data)


def test_ten_minutes():
    check = evidence.timing((tick(i) for i in range(30001)), "shadow")
    assert check["result"] == "PASS" and check["duration_s"] == 600
    assert check["control_hz"] == 50 and check["imu_seq_hz"] == 100


def test_timing_counters_and_freshness():
    short = evidence.timing([tick(0), tick(1, age_source="receive")], "shadow")
    assert short["result"] == "BLOCKED" and not short["sample_age_verified"]
    sample = evidence.timing([tick(0), tick(3, work_ms=20, bus_errors=1, imu={"seq": 0})], "loaded")
    assert sample["result"] == "FAIL"
    assert sample["events"] == {
        "frame_gaps": [[1, 2]],
        "stale": [3],
        "bus_errors": [3],
        "interval_ge_40ms": [3],
        "work_ge_20ms": [3],
    }
    for rows in (
        [tick(1), tick(0)],
        [tick(0, mode="SHADOW"), tick(1)],
        [tick(0), tick(1, infer_ms=float("nan"))],
    ):
        with pytest.raises(ValueError):
            evidence.timing(rows, "loaded")


@pytest.mark.parametrize(
    ("metric", "bound"), [("work_ms", 15), ("infer_ms", 4), ("imu_age_ms", 20)]
)
def test_p99_strict(metric, bound):
    sample = evidence.timing([tick(0), tick(1, **{metric: bound})], "shadow")
    assert sample["result"] == "FAIL"
