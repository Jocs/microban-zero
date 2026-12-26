"""Shared motion plans and trial grid for the evaluator and offline evidence review."""

import itertools
import math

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


def motion_checks(metrics, plan):
    """Apply the same criteria to live evaluator output and recorded measurements."""
    segments = metrics["segments"]
    checks = {
        "controller": metrics["fault"] is None,
        "upright": not metrics["fall"],
        "no_collision": not metrics["collision"],
        "no_limit": not metrics["limit"] and not metrics["limit_feedback"],
    }
    if metrics["frames"] == sum(p[1] for p in PLAN) and plan == PLAN:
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
    return checks
