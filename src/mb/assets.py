"""Verify the reference MJCF and the separate CAD-derived simulation assets."""

import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from .joints import CONFIG_HASH, ROOT, SWEEP, TABLE

LOCK = ROOT / "models/upstream.json"
ORIGIN = json.loads(LOCK.read_text())
BASE = ROOT / "local/assets" / ORIGIN["commit"]
MODEL_HASH = hashlib.sha256(LOCK.read_bytes()).hexdigest()
CAD_MANIFEST = ROOT / "models/cad/parts.json"
CAD_HASH = hashlib.sha256(CAD_MANIFEST.read_bytes()).hexdigest()


def verify_cad():
    raw, scan = CAD_MANIFEST.read_bytes(), SWEEP.read_bytes()
    cad, sweep = json.loads(raw), json.loads(scan)
    if (
        hashlib.sha256(raw).hexdigest() != CAD_HASH
        or hashlib.sha256(TABLE.read_bytes() + scan).hexdigest() != CONFIG_HASH
        or cad["version"] != 1
        or cad["mesh_unit"] != "mm"
        or cad["frame"] != "torso_zero"
        or cad["upstream"] != ORIGIN["commit"]
        or any(cad[k] != sweep[k] for k in ("upstream", "geometry_id", "dimensions"))
    ):
        raise ValueError(
            "CAD manifest and limit sweep disagree or changed. Rebuild both and restart."
        )
    for name, part in cad["parts"].items():
        path = CAD_MANIFEST.parent / part["mesh"]
        if (
            part["mesh"] != f"meshes/{name}.stl"
            or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != part["sha256"]
        ):
            raise ValueError(f"Missing or modified CAD mesh: {name}")
    return cad


def verify(base=BASE):
    for name, expected in ORIGIN["files"].items():
        path = base / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(
                f"Missing or modified asset {path}. Run make setup or inspect local/assets."
            )
    return base / "robot.xml"


def prepare():
    if not BASE.exists():
        BASE.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=BASE.parent) as tmp:
            source = ROOT / "local/upstream/microban/src/model/mjcf"
            if not source.exists():

                def git(*args):
                    subprocess.run(["git", *args], cwd=tmp, check=True, timeout=300)

                git("init", "-q")
                git("remote", "add", "origin", ORIGIN["repo"])
                git("sparse-checkout", "init", "--cone")
                git("sparse-checkout", "set", "src/model/mjcf")
                git("fetch", "--depth=1", "--filter=blob:none", "origin", ORIGIN["commit"])
                git("checkout", "--detach", "FETCH_HEAD")
                source = Path(tmp) / "src/model/mjcf"
            verify(source)
            stage = Path(tmp) / "verified"
            (stage / "assets").mkdir(parents=True)
            for name in ORIGIN["files"]:
                shutil.copyfile(source / name, stage / name)
            stage.rename(BASE)
    print("Rhoban Microban, Marc Duclusaud (2026)", verify(), MODEL_HASH)
    print("Microban Zero CAD", len(verify_cad()["parts"]), "meshes", CAD_HASH)


if __name__ == "__main__":
    prepare()
