"""Offline history contracts at packet, page and summary boundaries."""

import json

import pytest
from test_diagnostics import Serial

from mb.console import history
from mb.diagnostics import feetech
from mb.records import save


def capture(root, scenario, rows, **summary):
    path = root / "diagnostics" / f"{scenario}.jsonl"
    save(path.with_suffix(".jsonl.summary.json"), dict(scenario=scenario, **summary))
    path.write_text("\n".join(map(json.dumps, rows)))
    (item,) = history.runs(root)
    return item["id"]


def feedback_packet(ids):
    packets = []
    feetech.ReadBus(Serial(), packets.append).read(list(ids), feetech.FEEDBACK)
    return packets[0]


def test_shadow_checks_packets_beyond_preview_and_resets_between_frames(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "PAGE", 2)
    packet = feedback_packet(history.IDS)
    good = {"raw": packet}
    damaged = {"raw": dict(packet, rx="")}
    zeros = [0] * len(history.IDS)
    shadow = dict(mode="SHADOW", motion_enabled=False, q=zeros, dq=zeros, target_rad=zeros)
    rows = [good] * 200 + [
        damaged,
        good,
        dict(shadow, frame=0),
        good,
        dict(shadow, frame=1),
        good,
        dict(shadow, frame=2),
    ]
    run = capture(tmp_path, "shadow", rows, actual={"frames": 3})
    first = history.page(tmp_path, run)
    assert first["raw_count"] == 203 and len(first["packets"]) == 200
    invalid, valid = first["frames"]
    assert invalid["reason"] == "bad_packet" and invalid["target"] is None
    assert valid["q"] == zeros and first["error"] == "影子回读不完整或运动未明确禁用"
    second = history.page(tmp_path, run, first["next"])
    assert second["next"] is None and second["error"] is None
    assert second["raw_count"] == 1 and second["packets"] == [dict(packet, before=2)]
    assert not second["events"]


def test_bus_summary_must_match_last_read_by_id(tmp_path):
    ids = [15, 16]
    packet = feedback_packet(ids)
    _, values = history.read_packet(packet)
    actual = [dict(id=i, candidate_feedback=values[i]) for i in reversed(ids)]

    def query():
        run = capture(tmp_path, "bus", [packet], expected={"ids": ids}, actual=actual)
        return history.page(tmp_path, run)

    assert query()["error"] is None
    actual[0]["candidate_feedback"]["tick"] += 1
    assert query()["error"] == "指定 ID、总线事务或反馈不完整，本轮无效"


@pytest.mark.parametrize(
    "result, error",
    [
        ("FAIL", "第 0 帧附近记录损坏 · 操作事件无效"),
        ("INCOMPLETE", "记录队列或磁盘写入失败，证据不完整"),
    ],
)
def test_partial_capture_keeps_valid_events_and_prioritizes_disk_failure(tmp_path, result, error):
    row = dict(valid=True, events=[dict(code="start"), dict(code="stop", level="unknown")])
    run = capture(tmp_path, "imu", [row], result=result)
    page = history.page(tmp_path, run)
    assert page["error"] == error and page["next"] is None
    assert len(page["frames"]) == 1
    assert [event["code"] for event in page["events"]] == ["CAPTURED", "start"]
