"""Isolated, pinned Rhoban comparison. No Zero controller or user-supplied ONNX."""

import argparse
import json
import math
import urllib.request
from collections import deque
from hashlib import sha256

import mujoco as mj
import numpy as np

from mb.console.files import local
from mb.joints import NAMES, ROOT, WALK
from training import upstream

from .storage import atomic, read_bytes, write

MICROBAN = "d0a128d180ecfce69eaaf31b295a0fce31280bfd"
MJLAB = upstream.ORIGINS["mjlab_microban"][1]
BAM = "34936e21002e1cd85c35f1c596cff9c3c01104ac"
WALK_HASH = "e016ba7693a4c768e91625167244a08cee1667f188472d51ebdb6024bccfea7b"
PARAM_HASH = "61c699362fb3fabdde93eeba5e1ad3bf4ef9ca2f71d03e316b1924ff005b20d3"
TREE_HASH = "a9508305fe1fa11073f4abf4a77c4f0e7f34c86716d13d6b66974076aedf3808"
SOURCES = {
    "walk.onnx": ("microban", MICROBAN, "src/agents/walk.onnx", WALK_HASH),
    "xl330-m6.json": ("bam", BAM, "bam/params/xl330/m6.json", PARAM_HASH),
}
METADATA = {
    "run_path",
    "joint_names",
    "joint_stiffness",
    "joint_damping",
    "default_joint_pos",
    "command_names",
    "observation_names",
    "action_scale",
}


def source(name):
    return local(ROOT, "local", "training", "lab-sources", name)


def available():
    try:
        scene = local(ROOT, upstream.BASE, "mjlab_microban", upstream.ROBOT, "scene.xml").is_file()
        policy = source("walk.onnx").is_file()
        params = source("xl330-m6.json").is_file()
    except ValueError:
        scene = policy = params = False
    return dict(
        baseline=scene,
        weights=policy,
        original=scene and policy and params,
        microban=MICROBAN,
        mjlab=MJLAB,
        bam=BAM,
        sha256=WALK_HASH,
    )


def acquire():
    upstream.fetch(("mjlab_microban",))
    info = baseline()
    record = {}
    for name, (repo, commit, path, checksum) in SOURCES.items():
        target = source(name)
        url = f"https://raw.githubusercontent.com/Rhoban/{repo}/{commit}/{path}"
        if not target.exists():
            cached = local(ROOT, "local/training/mjlab-venv/lib/python3.12/site-packages", path)
            if repo == "bam" and cached.is_file():
                blob = read_bytes(cached, 65536)
            else:
                with urllib.request.urlopen(url, timeout=45) as stream:
                    blob = stream.read(2_000_001)
            if sha256(blob).hexdigest() != checksum:
                raise ValueError(f"{name} 校验失败，未保存")
            atomic(target, blob)
        checked_file(name)
        record[name] = dict(
            commit=commit,
            url=url,
            sha256=checksum,
            license="Apache-2.0" if repo == "bam" else "GPL-3.0-or-later code, weights local only",
        )
    record["scene"] = dict(commit=MJLAB, tree_sha256=info["asset_hash"], license="Apache-2.0")
    write(source("sources.json"), record)
    print(json.dumps(record, indent=2))


def checked_file(name):
    blob = read_bytes(source(name), 2_000_000)
    if sha256(blob).hexdigest() != SOURCES[name][-1]:
        raise ValueError("原机资源摘要不符，请保留旧文件并用 make lab-original 单独准备")
    return blob


def baseline():
    local(ROOT, upstream.BASE, "mjlab_microban", upstream.ROBOT, "scene.xml")
    data = upstream.baseline()
    if data["source"] != MJLAB or data["asset_hash"] != TREE_HASH:
        raise ValueError("原机场景来源不符")
    return data


def official():
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.inter_op_num_threads = options.intra_op_num_threads = 1
    session = ort.InferenceSession(
        checked_file("walk.onnx"), options, providers=["CPUExecutionProvider"]
    )
    return session, describe_policy(session)


def describe_policy(session):
    """Check the pinned overlay's ordering as well as the FP32 tensor shape."""
    for nodes, name, size in (
        (session.get_inputs(), "obs", 63),
        (session.get_outputs(), "actions", 18),
    ):
        if len(nodes) != 1 or (nodes[0].name, nodes[0].type, nodes[0].shape) != (
            name,
            "tensor(float)",
            [1, size],
        ):
            raise ValueError("原机策略须为 FP32 63→18，不支持额外相位")
    meta = session.get_modelmeta().custom_metadata_map
    if (
        meta.keys() != METADATA
        or meta["joint_names"].split(",") != ["head", *WALK]
        or meta["command_names"] != "twist"
        or meta["action_scale"] != "1.0"
        or meta["observation_names"]
        != "base_ang_vel,projected_gravity,joint_pos,joint_vel,actions,command"
    ):
        raise ValueError("原机关节、动作缩放或元数据不符")
    ref = np.array([float(v) for v in meta["default_joint_pos"].split(",")])
    if ref.shape != (19,) or not np.isfinite(ref).all():
        raise ValueError("原机参考角无效")
    return dict(
        commit=MICROBAN,
        sha256=WALK_HASH,
        input="obs",
        output="actions",
        input_shape=[1, 63],
        output_shape=[1, 18],
        dtype="float32",
        action_order=list(WALK),
        reference_rad=ref[1:].tolist() + [float(ref[0])],
        scale=1.0,
        metadata={key: v for key, v in meta.items() if key != "run_path"},
    )


