"""Fixed 63→18 contract shared by controllers, diagnostics and offline training."""

import json
from hashlib import sha256
from pathlib import Path

import numpy as np

from . import assets
from .files import decode
from .joints import CONFIG_HASH, LOWER, RATE, UPPER, WALK


def vector(value, size):
    a = np.asarray(value, dtype=np.float32)
    if a.shape != (size,) or not np.isfinite(a).all():
        raise ValueError(f"Expected {size} finite values")
    return a


def observation(gyro, gravity, q, dq, previous, command, reference):
    with np.errstate(over="raise", invalid="raise"):
        return np.concatenate(
            [
                vector(gyro, 3),
                vector(gravity, 3),
                vector(q[:18], 18) - vector(reference, 18),
                vector(dq[:18], 18),
                vector(previous, 18),
                vector(command, 3),
            ]
        )


def limit(desired, last_target):
    desired = vector(desired, 19)
    last = vector(last_target, 19)
    if np.any((last < LOWER - 1e-6) | (last > UPPER + 1e-6)):
        raise ValueError("Invalid initial target")
    return np.clip(np.clip(desired, last - RATE / 50, last + RATE / 50), LOWER, UPPER)


def desired_angles(policy, action, head=0.0):
    """Map gait output to the requested angles before joint limits and rate protection."""
    clipped = np.clip(action, -policy.clip, policy.clip)
    return np.r_[policy.reference + policy.scale * clipped, head]


def targets(policy, action, last_target, head=0.0):
    return limit(desired_angles(policy, vector(action, 18), head), last_target)


CONTRACT = dict(
    schema="mb.policy.v2",
    dtype="float32",
    input="obs",
    output="action",
    input_shape=[1, 63],
    output_shape=[1, 18],
    joint_order=list(WALK),
    control_hz=50,
    layout=["gyro_body", "gravity_body", "q_relative", "dq", "previous_raw", "vx_vy_yaw"],
    normalization="identity",
)


def physics_identity():
    """Bind native PPO, MjLab, exported networks and playback to the same assembly."""
    resources = dict(
        asset_sha256=assets.MODEL_HASH,
        cad_sha256=assets.CAD_HASH,
        joint_sha256=CONFIG_HASH,
    )
    if Path(__file__).with_name("sim.py").is_file():
        from .sim import MODEL_NAME, dynamics_hash

        return dict(resources, model=MODEL_NAME, xml_sha256=dynamics_hash())
    # Only the stripped board runtime omits sim.py. The installer checks this
    # build-time identity against the control bundle, independent of the policy.
    frozen = decode((assets.ROOT / "models/physics.json").read_bytes())
    if (
        not isinstance(frozen, dict)
        or frozen.keys() != resources.keys() | {"model", "xml_sha256"}
        or any(frozen[key] != value for key, value in resources.items())
    ):
        raise ValueError("Board model resources mismatch")
    return frozen


def digest(spec):
    return sha256(json.dumps(spec, sort_keys=True, allow_nan=False).encode()).hexdigest()


def write_manifest(directory, *, kind="MOCK", scale=0.25, clip=1.0, reference=None):
    """For our exporters only. Never relabel a third-party network's joint order."""
    import onnx

    root = Path(directory)
    ref = np.zeros(18) if reference is None else vector(reference, 18)
    spec = dict(
        CONTRACT,
        **physics_identity(),
        kind=kind,
        reference=ref.tolist(),
        scale=float(scale),
        clip=float(clip),
    )
    model = root / "policy.onnx"
    network = onnx.load(model, load_external_data=False)
    onnx.checker.check_model(network)
    metadata = {row.key: row.value for row in network.metadata_props}
    order = ",".join(WALK)
    if metadata.get("joint_names", order) != order:
        raise ValueError("Incompatible network order")
    key = digest(spec)
    if metadata.get("parameters_sha256", key) != key:
        raise ValueError("Refusing to relabel a network with different parameters")
    metadata.update(joint_names=order, parameters_sha256=key)
    onnx.helper.set_model_props(network, metadata)
    onnx.save(network, model)
    spec.update(parameters_sha256=key, model_sha256=sha256(model.read_bytes()).hexdigest())
    (root / "manifest.json").write_text(json.dumps(spec, indent=2) + "\n")
    return spec


class OnnxPolicy:
    def __init__(self, directory):
        import onnxruntime as ort

        root = Path(directory)
        spec = decode((root / "manifest.json").read_bytes())
        weights = (root / "policy.onnx").read_bytes()
        self.model_sha256 = sha256(weights).hexdigest()
        if self.model_sha256 != spec.pop("model_sha256"):
            raise ValueError("Network hash mismatch")
        key = spec.pop("parameters_sha256")
        if key != digest(spec) or any(spec.get(k) != v for k, v in CONTRACT.items()):
            raise ValueError("Policy contract mismatch")
        if any(spec.get(k) != v for k, v in physics_identity().items()):
            raise ValueError("Physics scene mismatch")
        self.reference = vector(spec["reference"], 18)
        self.scale, self.clip, self.kind = spec["scale"], spec["clip"], spec["kind"]
        if (
            self.kind not in ("MOCK", "PPO")
            or not 0 < self.scale <= 10
            or not 0 < self.clip <= 100
            or np.any((self.reference < LOWER[:18]) | (self.reference > UPPER[:18]))
        ):
            raise ValueError("Invalid policy parameters")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(weights, opts, providers=["CPUExecutionProvider"])
        meta = self.session.get_modelmeta().custom_metadata_map
        if meta.get("joint_names") != ",".join(WALK) or meta.get("parameters_sha256") != key:
            raise ValueError("Policy metadata mismatch")
        for nodes, name, n in (
            (self.session.get_inputs(), "obs", 63),
            (self.session.get_outputs(), "action", 18),
        ):
            if len(nodes) != 1 or (nodes[0].name, nodes[0].type, nodes[0].shape) != (
                name,
                "tensor(float)",
                [1, n],
            ):
                raise ValueError("Incompatible ONNX input/output")
        self(np.zeros(63))

    def __call__(self, obs):
        result = self.session.run(["action"], {"obs": vector(obs, 63)[None, :]})
        return vector(result[0][0], 18)
