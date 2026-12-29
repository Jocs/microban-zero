"""Offline assembly, dependency selection and isolated ONNX smoke tests."""

import hashlib
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from board import package
from mb.policy import digest, physics_identity


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    def no_fetch(*_):
        pytest.fail("simulation attempted a dependency download")

    monkeypatch.setattr(package, "cached", no_fetch)
    output = package.build(tmp_path / "test.tar.gz", simulation=True)
    folder = tmp_path / "runtime"
    with tarfile.open(output) as tar:
        assert all(item.isfile() for item in tar)
        tar.extractall(folder, filter="data")
    return folder


def selftest(folder):
    return subprocess.run(
        [sys.executable, "-BP", "-m", "mb.selftest"],
        env={"PYTHONPATH": str(folder / "src"), "PYTHONNOUSERSITE": "1"},
        cwd=folder,
        capture_output=True,
        timeout=30,
    )


def test_bundle_isolated_and_repeatable(bundle):
    second = package.build(bundle.parent / "second.tar.gz", simulation=True)
    assert second.read_bytes() == (bundle.parent / "test.tar.gz").read_bytes()
    manifest = json.loads((bundle / "manifest.json").read_bytes())
    assert manifest["schema"] == "mb.board.v1" and manifest["target"] == "simulation"
    assert manifest["files"] == {
        path.relative_to(bundle).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in bundle.rglob("*")
        if path.is_file() and path != bundle / "manifest.json"
    }
    assert not any(
        name.startswith(
            (
                "src/mb/sim",
                "src/mb/console",
                "web/",
                "training/",
                "runs/",
                "local/",
                "models/cad/meshes/",
                "python/",
            )
        )
        for name in manifest["files"]
    )
    assert json.loads((bundle / "models/physics.json").read_bytes()) == physics_identity()
    result = selftest(bundle)
    assert not result.returncode, result.stderr
    report = json.loads(result.stdout)
    assert report["result"] == "PASS" and not report["motion_enabled"]
    assert report["count"] == 63 and report["max_error"] == 0


@pytest.mark.parametrize(
    "resource", ["configs/joints.json", "models/cad/parts.json", "models/upstream.json"]
)
def test_bundle_rejects_changed_resources(bundle, resource):
    with (bundle / resource).open("ab") as stream:
        stream.write(b" ")
    result = selftest(bundle)
    assert result.returncode and b"resources mismatch" in result.stderr


@pytest.mark.parametrize("key", ["joint_order", "xml_sha256"])
def test_policy_cannot_override_board_identity(bundle, key):
    path = bundle / "checks/onnx/manifest.json"
    spec = json.loads(path.read_bytes())
    if key == "joint_order":
        spec[key].reverse()
    else:
        spec[key] = "f" * 64
    spec["parameters_sha256"] = digest(
        {k: v for k, v in spec.items() if k not in {"parameters_sha256", "model_sha256"}}
    )
    path.write_text(json.dumps(spec))
    result = selftest(bundle)
    assert result.returncode and b"mismatch" in result.stderr


def test_dependency_lock_and_bad_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(package, "CACHE", tmp_path)
    urls = dict(package.dependencies())
    for name in package.DEPS:
        assert any(Path(url).name.startswith(name + "-") for url in urls)
    assert all("aarch64" in url or url.endswith(("none-any.whl", ".tar.gz")) for url in urls)
    url, sha = package.PYTHON
    (tmp_path / sha).write_bytes(b"truncated")
    with pytest.raises(ValueError, match="摘要"):
        package.cached(url, sha)


def test_invalid_runtime_preserves_previous_artifact(tmp_path, monkeypatch):
    bundle = tmp_path / "target.tar.gz"
    bundle.write_bytes(b"previous")
    monkeypatch.setattr(package, "runtime", lambda: [("python/bin/python3", b"wrong platform")])
    with pytest.raises(ValueError, match="AArch64"):
        package.build(bundle)
    assert bundle.read_bytes() == b"previous"
