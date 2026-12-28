"""Send only the verified display mesh. Positions are in link space, in 10 µm units."""

import gzip
import json
import struct
from collections import defaultdict
from functools import lru_cache

import numpy as np

from mb.assets import CAD_MANIFEST, verify_cad
from mb.joints import NAMES

STL = np.dtype([("normal", "<f4", 3), ("xyz", "<f4", (3, 3)), ("attrs", "<u2")])
VERTEX = np.dtype([("xyz", "<i2", 3), ("normal", "i1", 3), ("color", "u1", 3)])
COLORS = {
    "print": (241, 241, 232),
    "housing": (48, 55, 71),
    "disc": (109, 115, 130),
    "board": (29, 144, 132),
    "battery": (64, 68, 79),
    "wire": (207, 90, 26),
    "hardware": (157, 166, 176),
    "accent": (255, 114, 37),
}


def skeleton(cad):
    """Same named frames for the mesh header and the small Lab fallback."""
    return [
        dict(name=name, parent=link["parent"], origin=link["origin_m"], axis=link["axis"])
        for name in ("torso", *NAMES)
        for link in (cad["links"][name],)
    ]


@lru_cache(maxsize=1)
def geometry():
    cad = verify_cad()
    meshes = defaultdict(list)
    for name, part in cad["parts"].items():
        key = part["link"]
        origin = cad["links"][key]["origin_m"]
        triangles = np.fromfile(CAD_MANIFEST.parent / part["mesh"], dtype=STL, offset=84)
        positions = triangles["xyz"].reshape(-1, 3)
        points = np.rint((positions * 0.001 - origin) * 100000)
        if np.abs(points).max() > 32767:
            raise ValueError("CAD 网格超出显示范围")
        material = (
            "accent"
            if name.endswith(("_foot", "_shoulder", "_spacer", "_dbl_block"))
            else part["kind"]
        )
        vertices = np.empty(len(positions), dtype=VERTEX)
        vertices["xyz"] = points
        vertices["normal"] = np.repeat(np.rint(triangles["normal"] * 127), 3, axis=0)
        vertices["color"] = COLORS[material]
        meshes[key].append(vertices.tobytes())
    links = skeleton(cad)
    data = bytearray()
    for link in links:
        start = len(data) // VERTEX.itemsize
        data.extend(b"".join(meshes[link["name"]]))
        link.update(start=start, count=len(data) // VERTEX.itemsize - start)
    header = json.dumps(links, separators=(",", ":")).encode()
    return gzip.compress(struct.pack("<I", len(header)) + header + data, compresslevel=2)
