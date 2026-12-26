"""Offline viewer of Microban-derived prints and hardware clearance envelopes."""

import base64
import json
from pathlib import Path

import numpy as np

from hardware.cad.check import transforms


def color(name, part):
    if name.startswith("hd_"):
        return (50, 53, 60)
    if name.startswith(("drive_", "idler_")):
        return (83, 87, 94)
    if name in ("pollen_c1", "radxa_zero_3w"):
        return (21, 122, 97)
    if not part.up:
        return (174, 107, 55) if "harness" in name or name.startswith("wire_") else (84, 105, 120)
    return (87, 91, 99)


def preview(root, kit, meshes, chain, report):
    parts = []
    for name, part in kit.parts.items():
        obj = meshes[name]

        def binary(data, dtype):
            return base64.b64encode(np.ascontiguousarray(data, dtype).tobytes()).decode()

        parts.append(
            dict(
                name=name,
                note=part.note,
                group=part.link,
                printable=bool(part.up),
                color=color(name, part),
                xyz=binary(obj.vertices, "<f4"),
                faces=binary(obj.faces, "<u4"),
            )
        )
    poses = []
    for sample in report["samples"]:
        label = sample["pose"]
        if label.startswith("ankles_") and label not in ("ankles_20_20", "ankles_-20_-20"):
            continue
        matrices = transforms(chain, sample["angles_rad"], kit.motors)
        poses.append(
            dict(
                label=label,
                hits=sample["overlaps_mm3"],
                matrices={k: m.T.round(7).flatten().tolist() for k, m in matrices.items()},
            )
        )
    page = Path(__file__).with_name("viewer.html").read_text()
    for token, data in (("__PARTS__", parts), ("__POSES__", poses)):
        page = page.replace(token, json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    (root / "index.html").write_text(page)
