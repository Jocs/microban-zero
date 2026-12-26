"""No trainer, hardware or downloaded optional reference profiles are required."""

import json

import numpy as np
import pytest

from mb import assets
from mb.joints import JOINTS, WALK
from mb.policy import OnnxPolicy, physics_identity, targets
from mb.sim import load_model
from training.accept import SHORT, TRIALS, evaluate
from training.export import export
from training.identify import compare, synthetic
from training.ppo import curriculum
from training.task import TASK, TASKS, Domain, Velocity, identity, validate
from training.upstream import parameters


def test_onnx_round_trip(tmp_path):
    result = export(tmp_path)
    assert result["kind"] == "MOCK" and result["count"] == 255 and result["max_error"] < 1e-4
    assert result["torch_max_error"] is None
    vectors = np.load(tmp_path / "vectors.npz")
    np.testing.assert_allclose(vectors["expected"], vectors["onnx"], atol=1e-5)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    for field, value in physics_identity().items():
        assert manifest[field] == result["identity"][field] == value
    assert manifest["cad_sha256"] == assets.CAD_HASH
    assert OnnxPolicy(tmp_path)(np.zeros(63)).shape == (18,)


@pytest.mark.parametrize("field", ("cad_sha256", "joint_sha256"))
def test_reject_stale_cad_checkpoint(tmp_path, field):
    checkpoint = tmp_path / "proxy.npz"
    np.savez(checkpoint, identity=json.dumps(identity() | {field: "stale"}))
    with pytest.raises(ValueError, match="Checkpoint"):
        export(tmp_path / "out", checkpoint)


@pytest.mark.parametrize("field", ("joint", "actuator"))
def test_reject_wrong_compiled_range(field):
    model = load_model()
    if field == "joint":
        model.joint("right_knee").range[1] += 0.01
    else:
        model.actuator("right_knee").ctrlrange[1] += 0.01
    with pytest.raises(ValueError, match="limits for right_knee"):
        validate(model)


def test_foreign_checkpoint_rejected(tmp_path):
    description = identity()
    description["action_order"].reverse()
    np.savez(tmp_path / "other.npz", identity=json.dumps(description))
    with pytest.raises(ValueError, match="Checkpoint"):
        export(tmp_path, tmp_path / "other.npz")
    with pytest.raises(ValueError, match="free base"):
        validate(load_model(free=False))


def test_domain_reset_and_delay():
    env = TASKS[TASK](load_model())
    domain = Domain(delay=2, backlash=0.01, mass_scale=1.03)
    env.reset(3, domain)
    mass = env.model.body_mass.sum()
    assert mass == pytest.approx(env.nominal[0].sum() * domain.mass_scale)
    np.testing.assert_allclose(env.model.body_inertia, env.nominal[1] * domain.mass_scale)
    cmd = np.array([0.05, 0, 0])
    for _ in range(2):
        r, _ = env.step(np.ones(18), cmd)
        assert np.isfinite(r) and not env.applied.any()
    env.step(np.ones(18), cmd)
    assert env.applied.max() == pytest.approx(0.045)
    env.reset(3, domain)
    assert env.model.body_mass.sum() == pytest.approx(mass)
    assert not env.previous.any()
    assert not env.applied.any()
    assert len(env.queue) == 2 and not np.any(env.queue)
    data = env.observe(cmd)
    np.testing.assert_allclose(data[3:6], [0, 0, -1])
    np.testing.assert_allclose(data[-3:], cmd)
    env.data.sensor("imu_ang_vel").data[:] = [0.1, -0.2, 0.3]
    np.testing.assert_allclose(env.observe(cmd)[:3], [0.1, -0.2, 0.3])


def test_matrix_and_no_shortcut(tmp_path):
    assert len(set(TRIALS)) == 30
    assert len({case[0] for case in TRIALS}) == 3
    assert len({case[1] for case in TRIALS}) == 2
    assert len({case[2] for case in TRIALS}) == 5
    export(tmp_path)
    env = TASKS[TASK](load_model())
    case = evaluate(env, OnnxPolicy(tmp_path), Domain(), 0, SHORT)
    assert not case["passed"] and not case["fault"]
    assert case["frames"] == 96
    assert {"stand", "start", "walk", "stop", "left", "right"} <= case["segments"].keys()


def test_replay_reports_out_of_range_joint():
    from mb.control import MockPolicy

    # A deliberately invalid encoder offset must trip the controller even before arming.
    case = evaluate(Velocity(load_model()), MockPolicy(), Domain(bias=2.0), 3, SHORT)
    assert case["fault"] == "feedback_limit" and not case["passed"] and case["frames"] == 0
    assert not case["checks"]["no_limit"]
    assert case["limit_feedback"]
    for row in case["limit_feedback"]:
        lo, hi = row["bounds_rad"]
        assert not lo - row["tolerance_rad"] <= row["measured_rad"] <= hi + row["tolerance_rad"]


