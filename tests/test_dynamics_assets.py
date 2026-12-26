"""Check the CAD-derived inertias, including the actual shipped triangles, without CadQuery."""

import hashlib
import json
import os
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest

from hardware.cad.dynamics import DEFAULTS, budgets
from hardware.cad.fingerprint import geometry_id

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = Path(os.environ.get("MB_CAD_DIR", ROOT / "models/cad"))
MODEL = json.loads((DIRECTORY / "parts.json").read_text())
PARTS = MODEL["parts"]


def test_assembly_matches_print_kit_and_joint_frames():
    assert MODEL["status"] == "ESTIMATED" and MODEL["hardware"] == "NOT_RUN"
    assert MODEL["frame"] == "torso_zero" and MODEL["mesh_unit"] == "mm"
    assert "CC BY-NC-SA 4.0" in MODEL["license"]
    with ZipFile(ROOT / "hardware/print/microban-zero-trial.zip") as archive:
        inspection = json.loads(archive.read("inspection.json"))
        assert MODEL["dimensions"] == json.loads(archive.read("dimensions.json"))
    assert MODEL["geometry_id"] == geometry_id(MODEL["dimensions"])
    assert MODEL["upstream"] == inspection["upstream"]
    if "MB_CAD_DIR" in os.environ:
        # OCC triangulates the curved hip faces differently on macOS and Linux.
        # The right hip changed by 0.98 mg and its link COM by 2.92 µm, with
        # identical part bounds. Keep the tensor and mesh integrity checks strict.
        shipped = json.loads((ROOT / "models/cad/parts.json").read_text())
        assert shipped["geometry_id"] == MODEL["geometry_id"]
        for name, part in PARTS.items():
            np.testing.assert_allclose(
                part["bounds_m"], shipped["parts"][name]["bounds_m"], atol=1e-7, rtol=0
            )
        for key, link in MODEL["links"].items():
            expected = shipped["links"][key]
            assert link["mass_kg"] == pytest.approx(expected["mass_kg"], rel=1e-4, abs=1e-6)
            np.testing.assert_allclose(link["com_m"], expected["com_m"], atol=4e-6, rtol=0)
            np.testing.assert_allclose(tensor(link), tensor(expected), atol=1e-9, rtol=1e-4)
    assert set(inspection["original_parts"]) == {
        n for n, p in PARTS.items() if p["kind"] == "print"
    }
    for name, ref in inspection["original_parts"].items():
        # Cross-platform mesh volumes differed by up to 0.0147% on the hip.
        assert PARTS[name]["volume_mm3"] == pytest.approx(ref["adapted_mm3"], rel=2e-4, abs=0.01)
    links = MODEL["links"]
    assert set(links) == {"torso", *inspection["axes"]}
    for joint, axis in inspection["axes"].items():
        np.testing.assert_allclose(links[joint]["origin_m"], np.array(axis["center"]) / 1000)
        np.testing.assert_array_equal(links[joint]["axis"], np.rint(axis["urdf_axis"]))
        assert {links[joint]["parent"], joint} == {axis["link"], axis["shaft"]}
        assert PARTS["hd_" + joint]["link"] == axis["link"]
        for label in ("drive_", "idler_"):
            assert PARTS[label + joint]["link"] == axis["shaft"]
    assert MODEL["imu_m"] == PARTS["c1_u11"]["com_m"]
    np.testing.assert_allclose(MODEL["imu_m"], [0.013425, 0.0025, 0.05])


def tensor(row):
    xx, yy, zz, xy, xz, yz = row["inertia_kg_m2"]
    result = np.array([[xx, xy, xz], [xy, yy, yz], [xz, yz, zz]])
    a, b, c = np.linalg.eigvalsh(result)
    assert 0 < a <= b <= c < a + b
    return result


