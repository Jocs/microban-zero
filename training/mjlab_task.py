"""Optional upstream MjLab registry adapter. Import GPU dependencies only on demand."""

import hashlib
import json
import os
import sys
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

import mujoco as mj
import numpy as np

from mb.joints import JOINTS, NAMES, WALK
from mb.policy import targets
from mb.sim import MODEL_NAME, SOLES, scene, validate_limits

from .ppo import save_actor
from .task import Velocity, identity
from .upstream import BASE, ORIGINS, baseline, verify_tree

ID = "Mjlab-Velocity-Microban-HD1910"
UPSTREAM = "Mjlab-Velocity-Microban"
FOOT_SITES = tuple(name.replace("_sole", "_foot") for name in SOLES)


def robot_spec():
    """Keep upstream observation/sensor names. MjLab adds the ground itself."""
    xml = ET.fromstring(scene())
    if xml.get("model") != MODEL_NAME:
        raise ValueError(f"Expected {MODEL_NAME}")
    # MjSpec.attach discards global options, so set them on SimulationCfg below.
    xml.remove(xml.find("option"))
    world = xml.find("worldbody")
    world.remove(world.find("geom[@name='floor']"))
    world.remove(world.find("light"))
    world.find("body").set("name", "trunk")
    xml.find(".//subtreeangmom").set("body", "trunk")
    for site, alias in zip(SOLES, FOOT_SITES, strict=True):
        world.find(f".//site[@name='{site}']").set("name", alias)
    return mj.MjSpec.from_string(ET.tostring(xml, encoding="unicode"))


def check_spec():
    model = robot_spec().compile()
    natural = tuple(
        model.joint(i).name for i in range(1, model.njnt) if model.joint(i).name != "head"
    )
    if natural != WALK or model.nu != 19 or model.nv != 25:
        raise ValueError("MjLab uses natural joint order, refusing unexpected joint tree")
    validate_limits(model)
    return dict(identity=identity(), mass_kg=float(model.body_mass.sum()), order=natural)


def action_bounds():
    # MjLab clips after scaling. The reference pose is zero for all joints.
    span = Velocity.scale * Velocity.clip
    return {j.name: (max(-span, j.lower), min(span, j.upper)) for j in JOINTS[:-1]}


def environment(play):
    from mjlab.actuator import XmlActuatorCfg
    from mjlab.entity import EntityArticulationInfoCfg, EntityCfg
    from mjlab.tasks.registry import load_env_cfg

    from .mjlab_actions import GuardedPositionCfg

    cfg = load_env_cfg(UPSTREAM, play=play)
    actuator = XmlActuatorCfg(
        target_names_expr=NAMES, delay_min_lag=0, delay_max_lag=0 if play else 10
    )
    cfg.scene.entities["robot"] = EntityCfg(
        spec_fn=robot_spec,
        init_state=EntityCfg.InitialStateCfg(pos=tuple(map(float, robot_spec().body("trunk").pos))),
        articulation=EntityArticulationInfoCfg(
            actuators=(actuator,), soft_joint_pos_limit_factor=0.9
        ),
    )
    cfg.sim.mujoco.timestep = 0.002
    cfg.sim.mujoco.cone = "elliptic"
    cfg.sim.mujoco.integrator = "implicitfast"
    cfg.sim.nconmax = 256
    cfg.sim.njmax = 1024
    cfg.decimation = 10
    cfg.actions["joint_pos"] = GuardedPositionCfg(
        entity_name="robot", actuator_names=WALK, scale=Velocity.scale, clip=action_bounds()
    )
    terms = cfg.observations["actor"].terms
    expected = ("base_ang_vel", "projected_gravity", "joint_pos", "joint_vel", "actions", "command")
    if tuple(terms) != expected:
        raise ValueError("Upstream actor observation order changed")
    for key in ("joint_pos", "joint_vel"):
        asset = terms[key].params["asset_cfg"]
        asset.joint_names = WALK
        asset.preserve_order = True
    twist = cfg.commands["twist"]
    twist.rel_standing_envs = 0.25
    twist.rel_rotation_envs = 0.25
    twist.ranges.lin_vel_x = (0.03, 0.10)
    twist.ranges.lin_vel_y = (0.0, 0.0)
    twist.ranges.ang_vel_z = (0.0, 0.0)
    twist.rotation_env_ang_vel_range = (-0.5, 0.5)
    twist.rotation_min_ang_vel = 0.15
    cfg.curriculum = {}
    cfg.rewards["upright"].params["pitch"] = 0.0
    cfg.rewards["feet_distance"].params["min_dist"] = 0.06
    for name in ("foot_clearance", "foot_slip", "feet_distance"):
        cfg.rewards[name].params["asset_cfg"].site_names = FOOT_SITES
    cfg.events.pop("push_robot", None)
    return cfg


