"""A portable two-layer actor checkpoint. Loading it never deserializes Python objects."""

import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from mb.policy import OnnxPolicy, write_manifest

from .task import identity

SHAPES = {"w1": (63, 64), "b1": (64,), "w2": (64, 18), "b2": (18,)}


def file_hash(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def export(directory, checkpoint=None, seed=0):
    """Publish only a complete, verified package. Preserve any previous nonempty directory."""
    destination = Path(directory)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent, prefix=".mb-verify-") as tmp:
        stage = Path(tmp) / "policy"
        result = _build(stage, checkpoint, seed)
        stage.replace(destination)
    return result


def _build(directory, checkpoint, seed):
    import onnx
    from onnx import TensorProto, numpy_helper
    from onnx import helper as h

    spec = identity()
    rng = np.random.default_rng(seed)
    if checkpoint is None:
        kind = "MOCK"
        weights = {k: rng.normal(0, 0.01, s).astype(np.float32) for k, s in SHAPES.items()}
    else:
        kind = "PPO"
        with np.load(checkpoint, allow_pickle=False) as archive:
            if json.loads(str(archive["identity"])) != spec:
                raise ValueError("Checkpoint does not match HD1910 model, timing or joint order")
            weights = {key: archive[key] for key in SHAPES}
            x, y = archive["observations"], archive["actions"]
        for k, w in weights.items():
            if w.dtype != np.float32 or w.shape != SHAPES[k] or not np.isfinite(w).all():
                raise ValueError(f"Invalid actor parameter: {k}")
        if (
            x.ndim != 2
            or x.shape[1] != 63
            or y.shape != (len(x), 18)
            or not len(x)
            or x.dtype != np.float32
            or y.dtype != np.float32
            or not np.isfinite(x).all()
            or not np.isfinite(y).all()
        ):
            raise ValueError("Missing or invalid FP32 PyTorch test vectors")
    output = Path(directory)
    output.mkdir(parents=True, exist_ok=True)
    graph = h.make_graph(
        [
            h.make_node("Gemm", ["obs", "w1", "b1"], ["features"]),
            h.make_node("Tanh", ["features"], ["hidden"]),
            h.make_node("Gemm", ["hidden", "w2", "b2"], ["action"]),
        ],
        "HD1910-" + kind,
        [h.make_tensor_value_info("obs", TensorProto.FLOAT, [1, 63])],
        [h.make_tensor_value_info("action", TensorProto.FLOAT, [1, 18])],
        [numpy_helper.from_array(w, k) for k, w in weights.items()],
    )
    model = h.make_model(graph, opset_imports=[h.make_opsetid("", 17)], ir_version=9)
    onnx.save(model, output / "policy.onnx")
    manifest = write_manifest(
        output, kind=kind, scale=spec["scale"], clip=spec["clip"], reference=spec["reference"]
    )
    policy = OnnxPolicy(output)
    samples = np.vstack((np.zeros(63), np.eye(63), -np.eye(63), rng.normal(size=(128, 63)))).astype(
        np.float32
    )
    if checkpoint is not None:
        samples = np.vstack((samples, x))
    expected = np.tanh(samples @ weights["w1"] + weights["b1"]) @ weights["w2"] + weights["b2"]
    actual = np.stack([policy(o) for o in samples])
    err = float(np.abs(expected - actual).max())
    torch_error = float(np.abs(actual[-len(x) :] - y).max()) if checkpoint is not None else None
    if any(v is not None and not (v < 1e-4) for v in (err, torch_error)):
        raise ValueError(f"FP32 mismatch {err=} {torch_error=}")
    np.savez(output / "vectors.npz", observations=samples, expected=expected, onnx=actual)
    report = {
        "kind": kind,
        "identity": spec,
        "model_sha256": manifest["model_sha256"],
        "graph_sha256": sha256(model.graph.SerializeToString()).hexdigest(),
        "checkpoint_sha256": file_hash(checkpoint) if checkpoint is not None else None,
        "count": len(samples),
        "vectors_sha256": file_hash(output / "vectors.npz"),
        "max_error": err,
        "torch_max_error": torch_error,
    }
    (output / "verification.json").write_text(json.dumps(report, indent=2))
    return report
