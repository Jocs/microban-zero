"""Canonical policy order, simulation guardrails and single-turn conversion."""

import hashlib
import json
from dataclasses import dataclass, replace
from math import isfinite, tau
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
TABLE = ROOT / "configs/joints.json"
SWEEP = ROOT / "models/cad/sweep.json"
FEEDBACK_TOLERANCE = 0.002  # radians, includes encoder quantisation
CONFIG_HASH = hashlib.sha256(TABLE.read_bytes() + SWEEP.read_bytes()).hexdigest()


@dataclass(frozen=True)
class Joint:
    name: str
    id: int
    index: int | None
    lower: float
    upper: float
    rate: float


def read_table(path):
    items = [Joint(**row) for row in json.loads(path.read_text())]
    if len(items) != 19 or len({j.id for j in items}) != 19 or len({j.name for j in items}) != 19:
        raise ValueError("Expected 19 unique names and IDs")
    if [j.index for j in items] != [*range(18), None] or items[-1].name != "head":
        raise ValueError("Action order must be explicit with independent head")
    for j in items:
        if not (
            type(j.id) is int
            and 1 <= j.id < 254
            and -3.14 < j.lower <= 0 <= j.upper < 3.14
            and j.lower < j.upper
            and 0 < j.rate < 100
        ):
            raise ValueError(f"Invalid config for {j.name}")
    return tuple(items)


def simulation_joints(original, sweep):
    """Apply only reviewed, narrower limits. Never fall back to the original scan domain."""
    domain = {j.name: [j.lower, j.upper] for j in original}
    if (
        sweep["stage"] != "SIMULATION_ONLY"
        or sweep["production_allowed"] is not False
        or sweep["original_limits"] != domain
        or sweep["limits"].keys() != domain.keys()
    ):
        raise ValueError("CAD sweep does not match the joint table")
    result = []
    for j in original:
        low, high = sweep["limits"][j.name]
        if (
            any(type(x) not in (float, int) for x in (low, high))
            or not j.lower <= low <= 0 <= high <= j.upper
            or low == high
        ):
            raise ValueError(f"Invalid simulation range: {j.name}")
        result.append(replace(j, lower=low, upper=high))
    return tuple(result)


SCAN_DOMAIN = read_table(TABLE)
JOINTS = simulation_joints(SCAN_DOMAIN, json.loads(SWEEP.read_text()))
NAMES = tuple(j.name for j in JOINTS)
WALK = NAMES[:-1]
LOWER, UPPER, RATE = (np.array([getattr(j, k) for j in JOINTS]) for k in ("lower", "upper", "rate"))


def check_tick(tick):
    if (
        isinstance(tick, (bool, np.bool_))
        or not isinstance(tick, (int, np.integer))
        or not 0 <= tick <= 4095
    ):
        raise ValueError("Invalid single-turn tick")
    return int(tick)


def check_sign(sign):
    if type(sign) is not int or sign not in (-1, 1):
        raise ValueError("Invalid direction")
    return sign


def encode(q, zero_tick, sign):
    if not isfinite(q):
        raise ValueError("Non-finite angle")
    return check_tick(round(check_tick(zero_tick) + check_sign(sign) * float(q) * 4096 / tau))


def decode(tick, zero_tick, sign):
    return check_sign(sign) * (check_tick(tick) - check_tick(zero_tick)) * tau / 4096
