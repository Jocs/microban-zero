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
