import json
from pathlib import Path

import mujoco as mj
import numpy as np
import pytest

from hardware.cad.sweep import check_feedback
from mb.assets import verify_cad
from mb.control import Controller, demo_request
from mb.demo import compare, demo, read_ticks, replay
from mb.joints import JOINTS
from mb.sim import Plant, load_model, smoke, step_control
from mb.viewer import Inspector


def test_gravity_and_pulses(tmp_path):
    smoke(tmp_path)
    result = json.loads((tmp_path / "summary.json").read_text())
    assert result["fixed_nv"] == 19 and result["free_nv"] == 25
    assert result["free_steps"] == 500
    assert result["foot_contacts"] == ["left", "right"]
    assert result["mass_kg"] == pytest.approx(result["cad_assembly"]["mass_kg"])
    assert result["mass_kg"] == pytest.approx(0.892376, abs=1e-5)
    assert result["original_kg"] == pytest.approx(0.81890954)
    assert result["hardware"] == "NOT_RUN"
    assert len(result["joints"]) == 19
    assert all(row["target"] * row["q"] > 0 for row in result["joints"])


def test_free_closed_loop_injection():
    plant = Plant(load_model(True))
    c = Controller(simulation=True)
    imu = None
    for i in range(406):
        result, imu = step_control(plant, c, i, demo_request(i), imu if 400 <= i < 405 else None)
        if i == 175:
            assert plant.data.joint("left_knee").qpos[0] > 0.30
        if i == 399:
            assert plant.data.ncon > 0 and plant.data.qpos[2] > 0.15
        if i >= 400:
            assert result["target"] is None
        assert (result["state"] == "FAULT") == (i >= 401)
    assert result["imu_fresh"] and result["reason"] == "imu_timeout"
    assert plant.model.opt.disableflags & int(mj.mjtDisableBit.mjDSBL_ACTUATION)


def test_inspector_pause_step_and_replay(tmp_path: Path):
    demo(tmp_path)
    lab = Inspector(directory=tmp_path)
    lab.step()
    lab.paused = True
    lab.step()
    assert lab.frame == 1
    lab.once = True
    lab.step()
    assert lab.frame == 2 and lab.paused
    lab.select(1)
    assert lab.index == 7
    lab.reset("replay")
    for _ in range(6):
        lab.step()
    assert lab.frame == 6 and lab.out["state"] == "STAND"
    assert np.allclose(lab.plant.data.time, 0.12)
    lab.seek(9)
    assert lab.frame == 10 and lab.paused
    lab.select(1)
    assert lab.mode == "replay"
    lab.seek(4)
    assert lab.frame == 5
    lab.reset("manual")
    assert lab.frame == 0
    for _ in range(20):
        lab.step({"S"})
    assert lab.out["state"] == "SQUAT"


def test_free_log_replay(tmp_path):
    report = demo(tmp_path, physics=True)
    assert report["backend"] == "MuJoCo CPU" and report["physics_steps"] == 6000
    heights = report["torso_height_m"]
    assert heights["175"] < heights["99"] and heights["599"] < 0.1
    rows = read_ticks(tmp_path / "ticks.jsonl")
    assert rows[399]["contacts"] > 0 and rows[400]["actuation_enabled"]
    assert all(not r["actuation_enabled"] for r in rows[401:])
    assert replay(tmp_path / "ticks.jsonl")["max_target_error_rad"] == 0

    rows[401]["actuation_enabled"] = True
    with pytest.raises(ValueError, match="frame 401: actuation_enabled"):
        compare(rows, report)
    report["physics_steps"] = 5990
    with pytest.raises(ValueError, match="Simulation mismatch"):
        compare(rows, report)


def test_pre_fault_cad_check_uses_unclipped_feedback(tmp_path):
    demo(tmp_path, physics=True)
    path = tmp_path / "ticks.jsonl"
    geometry = verify_cad()["geometry_id"]
    limits = {j.name: [j.lower, j.upper] for j in JOINTS}
    poses = []
    evidence = check_feedback(poses.append, path, geometry, limits)
    assert evidence["frames"] == len(poses) == 401
    assert min(pose["left_shoulder_roll"] for pose in poses) >= 0
    assert max(pose["right_shoulder_roll"] for pose in poses) <= 0
    # The target holds neutral while the actual soft stop offsets both shoulders.
    assert poses[99]["left_shoulder_roll"] > 0.001
    assert poses[99]["right_shoulder_roll"] < -0.001
    assert poses[175]["left_knee"] > 0.3
    with pytest.raises(ValueError, match="feedback frame 0"):
        check_feedback(lambda _: [["fork", "housing", 0.01]], path, geometry, limits)
    with pytest.raises(ValueError, match="this CAD"):
        check_feedback(poses.append, path, "stale", limits)
