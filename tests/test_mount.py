"""Upper chest physical-layout checks on tiny synthetic bounds, no external assets."""

import json
from pathlib import Path
from xml.etree.ElementTree import fromstring

import numpy as np
import pytest

from hardware.mount import BOARD, Profile, fixed_clearances, geometry, nearest
from hardware.mount_c1_step import BOUNDS, verify
from hardware.mount_drawing import pattern

HOLES = [(y, z) for y in (-24.732, 24.732) for z in (29.5, 85.8)]


def test_back_plate_and_compact_alternative():
    straight = geometry(Profile(), HOLES)
    side = geometry(Profile(**json.loads(Path("hardware/mount.compact.json").read_text())), HOLES)
    assert not straight["failures"] and not side["failures"]
    assert straight["minimum_guard_depth_mm"] == 56.4
    assert side["minimum_guard_depth_mm"] == 48.4
    assert straight["wire_to_clip_mm"] > side["wire_to_clip_mm"]
    assert len(straight["body_holes_yz"]) == 2
    assert len(straight["board_holes_yz"]) == 4
    assert len(straight["strips_yz"]) == 4
    assert straight["header_engagement_mm"] == 2.5
    assert straight["board"] == side["board"] == BOARD
    assert straight["ttl_outlet"] == side["ttl_outlet"] == "J14"
    assert straight["unused_rs485"] == ["J3", "J11"]
    paper = fromstring(pattern(straight))
    assert len(paper.findall(".//{*}circle")) == 6
    assert paper.get("width") == "115mm"


@pytest.mark.parametrize(
    "fields,check",
    [
        ({"guard_depth": 49}, "wire_to_guard"),
        ({"guard_depth": 45, "molded_exit": True, "plug_reach": 12}, "wire_to_hat"),
        ({"zero_back_clearance": 6.6}, "tf_to_plate"),
        ({"usb_width": 40}, "usb_to_posts"),
        ({"edge_overhang": 3}, "board_to_rails"),
        ({"hat_components": 13}, "wire_to_hat"),
        ({"plug_reach": 18}, "wire_to_guard"),
        ({"hat_length": 69}, "board_to_rails"),
        ({"header_gap": 9}, "between_pcbs"),
        ({"bend_radius": 20}, "clip_to_bend"),
        ({"j3_y": -21}, "socket_pitch"),
        ({"j14_y": -24.3}, "socket_pitch"),
        ({"strip_inner_y": 28}, "strip_to_j9"),
        ({"strip_inner_y": 30}, "strip_overlap"),
        ({"plug_width": 5.2}, "socket_pitch"),
        ({"pin_reach": 8.5}, "pin_engagement"),
        ({"pin_reach": 13}, "pin_engagement"),
        ({"hat_underside": 2}, "component_height"),
        ({"hat_hole_pitch_y": 56}, "hat_holes"),
        ({"wire_diameter": 6}, "strain_relief"),
        ({"zero_back_clearance": 5}, "zero_to_plate"),
    ],
)
def test_fit_fails_on_conflict(fields, check):
    assert check in geometry(Profile(**fields), HOLES)["failures"]


def test_3d_check_can_reject_false_projection_hit():
    # Same YZ projection but a measurable X gap. A sweep enclosing the plate must fail.
    body = np.array([[0, -1, -3], [2, 1, 3]])
    stationary = np.array([[[-5, -1, -2], [-4, 1, 2]]])
    assert nearest(body, stationary, ["arm"])["gap_mm"] == 4
    stationary[0, 1, 0] = 1
    assert nearest(body, stationary, ["arm"])["gap_mm"] < 0


def test_bad_inputs_do_not_produce_clearance():
    with pytest.raises(ValueError):
        Profile(hat_length=float("nan"))
    with pytest.raises(ValueError):
        Profile(molded_exit="yes")
    with pytest.raises(ValueError):
        Profile(board="JoyandAI Zero_Robot_HAT v1.6")


def test_fixed_contacts_and_motor_padding():
    point = np.array([[0, 0, 0], [1, 1, 1]])
    zones = {"plate": point, "wire": point}
    fixed = {"chest": [point], "xl330": [point + [9, 0, 0]]}
    bounds = fixed_clearances(zones, fixed, Profile(servo_span=24))
    assert bounds["plate"]["gap_mm"] == pytest.approx(8 - 4.2)
    assert bounds["wire"]["gap_mm"] < 0
    assert fixed_clearances(zones, fixed, Profile(servo_span=34))["plate"]["gap_mm"] == 0


def test_c1_production_centers_and_hold_down_conflicts():
    r = geometry(Profile(), HOLES)
    for key in ("J14", "J13", "J3", "J11"):
        data = np.array(r["outlines_yz"][key]) - [0, 104]
        np.testing.assert_allclose(data.flatten(), BOUNDS[key][:4], atol=1e-6)
    assert r["neighbor_gaps_mm"]["j13_j14"] == 1
    assert r["neighbor_gaps_mm"]["j14_j11"] == 1.05
    assert r["rejected_cap_gaps_mm"]["J13"] == 0.555
    assert r["rejected_cap_gaps_mm"]["J9"] < 0
    assert r["internal_gaps_mm"]["strip_to_parts"] >= 2
    assert r["zones_mm"]["wire"][0][1] == pytest.approx(-24.945 - 2)
    assert r["zones_mm"]["j14"][0][0] < r["zones_mm"]["j11"][0][0]


def test_wrong_step_fails_before_parsing(tmp_path):
    path = tmp_path / "other.zip"
    path.write_bytes(b"not the C1 production model")
    with pytest.raises(ValueError, match="SHA256"):
        verify(path)
