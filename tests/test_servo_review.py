"""Synthetic dimensional counterexamples. No supplier CAD or hardware in pytest."""

from copy import deepcopy
from math import nan

import numpy as np
import pytest

from hardware.ankle import Fit
from hardware.servo_review import HD, MODEL, gauge, layout, review, screen_sample


@pytest.fixture
def data():
    return {
        "case_xyz_mm": [34, 20, 23],
        "shaft_to_near_edge_mm": 9.5,
        "disc_od_xy_mm": {"front": [15.99, 15.99], "rear": [16, 16]},
        "front_rear_faces_mm": 29,
        "width_with_center_screws_mm": 30.2,
        "front_rear_screw_head_od_mm": [5, 5],
        "front_rear_screw_protrusion_mm": [0.8, 0.4],
        "holes_xy_d_mm": {
            f"{side}_{part}": [[x, y, 1.6] for x, y in reversed(points)]
            for side in ("front", "rear")
            for part, points in layout().items()
        },
    }


def test_hd_drawing_drives_ankle(data):
    d = Fit()
    assert [d.length, d.width, d.depth] == HD["case_xyz_mm"]
    assert [d.bolt_span, d.bolt_width] == HD["bolt_spacing_xy_mm"]
    assert d.shaft_offset == HD["shaft_to_near_edge_mm"]
    assert d.face_span == HD["front_rear_faces_mm"]
    assert d.disc_diameter == HD["disc_od_mm"] and d.pcd == HD["disc_pcd_mm"]
    assert set(layout()["case"]) == {(-8, -22.5), (-8, 7.5), (8, -22.5), (8, 7.5)}
    assert len(layout()["disc"]) == 8
    assert all(review(data)["checks"].values())
    page = gauge(dict(review(data), geometry="PASS", internal_name="test"))
    assert page.count('r="0.8"') == 12
    assert "__BORES__" not in page
    with pytest.raises(ValueError, match="螺钉"):
        Fit(head_od=6.2)


def test_wrong_phase_or_duplicate_disc_hole_rejected(data):
    disc = data["holes_xy_d_mm"]["rear_disc"]
    # Keeping exactly the correct PCD must not hide 3 degrees of angular error.
    x, y, _ = disc[0]
    a = np.deg2rad(3)
    disc[0][:2] = (np.cos(a) * x - np.sin(a) * y, np.sin(a) * x + np.cos(a) * y)
    assert not review(data)["checks"]["holes"]
    disc[0] = disc[1]
    with pytest.raises(ValueError, match="重复"):
        review(data)
    disc.pop()
    with pytest.raises(ValueError, match="孔数"):
        review(data)


def test_bad_envelopes_not_averaged(data):
    data["disc_od_xy_mm"]["front"][0] += 0.05
    data["holes_xy_d_mm"]["front_case"][2][2] = 1.57
    data["front_rear_screw_protrusion_mm"].reverse()
    result = review(data)["checks"]
    assert not result["holes"] and not result["front_disc"] and not result["screw_envelope"]
    assert result["rear_disc"]


@pytest.fixture
def sample(data):
    return dict(
        sample_id="synthetic",
        servo=dict(
            deepcopy(HD),
            model=MODEL,
            batch="fixture",
            width_with_center_screws_mm=data["width_with_center_screws_mm"],
            front_rear_screw_head_od_mm=data["front_rear_screw_head_od_mm"],
            front_rear_screw_protrusion_mm=data["front_rear_screw_protrusion_mm"],
        ),
    )


def test_screen_only(sample):
    assert screen_sample(sample)["result"] == "PASS"
    sample["servo"]["front_rear_faces_mm"] = 29.19
    assert screen_sample(sample)["review"] == ["exceeds_proxy_envelope"]
    sample["servo"]["front_rear_faces_mm"] = 29
    sample["servo"].update(
        front_rear_screw_head_od_mm=[6.2, 5], disc_hole_count=4, width_with_center_screws_mm=31
    )
    assert set(screen_sample(sample)["review"]) == {
        "head_interference",
        "disc_hole_count",
        "inconsistent_total_width",
        "exceeds_proxy_envelope",
    }


@pytest.mark.parametrize(
    "key, value",
    [
        ("case_xyz_mm", [34, 20]),
        ("model", "HL-2915-C002"),
        ("disc_hole_count", True),
        ("front_rear_faces_mm", nan),
        ("batch", None),
    ],
)
def test_screen_requires_real_dimensions(sample, key, value):
    sample["servo"][key] = value
    with pytest.raises(ValueError):
        screen_sample(sample)
