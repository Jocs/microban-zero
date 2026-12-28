"""Simulation-only Lab regressions. No optional trainer packages or target hardware."""

import json
from dataclasses import asdict

import numpy as np
import pytest

from mb.joints import NAMES
from mb.policy import physics_identity
from mb.sim import load_model
from training.lab.clips import TEMPLATE, checked, template
from training.lab.evaluation import compare
from training.lab.physics import CONDITIONS, HOLD, advance, rollout, track_observation, track_target
from training.task import Domain, Velocity


def test_physical_sample_matches_frozen_diagnostics():
    expected = json.loads(TEMPLATE.with_suffix(".expected.json").read_text())
    motion = template()
    assert motion["file_sha256"] == expected["file_sha256"]
    assert motion["clip"]["physics"] == physics_identity() == expected["model"]
    ref = checked(motion["clip"], tracking=True)
    right = NAMES.index("right_knee")
    left = NAMES.index("left_knee")
    assert ref[45, right] == ref[45, left] == 0.19
    assert ref[75, right] == ref[75, left] == 0.38
    for domain, case in zip(CONDITIONS, expected["cases"], strict=True):
        assert asdict(domain) == case["domain"]
        meta, rows = rollout(
            "test", "trial", "reference", domain, 7, ref=ref, keys=[0, 25, 65, 85, 125, 150]
        )
        m = meta["metrics"]
        assert m["active_ids"] == expected["active_joint_ids"]
        assert m["complete"] and len(rows) == case["states_including_initial"] == 151
        assert [row["sim_ms"] for row in rows] == list(range(0, 3001, 20))
        assert rows[0]["target_rad"] is rows[0]["applied_rad"] is None
        assert rows[-1]["target_rad"] == [0] * 19
        assert rows[-1]["events"][-1]["code"] == "end"
        assert m["fall"] == m["collision"] == m["limit"] == m["saturation_ratio"] == 0
        assert m["both_feet"] == case["frames_both_feet_ground"]
        assert m["drop_25_to_75_mm"] == pytest.approx(case["drop_25_to_75_mm"], abs=1)
        assert m["peak_drift_mm"] == pytest.approx(case["peak_xy_from_reset_mm"], abs=1)
        assert m["slip_mm"] == pytest.approx(case["summed_foot_slip_mm"], abs=0.1)
        assert m["active_mae_rad"] == pytest.approx(case["active_joint_mae_rad"], abs=0.005)
        assert rows[75]["q_rad"][right] == pytest.approx(case["right_knee_frame75_rad"], abs=0.005)
        assert rows[75]["q_rad"] != rows[75]["target_rad"]
        for k in (25, 75):
            assert rows[k]["root_xyz_m"][2] == pytest.approx(case[f"z_frame{k}_m"], abs=0.001)
        for k, f in enumerate(rows[1:], 1):
            np.testing.assert_allclose(f["target_rad"], ref[k], atol=1e-7)
            assert len(f["q_rad"]) == len(f["applied_rad"]) == 19
            assert f["raw_action"] is None
        if domain.delay:
            assert rows[75]["applied_rad"] != rows[75]["target_rad"]


def test_track_only_observes_prior_physics_and_head_is_independent():
    ref = checked(template()["clip"], tracking=True)
    ref[:, -1] = np.linspace(0, 0.2, len(ref))
    env = Velocity(load_model(free=True))
    x = track_observation(env, ref, 44)
    assert x.shape == (100,) and x.dtype == np.float32
    assert not np.any(x[60:63])
    np.testing.assert_allclose(x[63:81], ref[44, :18])
    np.testing.assert_allclose(x[81:99], ref[49, :18])
    assert x[-1] == pytest.approx(44 / 150)
    assert track_observation(env, ref, 175)[-1] == 1
    a = np.linspace(-2, 2, 18).astype(np.float32)
    goal = track_target(ref[44], a)
    assert goal[-1] == ref[44, -1]
    assert np.max(np.abs(goal[:-1] - ref[44, :-1])) <= 0.0800001
    advance(env, a, np.zeros(3), ref=ref[44], active=np.ones(18, dtype=bool))
    np.testing.assert_array_equal(track_observation(env, ref, 45)[42:60], a)
    with pytest.raises(ValueError):
        track_target(ref[45], np.zeros(19))
    with pytest.raises(ValueError):
        track_target(ref[45], np.full(18, np.nan))
    env.reset()
    assert not env.previous.any() and not env.queue and not env.last.any()