def test_invalid_trace_and_modified_parameters(tmp_path, monkeypatch):
    trace = synthetic()
    trace["samples"][3][0] = 0
    with pytest.raises(ValueError, match="timestamps"):
        compare(trace)
    monkeypatch.setattr("training.upstream.BASE", tmp_path)
    profile = tmp_path / "mozi_rl/bam/hd1910M.json"
    profile.parent.mkdir(parents=True)
    profile.write_text("{}")
    with pytest.raises(ValueError, match="Unexpected"):
        parameters("mozi_rl")


def test_course():
    rng = np.random.default_rng(22)
    assert not curriculum(rng, 0.1).any()
    commands = np.stack([curriculum(rng, 0.9) for _ in range(200)])
    assert np.any(commands[:, 2] < 0) and np.any(commands[:, 2] > 0)
    assert np.any(np.all(commands == 0, axis=1))
    forward = commands[commands[:, 0] > 0, 0]
    assert len(forward) > 0 and np.all((forward >= 0.03) & (forward <= 0.1))


def test_mjlab_adapter_spec():
    from training.mjlab_task import check_spec

    result = check_spec()
    assert list(result["order"]) == result["identity"]["action_order"]
    assert result["mass_kg"] == pytest.approx(load_model().body_mass.sum())


def test_mjlab_clipping_matches_controller():
    from training.mjlab_task import action_bounds

    clip = action_bounds()
    assert tuple(clip) == WALK
    for sign, index in ((-1, 0), (1, 1)):
        target = np.zeros(19)
        for _ in range(6):
            target = targets(Velocity, np.full(18, 2 * sign), target)
        np.testing.assert_allclose(target[:18], [clip[j.name][index] for j in JOINTS[:-1]])


def test_pendulum_damping_and_saturation():
    from training.identify import simulate

    # Deliberately synthetic dimensionless test values, never used for calibration.
    profile = {
        "kt": 1.0,
        "R": 1.0,
        "armature": 0.01,
        "command_delay": 0.01,
        "max_velocity": 0.5,
        "friction_base": 0.01,
        "friction_stribeck": 0.0,
        "friction_viscous": 0.1,
        "dtheta_stribeck": 0.5,
        "alpha": 2.0,
    }
    for side in ("motor", "external"):
        for suffix in ("", "_stribeck", "_quad"):
            profile[f"load_friction_{side}{suffix}"] = 0.01
    data = synthetic()
    t = np.arange(0, 0.2, 0.005)
    command = np.ones_like(t)
    measured, sat = simulate("ftservo-bam", profile, data, t, command, (0.0, 0.0))
    assert (measured[:3] == 0).all()
    assert sat > 0 and measured[-1, 0] > 0
    rate_limited, _ = simulate("mozi_rl", profile, data, t, command, (0.0, 0.0))
    assert rate_limited[-1, 0] < measured[-1, 0]


def test_replay_rejects_foreign_asset(tmp_path):
    from training.accept import matrix

    proof = export(tmp_path)
    proof["identity"]["xml_sha256"] = "unrelated"
    (tmp_path / "verification.json").write_text(json.dumps(proof))
    with pytest.raises(ValueError, match="current HD1910"):
        matrix(tmp_path, tmp_path / "results.jsonl", short=True)


def test_invalid_fp32_checkpoint(tmp_path):
    from training.export import SHAPES

    weights = {k: np.zeros(v, dtype=np.float32) for k, v in SHAPES.items()}
    np.savez(
        tmp_path / "bad.npz",
        identity=json.dumps(identity()),
        observations=np.zeros((1, 63)),
        actions=np.zeros((1, 18)),
        **weights,
    )
    with pytest.raises(ValueError, match="FP32"):
        export(tmp_path, tmp_path / "bad.npz")
    assert not (tmp_path / "policy.onnx").exists()


def test_failed_parity_leaves_no_policy(tmp_path):
    from training.export import SHAPES

    weights = {key: np.zeros(shape, dtype=np.float32) for key, shape in SHAPES.items()}
    # A valid, loadable zero network paired with a deliberately wrong trainer output.
    checkpoint = tmp_path / "mismatch.npz"
    np.savez(
        checkpoint,
        identity=json.dumps(identity()),
        observations=np.zeros((1, 63), dtype=np.float32),
        actions=np.ones((1, 18), dtype=np.float32),
        **weights,
    )
    destination = tmp_path / "policy"
    with pytest.raises(ValueError, match="FP32 mismatch"):
        export(destination, checkpoint)
    assert list(tmp_path.iterdir()) == [checkpoint]
    previous = export(destination)
    with pytest.raises(ValueError, match="FP32 mismatch"):
        export(destination, checkpoint)
    assert json.loads((destination / "verification.json").read_text()) == previous
    assert OnnxPolicy(destination).kind == "MOCK"


def test_short_explicit_zero_policy_calls():
    from mb.control import MockPolicy

    class Counter(MockPolicy):
        calls = 0

        def __call__(self, obs):
            assert np.all(obs[-3:] == 0)
            self.calls += 1
            return super().__call__(obs)

    policy = Counter()
    env = TASKS[TASK](load_model())
    plan = (("stand", 8, 0, 0), ("zero_speed", 5, 0, 0))
    case = evaluate(env, policy, Domain(), 7, plan)
    assert case["frames"] == 13
    assert policy.calls == 5 and not case["passed"]
