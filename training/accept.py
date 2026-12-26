"""Free-base evaluation. A full numerical run can still fail the walking criteria."""

import itertools
import json
import math
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from dataclasses import asdict
from functools import lru_cache

import numpy as np

from mb.control import Controller, imu_sample, packet, request
from mb.joints import FEEDBACK_TOLERANCE, JOINTS
from mb.policy import OnnxPolicy
from mb.sim import load_model

from .export import file_hash
from .task import PERIOD, Domain, Velocity, identity

# 30 s stand, ramp to 0.10 m/s, 1 m including ramp, stop, both turns with a pause.
PLAN = (
    ("stand", 1500, 0, 0),
    ("start", 20, 0.05, 0),
    ("walk", 490, 0.10, 0),
    ("stop", 125, 0, 0),
    ("left", 100, 0, math.pi / 8),
    ("pause", 50, 0, 0),
    ("right", 100, 0, -math.pi / 8),
    ("rest", 50, 0, 0),
)
ZERO_SPEED = (("settle", 25, 0, 0), ("zero_speed", 1500, 0, 0))
SHORT = tuple((k, 12, v, w) for k, _, v, w in PLAN)
TRIALS = tuple(itertools.product((0, 1, 2), (0.0, 0.012), range(5)))


def limit_violations(rows):
    """Report the same FP32 measurements the controller checked, including simulated bias."""
    measured = {r["id"]: float(np.float32(r["q"])) for r in rows}
    return [
        dict(
            name=j.name,
            measured_rad=measured[j.id],
            bounds_rad=[j.lower, j.upper],
            tolerance_rad=FEEDBACK_TOLERANCE,
        )
        for j in JOINTS
        if not j.lower - FEEDBACK_TOLERANCE <= measured[j.id] <= j.upper + FEEDBACK_TOLERANCE
    ]


def evaluate(env, policy, domain, seed, plan=PLAN):
    env.reset(seed, domain)
    env.reference, env.clip, env.scale = policy.reference, policy.clip, policy.scale
    stats = {"fall": 0, "collision": 0, "limit": 0, "saturation": 0, "slip_m": 0.0}
    segments = {}
    frames = 0
    controller = Controller(policy, simulation=True)
    fault = None
    limit_feedback = []
    for phase, length, vx, wz in plan:
        command = np.array([vx, 0, wz])
        origin = env.data.qpos[:2].copy()
        heading = math.atan2(env.rotation[1, 0], env.rotation[0, 0])
        start_heading = heading
        yaw = 0.0
        last_motion = 0
        for f in range(length):
            ms = frames * 20
            q, gyro = env.sense()
            rows = packet(q, env.data.qvel[env.plant.v])
            imu = imu_sample(ms, gyro, -env.rotation[2])
            mode = "WALK" if vx or wz or phase == "zero_speed" else "STOP"
            req = request(ms, "SIM_ARM" if not frames else mode, command)
            out = controller.tick(ms, rows, imu, req)
            if out["target"] is None:
                fault = out["reason"] or out["state"]
                if fault == "feedback_limit":
                    limit_feedback = limit_violations(rows)
                break
            _, info = env.step(controller.previous, command, np.array(out["target"]))
            frames += 1
            for key, value in info.items():
                stats[key] += value
            new_heading = math.atan2(env.rotation[1, 0], env.rotation[0, 0])
            yaw += math.remainder(new_heading - heading, 2 * math.pi)
            heading = new_heading
            if np.linalg.norm(env.data.qvel[:2]) > 0.02 or abs(env.data.qvel[5]) > 0.08:
                last_motion = f + 1
            if info["fall"]:
                break
        dx, dy = env.data.qpos[:2] - origin
        segments[phase] = {
            "frames": f + int(fault is None),
            "dx_m": float(dx),
            "dy_m": float(dy),
            "yaw_deg": math.degrees(yaw),
            "start_heading_rad": start_heading,
            "last_motion_s": last_motion * PERIOD,
        }
        if stats["fall"] or fault:
            break
    metrics = dict(
        seed=seed,
        fault=fault,
        limit_feedback=limit_feedback,
        domain=asdict(domain),
        frames=frames,
        segments=segments,
        **stats,
    )
    checks = {
        "controller": fault is None,
        "upright": not stats["fall"],
        "no_collision": not stats["collision"],
        "no_limit": not stats["limit"] and not limit_feedback,
    }
    if frames == sum(p[1] for p in PLAN) and plan == PLAN:
        s = segments
        checks.update(
            stand=math.hypot(s["stand"]["dx_m"], s["stand"]["dy_m"]) < 0.05,
            distance=abs(s["start"]["dx_m"] + s["walk"]["dx_m"] - 1) <= 0.15,
            stop=s["stop"]["last_motion_s"] <= 2,
            left=abs(s["left"]["yaw_deg"] - 45) <= 10,
            right=abs(s["right"]["yaw_deg"] + 45) <= 10,
        )
    elif plan == ZERO_SPEED and "zero_speed" in segments:
        z = segments["zero_speed"]
        checks.update(complete=z["frames"] == 1500, drift=math.hypot(z["dx_m"], z["dy_m"]) < 0.05)
    else:
        checks["complete"] = False
    return dict(**metrics, checks=checks, passed=all(checks.values()))