def test_zero_correction_is_reference_with_hold():
    ref = checked(template()["clip"], tracking=True)
    a, rows = rollout("run", "track", "reference", CONDITIONS[-1], 101, ref=ref)
    b, corrected = rollout(
        "run", "track", "policy", CONDITIONS[-1], 101, ref=ref, actor=lambda _: np.zeros(18)
    )
    assert len(rows) == len(ref) + HOLD
    assert a["metrics"] == b["metrics"]
    for u, v in zip(rows, corrected, strict=True):
        for key in (
            "target_rad",
            "applied_rad",
            "q_rad",
            "root_quat_wxyz",
            "root_xyz_m",
            "reward_terms",
            "events",
        ):
            assert u[key] == v[key]


def test_native_velocity_reward_is_unchanged():
    env = Velocity(load_model(free=True))
    rng = np.random.default_rng(17)
    for cmd in (np.zeros(3), np.array([0.08, 0, 0.35])):
        for _ in range(30):
            old = env.previous
            a = rng.normal(size=18) * 0.4
            reward, stats = env.step(a, cmd)
            velocity = env.rotation.T @ env.data.qvel[:3]
            track = np.sum((velocity[:2] - cmd[:2]) ** 2)
            angular = (env.data.qvel[5] - cmd[2]) ** 2
            original = (
                2 * np.exp(-track / 0.0025)
                + 2 * np.exp(-angular / 0.1)
                + env.rotation[2, 2]
                - 0.04 * np.sum((a - old) ** 2)
                - 2 * stats["slip_m"] / 0.02
                - 4 * stats["collision"]
                - 2 * stats["limit"]
                - 0.05 * stats["saturation"]
                - 10 * stats["fall"]
            )
            if not np.any(cmd):
                original += env.ground.all() - 2 * np.linalg.norm(velocity)
            assert reward == pytest.approx(original, abs=1e-10)
            assert reward == sum(env.reward_terms.values())


def test_rank_does_not_reward_early_failure_or_different_conditions():
    def result(error, drift, complete=True, seed=101):
        return [
            dict(
                conditions=dict(seed=seed, domain=asdict(Domain())),
                metrics=dict(complete=complete, active_mae_rad=error, peak_drift_mm=drift),
            )
        ]

    original = result(0.1, 2)
    assert not compare(original, result(0, 0, False), "track")["better"]
    assert not compare(original, result(0.096, 1), "track")["better"]
    assert not compare(original, result(0.05, 7.1), "track")["better"]
    assert compare(original, result(0.094, 7), "track")["better"]
    assert not compare(result(0.1, 3, False), result(0.02, 1, False), "track")["better"]
    with pytest.raises(ValueError, match="条件集"):
        compare(original, result(0.05, 2, seed=102), "track")


def test_contact_force_is_a_diagnostic_only_on_landing():
    env = Velocity(load_model(free=True))
    seen = []
    for _ in range(70):
        previous = env.ground.copy()
        _, stats = env.step(np.zeros(18), np.zeros(3))
        if (env.ground & ~previous).any():
            assert env.touchdown_n is not None
            seen.append(env.touchdown_n)
        else:
            assert env.touchdown_n is None
        assert "touchdown_n" not in stats and "touchdown_n" not in env.reward_terms
    assert seen and max(seen) > 0 and np.isfinite(seen).all()


def test_gait_requests_keep_raw_precision_until_the_controller_guard():
    from mb.policy import targets

    env = Velocity(load_model(free=True))
    env.reference = np.linspace(-0.01, 0.01, 18)
    env.scale, env.clip = 0.125, 0.75
    action = np.linspace(-1, 1, 18)
    _, _, desired, last = advance(env, action, np.zeros(3))
    expected = env.reference + 0.125 * np.clip(action, -0.75, 0.75)
    np.testing.assert_array_equal(desired, np.r_[expected, 0.0])
    guarded = targets(env, action, last, head=0.02)
    np.testing.assert_allclose(guarded[:-1], env.last[:-1], atol=1e-7)
    assert guarded[-1] == pytest.approx(0.02)
    assert env.last[-1] == 0
