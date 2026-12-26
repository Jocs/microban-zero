"""Canonical policy order, simulation guardrails and single-turn conversion."""

import hashlib
import json
from dataclasses import dataclass
from math import isfinite, tau
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
TABLE = ROOT / "configs/joints.json"
CONFIG_HASH = hashlib.sha256(TABLE.read_bytes()).hexdigest()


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


JOINTS = read_table(TABLE)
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
