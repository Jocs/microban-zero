"""One guarded control cycle for simulation, offline replay and fault injection."""

import math
from time import monotonic_ns

import numpy as np

from .joints import FEEDBACK_TOLERANCE, JOINTS, LOWER, NAMES, UPPER, decode, encode
from .policy import limit, observation, targets, vector

ZERO = (0.0, 0.0, 0.0)


def feedback(rows):
    by_id = {r["id"]: r for r in rows}
    if (
        len(rows) != 19
        or set(by_id) != {j.id for j in JOINTS}
        or any(type(r["id"]) is not int or r.get("error", 0) for r in rows)
    ):
        raise ValueError("bus_snapshot")
    q = vector([by_id[j.id]["q"] for j in JOINTS], 19)
    dq = vector([by_id[j.id]["dq"] for j in JOINTS], 19)
    if np.any((q < LOWER - FEEDBACK_TOLERANCE) | (q > UPPER + FEEDBACK_TOLERANCE)):
        raise ValueError("feedback_limit")
    return q, dq


def packet(q, dq):
    return [dict(id=j.id, q=float(x), dq=float(v)) for j, x, v in zip(JOINTS, q, dq, strict=True)]


def imu_sample(ms, gyro=ZERO, gravity=(0.0, 0.0, -1.0)):
    return dict(
        seq=ms // 10,
        sample_ms=ms,
        receive_ms=ms,
        valid=True,
        version="simulation-1",
        gyro=list(gyro),
        gravity=list(gravity),
    )


def request(ms, mode="STAND", command=ZERO, depth=0.0, **kw):
    return dict(mode=mode, command=list(command), depth=depth, expires_ms=ms + 60) | kw


def demo_request(frame):
    t = frame * 20
    if frame == 1:
        return request(t, "SIM_ARM")
    if 100 <= frame < 250:
        return request(t, "SQUAT", depth=math.sin(math.pi * (frame - 100) / 150) ** 2)
    if 250 <= frame < 350:
        return request(t, "WALK", (0.08, 0, 0))
    return request(t, "STOP" if frame >= 350 else "STAND")


class MockPolicy:
    kind = "MOCK"
    reference = np.zeros(18, dtype=np.float32)
    scale = 0.25
    clip = 1.0

    def __call__(self, obs):
        # A small symmetric response to velocity, no trained gait.
        action = np.zeros(18, dtype=np.float32)
        for i, name in enumerate(NAMES[:-1]):
            if name.endswith("elbow"):
                action[i] = -4 * obs[60]
            if name.endswith("hip_yaw"):
                action[i] = 0.4 * obs[62]
        return action


