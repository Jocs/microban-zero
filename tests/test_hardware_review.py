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


def test_c1_carrier_registration():
    from hardware.hat_review import check_mount
    from hardware.mount import Profile

    geometry = {
        "outline_mm": [65, 30.9],
        "mount_centers_mm": [[x - 0.005, y + 0.455] for x in (-29, 29) for y in (-11.5, 11.5)],
    }
    sockets = {
        "J14": {"body_yz_mm": [[-26.845, -1.555], [-23.045, 8.445]], "bus": "TTL"},
        "J3": {"body_yz_mm": [[-17.195, 1.495], [-13.395, 13.995]], "bus": "RS485"},
    }
    check_mount(geometry, 1, sockets, Profile())
    with pytest.raises(ValueError, match="PCB"):
        check_mount(geometry, 1.6, sockets, Profile())
    with pytest.raises(ValueError, match="J14"):
        check_mount(geometry, 1, sockets, Profile(j14_y=-29.745))


@pytest.mark.parametrize(
    ("ref", "pads", "bad_pin"),
    [
        ("J13", ["DATA", "+BATT", "GND"], 1),
        ("J14", ["GND", "+5V", "DATA"], 2),
        ("J14", ["GND", "+BATT", "Net-(J11-Pin_3)"], 3),
        ("TH1", ["Net-(D4-K)", "+BATT"], 2),
        ("R15", ["+3V3", "Net-(U11-SDO2)"], 1),
    ],
)
def test_c1_rejects_wrong_pin(ref, pads, bad_pin):
    from hardware.hat_review import C1_NETS, check_nets

    footprints = {}
    for net, pins in C1_NETS.items():
        for contact in pins.split():
            part, pin = contact.split(".")
            footprints.setdefault(part, "")
            footprints[part] += f'(pad "{pin}" (net 1 "{net}"))'
    check_nets(footprints)
    footprints[ref] = "".join(f'(pad "{i}" (net {i} "{net}"))' for i, net in enumerate(pads, 1))
    with pytest.raises(ValueError, match=rf"{ref}\.{bad_pin} "):
        check_nets(footprints)


def test_c1_identity_is_consistent_across_diagnostics_and_mechanics():
    import json

    from hardware.compare import HERE
    from hardware.mount import Profile
    from hardware.mount_c1_step import ARCHIVE_SHA, STEP_NAME
    from mb.diagnostics import hat

    sources = json.loads((HERE / "sources.json").read_text())
    production = sources["pollen-robotics/elec_RPI_Robot_HAT"]["sha256"]
    assert Profile().board == hat.TEMPLATE["board"] == hat.C1
    revision = hat.SILK[hat.C1]
    base = f"production/{revision}_elec_RPI_Robot_HAT"
    assert production[f"{base}_BOM.csv"] == hat.C1_BOM
    assert production[f"{base}_STEP.zip"] == ARCHIVE_SHA
    assert f"production/{STEP_NAME}" == f"{base}_STEP.step"