def register():
    # Verify executable source before importing the optional third-party package.
    key = "mjlab_microban"
    source = BASE / key
    sha = ORIGINS[key][1]
    tree = verify_tree(source, sha, "src/mjlab_microban", python_only=True)
    sys.path.insert(0, str((source / "src").resolve()))
    import mjlab_microban.tasks  # noqa: F401
    from mjlab.tasks.registry import load_rl_cfg, load_runner_cls, register_mjlab_task

    report = check_spec()
    report.update(task_id=ID, upstream=sha, sources_sha256=hashlib.sha256(tree).hexdigest())
    runner = load_rl_cfg(UPSTREAM)
    runner.experiment_name = "microban_zero_hd1910_cad"
    runner.logger = "tensorboard"
    runner.upload_model = False
    runner.actor.hidden_dims = (64,)
    runner.actor.activation = "tanh"
    runner.actor.obs_normalization = False
    runner.actor.distribution_cfg["init_std"] = 0.14

    class ExportRunner(load_runner_cls(UPSTREAM)):
        def load(self, path, *args, **kwargs):
            import torch

            saved = torch.load(path, map_location="cpu", weights_only=True)
            if (saved.get("infos") or {}).get("microban") != identity():
                raise ValueError("Refusing to resume MjLab on a different model or joint map")
            return super().load(path, *args, **kwargs)

        def save(self, path, infos=None):
            import torch

            super().save(path, {**(infos or {}), "microban": identity()})
            with torch.no_grad():
                model = self.alg.get_policy().as_onnx(verbose=False).cpu().eval()
                if not isinstance(model.obs_normalizer, torch.nn.Identity) or not isinstance(
                    model.mlp[1], torch.nn.Tanh
                ):
                    raise ValueError("Actor must have identity normalization and tanh hidden units")
                # The pinned RSL-RL clear() resets the cursor but retains this rollout.
                rollout = self.alg.storage.observations["actor"].flatten(0, 1)[:256].cpu()
                samples = torch.cat((torch.zeros((1, 63)), torch.eye(63), -torch.eye(63), rollout))
                save_actor(Path(path).with_suffix(".npz"), model.mlp, samples, model(samples))

    register_mjlab_task(
        task_id=ID,
        env_cfg=environment(False),
        play_env_cfg=environment(True),
        rl_cfg=runner,
        runner_cls=ExportRunner,
    )
    print(json.dumps(report), flush=True)
    return report


