# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["manifold3d==4.0.0", "numpy==2.3.5"]
# ///
"""Left ankle fit study only. Generate a local 3D inspection page, never tooling."""

import argparse
import json
import math
from dataclasses import asdict, dataclass
from hashlib import sha256
from itertools import combinations, product
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
PIVOTS = ("tibia", "carrier", "foot")
ANGLES = range(-20, 21, 5)


@dataclass(frozen=True)
class Fit:
    # Millimetres. Drawing dimensions and provisional adapter dimensions.
    length: float = 34
    width: float = 20
    depth: float = 23
    shaft_offset: float = 9.5
    bolt_span: float = 30
    bolt_width: float = 16
    face_span: float = 29
    disc_diameter: float = 16
    pcd: float = 12
    # Screw envelope is provisional. The HD drawing specifies only the disc faces.
    head_od: float = 5
    front_projection: float = 0.8
    rear_projection: float = 0.4
    center_clearance: float = 6.2
    pass_hole: float = 2.2
    plate: float = 2.4
    roll_offset: float = 31.5
    bridge_height: float = 37
    sole_depth: float = 23
    sole_length: float = 90
    sole_width: float = 45
    plug_length: float = 9

    def __post_init__(self):
        for k, v in asdict(self).items():
            if type(v) not in (int, float) or not math.isfinite(v) or not 0 < v < 200:
                raise ValueError(f"尺寸错误 {k}={v} mm")
        if not (
            self.center_clearance + self.pass_hole < self.pcd < self.disc_diameter - self.pass_hole
        ):
            raise ValueError("分度圆、过孔与中心避空重叠")
        if self.head_od >= self.center_clearance:
            raise ValueError("中心螺钉无法穿过叉板避空孔")
        if not (
            self.depth + 1 < self.face_span
            and self.shaft_offset < self.length / 2
            and self.bolt_span < self.length
            and self.bolt_width < self.width
        ):
            raise ValueError("舵机几何矛盾")
        if self.sole_length / 2 - 3.5 < self.roll_offset + self.plate:
            raise ValueError("后支撑桥超出足底")
        if self.plate >= self.sole_depth or self.plate >= self.bridge_height:
            raise ValueError("板厚超出支撑高度")

    @property
    def installed_span(self):
        return self.face_span + self.front_projection + self.rear_projection


def pose(pitch_deg, roll_deg):
    """Pitch about body +Y, then roll about the carrier's +X through the same origin."""
    p, r = np.deg2rad([pitch_deg, roll_deg])
    cp, cr = np.cos([p, r])
    sp, sr = np.sin([p, r])
    ry = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
    rx = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
    return dict(zip(PIVOTS, (np.eye(3), ry, ry @ rx), strict=True))


def pattern(pcd):
    return [
        (math.cos(i * math.pi / 4) * pcd / 2, math.sin(i * math.pi / 4) * pcd / 2) for i in range(8)
    ]


