"""Build a relocatable, offline diagnostics runtime for Linux ARM64 or local simulation."""

import argparse
import gzip
import hashlib
import io
import re
import subprocess
import tarfile
import tempfile
import tomllib
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

import numpy as np

from mb.files import encode
from mb.joints import ROOT
from mb.policy import digest, physics_identity, write_manifest

CACHE = ROOT / "local/board"
# python-build-standalone release asset 887275459. Keep its interpreter, stdlib
# and LICENSE, without pip, headers, graphical tools or host-specific symlinks.
PYTHON = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/"
    "cpython-3.12.16%2B20261215-aarch64-unknown-linux-gnu-install_only_stripped.tar.gz",
    "377068f63325422b75679c9c1b3f9a73d5630ea545b289cfe4bc6b969dfd1c20",
)
DEPS = ("numpy", "onnxruntime", "pillow", "pyserial", "smbus2")
MODULES = (
    "__init__",
    "assets",
    "board",
    "files",
    "joints",
    "locking",
    "policy",
    "records",
    "selftest",
    "trials",
)


def dependencies():
    """Resolve only the locked, unconditional CPython 3.12 ARM64 runtime closure."""
    packages = tomllib.loads((ROOT / "uv.lock").read_text())["package"]
    pending = set(DEPS)
    seen = set()
    while pending:
        name = min(pending)
        pending.remove(name)
        seen.add(name)
        (entry,) = [item for item in packages if item["name"] == name]
        # Fail on lockfile changes that would require evaluating platform markers.
        for dep in entry.get("dependencies", []):
            if dep.keys() != {"name"}:
                raise ValueError(f"请复核 {name} 的平台依赖")
            if dep["name"] not in seen:
                pending.add(dep["name"])
        candidates = [
            item
            for item in entry["wheels"]
            if item["url"].endswith(
                (
                    "py3-none-any.whl",
                    "-cp312-cp312-manylinux_2_27_aarch64.manylinux_2_28_aarch64.whl",
                )
            )
        ]
        if len(candidates) != 1:
            raise ValueError(f"缺少唯一的 Linux ARM64 Python 3.12 安装包 {name}")
        item = candidates[0]
        yield item["url"], item["hash"].removeprefix("sha256:")
        if name == "pyserial":
            # The 3.5 wheel lacks its BSD notice. Pull just that file from the
            # corresponding locked source distribution, without running setup.
            source = entry["sdist"]
            yield source["url"], source["hash"].removeprefix("sha256:")


def cached(url, expected):
    if not re.fullmatch("[a-f0-9]{64}", expected) or not url.startswith("https://"):
        raise ValueError("缺少依赖的 HTTPS 来源或 SHA-256")
    CACHE.mkdir(parents=True, exist_ok=True)
    target = CACHE / expected
    with tempfile.TemporaryDirectory(dir=CACHE) as temp:
        path = target if target.exists() else Path(temp) / "download"
        if path != target:
            subprocess.run(
                [
                    "curl",
                    "-q",
                    "--proto",
                    "=https",
                    "--fail",
                    "--location",
                    "--silent",
                    "--show-error",
                    "--retry",
                    "2",
                    "--connect-timeout",
                    "20",
                    "--max-time",
                    "300",
                    "--output",
                    path,
                    url,
                ],
                check=True,
            )
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError(f"依赖摘要不匹配，请检查 {target} 和来源 {url}")
        if path != target:
            path.replace(target)
    return target


def runtime():
    packages = [PYTHON, *dependencies()]
    yield "dependencies.json", encode(dict(packages))
    with tarfile.open(cached(*PYTHON)) as archive:
        for entry in archive:
            if not entry.isfile():
                continue
            name = entry.name
            if name == "python/bin/python3.12":
                name = "python/bin/python3"
            elif not name.startswith(
                ("python/lib/python3.12/", "python/lib/libpython", "python/lib/libncurses")
            ):
                continue
            elif any(
                s in name
                for s in ("/site-packages/", "/ensurepip/", "/idlelib/", "/tkinter/", "/_tkinter.")
            ):
                continue
            yield name, archive.extractfile(entry).read()
    for url, sha in packages[1:]:
        if url.endswith(".tar.gz"):
            with tarfile.open(cached(url, sha)) as source:
                license_path = url.split("/")[-1].removesuffix(".tar.gz") + "/LICENSE.txt"
                yield "LICENSES/pyserial.txt", source.extractfile(license_path).read()
            continue
        with ZipFile(cached(url, sha)) as wheel:
            for item in wheel.infolist():
                name = item.filename
                if item.is_dir() or "/tests/" in name:
                    continue
                if ".data/" in name:
                    # sympy's shell completion / manpage is not an import.
                    if ".data/data/" not in name:
                        raise ValueError(f"需要复核 wheel 安装路径 {name}")
                    continue
                yield "python/lib/python3.12/site-packages/" + name, wheel.read(item)


