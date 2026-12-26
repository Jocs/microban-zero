# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["cadquery-ocp==7.8.1.1.post1", "numpy==2.3.5"]
# ///
"""Check only the mechanical interface of the pinned, ambiguously named STEP."""

import argparse
import hashlib
import json
import math
import re
import sys
from datetime import UTC, datetime
from importlib.metadata import version
from itertools import product
from pathlib import Path

import numpy as np

from hardware.ankle import Fit, pattern
from hardware.compare import HERE, verified_files

# Transcribed independently of the STEP from the HD drawing (A/0, §9).
MODEL = "HD-1910-C001"
HD = {
    "case_xyz_mm": [34, 20, 23],  # length, width, thickness at the four mounting holes
    "shaft_to_near_edge_mm": 9.5,
    "bolt_spacing_xy_mm": [30, 16],
    "case_hole_diameter_mm": 1.6,
    "front_rear_faces_mm": 29,  # single distance across the two mating faces
    "disc_od_mm": 16,
    "disc_pcd_mm": 12,
    "disc_hole_diameter_mm": 1.6,
    "disc_hole_count": 8,
}
CAD_EPS = 0.02  # mm, a numerical drawing comparison, not a manufacturing tolerance


def layout():
    """Nominal XY hole coordinates in the supplier's frame, shaft at (0, 0)."""
    length, _, _ = HD["case_xyz_mm"]
    span, width = HD["bolt_spacing_xy_mm"]
    near = HD["shaft_to_near_edge_mm"] - (length - span) / 2
    case = list(product((-width / 2, width / 2), (near, near - span)))
    return {"case": case, "disc": pattern(HD["disc_pcd_mm"])}


def check_holes(holes):
    """Match each opening once per face. A mean radius cannot detect angular errors."""
    errors = {}
    for kind, points in layout().items():
        for side in ("front", "rear"):
            key = f"{side}_{kind}"
            actual = np.asarray(holes[key])
            if actual.shape != (len(points), 3) or not np.isfinite(actual).all():
                raise ValueError(f"{key} 孔数或数据错误")
            distances = np.linalg.norm(actual[:, None, :2] - points, axis=2)
            if len(set(distances.argmin(axis=1))) != len(points):
                raise ValueError(f"{key} 重复或缺失孔位")
            errors[key] = {
                "center": round(float(distances.min(axis=1).max()), 6),
                "diameter": round(
                    float(abs(actual[:, 2] - HD[kind + "_hole_diameter_mm"]).max()), 6
                ),
            }
    return errors


