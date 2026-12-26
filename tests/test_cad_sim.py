"""Compare the compiled physics scene with CAD evidence, outside the control loop."""

import hashlib
import json
import os
from pathlib import Path

import mujoco as mj
import numpy as np
import pytest

from hardware.cad.sweep import endpoints, pairs
from mb import assets
from mb.joints import JOINTS, SCAN_DOMAIN, SWEEP, simulation_joints
from mb.sim import Plant, load_model
from mb.viewer import Inspector


@pytest.fixture
def compiled(monkeypatch):
    # CI checks both the shipped scene and a fresh Linux tessellation of the same assembly.
    if folder := os.getenv("MB_CAD_DIR"):
        source = Path(folder).resolve() / "parts.json"
        monkeypatch.setattr(assets, "CAD_MANIFEST", source)
        monkeypatch.setattr(assets, "CAD_HASH", hashlib.sha256(source.read_bytes()).hexdigest())
        monkeypatch.setattr("mb.assembly.CAD_MANIFEST", source)
    return Plant(load_model(False))


def test_cad_mesh_frames_inertias_and_sensors(compiled):
    model, data = compiled.model, compiled.data
    cad = assets.verify_cad()
    root = data.body("torso").xpos
    assert data.ncon == 0 and model.nbody == 21
    np.testing.assert_allclose(data.site("imu").xpos - root, cad["imu_m"])
    np.testing.assert_allclose(
        data.body("torso").subtree_com - root, cad["assembly"]["com_m"], atol=1e-11
    )
    ids = {"torso": model.body("torso").id}
    for joint in JOINTS:
        hinge = model.joint(joint.name)
        ids[joint.name] = hinge.bodyid[0]
        link = cad["links"][joint.name]
        np.testing.assert_allclose(data.xanchor[hinge.id] - root, link["origin_m"], atol=1e-12)
        np.testing.assert_array_equal(data.xaxis[hinge.id], link["axis"])
    for key, idx in ids.items():
        link = cad["links"][key]
        assert model.body_mass[idx] == pytest.approx(link["mass_kg"])
        np.testing.assert_allclose(data.xipos[idx] - root, link["com_m"], atol=1e-11)
        basis = data.ximat[idx].reshape(3, 3)
        tensor = basis @ np.diag(model.body_inertia[idx]) @ basis.T
        i, j, k, xy, xz, yz = link["inertia_kg_m2"]
        np.testing.assert_allclose(tensor, [[i, xy, xz], [xy, j, yz], [xz, yz, k]], atol=1e-10)
    for name, part in cad["parts"].items():
        g = model.geom(name)
        assert g.bodyid[0] == ids[part["link"]]
        # The mesh compiler may shift and rotate individual mesh frames.
        mid = g.dataid[0]
        offset = model.mesh_vertadr[mid]
        points = model.mesh_vert[offset : offset + model.mesh_vertnum[mid]]
        xyz = points @ data.geom_xmat[g.id].reshape(3, 3).T + (data.geom_xpos[g.id] - root)
        np.testing.assert_allclose([xyz.min(0), xyz.max(0)], part["bounds_m"], atol=1e-7)


def test_cad_and_contact_model_agree_on_paired_endpoint_regression(compiled):
    model, data = compiled.model, compiled.data
    sweep = json.loads(SWEEP.read_text())

    def contacts(angles):
        # Static kinematics only. Never use qpos assignments as motion evidence.
        mj.mj_resetData(model, data)
        for name, angle in angles.items():
            data.joint(name).qpos[0] = angle
        mj.mj_forward(model, data)
        return data.ncon

    for both, key in ((False, "pairs"), (True, "mirrored_pairs")):
        # Keep the original blocked pairs as positive controls for self-contact.
        for row in sweep["before"][key]["conflicts"]:
            assert contacts(row["angles_rad"]) > 0
        for group in (endpoints, pairs):
            for pose in group(sweep["limits"], both):
                assert contacts(pose) == 0, pose


def test_viewer_inspection_respects_asymmetric_ranges():
    lab = Inspector()
    for name in ("left_hip_roll", "right_hip_yaw", "right_shoulder_roll"):
        lab.reset("inspect")
        lab.index = next(i for i, j in enumerate(JOINTS) if j.name == name)
        joint = JOINTS[lab.index]
        for _ in range(125):
            lab.step()
            assert lab.out["state"] != "FAULT"
            assert joint.lower <= lab.out["target"][lab.index] <= joint.upper


def test_refuse_invalid_sweep_and_mixed_assets(tmp_path, monkeypatch):
    sweep = json.loads(SWEEP.read_text())
    sweep["limits"]["left_knee"][1] = 2
    with pytest.raises(ValueError, match="left_knee"):
        simulation_joints(SCAN_DOMAIN, sweep)
    source = tmp_path / "parts.json"
    cad = assets.verify_cad()
    monkeypatch.setattr(assets, "CAD_MANIFEST", source)
    for row, error in ((cad, "mesh"), (cad | {"geometry_id": "stale"}, "sweep")):
        source.write_text(json.dumps(row))
        monkeypatch.setattr(assets, "CAD_HASH", hashlib.sha256(source.read_bytes()).hexdigest())
        with pytest.raises(ValueError, match=error):
            load_model()
