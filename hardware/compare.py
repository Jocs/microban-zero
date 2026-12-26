# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["cadquery-ocp==7.8.1.1.post1", "numpy==2.3.5"]
# ///
"""Reproduce local CAD checks. Fetch only when explicitly requested."""

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent


def git_blob(repo, commit, filename):
    """Read one blob at the pinned commit without checking out an upstream tree."""
    with tempfile.TemporaryDirectory() as tmp:

        def git(*args):
            return subprocess.check_output(["git", *args], cwd=tmp, timeout=180)

        git("init", "-q")
        git("remote", "add", "origin", f"https://github.com/{repo}.git")
        git("fetch", "-q", "--depth=1", "--filter=blob:none", "origin", commit)
        return git("cat-file", "blob", f"{commit}:{filename}")


def verified_files(cache, fetch=False, suffixes=None):
    manifest = json.loads((HERE / "sources.json").read_text())
    for repo, source in manifest.items():
        base = f"https://raw.githubusercontent.com/{repo}/{source['commit']}"
        for filename, expected in source["sha256"].items():
            if suffixes and not filename.endswith(suffixes):
                continue
            path = cache / repo.split("/")[-1] / filename
            if not path.resolve().is_relative_to(cache.resolve()):
                raise ValueError(f"不合法的缓存路径 {path}")
            missing = not path.exists()
            if missing:
                if not fetch:
                    raise FileNotFoundError(f"缺少 {path}。可用 --fetch 获取授权范围内的资料。")
                try:
                    data = subprocess.check_output(
                        [
                            "curl",
                            "-fsSL",
                            "--max-time",
                            "90",
                            "--retry",
                            "2",
                            f"{base}/{quote(filename)}",
                        ]
                    )
                except subprocess.CalledProcessError:
                    print(
                        f"原始文件下载失败，改用 Git 读取相同提交 · {repo}/{filename}", flush=True
                    )
                    data = git_blob(repo, source["commit"], filename)
            else:
                data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError(f"SHA256 不匹配 {path}，请移开本地副本后重新获取")
            if missing:
                path.parent.mkdir(exist_ok=True, parents=True)
                with path.open("xb") as stream:
                    stream.write(data)
            yield path


def measure(path):
    import numpy as np

    if path.suffix.lower() == ".stl":
        triangles = np.fromfile(
            path, dtype=[("normal", "<f4", 3), ("xyz", "<f4", (3, 3)), ("attr", "<u2")], offset=84
        )
        return np.ptp(triangles["xyz"].reshape(-1, 3), axis=0).astype(float).round(3).tolist()
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.STEPControl import STEPControl_Reader

    reader = STEPControl_Reader()
    reader.ReadFile(str(path))
    if not reader.TransferRoots():
        raise ValueError(f"STEP 解码失败 {path}")
    bounds = Bnd_Box()
    BRepBndLib.AddOptimal_s(reader.OneShape(), bounds, False, False)
    low, high = np.array(bounds.Get()).reshape(2, 3)
    return (high - low).round(3).tolist()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="下载缺失的锁定文件至 local/mech")
    parser.add_argument("--measure", action="store_true", help="用 OpenCascade 复算装配及零件包络")
    args = parser.parse_args()
    files = list(verified_files(HERE.parent / "local" / "mech", args.fetch))
    print(f"SHA256 一致 · {len(files)} 份资料", flush=True)
    if args.measure:
        for path in files:
            if path.suffix.lower() in (".stl", ".stp", ".step"):
                print(path.name, measure(path), "mm", flush=True)


if __name__ == "__main__":
    main()