def inspect_step(path):
    """Use the front (+Z) and rear (-Z) openings, not the bearing boss, as case datums."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBndLib import BRepBndLib
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    def bounds(obj):
        box = Bnd_Box()
        BRepBndLib.AddOptimal_s(obj, box, False, False)
        return np.array(box.Get()).reshape(2, 3)

    def explore(obj, kind):
        it = TopExp_Explorer(obj, kind)
        while it.More():
            yield it.Current()
            it.Next()

    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone or not reader.TransferRoots():
        raise ValueError("STEP 解码失败")
    shape = reader.OneShape()
    parts = list(explore(shape, TopAbs_SOLID))
    if len(parts) != 14:
        raise ValueError("STEP 结构改变，需重新确定安装基准")
    low, high = bounds(shape)
    holes, ends, heads, discs = {}, {}, {}, {}
    for part in parts:
        box = bounds(part)
        side, end = ("front", 1) if box[:, 2].mean() > 0 else ("rear", 0)
        if abs(box[end, 2] - (high if end else low)[2]) < 1e-5:
            heads[side] = float(np.ptp(box[:, :2], axis=0).max())
        # STEP splits cylindrical faces into arcs. Deduplicate by axis and diameter.
        openings = {}
        for face in explore(part, TopAbs_FACE):
            if face.Orientation() != TopAbs_REVERSED:
                continue
            surf = BRepAdaptor_Surface(TopoDS.Face_s(face))
            if surf.GetType() != GeomAbs_Cylinder:
                continue
            cyl = surf.Cylinder()
            x, y, _ = cyl.Location().Coord()
            diameter = cyl.Radius() * 2
            if abs(cyl.Axis().Direction().Z()) < 0.999999 or abs(diameter - 1.6) > 0.05:
                continue
            coord = tuple(round(v, 6) for v in (x, y, diameter))
            openings[coord] = bounds(face)[end, 2]
        if not openings:
            continue
        kind = "disc" if np.ptp(box[:, 1]) < 20 else "case"
        label = f"{side}_{kind}"
        if label in holes or np.ptp(list(openings.values())) > CAD_EPS:
            raise ValueError(f"{label} 安装面不唯一")
        holes[label] = sorted(openings)
        ends[label] = round(float(np.mean(list(openings.values()))), 5)
        if kind == "disc":
            discs[side] = np.ptp(box[:, :2], axis=0).round(5).tolist()

    return {
        "case_xyz_mm": [
            round(float(v), 5)
            for v in (high[1] - low[1], high[0] - low[0], ends["front_case"] - ends["rear_case"])
        ],
        "shaft_to_near_edge_mm": round(float(high[1]), 5),
        "disc_od_xy_mm": discs,
        "front_rear_faces_mm": ends["front_disc"] - ends["rear_disc"],
        "holes_xy_d_mm": holes,
        "axial_datums_mm": ends,
        "front_rear_screw_head_od_mm": [round(heads[k], 5) for k in ("front", "rear")],
        "front_rear_screw_protrusion_mm": [
            round(float(high[2] - ends["front_disc"]), 5),
            round(float(ends["rear_disc"] - low[2]), 5),
        ],
        "width_with_center_screws_mm": round(float(high[2] - low[2]), 5),
    }


def review(cad):
    errors = check_holes(cad["holes_xy_d_mm"])
    dims = ("case_xyz_mm", "shaft_to_near_edge_mm", "front_rear_faces_mm")
    checks = {k: bool(np.allclose(cad[k], HD[k], atol=CAD_EPS, rtol=0)) for k in dims}
    for side in ("front", "rear"):
        checks[side + "_disc"] = bool(
            np.allclose(cad["disc_od_xy_mm"][side], HD["disc_od_mm"], atol=CAD_EPS, rtol=0)
        )
    checks["holes"] = all(max(e.values()) <= CAD_EPS for e in errors.values())
    fit = Fit()
    checks["screw_envelope"] = bool(
        np.allclose(
            cad["front_rear_screw_protrusion_mm"], [fit.front_projection, fit.rear_projection]
        )
        and np.allclose(cad["front_rear_screw_head_od_mm"], fit.head_od)
        and np.isclose(cad["width_with_center_screws_mm"], fit.installed_span)
    )
    return {"checks": checks, "max_hole_error_mm": errors}


def screen_sample(sample):
    """Screen one operator record against the drawing. Never authorize manufacture."""
    values = sample.get("servo")
    if not isinstance(values, dict) or values.get("model") != MODEL:
        raise ValueError(f"缺少舵机铭牌或型号不是 {MODEL}")
    for record, key in [(sample, "sample_id"), (values, "batch")]:
        if not isinstance(record.get(key), str) or not record[key].strip():
            raise ValueError(f"缺少 {key}")

    def read(key, size=None):
        v = values.get(key)
        group = [v] if size is None else v
        if (
            not isinstance(group, list)
            or len(group) != (size or 1)
            or any(
                type(x) not in (float, int) or not math.isfinite(x) or not 0 < x < 200
                for x in group
            )
        ):
            raise ValueError(f"请复核 {key} 的数量、单位和正值")
        return v

    mismatches = []
    for key, nominal in HD.items():
        actual = read(key, len(nominal) if isinstance(nominal, list) else None)
        # Screening band for nominal dimensions only, not a fit or thread specification.
        tol = 0 if key == "disc_hole_count" else 0.2
        if np.max(abs(np.subtract(actual, nominal))) > tol + 1e-9:
            mismatches.append(key)
    heads = read("front_rear_screw_head_od_mm", 2)
    projections = read("front_rear_screw_protrusion_mm", 2)
    width = read("width_with_center_screws_mm")
    face_span = values["front_rear_faces_mm"]
    inferred_width = face_span + sum(projections)
    if abs(width - inferred_width) > 0.2 + 1e-9:
        mismatches.append("inconsistent_total_width")
    fit = Fit()
    gap = round((fit.center_clearance - max(heads)) / 2, 4)
    if gap <= 0:
        mismatches.append("head_interference")
    if (
        max(width, inferred_width) > fit.installed_span + 1e-9
        or max(heads) > fit.head_od
        or face_span / 2 + projections[0] > fit.face_span / 2 + fit.front_projection + 1e-9
        or face_span / 2 + projections[1] > fit.face_span / 2 + fit.rear_projection + 1e-9
    ):
        mismatches.append("exceeds_proxy_envelope")
    return {
        "source": "operator_record",
        "sample_id": sample["sample_id"],
        "result": "FAIL" if mismatches else "PASS",
        "review": mismatches,
        "inferred_width_mm": round(inferred_width, 4),
        "radial_head_clearance_mm": gap,
    }


def gauge(report):
    """Render nominal HD outlines from the dimension sheet, never from the STEP."""
    marks = []
    for kind, centers in layout().items():
        radius = HD[kind + "_hole_diameter_mm"] / 2
        for x, y in centers:
            marks.append(f'<circle cx="{y:.4f}" cy="{x:.4f}" r="{radius}"/>')
    page = (HERE / "servo.html").read_text()
    return (
        page.replace("__BORES__", "".join(marks))
        .replace("__RESULT__", report["geometry"])
        .replace("__SAMPLE__", report.get("sample_screen", {}).get("result", "未提供样件记录"))
        .replace("__INTERNAL__", report["internal_name"])
        .replace(
            "__DEVIATION__", str(max(e["center"] for e in report["max_hole_error_mm"].values()))
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--out", type=Path, default=Path("runs/servo"))
    parser.add_argument("--sample", type=Path, help="复核一份本地样件记录，结果单列")
    args = parser.parse_args()
    files = list(
        verified_files(
            HERE.parent / "local/mech",
            args.fetch,
            (".stp", ".pdf", "/drawing.webp", "/manifest.json"),
        )
    )
    (step,) = (p for p in files if p.suffix == ".stp")
    (manifest,) = (json.loads(p.read_text()) for p in files if p.name == "manifest.json")
    (cad,) = (item for item in manifest["assets"] if item["kind"] == "cad")
    if manifest["model_name"] != MODEL or Path(cad["path"]).name != step.name:
        raise ValueError("资料清单与目标型号不符")
    src = step.read_text(encoding="latin1")
    header = re.search(r"FILE_NAME\('([^']+)'", src)
    if not header or f"PRODUCT('{header[1]}'" not in src:
        raise ValueError("STEP 内部产品名改变，重新核实装配版本")
    internal = header[1]
    actual = inspect_step(step)
    result = review(actual)
    ok = all(result["checks"].values())
    report = {
        "run_id": datetime.now(UTC).strftime("servo-%Y%m%dT%H%M%S%fZ"),
        "backend": "OpenCascade",
        "version": version("cadquery-ocp"),
        "timebase": "static",
        "seed": None,
        "scenario": "HD drawing vs pinned CAD mounting geometry only",
        "source_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
        "model": MODEL,
        "file_name": step.name,
        "internal_name": internal,
        "cad_revision": cad["revision"],
        "step_identity": "UNVERIFIED",
        "expected": HD,
        "cad_threshold_mm": CAD_EPS,
        "actual": actual,
        **result,
        "geometry": "PASS" if ok else "FAIL",
        "hardware": "NOT_RUN",
        "production_allowed": False,
        "evidence": ["summary.json", "index.html"],
    }
    if args.sample:
        raw = args.sample.read_bytes()
        record = json.loads(raw)
        if not isinstance(record, dict):
            raise ValueError("需要一份 measurements.template.json 格式的记录")
        report["sample_screen"] = screen_sample(record)
        report["sample_screen"]["sha256"] = hashlib.sha256(raw).hexdigest()
        print("样件记录初筛", report["sample_screen"])
        ok &= report["sample_screen"]["result"] == "PASS"
    report["result"] = "PASS" if ok else "FAIL"
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "index.html").write_text(gauge(report), encoding="utf-8")
    (args.out / "summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    )
    print(f"{report['result']} · {MODEL} / {internal} · 型号未确认，禁止投产 · {args.out}")
    return int(not ok)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, KeyError, ValueError) as exc:
        print(f"检查失败，请核对原件和尺寸 · {exc}", file=sys.stderr)
        sys.exit(2)
