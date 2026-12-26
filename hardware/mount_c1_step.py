# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["cadquery-ocp==7.8.1.1.post1"]
# ///
"""Recompute Pollen C1 carrier keep-outs from the pinned production archive."""

import argparse
import hashlib
import tempfile
import zipfile
from pathlib import Path

from hardware.compare import HERE, verified_files

ARCHIVE_SHA = "656ffca6426b3a50c92d4f4985ea889b4ba297001dd99d54892a03f5937c2ddc"
STEP_NAME = "ASE01187-C1_elec_RPI_Robot_HAT_STEP.step"
# Bounds relative to four-hole centroid in torso Y/Z, then original STEP height.
# Keep the connectors and the perimeter parts nearest each hold-down. Unit mm.
BOUNDS = {
    "J3": (-17.195, 1.495, -13.395, 13.995, -2.24, 6.96),
    "J11": (-21.995, 1.495, -18.195, 13.995, -2.24, 6.96),
    "J13": (-31.645, -1.555, -27.845, 8.445, -2.24, 6.96),
    "J14": (-26.845, -1.555, -23.045, 8.445, -2.24, 6.96),
    "J4": (-25.595, -14.805, 25.606, -8.205, -4.02, 0.88),
    "J5": (-31.238, -6.505, -25.238, -2.905, 0.96, 5.28),
    "J6": (-23.238, -6.515, -17.238, -2.915, 0.96, 5.28),
    "J9": (20.605, 5.798, 26.505, 13.648, 0.91, 3.61),
    "TP2": (28.355, 6.845, 30.855, 7.345, -2.04, 3.31),
    "R12": (-28.795, -8.155, -27.795, -7.655, 0.96, 1.31),
    "R13": (-31.345, -7.705, -30.845, -6.705, 0.96, 1.31),
    "C19": (-12.638, 5.895, -6.038, 13.695, 0.96, 8.66),
    "U11": (-11.25, -4, -6.75, -1, 0.96, 1.91),
}


def read_components(path):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_LabelSequence
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    reader = STEPCAFControl_Reader()
    reader.ReadFile(str(path))
    if not reader.Transfer(doc):
        raise ValueError("STEP transfer failed")
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    roots, items = TDF_LabelSequence(), TDF_LabelSequence()
    shapes.GetFreeShapes(roots)
    shapes.GetComponents_s(roots.Value(1), items)
    for index in range(1, items.Length() + 1):
        part = items.Value(index)
        name = TDataStd_Name()
        if not part.FindAttribute(TDataStd_Name.GetID_s(), name):
            raise ValueError("Missing assembly name")
        tag = name.Get().ToExtString()
        box = Bnd_Box()
        BRepBndLib.AddOptimal_s(shapes.GetShape_s(part), box, False, False)
        x0, y0, h0, x1, y1, h1 = box.Get()
        # J4 also labels the entire Raspberry Pi Zero 2 W. Do not use its dimensions.
        if tag == "J4" and x1 - x0 > 60:
            continue
        yield tag, (x0 - 28.995, -y1 - 11.505, x1 - 28.995, -y0 - 11.505, h0, h1)


def verify(archive):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != ARCHIVE_SHA:
        raise ValueError("C1 production archive SHA256 mismatch")
    with tempfile.TemporaryDirectory() as work, zipfile.ZipFile(archive) as zipped:
        path = Path(work) / STEP_NAME
        path.write_bytes(zipped.read(STEP_NAME))
        parts = dict(read_components(path))
    for key, expected in BOUNDS.items():
        if max(abs(a - b) for a, b in zip(parts[key], expected, strict=True)) > 0.001:
            raise ValueError(f"C1 reference mismatch {key} {parts[key]}")
        print(key, expected)
    # Confirm no omitted part is closer to the four outboard pressure strips.
    for key, (a, b, c, d, _, _) in parts.items():
        if key.startswith("=>") or key in BOUNDS:
            continue
        if max(-a, c) > 27 and max(-b, d) > 9.5:
            raise ValueError(f"Review omitted edge component {key}")
    print("C1 STEP reference dimensions match · hardware NOT_RUN")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="仅下载缺失的 C1 生产 STEP 压缩包")
    args = parser.parse_args()
    (archive,) = verified_files(
        HERE.parent / "local/mech", args.fetch, (Path(STEP_NAME).with_suffix(".zip").name,)
    )
    verify(archive)
