"""FK and packaging tests independent of downloaded CAD or local calibration."""

from io import StringIO

import numpy as np
import pytest

from hardware.fit_review import fk, margins, mirrored, parse_tree


def test_fk_child_listed_before_parent():
    xml = StringIO("""<robot>
      <joint name="tool"><parent link="rod"/><child link="tip"/>
      <origin xyz="0.05 0 0" rpy="0 0 0"/><axis xyz="0 0 1"/></joint>
      <joint name="drive"><parent link="trunk"/><child link="rod"/>
      <origin xyz="0.01 0 0" rpy="0 0 0"/><axis xyz="0 0 1"/></joint>
    </robot>""")
    points, axes, frames = fk(parse_tree(xml), {"drive": np.pi / 2})
    np.testing.assert_allclose(points["tool"], [10, 50, 0])
    np.testing.assert_allclose(axes["drive"], [0, 0, 1])
    np.testing.assert_allclose(frames["tip"][1][:, 0], [0, 1, 0], atol=1e-12)


def test_mirror_axial_sign():
    q = mirrored({"hip_pitch": -0.1, "hip_yaw": 0.2, "ankle_roll": -0.3, "knee": 0.4})
    assert q["right_hip_pitch"] == -0.1
    assert q["right_hip_yaw"] == -0.2
    assert q["right_ankle_roll"] == 0.3
    assert q["right_knee"] == 0.4


def test_projection_is_not_an_assembly_release():
    # Synthetic bounding boxes, with deliberately different gaps from the robot.
    boxes = {
        "torso_motor": np.array(
            [
                [[0, 30, 52], [10, 56, 82]],
                [[0, -56, 52], [10, -30, 82]],
                [[0, 15, 0], [10, 40, 26]],
                [[0, -40, 0], [10, -15, 26]],
                [[0, -10, 102], [10, 10, 128]],
            ]
        ),
        "chest": np.array([[[-30, -40, 30], [30, 40, 80]]]),
        "battery": np.array([[[-15, -20, 20], [-5, 20, 70]]]),
        "foot": np.array([[[0, -50, -100], [10, -20, -90]], [[0, 20, -100], [10, 50, -90]]]),
    }
    result = margins(boxes, {"outline_mm": [65, 31]})
    assert result["original_yz_mm"] == [60, 76]
    assert result["stress_vertical_slack_mm"] == [20.6, 2.6]
    assert result["foot_gap_mm"] == 40
    assert result["fit"] == "BLOCKED"
    boxes["torso_motor"][2, 1, 2] = 28
    with pytest.raises(ValueError, match="Inconsistent"):
        margins(boxes, {"outline_mm": [65, 31]})


def test_hat_photo_rectification_only():
    from hardware.hat_review import HOLES, photo_estimate, rectifier

    convert = rectifier(HOLES)
    np.testing.assert_allclose(
        convert(HOLES), [[-29, -11.5], [29, -11.5], [-29, 11.5], [29, 11.5]], atol=1e-7
    )
    study = photo_estimate()
    assert study["kind"] == "PHOTO_ESTIMATE"
    assert study["u11_model"] == "UNVERIFIED"
    assert abs(study["header_pitch_estimate_mm"] - 2.54) < 0.04
    bounds = study["estimated_yz_bounds_mm"]
    assert bounds["J13"][0][0] < bounds["outline"][0][0]
    assert bounds["J15"][0][1] < bounds["J3"][1][1]


def test_joy_hat_includes_connector_projections():
    from hardware.hat_review import photo_estimate
    from hardware.mount import Profile

    p = Profile()
    bounds = photo_estimate()["estimated_yz_bounds_mm"]
    np.testing.assert_allclose(np.mean(bounds["J3"], axis=0), [p.j3_y, p.j3_z], atol=0.05)
    for ref in ["J13", "J14", "J15"]:
        (left, low), (right, high) = bounds[ref]
        assert left >= p.hat_center_y - p.hat_length / 2 - p.edge_overhang
        assert right <= p.hat_center_y + p.hat_length / 2
        assert high <= p.hat_center_z + p.hat_width / 2 + p.edge_overhang
        assert low >= p.hat_center_z - p.hat_width / 2
