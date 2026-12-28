"""Immutable local numeric checkpoints. Neither serving nor evaluation needs torch."""

import io
from hashlib import sha256
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, BadZipFile, ZipFile

import numpy as np

from mb.console.files import local
from mb.joints import NAMES
from mb.policy import CONTRACT, digest, physics_identity
from training.ppo import save_actor
from training.task import identity

from . import state
from .physics import LOOKAHEAD, RESIDUAL, TRACK_REWARD
from .spec import ACTUATOR, TRAIN
from .storage import decode, integer, read, read_bytes, write

MAX_ACTOR = 512_000
MAX_TRAINING = 2_000_000


def contract(spec):
    if spec["recipe"] != "track":
        return identity()
    return dict(
        schema="mb.lab.track.v1",
        model=spec["physics"],
        actuator_sha256=digest(ACTUATOR),
        clip_sha256=spec["clip"]["sha256"],
        action_order=list(NAMES[:-1]),
        head=NAMES[-1],
        head_track="reference[k]",
        lookahead=LOOKAHEAD,
        progress="min(k/T,1)",
        scale=RESIDUAL,
        decode="ref[k,:18]+scale*clip(raw,-1,1)",
        architecture=[100, 64, 18],
        activation="tanh",
        observation="mb.policy.v2 + ref[k,:18] + ref[k+5,:18] + progress",
        control_hz=50,
        simulation_only=True,
    )


class Actor:
    def __init__(self, weights):
        self.w1, self.b1, self.w2, self.b2 = (weights[k] for k in ("w1", "b1", "w2", "b2"))

    def __call__(self, obs):
        x = np.asarray(obs, dtype=np.float32)
        if x.ndim not in (1, 2) or x.shape[-1] != len(self.w1) or not np.isfinite(x).all():
            raise ValueError("策略观测维数或数值错误")
        y = np.tanh(x @ self.w1 + self.b1) @ self.w2 + self.b2
        if not np.isfinite(y).all():
            raise ValueError("策略输出存在非有限数")
        return y

    def initialize(self, learner):
        import torch

        with torch.no_grad():
            for p, val in zip(
                learner.actor.parameters(), (self.w1.T, self.b1, self.w2.T, self.b2), strict=True
            ):
                p.copy_(torch.from_numpy(val))


def arrays(raw, width):
    """Reject oversized or object NPY headers before NumPy can allocate their arrays."""
    shapes = {
        "identity": (),
        "w1": (width, 64),
        "w2": (64, 18),
        "b1": (64,),
        "b2": (18,),
        "observations": (None, width),
        "actions": (None, 18),
    }
    if len(raw) > MAX_ACTOR:
        raise ValueError("策略文件过大")
    with ZipFile(io.BytesIO(raw)) as z:
        if sorted(z.namelist()) != sorted(n + ".npy" for n in shapes):
            raise ValueError("策略检查点字段不匹配")
        for name, shape in shapes.items():
            member = z.getinfo(name + ".npy")
            if (
                member.compress_type != ZIP_STORED
                or member.file_size > MAX_ACTOR
                or member.flag_bits & 1
            ):
                raise ValueError("仅支持原生数值策略存档")
            with z.open(member) as f:
                if np.lib.format.read_magic(f) != (1, 0):
                    raise ValueError("数值格式不支持")
                dims, _, dtype = np.lib.format.read_array_header_1_0(f)
                if name == "identity":
                    ok = dims == () and dtype.kind == "U" and dtype.itemsize <= 32768
                else:
                    ok = dtype == np.dtype("float32") and (
                        dims == shape
                        if shape[0]
                        else len(dims) == 2 and 1 <= dims[0] <= 384 and dims[1] == shape[1]
                    )
                if not ok or f.tell() + int(np.prod(dims)) * dtype.itemsize != member.file_size:
                    raise ValueError("检查点张量维度或类型错误 · " + name)
    with np.load(io.BytesIO(raw), allow_pickle=False) as z:
        return {k: z[k] for k in shapes}


def load_actor(raw, expected):
    try:
        fields = arrays(raw, 100 if expected.get("schema") == "mb.lab.track.v1" else 63)
    except (BadZipFile, EOFError, OSError, TypeError, OverflowError, ValueError) as exc:
        raise ValueError(f"数值检查点损坏 · {exc}") from exc
    if digest(decode(str(fields.pop("identity")))) != digest(expected):
        raise ValueError("检查点与本机物理身份、关节顺序或动作版本不匹配")
    if not all(np.isfinite(v).all() for v in fields.values()):
        raise ValueError("检查点包含非有限数")
    actor = Actor(fields)
    x, y = fields["observations"], fields["actions"]
    if len(x) != len(y) or not np.max(np.abs(actor(x) - y)) < 1e-4:
        raise ValueError("策略未通过真实训练向量一致性校验")
    return actor


