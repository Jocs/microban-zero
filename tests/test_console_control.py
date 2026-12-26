"""Control arbitration and safety using virtual time, with a separate MuJoCo smoke test."""

import time

import pytest

from mb.console import live
from mb.console.server import Console
from mb.control import imu_sample, packet


class TestPlant:
    def observe(self, ms):
        return packet([0] * 19, [0] * 19), imu_sample(ms)

    def apply(self, out):
        assert not out["ticks"] or len(out["ticks"]) == 19


@pytest.fixture
def armed():
    session = live.Session()
    token = session.claim(0)
    plant = TestPlant()
    assert session.cycle(0, plant, 0)["state"] == "DISARMED"
    session.submit(token, 1, 1, "arm", 3)
    assert [session.cycle(i, plant, 20 * i)["state"] for i in (1, 2, 3)] == [
        "HOLD",
        "NEUTRAL",
        "STAND",
    ]
    return session, plant, token


def test_one_owner_rejects_stale_and_reordered_input(armed):
    session, plant, token = armed
    with pytest.raises(ValueError, match="已有控制方"):
        session.claim(62)
    with pytest.raises(ValueError, match="会话无效"):
        session.submit("old", 2, 64, "forward", 65)
    session.submit(token, 3, 65, "forward", 66)
    for seq in [1, 2, 3, True]:
        with pytest.raises(ValueError, match="逆序"):
            session.submit(token, seq, 69, "forward", 70)
    assert session.cycle(4, plant, 80)["state"] == "WALK"
    with pytest.raises(ValueError, match="互斥"):
        session.submit(token, 4, 81, "squat", 82)
    for i, t in enumerate([30, 120, float("inf"), None], 5):
        with pytest.raises(ValueError, match="过期"):
            session.submit(token, i, t, "forward", 90)
    with pytest.raises(ValueError, match="未知"):
        session.submit(token, 9, 95, "write_register", 96)
    with pytest.raises(ValueError, match="逆序"):
        session.submit(token, 9, 97, "forward", 98)
    assert not session.check("old", 100)
    # Viewing the current state never renews the 60 ms action.
    for frame in range(5, 10):
        assert session.check(token, frame * 20)
        row = session.cycle(frame, plant, frame * 20)
        assert row["accepted_seq"] == 3
        if frame == 7:
            assert row["state"] == "STOPPING"
    assert row["velocity"] == [0, 0, 0]
    assert session.cycle(10, plant, 200)["state"] == "STAND"
    session.submit(token, 10, 210, "forward", 210)
    session.cycle(11, plant, 220)
    session.submit(token, 11, 222, "release", 223)
    for i in (12, 13, 14):
        row = session.cycle(i, plant, 20 * i)
    assert row["state"] == "DISARMED" and not row["actuation_enabled"]
    assert session.claim(290) != token
    with pytest.raises(ValueError, match="会话无效"):
        session.submit(token, 12, 299, "forward", 300)


@pytest.mark.parametrize(
    ("action", "mode", "command"),
    [
        ("left", "WALK", [0, 0, 0.35]),
        ("right", "WALK", [0, 0, -0.35]),
        ("forward", "WALK", [0.08, 0, 0]),
        ("squat", "SQUAT", [0, 0, 0]),
    ],
)
def test_held_actions_and_browser_disappearance(armed, action, mode, command):
    session, plant, token = armed
    for frame in range(4, 19):
        session.submit(token, frame, frame * 20 - 2, action, frame * 20 - 1)
        row = session.cycle(frame, plant, 20 * frame)
    assert row["state"] == mode and row["input"]["req"]["command"] == command
    for frame in range(19, 40):
        row = session.cycle(frame, plant, frame * 20)
    assert not session.owner and row["state"] == "DISARMED" and row["velocity"] == [0, 0, 0]
    assert live.Session().controller.state == "DISARMED"


def test_new_telemetry_and_late_renewals_cannot_restart_a_press(armed):
    session, plant, token = armed
    session.submit(token, 2, 61, "forward", 62, press=2)
    session.submit(token, 3, 78, "forward", 79, press=2)
    assert session.cycle(4, plant, 80)["state"] == "WALK"
    assert session.check(token, 138)
    with pytest.raises(ValueError, match="持续输入已失效"):
        session.submit(token, 4, 137, "forward", 139, press=2)
    assert session.action == "stop"
    session.submit(token, 5, 140, "forward", 141, press=5)
    session.submit(token, 6, 141, "stop", 142)
    with pytest.raises(ValueError, match="持续输入已失效"):
        session.submit(token, 7, 142, "forward", 143, press=5)
    assert session.action == "stop"


def test_first_stale_lock_and_reset(armed):
    session, plant, token = armed
    session.submit(token, 2, 62, "freeze", 63)
    row = session.cycle(4, plant, 80)
    assert row["reason"] == "imu_stale" and row["target"] is None and row["actuation_enabled"]
    row = session.cycle(5, plant, 100)
    assert row["state"] == "FAULT" and not row["actuation_enabled"]
    assert session.fault_frame == 5 and row["reason"] == "imu_timeout"
    with pytest.raises(ValueError):
        session.submit(token, 3, 100, "reset", 101)
    for frame in range(6, 11):
        row = session.cycle(frame, plant, frame * 20)
    assert row["imu_fresh"] and row["state"] == "FAULT" and not row["ticks"]
    session.submit(token, 4, 200, "reset", 201)
    row = session.cycle(11, plant, 220)
    assert row["state"] == "DISARMED" and not row["ticks"] and session.fault_frame is None


def test_simulation_keeps_raw_log_when_no_consumer(tmp_path):
    app = Console(tmp_path)
    try:
        app.call("start")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            state = app.call("state")
            if state["frames"] and state["frames"][-1]["frame"] >= 35:
                break
            time.sleep(0.15)
        assert len(state["frames"]) == 30
        assert all(not f["enabled"] for f in state["frames"])
        with pytest.raises(ValueError, match="结束实时仿真"):
            app.call("bench", task="inspect")
        app.call("command", action="finish")
    finally:
        app.live.close()
    page = app.call("history", run=state["run"])
    assert page["item"]["result"] == "CAPTURED" and not page["error"]
    assert page["frames"][0]["frame"] == 0 and len(page["frames"]) >= 36
    assert not page["recompute"]


def test_log_failure_stops_session_and_marks_evidence(tmp_path, monkeypatch):
    def broken(self, row):
        raise BufferError("queue full")

    monkeypatch.setattr(live.JsonLog, "write", broken)
    app = Console(tmp_path)
    app.call("start")
    app.live.worker.join(5)
    state = app.call("state")
    assert not state["running"] and "queue full" in state["error"]
    page = app.call("history", run=state["run"])
    assert page["error"] and page["item"]["result"] == "INCOMPLETE" and not page["recompute"]
