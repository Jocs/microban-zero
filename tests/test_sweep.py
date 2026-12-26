"""Offline sweep evidence and numerical search tests. The CAD build runs separately."""

import json
import math
import os
from pathlib import Path
from zipfile import ZipFile

import pytest

from hardware.cad import sweep
from hardware.cad.fingerprint import geometry_id

ROOT = Path(__file__).resolve().parents[1]
SHIPPED = ROOT / "models/cad/sweep.json"


@pytest.fixture(scope="module")
def report():
    actual = json.loads(Path(os.environ.get("MB_SWEEP_PATH", SHIPPED)).read_text())
    pinned = json.loads(SHIPPED.read_text())
    assert actual["limits"] == pinned["limits"]
    assert actual["geometry_id"] == geometry_id(actual["dimensions"]) == pinned["geometry_id"]
    assert actual["stage"] == "SIMULATION_ONLY"
    assert actual["hardware"] == "NOT_RUN" and actual["production_allowed"] is False
    return actual


@pytest.mark.parametrize("sign", [-1, 1])
def test_refine_first_blocked_island_even_if_endpoint_clears(sign):
    def query(angles):
        q = sign * angles["head"]
        return [["a", "b", 0.1]] if 0.2456 <= q <= 0.32 or 0.68 <= q <= 0.81 else []

    row = sweep.trace(query, lambda q: {"head": q}, sign * 1.0)
    assert not row["end_overlaps_mm3"] and row["blocked"] > 1
    clear = row["first"]["clear_rad"] * sign
    blocked = row["first"]["blocked_rad"] * sign
    assert clear < 0.2456 <= blocked
    assert blocked - clear <= sweep.RESOLUTION


def test_do_not_publish_unusable_ranges():
    with pytest.raises(ValueError, match="neutral"):
        sweep.sweep(lambda _: True, {"head": [-1, 1]})
    with pytest.raises(ValueError, match="margin"):
        sweep.sweep(lambda angles: abs(angles.get("head", 0)) >= 0.04, {"head": [-1, 1]})
    with pytest.raises(ValueError, match="Outside"):
        sweep.evaluate(lambda _: [], [{"head": 1.01}], {"head": [-1, 1]})


def test_coupled_retreat_holds_other_axis_and_respects_mirror_sign():
    initial = {
        "left_hip_yaw": [-0.2, 0.2],
        "right_hip_yaw": [-0.2, 0.2],
        "left_hip_roll": [-0.3, 0.3],
        "right_hip_roll": [-0.3, 0.3],
    }

    def query(angles):
        if angles.get("left_hip_roll") == 0.3 and angles.get("left_hip_yaw", 0) > 0.155:
            return [["hip", "arm", 1.0]]
        return []

    final, before = sweep.coupled(query, initial)
    assert len(before["pairs"]["conflicts"]) == len(before["mirrored_pairs"]["conflicts"]) == 1
    assert initial["left_hip_yaw"] == [-0.2, 0.2]
    assert final["left_hip_yaw"] == [-0.2, 0.14] and final["right_hip_yaw"] == [-0.14, 0.2]
    for both in (False, True):
        assert not sweep.evaluate(query, sweep.pairs(final, both), final)["conflicts"]


def test_original_domain_and_counterexamples(report):
    rows = json.loads((ROOT / "configs/joints.json").read_text())
    domain = {r["name"]: [r["lower"], r["upper"]] for r in rows}
    assert report["original_limits"] == domain
    with ZipFile(ROOT / "hardware/print/microban-zero-trial.zip") as kit:
        inspection = json.loads(kit.read("inspection.json"))
        assert report["dimensions"] == json.loads(kit.read("dimensions.json"))
        assert report["upstream"] == inspection["upstream"]
        assert report["overlap_threshold_mm3"] == inspection["overlap_threshold_mm3"]
    old = {s["pose"] for s in inspection["samples"] if s["overlaps_mm3"]}
    scans = report["scans"]
    solo = {name for name in scans if not name.startswith("mirror_")}
    assert len(solo) == 36 and len(scans) == 53
    assert {k for k in solo if scans[k]["end_overlaps_mm3"]} == old
    extra = {f"{s}_hip_pitch_lower" for s in ("left", "right")}
    assert {k for k in solo if "first" in scans[k]} == old | extra
    for key in extra:
        assert any("wire_" in part for part in scans[key]["first"]["overlaps_mm3"][0][:2])
    for joint in ("hip_yaw", "hip_roll"):
        key = f"left_{joint}_lower"
        assert abs(scans["mirror_" + key]["first"]["blocked_rad"]) < abs(
            scans[key]["first"]["blocked_rad"]
        )


def test_scan_coverage_and_retreat(report):
    original = report["original_limits"]
    limits = report["limits"]
    initial = report["initial_limits"]
    assert report["margin_rad"] == sweep.MARGIN
    assert report["pair_margin_rad"] == sweep.PAIR_MARGIN
    assert report["step_rad"] == sweep.STEP
    assert report["resolution_rad"] == sweep.RESOLUTION
    for both in (False, True):
        for key, joint, end in sweep.directions(original, both):
            row = report["scans"][key]
            assert row["end_rad"] == end
            assert row["samples"] == math.ceil(abs(end) / sweep.STEP)
            sign = 1 if end > 0 else -1
            side = int(end > 0)
            proposed = initial[joint][side] * sign
            assert 0 < limits[joint][side] * sign <= proposed <= abs(end)
            if row["blocked"]:
                bracket = row["first"]
                clear = sign * bracket["clear_rad"]
                blocked = sign * bracket["blocked_rad"]
                assert proposed <= clear - sweep.MARGIN
                assert 0 < blocked - clear <= sweep.RESOLUTION
                assert blocked <= abs(end) and bracket["overlaps_mm3"]
    for key, angles in limits.items():
        if key.startswith("left_"):
            right = limits[key.replace("left_", "right_")]
            assert right == ([-angles[1], -angles[0]] if key.endswith(("yaw", "roll")) else angles)


def test_conflicting_corners_excluded_and_final_samples_clear(report):
    limits = report["limits"]
    for key, count in (("pairs", 2), ("mirrored_pairs", 9)):
        conflicts = report["before"][key]["conflicts"]
        assert len(conflicts) == count
        for row in conflicts:
            assert row["overlaps_mm3"]
            joint = row["swept"]
            previous = row["angles_rad"][joint]
            proposed = limits[joint][int(previous > 0)]
            assert (
                abs(proposed) <= abs(row["first"]["clear_rad"]) - sweep.PAIR_MARGIN < abs(previous)
            )
    expected = {
        "endpoints": 36,
        "mirrored_endpoints": 17,
        "nominal": 40,
        "pairs": 613,
        "mirrored_pairs": 128,
    }
    assert report["checks"] == {k: {"count": n, "conflicts": []} for k, n in expected.items()}