def test_mass_and_inertia_by_integrating_stl_tetrahedra():
    assert len(PARTS) == 148
    for name, p in PARTS.items():
        assert p["mesh"] == f"meshes/{name}.stl"
        data = (DIRECTORY / p["mesh"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == p["sha256"]
        tris = (
            np.frombuffer(
                data, dtype=[("n", "<f4", 3), ("xyz", "<f4", (3, 3)), ("attr", "<u2")], offset=84
            )["xyz"].astype(float)
            * 0.001
        )
        assert len(tris) == int.from_bytes(data[80:84], "little")
        bounds = [tris.min((0, 1)), tris.max((0, 1))]
        np.testing.assert_allclose(bounds, p["bounds_m"], atol=1e-8)
        if name in ("left_foot", "right_foot"):
            sole = np.array(p["sole_outline_m"])
            bottom = np.unique(tris[tris[:, :, 2] == bounds[0][2]], axis=0)
            np.testing.assert_allclose(np.unique(sole, axis=0), bottom, atol=1e-8)
            y = 0.036 if name == "left_foot" else -0.036
            np.testing.assert_allclose(sole.mean(0), [0.019, y, -0.167613058], atol=1e-9)
            assert len(sole) == 8
        # Independent quadrature about the declared COM. Each triangle with the
        # COM makes a signed tetrahedron. Its first moment should cancel in sum.
        xyz = tris - p["com_m"]
        a, b, c = xyz.transpose(1, 0, 2)
        volumes = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6
        assert volumes.sum() * 1e9 == pytest.approx(p["volume_mm3"], rel=2e-5), name
        weights = volumes / volumes.sum()
        xyz_sum = xyz.sum(axis=1)
        np.testing.assert_allclose(weights @ xyz_sum / 4, 0, atol=1e-8)
        moments = xyz.transpose(0, 2, 1) @ xyz + xyz_sum[:, :, None] * xyz_sum[:, None, :]
        second = np.einsum("i,ijk->jk", weights, moments) * p["mass_kg"] / 20
        np.testing.assert_allclose(
            np.trace(second) * np.eye(3) - second, tensor(p), rtol=2e-5, atol=1e-12, err_msg=name
        )


def test_mass_budgets_count_each_envelope_once():
    m = MODEL["mass_settings"]
    assert m == DEFAULTS
    for key, expected in m.items():
        members = [p for p in PARTS.values() if p["budget"] == key]
        grams = sum(p["mass_kg"] for p in members) * 1000
        if key == "print_density_g_cm3":
            expected *= sum(p["volume_mm3"] for p in members) / 1000
        elif key == "servo_g":
            expected = 19 * (expected - 2 * m["disc_g"])
        elif key == "disc_g":
            expected *= 38
        assert grams == pytest.approx(expected, rel=1e-8)


def test_parallel_axis_identity_for_each_link_and_whole_robot():
    def about_origin(p):
        x, y, z = p["com_m"]
        skew = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
        return tensor(p) + p["mass_kg"] * skew.T @ skew

    for name, body in (MODEL["links"] | {"all": MODEL["assembly"]}).items():
        parts = [p for p in PARTS.values() if name == "all" or p["link"] == name]
        assert body["mass_kg"] == pytest.approx(sum(p["mass_kg"] for p in parts))
        com = np.average([p["com_m"] for p in parts], weights=[p["mass_kg"] for p in parts], axis=0)
        np.testing.assert_allclose(body["com_m"], com, atol=1e-12)
        np.testing.assert_allclose(about_origin(body), sum(map(about_origin, parts)), atol=1e-13)


@pytest.mark.parametrize("bad", [{"servo_g": 1}, {"battery_g": 0}, {"typo": 1}, {"wires_g": True}])
def test_invalid_estimate_override(tmp_path, bad):
    path = tmp_path / "mass.json"
    path.write_text(json.dumps(bad))
    with pytest.raises(ValueError):
        budgets(path)


def test_mass_override_keeps_unrelated_estimates(tmp_path):
    path = tmp_path / "mass.json"
    path.write_text('{"servo_g": 22, "battery_g": 105}')
    assert budgets(path) == DEFAULTS | {"servo_g": 22, "battery_g": 105}
    assert budgets(None) == MODEL["mass_settings"]
