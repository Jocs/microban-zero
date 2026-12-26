"""Screen connector placement using a photo for JoyandAI and production data for C1."""

import csv
import re
from itertools import product

import numpy as np

# Manually marked pixel centres (TL, TR, BL, BR) and silhouettes on the original
# 1510 x 979 image. Only coplanar points can be rectified by the same homography.
IMAGE = "https://makerobots.oss-cn-shenzhen.aliyuncs.com/images/guides/1796466331370-baxv4t.webp"
IMAGE_SHA = "b372c97eb3e229ff2c9c3948926e11d53d0538eac5505bc769ac3fdcdf6b5246"
HOLES = [(438, 225), (1179, 224), (437, 522), (1180, 521)]
BOUNDS = {
    "J13": (385, 350, 448, 481),
    "J14": (452, 349, 511, 481),
    "J11": (510, 385, 569, 498),
    "J3": (570, 384, 631, 498),
    "J15": (539, 498, 628, 566),
    "U11": (664, 318, 725, 361),
    "outline": (393, 169, 1224, 564),
}


def rectifier(holes):
    # Board right/down map to torso +Y/+Z. Origin at the mount pattern centre.
    a, b = [], []
    for (u, v), (y, z) in zip(
        holes, [(-29, -11.5), (29, -11.5), (-29, 11.5), (29, 11.5)], strict=True
    ):
        a.extend([[u, v, 1, 0, 0, 0, -y * u, -y * v], [0, 0, 0, u, v, 1, -z * u, -z * v]])
        b.extend([y, z])
    transform = np.append(np.linalg.solve(a, b), 1).reshape(3, 3)

    def convert(uv):
        p = np.column_stack([uv, np.ones(len(uv))]) @ transform.T
        return p[:, :2] / p[:, 2:]

    return convert


def photo_estimate():
    convert = rectifier(HOLES)
    estimates = {}
    for ref, (u, v, u1, v1) in BOUNDS.items():
        pts = convert(list(product([u, u1], [v, v1])))
        estimates[ref] = np.stack([pts.min(0), pts.max(0)]).round(2).tolist()
    pins = convert([(503, 207), (1115, 208)])
    return {
        "source": IMAGE,
        "sha256": IMAGE_SHA,
        "holes_px": HOLES,
        "bounds_px": BOUNDS,
        "assumed_pitch_mm": [58, 23],
        "header_pitch_estimate_mm": round(float(np.linalg.norm(pins[1] - pins[0]) / 19), 3),
        "estimated_yz_bounds_mm": estimates,
        "u11_model": "UNVERIFIED",
        "kind": "PHOTO_ESTIMATE",
    }


def production_check(pcb, bom, pos, geometry, joy):
    """Compare C1 with v1.4 only. Check the hitherto assumed Ø5 top heads on C1."""

    def parts(path):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            return {
                ref.strip(): row
                for row in csv.DictReader(stream)
                for ref in row["Designator"].split(",")
            }

    components, positions = parts(bom), parts(pos)
    if components["U11"]["Value"] != "BMI088" or positions["U11"]["Layer"] != "top":
        raise ValueError("C1 U11 生产记录变化")
    # J4 origin maps to the top row of its through holes. Use the mean of the
    # four MP pads from this footprint, rotated -90 degrees in KiCad coordinates.
    text = pcb.read_text()
    footprints = text.split('(footprint "')

    def origin(ref, angle):
        (f,) = (part for part in footprints if f'(property "Reference" "{ref}"' in part)
        x, y, r = map(float, re.search(r"\(at ([\d.]+) ([\d.]+) (-?[\d.]+)\)", f).groups())
        if r != angle:
            raise ValueError(f"C1 {ref} 封装角度改变")
        return np.array([x, y]), f

    anchor, j4 = origin("J4", -90)
    pads = re.findall(r'\(pad "MP" thru_hole circle\s+\(at ([\d.-]+) ([\d.-]+)', j4)
    u, v = np.mean(np.array(pads, dtype=float), axis=0)
    center = anchor + [-v, u]
    sockets = {}
    for ref in ("J13", "J14"):
        xy, f = origin(ref, 90)
        if not f.startswith("Connector_JST:JST_EH_B3B-") or components[ref]["Quantity"] != "2":
            raise ValueError(f"请复核 C1 {ref} 封装和贴片表")
        (fab,) = (r for r in f.split("(fp_rect")[1:] if '(layer "F.Fab")' in r.split("\n\t\t)")[0])
        points = np.array(re.findall(r"\((?:start|end) ([\d.-]+) ([\d.-]+)\)", fab), dtype=float)
        edges = xy - center + points @ np.array([[0, -1], [1, 0]])
        low, high = edges.min(0), edges.max(0)
        posts = np.array(geometry["mount_centers_mm"]) - np.mean(
            geometry["mount_centers_mm"], axis=0
        )
        gaps = np.linalg.norm(posts - np.clip(posts, low, high), axis=1) - 2.5
        sockets[ref] = {
            "body_yz_mm": np.stack([low, high]).round(3).tolist(),
            "gap_to_5mm_head_mm": round(float(gaps.min()), 3),
        }
    return {
        "geometry": geometry,
        "u11_bom": components["U11"]["Value"],
        "matches_v14_outline_holes_and_u11_xy": geometry == joy,
        "ttl_connectors": sockets,
        "electrical_fit": "UNVERIFIED",
        "physical_fit": "BLOCKED",
    }