def assembly(d):
    """Manifold solids in neutral pose. Z up. Pitch is drawn first, then rotated for roll."""
    from manifold3d import Manifold as Solid

    def box(x, y, z, a, b, c):
        return Solid.cube((a, b, c), center=True).translate((x, y, z))

    def bore(x, y, z, diameter, length):
        return (
            Solid.cylinder(length, diameter / 2, quality=32, center=True)
            .rotate((-90, 0, 0))
            .translate((x, y, z))
        )

    parts = {}
    face, top = d.face_span / 2, d.length - d.shaft_offset
    wall = d.plate
    for roll, group in enumerate(("tibia", "foot")):

        def add(label, color, solid, mount=group, roll=roll):
            if roll:
                solid = solid.rotate((0, 0, 90)).translate((-d.roll_offset, 0, 0))
            if solid.is_empty() or solid.volume() <= 0:
                raise ValueError(f"无效几何 {label}")
            parts[("R" if roll else "P") + " · " + label] = (mount, color, solid)

        # Housings are rigidly joined. Their +Z ends point toward the knee.
        shell = box(0, 0, top - d.length / 2, d.width, d.depth, d.length)
        ears = box(0, 0, top - 2, d.width, d.depth + 4, 4) - shell
        for x, z in product(
            (-d.bolt_width / 2, d.bolt_width / 2),
            (top - (d.length - d.bolt_span) / 2, (d.length - d.bolt_span) / 2 - d.shaft_offset),
        ):
            shell -= bore(x, 0, z, 1.6, d.depth + 1)
            ears -= bore(x, 0, z, d.pass_hole, d.depth + 6)
        add("壳体", "#435873", shell, "carrier")
        add("夹耳", "#0c978d", ears, "carrier")
        caps = Solid()
        for x, sign in product((-d.bolt_width / 2, d.bolt_width / 2), (-1, 1)):
            caps += bore(
                x, sign * (d.depth / 2 + 2.3), top - (d.length - d.bolt_span) / 2, 3.4, 0.6
            )
        add("沉头占位", "#cdd9e4", caps, "carrier")
        # First few mm of plug and cable bend, mirrored away from the block.
        side = -1 if roll else 1
        lead = side * (d.width / 2 + d.plug_length / 2)
        plug = box(lead, -3.5, 8.75, d.plug_length, 8, 8)
        wire = box(lead + side * (d.plug_length / 2 - 1.5), -3.5, 20, 3, 5, 20)
        add("出线占位", "#e39c2b", plug + wire, "carrier")

        for sign, label in [(1, "主动"), (-1, "从动")]:
            y = sign * (face + wall / 2)
            z = (-d.sole_depth + wall * (2 if sign > 0 else 1)) if roll else d.bridge_height
            arm = bore(0, y, 0, 19, wall) + box(0, y, z / 2, 13, wall, abs(z))
            arm -= bore(0, y, 0, d.center_clearance, wall + 2)
            disc_thick = face - d.depth / 2 - 0.4
            disc = bore(0, sign * (face - disc_thick / 2), 0, d.disc_diameter, disc_thick)
            disc -= bore(0, sign * face, 0, 3, disc_thick * 3)
            projection = d.front_projection if sign > 0 else d.rear_projection
            heads = bore(0, sign * (face + projection / 2), 0, d.head_od, projection)
            for i, (x, h) in enumerate(pattern(d.pcd)):
                arm -= bore(x, y, h, d.pass_hole, wall + 2)
                disc -= bore(x, sign * face, h, 1.6, disc_thick * 3)
                if i % 2:
                    heads += bore(x, sign * (face + wall + 0.65), h, 3.5, 1.3)
            add(label + "盘", "#cf8a41" if sign > 0 else "#7189ad", disc)
            add(label + "紧固件", "#cdd9e4", heads)
            add(label + "叉板", "#3672c9" if roll else "#de503b", arm)

    bridge = box(-d.roll_offset / 2, 0, top + wall / 2, d.roll_offset + 27, 27, wall)
    for x in (-d.roll_offset, 0):
        for y in (-5, 5):
            bridge -= box(x, y, top, 10, 3, 3 * wall)
    parts["双机桥"] = ("carrier", "#0c978d", bridge)
    parts["小腿下端"] = (
        "tibia",
        "#de503b",
        box(0, 0, d.bridge_height + wall / 2, 13, 2 * (face + wall), wall),
    )
    parts["脚底"] = (
        "foot",
        "#3672c9",
        box(3.5, 0, -d.sole_depth + wall / 2, d.sole_length, d.sole_width, wall),
    )
    # Keep the original sole contact patch. An elevated tab reaches the rear horn.
    tab = face + wall
    parts["后支撑桥"] = (
        "foot",
        "#3672c9",
        box(-d.roll_offset - tab / 2, 0, -d.sole_depth + 1.5 * wall, tab, 13, wall),
    )
    return parts


