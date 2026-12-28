"""Optional acquisition of pinned reference assets. Never run upstream code."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

BASE = Path("local/training")
ROBOT = "src/mjlab_microban/robot/microban"
ORIGINS = {
    "mjlab_microban": (
        "https://github.com/Rhoban/mjlab_microban.git",
        "d594a6088bb7b6600fe8098321169031fbca680c",
        ROBOT,
    ),
    "mozi_rl": (
        "https://github.com/ZhibanpandaRobot/mozi_rl.git",
        "db66e771ed8fef0f0d43f0baf0d59b09a45539a8",
        "bam/hd1910M.json",
    ),
    "ftservo-bam": (
        "https://gitee.com/ftservo/ftservo-bam.git",
        "bab3967811f0bec8b79898cb03e7f5812fe581f9",
        "bam/params/feetech_hd1910_7_4V/m6.json",
    ),
}
HASHES = {
    "mozi_rl": "ce98d9d9fb107fc8cc103104252132ff491758180e9156fe134e6841a501fbd9",
    "ftservo-bam": "81a441fb921130bcc9bcfbd9ee0c77e3c38d9ab758bc7e0559fb029c436355ba",
}


def fetch(names=None):
    for name, (url, sha, key) in ORIGINS.items():
        if names is not None and name not in names:
            continue
        directory = BASE / name
        if directory.exists():
            print(f"Preserving {directory}, verify with baseline/identify")
            continue
        directory.mkdir(parents=True)
        files = [key]
        if name == "mjlab_microban":
            files.extend(
                [
                    "src/mjlab_microban/__init__.py",
                    "src/mjlab_microban/robot",
                    "src/mjlab_microban/tasks",
                    "src/mjlab_microban/scripts",
                ]
            )
        for args in [
            ["init", "-q"],
            ["remote", "add", "origin", url],
            ["fetch", "--depth=1", "--filter=blob:none", "origin", sha],
            ["checkout", "FETCH_HEAD", "--", "LICENSE", *files],
        ]:
            subprocess.run(["git", *args], cwd=directory, check=True)


def parameters(name):
    path = BASE / name / ORIGINS[name][2]
    if hashlib.sha256(path.read_bytes()).hexdigest() != HASHES[name]:
        raise ValueError(f"Unexpected {name} actuator parameters: {path}")
    return json.loads(path.read_text())


def verify_tree(src, sha, folder, *, python_only=False):
    # Compare each asset to the pinned Git tree before MuJoCo resolves includes.
    tree = subprocess.check_output(
        ["git", "ls-tree", "-r", sha, "--", folder],
        cwd=src,
        timeout=10,
        env=dict(
            os.environ, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_NO_REPLACE_OBJECTS="1"
        ),
    )
    if not tree:
        raise ValueError("Missing upstream asset list")
    for row in tree.decode().splitlines():
        meta, path = row.split("\t")
        if python_only and not path.endswith(".py"):
            continue
        from mb.console.files import local

        asset = local(src, path)
        if not asset.is_file() or asset.stat().st_size > 32_000_000:
            raise ValueError("Invalid upstream asset")
        blob = asset.read_bytes()
        if hashlib.sha1(f"blob {len(blob)}\0".encode() + blob).hexdigest() != meta.split()[-1]:
            raise ValueError(f"Modified upstream asset: {path}")
    return tree


def baseline():
    import mujoco
    import numpy as np

    from mb.joints import NAMES

    name = "mjlab_microban"
    src = BASE / name
    sha = ORIGINS[name][1]
    tree = verify_tree(src, sha, ROBOT)
    path = src / ROBOT / "scene.xml"
    m = mujoco.MjModel.from_xml_path(str(path))
    data = mujoco.MjData(m)
    names = [m.joint(i).name for i in range(m.njnt) if m.jnt_type[i] == mujoco.mjtJoint.mjJNT_HINGE]
    if set(names) != set(NAMES) or m.nu != 19:
        raise ValueError(f"Unexpected upstream model: {names}")
    mujoco.mj_step(m, data, nstep=100)
    if not np.isfinite(data.qpos).all() or data.warning.number.any():
        raise ValueError("Upstream numerical failure")
    return {
        "model": "original XL330",
        "source": sha,
        "path": str(path),
        "joints": names,
        "asset_hash": hashlib.sha256(tree).hexdigest(),
        "mass_kg": float(m.body_mass.sum()),
        "dt_s": m.opt.timestep,
        "steps": 100,
        "test": "raw MJCF only, no RL or BAM",
    }
