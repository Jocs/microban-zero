# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["cadquery==2.6.1", "cadquery-ocp==7.8.1.1.post1", "numpy==2.3.5",
#                 "trimesh==4.9.0", "manifold3d==3.3.2", "mujoco==3.7.0"]
# ///
"""Derive *simulation* bounds from sampled intersections in the trial CAD."""

import argparse
import json
import math
from itertools import combinations
from pathlib import Path

from hardware.cad.fingerprint import geometry_id
from hardware.kinematics import mirrored

STEP = 0.01  # rad, maximum separation of consecutive coarse samples
RESOLUTION = 0.0001  # rad, width of a sampled clear/blocked bracket
MARGIN = 0.05  # rad, heuristic retreat from the clear side; no hardware inference
PAIR_MARGIN = 0.01  # rad, additional retreat where the other axis is already limited
ROOT = Path(__file__).resolve().parents[2]


def trace(query, motion, end):
    """Check a signed path from neutral. The original endpoint may clear again."""
    count = math.ceil(abs(end) / STEP)
    if not count:
        raise ValueError("A sweep needs nonzero travel")
    clear = 0.0
    record = {"end_rad": end, "samples": count, "blocked": 0}
    for i in range(1, count + 1):
        angle = end if i == count else end * i / count
        overlaps = query(motion(angle))
        if overlaps:
            record["blocked"] += 1
        elif not record["blocked"]:
            clear = angle
        if overlaps and "first" not in record:
            blocked, hits = angle, overlaps
            while abs(blocked - clear) > RESOLUTION:
                mid = (blocked + clear) / 2
                if found := query(motion(mid)):
                    blocked, hits = mid, found
                else:
                    clear = mid
            record["first"] = {
                "clear_rad": round(clear, 8),
                "blocked_rad": round(blocked, 8),
                "overlaps_mm3": hits,
            }
    record["end_overlaps_mm3"] = overlaps
    return record


def directions(limits, bilateral):
    for name, pair in limits.items():
        if bilateral and not name.startswith("left_"):
            continue
        for direction, end in zip(("lower", "upper"), pair, strict=True):
            if end:
                key = ("mirror_" if bilateral else "") + f"{name}_{direction}"
                yield key, name, end


def movement(name, bilateral, base=None):
    """Vary one angle (and its optional mirror), holding any other joints fixed."""

    def motion(angle):
        active = mirrored({name.removeprefix("left_"): angle}) if bilateral else {name: angle}
        return (base or {}) | active

    return motion


def tighten(limits, name, end, margin, record):
    if "first" not in record:
        return
    retreat = abs(record["first"]["clear_rad"]) - margin
    if retreat < 0.01:
        raise ValueError(f"No nonzero candidate with margin on {name}")
    magnitude = math.floor(retreat * 100) / 100
    # The tighter side governs both limbs, including mirrored yaw/roll.
    partners = {"head": end} if name == "head" else mirrored({name.split("_", 1)[1]: end})
    if partners[name] != end:
        partners = {k: -q for k, q in partners.items()}
    for joint, value in partners.items():
        side = int(value > 0)
        if abs(limits[joint][side]) > magnitude:
            limits[joint][side] = math.copysign(magnitude, value)


def sweep(query, original):
    if hits := query({}):
        raise ValueError(f"Overlaps at neutral: {hits}")
    limits = {name: list(pair) for name, pair in original.items()}
    scans = {}
    for bilateral in (False, True):
        for key, name, end in directions(original, bilateral):
            scans[key] = row = trace(query, movement(name, bilateral), end)
            tighten(limits, name, end, MARGIN, row)
    return limits, scans


def endpoints(limits, bilateral=False):
    for _, name, end in directions(limits, bilateral):
        yield movement(name, bilateral)(end)


def pairs(limits, bilateral=False):
    for a, b in combinations(endpoints(limits, bilateral), 2):
        if a.keys().isdisjoint(b):
            yield a | b


def nominal(poses):
    for label, angles in poses:
        if label in ("squat", "compound"):
            for t in range(1, 21):
                yield {name: value * (t / 20) for name, value in angles.items()}


def evaluate(query, samples, limits):
    conflicts = []
    count = 0
    for angles in samples:
        if not all(limits[k][0] <= v <= limits[k][1] for k, v in angles.items()):
            raise ValueError(f"Outside proposed limits: {angles}")
        count += 1
        if hits := query(angles):
            conflicts.append({"angles_rad": angles, "overlaps_mm3": hits})
    return {"count": count, "conflicts": conflicts}