def scan(parts, angles=ANGLES):
    """Check relative-motion pairs in the carrier frame and retain every failing pose."""
    from manifold3d import Manifold as Solid
    from manifold3d import OpType

    groups = {
        p: Solid.batch_boolean([s for g, _, s in parts.values() if g == p], OpType.Add)
        for p in PIVOTS
    }
    for group, union in groups.items():
        raw = sum(s.volume() for g, _, s in parts.values() if g == group)
        if raw - union.volume() > 1e-4:
            raise ValueError(f"{group} 刚性零件存在重叠，请检查定位尺寸与出线空间")
    lookup = {}
    results = []
    for p, r in product(angles, repeat=2):
        transforms = pose(p, r)
        hits = {}
        for a, b in combinations(PIVOTS, 2):
            key = (a, b, p if a == "tibia" else 0, r if b == "foot" else 0)
            if key not in lookup:
                relative = transforms[a].T @ transforms[b]
                other = groups[b].transform(np.column_stack((relative, np.zeros(3))))
                gap = groups[a].min_gap(other, 1.0)
                overlap = (groups[a] ^ other).volume() if gap < 1e-6 else 0
                lookup[key] = [round(gap, 4), round(max(overlap, 0), 4)]
            hits[f"{a}/{b}"] = lookup[key]
        results.append({"pitch": p, "roll": r, "pairs": hits})
    return results


def analyze(parts, fit):
    rows = scan(parts)
    import importlib.metadata

    digest = sha256(Path(__file__).read_bytes()).hexdigest()
    params = sha256(json.dumps(asdict(fit), sort_keys=True).encode()).hexdigest()
    count = sum(any(v > 0 for _, v in row["pairs"].values()) for row in rows)
    return {
        "run_id": f"ankle-{digest[:8]}-{params[:8]}",
        "backend": "manifold3d",
        "version": importlib.metadata.version("manifold3d"),
        "scenario": "left_ankle_static_grid",
        "expected": "zero overlapping sampled poses",
        "result": "FAIL" if count else "PASS",
        "seed": None,
        "clock": "static",
        "evidence": ["report.json", "index.html"],
        "kind": "PROXY",
        "units": "mm",
        "production_allowed": False,
        "servo_reference": "HD-1910-C001 drawing; provisional screw and cable envelopes",
        "installed_span_mm": fit.installed_span,
        "radial_head_clearance_mm": (fit.center_clearance - fit.head_od) / 2,
        "dimensions": asdict(fit),
        "source_sha256": digest,
        "parameters_sha256": params,
        "collision_count": count,
        "columns": ["gap_capped_at_1mm", "overlap_mm3"],
        "samples": rows,
    }


def display_mesh(part):
    group, color, solid = part
    mesh = solid.to_mesh()
    return {
        "group": group,
        "color": color,
        "xyz": mesh.vert_properties[:, :3].astype(float).round(5).tolist(),
        "triangles": mesh.tri_verts.tolist(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE.parent / "runs" / "ankle")
    parser.add_argument("--dimensions", type=Path, help="JSON overrides in millimetres")
    args = parser.parse_args()
    overrides = json.loads(args.dimensions.read_text()) if args.dimensions else {}
    fit = Fit(**overrides)
    parts = assembly(fit)
    report = analyze(parts, fit)
    data = {k: display_mesh(v) for k, v in parts.items()}
    html = (HERE / "ankle.html").read_text(encoding="utf-8")
    html = html.replace("__PARTS__", json.dumps(data, separators=(",", ":")))
    html = html.replace("__REPORT__", json.dumps(report))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.out / "index.html").write_text(html, encoding="utf-8")
    print(
        f"PROXY · {len(parts)} parts · {report['collision_count']}/{len(report['samples'])}"
        f" poses overlap · manufacturing blocked · {args.out / 'index.html'}"
    )
    return int(report["collision_count"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
