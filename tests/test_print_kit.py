"""Audit the shipped dry-fit kit without CadQuery, network or printer hardware."""

import io
import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SHIPPED = ROOT / "hardware/print/microban-zero-trial.zip"


def stl_points(kit, name):
    raw = kit.read(f"stl/{name}.stl")
    tris = np.frombuffer(
        raw, dtype=[("normal", "<f4", 3), ("points", "<f4", (3, 3)), ("attr", "<u2")], offset=84
    )["points"]
    assert len(tris) == int.from_bytes(raw[80:84], "little")
    return tris


@pytest.fixture(scope="module")
def kit():
    with ZipFile(os.environ.get("MB_TRIAL_ARCHIVE", SHIPPED)) as archive:
        assert archive.testzip() is None
        yield archive


def test_scope_and_sources(kit):
    data = json.loads(kit.read("inspection.json"))
    assert data["stage"] == "TRIAL_ONLY"
    assert data["production_allowed"] is False and data["hardware"] == "NOT_RUN"
    assert data["upstream"] == json.loads((ROOT / "models/upstream.json").read_text())["commit"]
    joints = json.loads((ROOT / "configs/joints.json").read_text())
    assert set(data["axes"]) == {j["name"] for j in joints}
    assert max(pos["radial_error_mm"] for pos in data["axes"].values()) < 0.01
    poses = {r["pose"]: r["overlaps_mm3"] for r in data["samples"]}
    assert len(poses) == data["poses_checked"] == 119
    assert not any(poses[key] for key in ("neutral", "squat", "compound"))
    ankles = [v for k, v in poses.items() if k.startswith("ankles_")]
    assert len(ankles) == 80 and not any(ankles)
    conflicts = {key for key, hits in poses.items() if hits}
    assert len(conflicts) == data["poses_with_overlap"]
    # Revisit the documented counterexamples if the geometry or limits change.
    assert conflicts == {
        f"{side}_{joint}_{limit}"
        for side, inward in (("left", "lower"), ("right", "upper"))
        for joint, limit in (
            ("hip_yaw", "lower"),
            ("hip_yaw", "upper"),
            ("hip_roll", inward),
            ("hip_pitch", "upper"),
            ("knee", "upper"),
            ("ankle_pitch", "lower"),
            ("ankle_pitch", "upper"),
        )
    }
    assert "CC BY-NC-SA 4.0" in kit.read("README.md").decode()
    assert not any(name.endswith(".gcode") for name in kit.namelist())


def test_original_microban_geometry(kit):
    original = json.loads(kit.read("inspection.json"))["original_parts"]
    parts = json.loads(kit.read("parts.json"))
    assert set(original) == {k for k in parts if not k.startswith("gauge_")}
    assert len({r["step_solid_index"] for r in original.values()}) == 40
    for name, row in original.items():
        assert row["adapted_mm3"] == pytest.approx(parts[name]["solid_mm3"], rel=0.005)
        assert 0 < row["common_mm3"] <= min(row["original_mm3"], row["adapted_mm3"]) + 0.001
    # A matching bounding box alone would accept a redesigned face, chassis or palm.
    for name, minimum in {
        "head": 0.998,
        "chest": 0.97,
        "trunk_top": 0.96,
        "left_radius": 0.96,
        "right_radius": 0.96,
        "left_foot": 0.96,
        "right_foot": 0.96,
    }.items():
        row = original[name]
        assert row["common_mm3"] >= minimum * row["original_mm3"], name
    for name in ("pelvis", "left_arm_bearing_support", "right_arm_bearing_support"):
        row = original[name]
        assert row["original_mm3"] == row["common_mm3"] == row["adapted_mm3"]


def test_trial_solids(kit):
    parts = json.loads(kit.read("parts.json"))
    if "MB_TRIAL_ARCHIVE" in os.environ:
        # Tessellation can differ across operating systems. Compare CAD dimensions and volumes.
        with ZipFile(SHIPPED) as release:
            assert json.loads(kit.read("dimensions.json")) == json.loads(
                release.read("dimensions.json")
            )
            expected = json.loads(release.read("parts.json"))
        assert expected.keys() == parts.keys()
        for name, part in parts.items():
            ref = expected[name]
            assert part["plate"] == ref["plate"]
            assert part["solid_mm3"] == pytest.approx(ref["solid_mm3"], abs=0.01)
            np.testing.assert_allclose(part["print_xyz_mm"], ref["print_xyz_mm"], atol=0.01)
    assert len(parts) == 43
    assert {n for n in parts if n.startswith("gauge_")} == {
        "gauge_case",
        "gauge_disc",
        "gauge_header",
    }
    assert {p for p in kit.namelist() if p.endswith(".stl")} == {f"stl/{n}.stl" for n in parts}
    assert kit.read("assembly.step").startswith(b"ISO-10303-21")
    for name, data in parts.items():
        assert b"MANIFOLD_SOLID_BREP" in kit.read(f"step/{name}.step")
        tris = stl_points(kit, name)
        assert len(tris) == data["triangles"]
        assert np.isfinite(tris).all()
        np.testing.assert_allclose(tris.min((0, 1)), 0, atol=1e-5)
        np.testing.assert_allclose(tris.max((0, 1)), data["print_xyz_mm"], atol=0.001)
        a, b, c = tris.astype(float).transpose(1, 0, 2)
        vol = np.einsum("ij,ij->", a, np.cross(b, c)) / 6
        assert vol == pytest.approx(data["solid_mm3"], rel=0.005), name


def test_3mf_objects_match_stls_and_fit_plate(kit):
    parts = json.loads(kit.read("parts.json"))
    remaining = set(parts)
    if "MB_TRIAL_ARCHIVE" not in os.environ:
        assert (
            kit.read("3mf/00_gauges_01.3mf")
            == (ROOT / "hardware/print/00_gauges_01.3mf").read_bytes()
        )
    for page in sorted({p["plate"] for p in parts.values()}):
        with ZipFile(io.BytesIO(kit.read(f"3mf/{page}"))) as sheet:
            model = ET.fromstring(sheet.read("3D/3dmodel.model"))
        assert model.get("unit") == "millimeter"
        objects = {obj.get("id"): obj for obj in model.findall("{*}resources/{*}object")}
        zones = []
        for item in model.findall("{*}build/{*}item"):
            obj = objects.pop(item.get("objectid"))
            name = obj.get("name")
            remaining.remove(name)
            assert parts[name]["plate"] == page
            points = np.array(
                [[p.get(k) for k in ("x", "y", "z")] for p in obj.find("{*}mesh/{*}vertices")],
                dtype=float,
            )
            faces = np.array(
                [[t.get(k) for k in ("v1", "v2", "v3")] for t in obj.find("{*}mesh/{*}triangles")],
                dtype=int,
            )
            assert np.all(faces >= 0)
            np.testing.assert_allclose(points[faces], stl_points(kit, name), atol=1e-5)
            transform = np.fromstring(item.get("transform"), sep=" ").reshape(4, 3)
            np.testing.assert_array_equal(transform[:3], np.eye(3))
            assert transform[3, 2] == 0
            low = transform[3, :2]
            high = low + parts[name]["print_xyz_mm"][:2]
            assert np.all(low >= 11.999) and np.all(high <= 168.001)
            for first, last in zones:
                assert np.any((low - last >= 11.999) | (first - high >= 11.999))
            zones.append((low, high))
        assert not objects
    assert not remaining
