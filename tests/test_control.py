import math

import numpy as np
import pytest

from mb.control import Controller, MockPolicy, feedback, imu_sample, packet, request
from mb.joints import JOINTS, NAMES, decode, encode
from mb.policy import observation, targets


def sample(ctrl, frame, mode="STAND", command=(0, 0, 0), rows=None, sensor=None, **extra):
    ms = frame * 20
    return ctrl.tick(
        ms,
        rows if rows is not None else packet(np.zeros(19), np.zeros(19)),
        sensor or imu_sample(ms),
        request(ms, mode, command, **extra),
    )


def armed(policy=None):
    c = Controller(policy, simulation=True)
    assert sample(c, 0, "SIM_ARM")["state"] == "HOLD"
    assert sample(c, 1)["state"] == "NEUTRAL"
    assert sample(c, 2)["state"] == "STAND"
    return c


def test_disarmed_on_start_restart_reset():
    for c in (Controller(), Controller(simulation=True)):
        assert sample(c, 0, "WALK")["ticks"] is None
        assert (sample(c, 1, "SIM_ARM")["ticks"] is not None) == c.simulation
    c = armed()
    sample(c, 3, "WALK", (0.08, 0, 0))
    assert np.any(c.previous)
    c.reset()
    assert c.state == "DISARMED" and not c.previous.any() and c.target is None
    assert sample(c, 4)["target"] is None
    assert sample(Controller(simulation=True), 5)["target"] is None


def test_expired_request_stops_smoothly():
    c = armed()
    for i in range(3, 12):
        sample(c, i, "WALK", (0.08, 0, 0))
    assert c.velocity[0] == pytest.approx(0.08)
    for i in range(12, 23):
        out = sample(c, i, "WALK", (0.08, 0, 0), expires_ms=240)
        if i == 12:
            assert out["state"] == "STOPPING" and c.velocity[0] == pytest.approx(0.07)
    assert out["state"] == "STAND" and not c.velocity.any()
    assert not c.previous.any()


@pytest.mark.parametrize("corruption", ["missing", "duplicate", "status", "nan", "range"])
def test_feedback_rejected(corruption):
    r = packet(np.zeros(19), np.zeros(19))
    if corruption == "missing":
        r.pop()
    elif corruption == "duplicate":
        r[-1] = r[1]
    elif corruption == "status":
        r[2]["error"] = 1
    else:
        r[6]["q"] = math.nan if corruption == "nan" else 2.2
    c = armed()
    out = sample(c, 3, rows=r)
    assert out["state"] == "FAULT" and out["ticks"] is None
    assert sample(c, 4, "SIM_ARM")["target"] is None


@pytest.mark.parametrize("invalid", ["age", "repeat", "attitude", "seq", "invalid", "gyro"])
def test_imu_fails_closed(invalid):
    c = armed()
    sensor = imu_sample(60)
    if invalid == "repeat":
        sensor = imu_sample(40)
    if invalid == "age":
        sensor["sample_ms"] = 20
    if invalid == "attitude":
        sensor["gravity"] = [0, 0, 1]
    if invalid == "seq":
        sensor["seq"] = 4
    if invalid == "invalid":
        sensor["valid"] = False
    if invalid == "gyro":
        sensor["gyro"][1] = float("nan")
    out = sample(c, 3, sensor=sensor)
    assert out["target"] is None
    if invalid in ("repeat", "seq", "invalid"):
        assert out["state"] != "FAULT"
        out = sample(c, 4, sensor=sensor)
    assert out["state"] == "FAULT"
    assert sample(c, 5)["ticks"] is None


def test_19_by_name_and_single_pulses():
    assert [j.id for j in JOINTS] == [
        41,
        42,
        43,
        21,
        22,
        23,
        24,
        25,
        26,
        31,
        32,
        33,
        11,
        12,
        13,
        14,
        15,
        16,
        51,
    ]
    q = np.arange(19) / 100
    q[1] = 0
    rows = packet(q, -q)
    np.testing.assert_allclose(feedback(rows[::-1])[0], q)
    for j in JOINTS:
        angle = -0.1 if j.upper < 0.1 else 0.1
        out = sample(armed(), 3, "INSPECT", joint=j.name, angle=angle)
        assert [r["id"] for r in out["ticks"] if r["tick"] != 2048] == [j.id]
        if j.index is not None:
            a = np.zeros(18)
            a[j.index] = math.copysign(2, angle)
            y = targets(MockPolicy(), a, np.zeros(19))
            assert np.flatnonzero(y).tolist() == [j.index] and max(abs(y)) <= 0.050001
            assert NAMES[j.index] == j.name


def test_original_knee_and_interior_hip_conflict_are_blocked():
    for joint, angle in (("left_knee", 1.9), ("right_hip_pitch", -0.48)):
        out = sample(armed(), 3, "INSPECT", joint=joint, angle=angle)
        assert out["state"] == "FAULT" and out["reason"] == "inspection_limit"
        assert out["ticks"] is None and out["target"] is None


def test_tick_roundtrip_no_wrap():
    for sign in (-1, 1):
        for tick in range(4096):
            assert encode(decode(tick, 2048, sign), 2048, sign) == tick
    for tick in (-1, 4096, True, 1.5):
        with pytest.raises(ValueError):
            decode(tick, 2048, 1)
    for val in (10.0, -10.0, math.nan):
        with pytest.raises(ValueError):
            encode(val, 2048, 1)


def test_layout_and_history():
    a = np.arange(63, dtype=np.float32)
    obs = observation(a[:3], a[3:6], a[6:24] + 1, a[24:42], a[42:60], a[60:], np.ones(18))
    np.testing.assert_array_equal(a, obs)
    assert obs.dtype == np.float32

    class Pulse(MockPolicy):
        def __call__(self, x):
            self.x = x
            return np.full(18, 4.0)

    p = Pulse()
    c = armed(p)
    sample(c, 3, "WALK", (0.08, 0, 0))
    assert np.all(p.x[42:60] == 0)
    sample(c, 4, "WALK", (0.08, 0, 0))
    assert np.all(p.x[42:60] == 4)


def test_invalid_inference_locks():
    class Bad(MockPolicy):
        def __call__(self, x):
            return np.full(18, np.nan)

    out = sample(armed(Bad()), 3, "WALK", (0.08, 0, 0))
    assert out["state"] == "FAULT" and out["target"] is None


@pytest.mark.parametrize("key", ["seq", "sample_ms", "receive_ms", "gyro", "gravity", "version"])
def test_malformed_imu(key):
    imu = imu_sample(60)
    del imu[key]
    out = sample(armed(), 3, sensor=imu)
    assert out["state"] == "FAULT" and out["target"] is None


def test_disarm_beats_stale_and_expiration_but_cannot_unlock():
    c = armed()
    assert sample(c, 3, "DISARM", sensor=imu_sample(40), expires_ms=40)["state"] == "DISARMED"
    assert sample(c, 4, "WALK", (0.08, 0, 0))["ticks"] is None
    c.lock("bus_error")
    assert sample(c, 5, "DISARM")["state"] == "FAULT"
    assert sample(c, 6, "SIM_ARM")["ticks"] is None
