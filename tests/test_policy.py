import json

import numpy as np
import onnx
import pytest
from onnx import TensorProto as T
from onnx import helper as h

from mb.policy import OnnxPolicy, digest, physics_identity, write_manifest


def network(tmp_path, n=63):
    inputs = [h.make_tensor_value_info("obs", T.FLOAT, [1, n])]
    outputs = [h.make_tensor_value_info("action", T.FLOAT, [1, 18])]
    param = h.make_tensor("w", T.FLOAT, [n, 18], np.eye(n, 18, dtype=np.float32).ravel())
    graph = h.make_graph(
        [h.make_node("MatMul", ["obs", "w"], ["action"])], "pulse", inputs, outputs, [param]
    )
    model = h.make_model(graph, opset_imports=[h.make_opsetid("", 17)], ir_version=9)
    onnx.save(model, tmp_path / "policy.onnx")
    return write_manifest(tmp_path)


def test_valid_and_tampered_network(tmp_path):
    network(tmp_path)
    p = OnnxPolicy(tmp_path)
    assert p.kind == "MOCK"
    np.testing.assert_array_equal(p(np.arange(63)), np.arange(18))
    with pytest.raises(ValueError):
        p(np.zeros(65))
    with (tmp_path / "policy.onnx").open("ab") as f:
        f.write(b"bad")
    with pytest.raises(ValueError, match="hash"):
        OnnxPolicy(tmp_path)


def test_reject_phase_model(tmp_path):
    network(tmp_path, 65)
    with pytest.raises(ValueError, match="ONNX"):
        OnnxPolicy(tmp_path)


@pytest.mark.parametrize(
    "field",
    ["joint_order", "scale", "layout", "asset_sha256", "cad_sha256", "joint_sha256", "xml_sha256"],
)
def test_reject_inconsistent_package(tmp_path, field):
    config = network(tmp_path)
    if field == "scale":
        config[field] = 1.0
    elif field.endswith("_sha256"):
        config[field] = "other"
    else:
        config[field].reverse()
    config["parameters_sha256"] = digest(
        {k: v for k, v in config.items() if k not in ["parameters_sha256", "model_sha256"]}
    )
    (tmp_path / "manifest.json").write_text(json.dumps(config))
    with pytest.raises(ValueError):
        OnnxPolicy(tmp_path)


def test_reject_stale_cad_and_refuse_to_relabel(tmp_path, monkeypatch):
    stale = physics_identity() | {"cad_sha256": "other"}
    with monkeypatch.context() as patch:
        patch.setattr("mb.policy.physics_identity", lambda: stale)
        network(tmp_path)
    with pytest.raises(ValueError, match="Physics scene"):
        OnnxPolicy(tmp_path)
    with pytest.raises(ValueError, match="relabel"):
        write_manifest(tmp_path)


def test_shadow_requires_verified_export():
    from types import SimpleNamespace

    from mb.diagnostics import verify_export

    p = SimpleNamespace(kind="PPO", model_sha256="a" * 64)
    report = dict(
        kind="PPO",
        model_sha256=p.model_sha256,
        count=303,
        checkpoint_sha256="b" * 64,
        max_error=1e-6,
        torch_max_error=1e-7,
    )
    verify_export(p, report)
    for invalid in (
        {"kind": "MOCK"},
        {"model_sha256": "e" * 64},
        {"count": 255},
        {"checkpoint_sha256": None},
        {"max_error": 0.0001},
        {"torch_max_error": float("nan")},
        {"torch_max_error": None},
    ):
        with pytest.raises(ValueError):
            verify_export(p, report | invalid)