def coupled(query, initial):
    """Keep pitch, knee and hip roll travel. Retreat yaw or ankle roll at blocked corners."""
    limits = {k: list(pair) for k, pair in initial.items()}
    before = {}
    for label, both in (("pairs", False), ("mirrored_pairs", True)):
        before[label] = result = evaluate(query, pairs(initial, both), initial)
        for conflict in result["conflicts"]:
            angles = conflict["angles_rad"]
            for axis in ("hip_yaw", "ankle_roll"):
                if moving := [k for k in angles if k.endswith("_" + axis)]:
                    break
            else:
                raise ValueError(f"No reviewed rule to resolve {angles}")
            name = moving[0]
            motion = movement(name, both, angles)
            if query(motion(0)):
                raise ValueError(f"Conflict before moving {name}: {angles}")
            row = trace(query, motion, angles[name])
            conflict.update(swept=name, first=row["first"])
            tighten(limits, name, angles[name], PAIR_MARGIN, row)
    return limits, before


def check_feedback(query, path, geometry, limits):
    """Check the measured poses in the free-base log up to the fault latch."""
    from mb.assets import verify_cad
    from mb.demo import compare, read_ticks
    from mb.joints import JOINTS

    report = json.loads(path.with_name("summary.json").read_text())
    if (
        report["backend"] != "MuJoCo CPU"
        or report["scenario"] != "imu_freeze"
        or report["result"] != "PASS"
        or verify_cad()["geometry_id"] != geometry
        or limits != {j.name: [j.lower, j.upper] for j in JOINTS}
    ):
        raise ValueError("Expected a passing free-base run for this CAD and joint sweep")
    rows = read_ticks(path)
    compare(rows, report)
    names = {j.id: j.name for j in JOINTS}
    count = report["actual"]["lock"]
    for row in rows[:count]:
        # Use raw q, including any soft-stop penetration, never clipped targets.
        angles = {names[r["id"]]: r["q"] for r in row["input"]["rows"]}
        if hits := query(angles):
            raise ValueError(f"CAD overlap at feedback frame {row['frame']}: {hits}")
    return {
        "run_id": report["run_id"],
        "simulation": report["simulation"],
        "cad_sha256": report["cad_sha256"],
        "joint_sha256": report["joint_sha256"],
        "frames": count,
        "conflicts": [],
        "hardware": "NOT_RUN",
    }


def generate(params, fetch, feedback=None):
    from hardware.cad import build, check, original

    original.source(fetch)
    chain = check.tree(fetch)
    kit = build.make_kit(params)
    check.axes(kit, chain)
    models = {key: check.mesh(part.shape, key) for key, part in kit.parts.items()}
    query = check.collision_query(kit, chain, models)
    domain = {k: [v["lower"], v["upper"]] for k, v in check.LIMITS.items()}
    initial, scans = sweep(query, domain)
    limits, before = coupled(query, initial)
    checks = {}
    for label, samples in (
        ("endpoints", endpoints(limits)),
        ("mirrored_endpoints", endpoints(limits, True)),
        ("nominal", nominal(check.poses())),
        ("pairs", pairs(limits)),
        ("mirrored_pairs", pairs(limits, True)),
    ):
        checks[label] = result = evaluate(query, samples, limits)
        count = len(result["conflicts"])
        print(f"{label} · {count}/{result['count']} conflicts", flush=True)
        if count:
            raise ValueError(f"Rejected {label}: {result['conflicts'][0]}")
    dimensions = build.dimensions(params)
    geometry = geometry_id(dimensions)
    if feedback:
        evidence = check_feedback(query, feedback, geometry, limits)
        evidence["overlap_threshold_mm3"] = check.VOLUME_TOL
        build.write_json(feedback.with_name("cad_feedback.json"), evidence)
        print(f"feedback · 0/{evidence['frames']} conflicts", flush=True)
    return {
        "stage": "SIMULATION_ONLY",
        "hardware": "NOT_RUN",
        "production_allowed": False,
        "upstream": json.loads((ROOT / "hardware/sources.json").read_text())["Rhoban/microban"][
            "commit"
        ],
        "dimensions": dimensions,
        "geometry_id": geometry,
        "parts": len(models),
        "overlap_threshold_mm3": check.VOLUME_TOL,
        "step_rad": STEP,
        "resolution_rad": RESOLUTION,
        "margin_rad": MARGIN,
        "pair_margin_rad": PAIR_MARGIN,
        "original_limits": domain,
        "initial_limits": initial,
        "before": before,
        "limits": limits,
        "scans": scans,
        "checks": checks,
    }


def main():
    from hardware.cad import build

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="fetch pinned STEP and URDF if absent")
    parser.add_argument("--dimensions", type=Path, help="same overrides as make cad")
    parser.add_argument("--feedback", type=Path, help="check pre-fault poses from free/ticks.jsonl")
    parser.add_argument("--out", type=Path, default=ROOT / "runs/sweep.json")
    args = parser.parse_args()
    report = generate(build.parameters(args.dimensions), args.fetch, args.feedback)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    build.write_json(args.out, report)
    print(f"SIMULATION_ONLY · hardware NOT_RUN · {args.out.resolve()}")


if __name__ == "__main__":
    main()