class Controller:
    def __init__(self, policy=None, *, simulation=False):
        self.policy = policy if policy is not None else MockPolicy()
        self.simulation = simulation
        self.reset()

    def reset(self):
        self.state = "DISARMED"
        self.fault = None
        self.last_seq = self.last_sample = self.last_time = -1
        self.previous = np.zeros(18, dtype=np.float32)
        self.target = None
        self.misses = 0
        self.velocity = np.zeros(3)
        self.inference_ms = 0.0

    def lock(self, reason):
        self.state = "FAULT"
        self.fault = self.fault or reason
        self.velocity[:] = 0

    def tick(self, ms, rows, imu, req, *, bus_errors=0):
        self.inference_ms = 0.0
        out = None
        reason = None
        fresh = False
        age = None
        try:
            clocks = (ms, imu["sample_ms"], imu["receive_ms"], imu["seq"])
            if any(type(x) is not int or x < 0 for x in clocks):
                raise ValueError("invalid_timestamp")
            age = ms - imu["sample_ms"]
            if not imu["sample_ms"] <= imu["receive_ms"] <= ms:
                raise ValueError("invalid_timestamp")
            if ms <= self.last_time:
                raise ValueError("non_monotonic_clock")
            self.last_time = ms
            fresh = (
                imu["valid"] is True
                and imu["seq"] > self.last_seq
                and self.last_sample < imu["sample_ms"] <= imu["receive_ms"] <= ms
                and bool(imu["version"])
                and age < 40
            )
            if fresh:
                self.last_seq, self.last_sample = imu["seq"], imu["sample_ms"]
            self.misses = 0 if fresh else self.misses + 1
            q, dq = feedback(rows)
            if bus_errors:
                raise ValueError("bus_error")
            g = vector(imu["gravity"], 3)
            vector(imu["gyro"], 3)
            if not 0.95 <= np.linalg.norm(g) <= 1.05 or g[2] > -0.5:
                raise ValueError("attitude")
            if age >= 40 or self.misses >= 2:
                self.lock("imu_timeout")
            elif req["mode"] == "DISARM" and self.state != "FAULT":
                self.state = "DISARMED"
                self.velocity[:] = 0
                self.previous[:] = 0
                self.target = None
            elif not fresh:
                reason = "imu_stale"
            elif self.state != "FAULT":
                out = self._step(ms, q, dq, imu, req)
        except (ValueError, KeyError, TypeError, IndexError, ArithmeticError) as exc:
            self.lock(str(exc))
        return dict(
            state=self.state,
            reason=self.fault or reason,
            imu_age_ms=age,
            imu_fresh=bool(fresh),
            bus_errors=bus_errors,
            velocity=self.velocity.tolist(),
            target=None if out is None else out.tolist(),
            ticks=None
            if out is None
            else [
                {"id": j.id, "tick": encode(x, 2048, 1)} for j, x in zip(JOINTS, out, strict=True)
            ],
        )

    def _step(self, ms, q, dq, imu, req):
        mode = req["mode"] if ms < req["expires_ms"] else "STOP"
        if self.state == "DISARMED":
            if mode != "SIM_ARM" or not self.simulation:
                return None
            self.target = np.clip(q, LOWER, UPPER)
            self.state = "HOLD"
            return self.target
        desired = np.zeros(19)
        desired[-1] = self.target[-1]
        if self.state in ("HOLD", "NEUTRAL"):
            self.state = (
                "NEUTRAL"
                if self.state == "HOLD" or np.max(np.abs(self.target[:-1])) > 1e-5
                else "STAND"
            )
        elif mode == "INSPECT" and self.simulation:
            self.state = "INSPECT"
            idx = NAMES.index(req["joint"])
            if not LOWER[idx] <= req["angle"] <= UPPER[idx]:
                raise ValueError("inspection_limit")
            desired[idx] = req["angle"]
        elif mode == "WALK" or np.any(self.velocity):
            self.state = "WALK" if mode == "WALK" else "STOPPING"
            cmd = vector(req["command"], 3) if mode == "WALK" else np.zeros(3)
            if np.any(np.abs(cmd) > [0.11, 0.11, 1.0]):
                raise ValueError("command_limit")
            self.velocity += np.clip(cmd - self.velocity, -0.01, 0.01)
            obs = observation(
                imu["gyro"],
                imu["gravity"],
                q,
                dq,
                self.previous,
                self.velocity,
                self.policy.reference,
            )
            start = monotonic_ns()
            try:
                self.previous = vector(self.policy(obs), 18)
            except Exception as exc:
                raise ValueError("policy_failure") from exc
            self.inference_ms = (monotonic_ns() - start) / 1e6
            self.target = targets(self.policy, self.previous, self.target, desired[-1])
            return self.target
        elif mode == "SQUAT":
            if not 0 <= req["depth"] <= 1:
                raise ValueError("invalid_squat")
            self.state = "SQUAT"
            for i, n in enumerate(NAMES):
                if n.endswith(("hip_pitch", "ankle_pitch")):
                    desired[i] = -0.19 * req["depth"]
                if n.endswith("knee"):
                    desired[i] = 0.38 * req["depth"]
        elif mode in ("STOP", "STAND", "CENTER"):
            self.state = "STAND"
            self.previous[:] = 0
            if mode == "CENTER":
                desired[-1] = 0
        else:
            raise ValueError("invalid_transition")
        self.target = limit(desired, self.target)
        return self.target


class MockBus:
    def __init__(self, seed):
        self.rng = np.random.default_rng(seed)
        self.q = np.zeros(19)
        self.dq = np.zeros(19)

    def read(self):
        rows = packet(self.q, self.dq)
        self.rng.shuffle(rows)
        return rows

    def apply(self, ticks):
        if ticks is None:
            self.dq[:] = 0
            return
        target = {r["id"]: decode(r["tick"], 2048, 1) for r in ticks}
        delta = 0.6 * (np.array([target[j.id] for j in JOINTS]) - self.q)
        self.q += delta
        self.dq = delta * 50