def run_case(model, session, ref, params, seed, vx, wz):
    """Approximate M6 on native MuJoCo. Sensor feedback is read after each 4 × 5 ms."""
    rng = np.random.default_rng(seed)
    supply = rng.uniform(7, 8)
    sag = rng.uniform(0, 0.2)
    lag = int(rng.integers(3, 7))
    d = mj.MjData(model)
    q = [model.joint(n).qposadr[0] for n in NAMES]
    v = [model.joint(n).dofadr[0] for n in NAMES]
    model.opt.timestep = 0.005
    model.actuator_gainprm[:] = 0
    model.actuator_biasprm[:] = 0
    model.dof_armature[v] = params["armature"]
    model.dof_damping[v] = params["friction_viscous"]
    model.dof_frictionloss[v] = params["friction_base"]
    model.dof_solref[v] = [-5e4, -2e2]
    model.dof_solimp[v] = [0.95, 0.99, 0.001, 0.5, 2]
    mj.mj_setConst(model, d)
    mj.mj_resetData(model, d)
    # Original MjLab home frame is used only at reset. No pose forcing during the rollout.
    d.joint("trunk_freejoint").qpos[:] = [0, 0, 0.168, 1, 0, 0, 0]
    d.qpos[q] = ref
    mj.mj_forward(model, d)
    queue = deque([ref] * lag)
    prev = np.zeros(18)
    tau = np.zeros(19)
    kt, r = params["kt"], params["R"]
    yaw = last = 0
    fell = False
    for _frame in range(1, 251):
        trunk = d.body("trunk")
        obs = np.r_[
            d.sensor("imu_ang_vel").data,
            -trunk.xmat.reshape(3, 3)[2],
            d.qpos[q[:-1]] - ref[:-1],
            d.qvel[v[:-1]],
            prev,
            vx,
            0,
            wz,
        ].astype(np.float32)
        prev = session.run(["actions"], {"obs": obs[None, :]})[0][0]
        if not np.isfinite(prev).all():
            raise ValueError("原机推理输出非有限")
        target = ref + np.r_[prev, 0]
        for _ in range(4):
            queue.append(target)
            speed = d.qvel[v]
            voltage = max(6, supply - sag * np.abs(tau).sum())
            duty = (queue.popleft() - d.qpos[q]) * 125 * 4096 / (math.tau * 256 * 885)
            center = kt * speed / voltage
            span = 1.75 * r / voltage
            duty = np.clip(np.clip(duty, center - span, center + span), -1, 1)
            load = d.qfrc_constraint - d.qfrc_bias
            mask = d.efc_type == mj.mjtConstraint.mjCNSTR_FRICTION_DOF
            np.subtract.at(load, d.efc_id[mask], d.efc_force[mask])
            external = load[v]
            slow = np.exp(-((np.abs(speed) / params["dtheta_stribeck"]) ** params["alpha"]))

            def gear(suffix, motor=tau, ext=external):
                return np.abs(
                    params["load_friction_motor" + suffix] * motor
                    - params["load_friction_external" + suffix] * ext
                )

            quadratic = np.where(
                np.abs(tau) > np.abs(external),
                params["load_friction_external_quad"] * external**2,
                params["load_friction_motor_quad"] * tau**2,
            )
            model.dof_frictionloss[v] = (
                params["friction_base"]
                + gear("")
                + slow * (params["friction_stribeck"] + gear("_stribeck") + quadratic)
            )
            tau = kt * (duty * voltage - kt * speed) / r
            d.qfrc_applied[v] = tau
            mj.mj_step(model, d)
        mj.mj_forward(model, d)
        if d.warning.number.any() or not np.isfinite(d.qpos).all():
            raise ValueError("原机对照出现数值异常")
        rotation = trunk.xmat.reshape(3, 3)
        heading = math.atan2(rotation[1, 0], rotation[0, 0])
        yaw += math.remainder(heading - last, math.tau)
        last = heading
        if rotation[2, 2] < 0.5 or trunk.xpos[2] < 0.10:
            fell = True
            break
    return dict(
        seed=seed,
        command=[vx, 0, wz],
        frames=_frame,
        fall=fell,
        dx_m=float(trunk.xpos[0]),
        dy_m=float(trunk.xpos[1]),
        yaw_deg=math.degrees(yaw),
        voltage_v=supply,
        sag_v_nm=sag,
        delay_steps=lag,
    )


def compare(job):
    task = job.spec["task"]
    if not available()[task]:
        raise ValueError("原机资源未准备，请执行 make lab-original")
    result = dict(model="Rhoban Microban · XL330", release_eligible=False)
    if task != "weights":
        result["baseline"] = baseline()
    if task != "baseline":
        session, info = official()
        result["weights"] = info
    if task == "original":
        params = json.loads(checked_file("xl330-m6.json"))
        model = mj.MjModel.from_xml_path(result["baseline"]["path"])
        result.update(
            approximate=True,
            method="native MuJoCo · XL330 M6 approximation",
            bam_commit=BAM,
            params_sha256=PARAM_HASH,
            kp=125,
            max_current_a=1.75,
            physics_ms=5,
            substeps=4,
            cases=[],
        )
        for vx, wz in ((0, 0), (0.15, 0), (0, 0.5), (0, -0.5)):
            for seed in (7, 8, 9):
                job.check()
                job.update(phase=f"原机独立策略对照 · {len(result['cases']) + 1}/12")
                result["cases"].append(
                    run_case(
                        model, session, np.asarray(info["reference_rad"]), params, seed, vx, wz
                    )
                )
    if "baseline" in result:
        result["baseline"].pop("path", None)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--fetch", action="store_true", required=True)
    cli.parse_args()
    acquire()
