"""Tie the model and sweep to the same mechanical inputs, without importing CAD libraries."""

import hashlib
import json
from pathlib import Path

HARDWARE = Path(__file__).resolve().parents[1]
GEOMETRY_FILES = (
    "ankle.py",
    "kinematics.py",
    "mount_c1_step.py",
    "cad/build.py",
    "cad/check.py",
    "cad/common.py",
    "cad/legs.py",
    "cad/original.py",
    "cad/torso.py",
    "cad/upper.py",
)


def geometry_id(dimensions):
    sources = json.loads((HARDWARE / "sources.json").read_text())
    robot = sources["Rhoban/microban"]
    inputs = dict(
        dimensions=dimensions,
        upstream=robot["commit"],
        step=robot["sha256"]["cad/microban.step"],
        urdf=robot["sha256"]["src/model/urdf/robot.urdf"],
        files={
            name: hashlib.sha256((HARDWARE / name).read_text().encode()).hexdigest()
            for name in GEOMETRY_FILES
        },
    )
    return hashlib.sha256(json.dumps(inputs, sort_keys=True, allow_nan=False).encode()).hexdigest()