@lru_cache(maxsize=1)
def worker(directory, network_hash):
    if file_hash(directory / "policy.onnx") != network_hash:
        raise ValueError("Policy changed while starting verification")
    return Velocity(load_model()), OnnxPolicy(directory)


def run_case(args):
    directory, network_hash, plan, (delay, play, seed) = args
    env, policy = worker(directory, network_hash)
    domain = Domain(delay, play, bias=0.0006, noise=0.001)
    return evaluate(env, policy, domain, seed, plan)


def verify_export(directory):
    verification = json.loads((directory / "verification.json").read_text())
    if verification["identity"] != identity() or verification["model_sha256"] != file_hash(
        directory / "policy.onnx"
    ):
        raise ValueError("Verify that this actor was exported for the current HD1910 task")
    return verification


def zero_speed(model, directory, seed, evidence):
    verification = verify_export(directory)

    class Measured(OnnxPolicy):
        def __init__(self, directory):
            super().__init__(directory)
            self.observations = []
            self.actions = []

        def __call__(self, obs):
            action = super().__call__(obs)
            if hasattr(self, "actions"):
                self.observations.append(obs.copy())
                self.actions.append(action)
            return action

    policy = Measured(directory)
    result = evaluate(Velocity(model), policy, Domain(), seed, ZERO_SPEED)
    np.savez(evidence, obs=policy.observations, action=policy.actions)
    calls = len(policy.observations)
    valid = calls == 1500 and not np.any(np.asarray(policy.observations)[:, -3:])
    result["checks"]["zero_speed_inferences"] = bool(valid)
    result.update(
        passed=all(result["checks"].values()),
        calls=calls,
        kind=policy.kind,
        evidence=str(evidence),
        model_sha256=verification["model_sha256"],
        checkpoint_sha256=verification["checkpoint_sha256"],
        release_eligible=False,
    )
    return result


def matrix(directory, log, short=False, workers=1):
    plan = SHORT if short else PLAN
    verification = verify_export(directory)
    policy = OnnxPolicy(directory)
    jobs = [(directory, verification["model_sha256"], plan, trial) for trial in TRIALS]
    results = []

    with (
        log.open("x") as stream,
        ProcessPoolExecutor(max_workers=workers) if workers > 1 else nullcontext() as pool,
    ):
        for result in pool.map(run_case, jobs) if pool else map(run_case, jobs):
            results.append(result)
            print(json.dumps(result, allow_nan=False), file=stream, flush=True)
            print(
                f"case {len(results)}/{len(TRIALS)}: {result['frames']} frames, {result['checks']}",
                flush=True,
            )
    count = sum(r["passed"] for r in results)
    return {
        "kind": policy.kind,
        "total": len(results),
        "passed": count,
        "log": str(log),
        "model_sha256": verification["model_sha256"],
        "plan": plan,
        "short": short,
        "cycle_checks": all(
            not r["fault"] and not r["collision"] and not r["limit"] and not r["fall"]
            for r in results
        ),
        "completed": sum(r["frames"] == sum(p[1] for p in plan) for r in results),
        "metrics_pass": count == len(TRIALS),
        "release_eligible": False,
    }