def check_graph():
    import onnx
    from onnx import TensorProto as T
    from onnx import helper as h

    weights = np.eye(18, dtype=np.float32)[np.arange(63) % 18]
    graph = h.make_graph(
        [h.make_node("MatMul", ["obs", "w"], ["action"])],
        "diagnostic-pulses",
        [h.make_tensor_value_info("obs", T.FLOAT, [1, 63])],
        [h.make_tensor_value_info("action", T.FLOAT, [1, 18])],
        [h.make_tensor("w", T.FLOAT, [63, 18], weights.ravel())],
    )
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        model = h.make_model(graph, opset_imports=[h.make_opsetid("", 17)], ir_version=9)
        onnx.save(model, folder / "policy.onnx")
        write_manifest(folder)
        for path in sorted(folder.iterdir()):
            yield "checks/onnx/" + path.name, path.read_bytes()


def contents(simulation):
    yield "models/physics.json", encode(physics_identity())
    paths = [
        ROOT / "LICENSE",
        ROOT / "LICENSES/CC-BY-NC-SA-4.0.txt",
        ROOT / "configs/joints.json",
        ROOT / "models/upstream.json",
        ROOT / "models/cad/parts.json",
        ROOT / "models/cad/sweep.json",
    ]
    source = ROOT / "src/mb"
    paths.extend(source / f"{name}.py" for name in MODULES)
    if simulation:
        paths.append(source / "board_mock.py")
    paths.extend(sorted((source / "diagnostics").glob("*.py")))
    for path in paths:
        yield path.relative_to(ROOT).as_posix(), path.read_bytes()
    yield from check_graph()
    if not simulation:
        yield from runtime()


def add(archive, name, data):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or str(path) != name:
        raise ValueError(f"非法安装路径 {name}")
    if data.startswith(b"\x7fELF") or name == "python/bin/python3":
        if data[:6] != b"\x7fELF\x02\x01" or data[18:20] != b"\xb7\0":
            raise ValueError(f"不是 AArch64 ELF 文件 {name}")
    entry = tarfile.TarInfo(name)
    entry.size = len(data)
    entry.mode = 0o755 if name == "python/bin/python3" else 0o644
    archive.addfile(entry, io.BytesIO(data))


def build(output: Path, *, simulation: bool = False) -> Path:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    target = "simulation" if simulation else "linux-aarch64"
    hashes = {}
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        artifact = Path(tmp) / "bundle.tar.gz"
        with (
            artifact.open("wb") as stream,
            gzip.GzipFile(
                filename="", mode="wb", fileobj=stream, mtime=0, compresslevel=5
            ) as compressed,
            tarfile.open(mode="w", fileobj=compressed) as archive,
        ):
            for name, data in contents(simulation):
                if name == "manifest.json" or name in hashes:
                    raise ValueError(f"重复的安装路径 {name}")
                hashes[name] = hashlib.sha256(data).hexdigest()
                add(archive, name, data)
            version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
            manifest = dict(
                schema="mb.board.v1",
                version=f"{version}-{digest(hashes)[:12]}",
                target=target,
                files=hashes,
            )
            add(archive, "manifest.json", encode(manifest))
        artifact.replace(output)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--simulation", action="store_true")
    args = parser.parse_args()
    target = "simulation" if args.simulation else "linux-aarch64"
    path = build(
        args.output or ROOT / f"runs/board/mb-board-{target}.tar.gz", simulation=args.simulation
    )
    with path.open("rb") as stream:
        print(hashlib.file_digest(stream, "sha256").hexdigest(), path)


if __name__ == "__main__":
    main()