def save(folder, spec, learner, iteration, expected):
    track = spec["recipe"] == "track"
    name = "track.npz" if track else "actor.npz"
    root = local(folder, "checkpoints")
    root.mkdir(exist_ok=True)
    dest = local(root, f"{iteration:06d}")
    if dest.exists():
        raise ValueError("检查点已存在，拒绝覆盖")
    with TemporaryDirectory(dir=root, prefix=".building-") as tmp:
        from pathlib import Path

        stage = Path(tmp) / "checkpoint"
        stage.mkdir()
        save_actor(stage / name, learner.actor, learner.inputs, learner.outputs, contract=expected)
        raw = read_bytes(stage / name, MAX_ACTOR)
        load_actor(raw, expected)
        numeric = {
            f"critic_{k}": v.detach().cpu().numpy() for k, v in learner.critic.named_parameters()
        }
        numeric["log_std"] = learner.log_std.detach().cpu().numpy()
        for i, p in enumerate(learner.params):
            for key, t in learner.optimizer.state[p].items():
                numeric[f"adam_{i}_{key}"] = t.detach().cpu().numpy()
        if not all(np.isfinite(v).all() for v in numeric.values()):
            raise ValueError("优化器包含非有限数")
        np.savez(stage / "training.npz", **numeric)
        checksum = sha256(raw).hexdigest()
        meta = dict(
            schema="mb.lab.checkpoint.v1",
            run_id=folder.name,
            iteration=iteration,
            config_sha256=digest(spec),
            actor_sha256=checksum,
            actor=name,
            training_sha256=sha256(read_bytes(stage / "training.npz", MAX_TRAINING)).hexdigest(),
            identity=expected,
            backend="PyTorch CPU",
            optimizer="Adam",
            release_eligible=False,
        )
        write(stage / "index.json", meta)
        stage.rename(dest)
    return meta


def verified(folder, iteration, spec, expected):
    integer(iteration, 1, 50000, "轮次")
    path = local(folder, "checkpoints", f"{iteration:06d}")
    meta = read(local(path, "index.json"))
    name = "track.npz" if spec["recipe"] == "track" else "actor.npz"
    if (
        meta.get("schema") != "mb.lab.checkpoint.v1"
        or meta["actor"] != name
        or meta["iteration"] != iteration
        or meta["run_id"] != folder.name
        or meta["config_sha256"] != digest(spec)
        or digest(meta["identity"]) != digest(expected)
    ):
        raise ValueError("检查点清单与运行不匹配")
    raw = read_bytes(local(path, name), MAX_ACTOR)
    if (
        sha256(raw).hexdigest() != meta["actor_sha256"]
        or sha256(read_bytes(local(path, "training.npz"), MAX_TRAINING)).hexdigest()
        != meta["training_sha256"]
    ):
        raise ValueError("检查点摘要不符，禁止复用")
    return raw, meta


def verify_saved(folder, spec, hashes):
    """Check the files on reading a full report, without slowing down live polls."""
    expected = contract(spec)
    for key, checksum in hashes.items():
        _, meta = verified(folder, int(key), spec, expected)
        if meta["actor_sha256"] != checksum:
            raise ValueError("检查点与实验结果不一致")


def approved(folder, iteration, spec):
    task = spec["task"]
    row = state.current(folder)
    if (
        spec["schema"] != "mb.lab.run.v1"
        or spec["run_id"] != folder.name
        or task not in TRAIN
        or spec["recipe"] != task
        or spec["interface"] != ("mb.lab.track.v1" if task == "track" else CONTRACT["schema"])
        or spec["physics"] != physics_identity()
        or spec["actuator"] != ACTUATOR
        or spec["actuator_sha256"] != digest(ACTUATOR)
        or iteration not in row["checkpoints"]
    ):
        raise ValueError("不是与当前 Zero 物理模型匹配的 PPO 检查点")
    if task == "track" and (
        spec["reward"] != TRACK_REWARD
        or spec["residual_rad"] != RESIDUAL
        or spec["lookahead"] != LOOKAHEAD
    ):
        raise ValueError("跟踪协议不匹配")
    expected = contract(spec)
    raw, meta = verified(folder, iteration, spec, expected)
    if row["state"] == "completed":
        result = read(local(folder, "result.json"))
        if (
            digest(result) != row.get("result_sha256")
            or result["checkpoints"].get(str(iteration)) != meta["actor_sha256"]
        ):
            raise ValueError("指定轮次的检查点与最终实验结果不一致，禁止复用")
    elif iteration == row["checkpoint"] and meta["actor_sha256"] != row.get("checkpoint_sha256"):
        raise ValueError("最后一个检查点与保存时的摘要不一致，禁止复用")
    load_actor(raw, expected)
    return raw, meta["actor_sha256"]


def initial(folder, spec):
    raw = read_bytes(local(folder, "initial.npz"), MAX_ACTOR)
    if sha256(raw).hexdigest() != spec["parent"]["sha256"]:
        raise ValueError("来源检查点副本已改变")
    return load_actor(raw, contract(spec))