def cpu_smoke(task):
    """Run the same registered environment through Warp on CPU, no updates."""
    import torch
    from mjlab.envs import ManagerBasedRlEnv
    from mjlab.tasks.registry import load_env_cfg

    torch.set_num_threads(1)
    cfg = load_env_cfg(task, play=True)
    # Upstream defaults can overflow Warp's contact buffers on this model.
    cfg.sim.nconmax = 256
    cfg.sim.njmax = 1024
    cfg.scene.num_envs = 1
    cfg.seed = 7
    env = ManagerBasedRlEnv(cfg=cfg, device="cpu")
    try:
        # Check every physics substep. Warp can log overflow while returning finite rewards.
        data = env.sim.wp_data
        limits = dict(nefc=data.njmax, ncollision=data.naconmax, nacon=data.naconmax)
        peaks = dict.fromkeys(limits, 0)
        step = env.sim.step

        def checked_step():
            step()
            for key, limit in limits.items():
                peaks[key] = max(peaks[key], int(getattr(data, key).numpy().max()))
                if peaks[key] > limit:
                    raise RuntimeError(f"Warp overflow {key}: {peaks[key]} > {limit}")

        env.sim.step = checked_step
        obs, _ = env.reset(seed=7)
        joint_action = env.action_manager.get_term("joint_pos")
        if (
            obs["actor"].shape != (1, 63)
            or env.action_manager.total_action_dim != 18
            or tuple(joint_action.target_names) != WALK
        ):
            raise RuntimeError("Actor layout mismatch")
        if task == ID:
            # Exercise rate caps, one-sided limits and reset without stepping the simulation.
            for sign in (-1, 1):
                last = np.zeros(19)
                raw = torch.full((1, 18), 2.0 * sign)
                for _ in range(6):
                    joint_action.process_actions(raw)
                    last = targets(Velocity, raw[0].numpy(), last)
                    np.testing.assert_allclose(
                        joint_action._processed_actions[0].numpy(), last[:18], atol=1e-6
                    )
                joint_action.reset()
        rewards = []
        for i in range(3):
            action = torch.zeros(1, 18)
            action[0, 6] = 0.04 * i
            obs, reward, terminated, timeout, _ = env.step(action)
            if (
                not torch.isfinite(obs["actor"]).all()
                or not torch.equal(obs["actor"][:, 42:60], action)
                or not torch.isfinite(reward).all()
                or terminated.any()
                or timeout.any()
            ):
                raise RuntimeError("Unexpected MjLab episode termination or numerical failure")
            rewards.append(float(reward[0]))
        return {
            "actor_shape": list(obs["actor"].shape),
            "actions": env.action_manager.total_action_dim,
            "action_names": joint_action.target_names,
            "warp_peaks": peaks,
            "warp_limits": limits,
            "physics_s": env.physics_dt,
            "control_s": env.step_dt,
            "rewards": rewards,
        }
    finally:
        env.close()


def run_smoke(report):
    run_id = "mjlab-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    path = Path("runs/training") / run_id / "summary.json"
    path.parent.mkdir(parents=True)
    report.update(
        run_id=run_id,
        evidence=str(path),
        backend="Warp CPU",
        seed=7,
        version={
            k: version(k)
            for k in (
                "mujoco",
                "mjlab",
                "torch",
                "warp-lang",
                "mujoco-warp",
                "better-actuator-models",
                "rsl-rl-lib",
            )
        },
        scenario="one reset and three commands without PPO",
        expected="finite 63 -> 18 and rewards",
        status="FAIL",
    )
    try:
        report["actual"] = cpu_smoke(report["task_id"])
        report["status"] = "PASS"
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        path.write_text(json.dumps(report, allow_nan=False, indent=2) + "\n")
        print(report["status"], path, flush=True)


def main():
    os.environ["WANDB_MODE"] = "disabled"
    os.environ.setdefault("MPLBACKEND", "Agg")
    os.environ.setdefault("MPL_IGNORE_SYSTEM_FONTS", "1")
    os.environ.setdefault("MPLCONFIGDIR", str(Path("local/training/matplotlib").resolve()))
    report = register()
    if sys.argv[1:] in (["--cpu-smoke"], ["--cpu-compare"]):
        if sys.argv[1] == "--cpu-compare":
            run_smoke(dict(task_id=UPSTREAM, raw_baseline=baseline(), actuator="XL330 BAM M6"))
        run_smoke(report)
    elif len(sys.argv) > 1:
        from mjlab.scripts.train import main as launch

        output = Path("runs/training/mjlab")
        output.mkdir(parents=True, exist_ok=True)
        os.chdir(output)
        sys.argv.insert(1, ID)
        launch()


if __name__ == "__main__":
    main()
