# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["cadquery==2.6.1", "cadquery-ocp==7.8.1.1.post1", "numpy==2.3.5",
#                 "trimesh==4.9.0", "manifold3d==3.3.2"]
# ///
"""Rebuild the non-commercial Microban Zero trial kit. All dimensions are in mm."""

import argparse
import json
import math
import tempfile
from dataclasses import asdict
from pathlib import Path

import cadquery as cq

from hardware.cad import check, formats, gauges, legs, original, torso, upper
from hardware.cad.common import Fit, Kit
from hardware.cad.package import bundle
from hardware.compare import HERE

PARAMETERS = {"interface": Fit, "legs": legs.Params, "torso": torso.Params, "upper": upper.Params}
# Fit also serves the early ankle study. Its synthetic bridge and sole have no
# editable counterparts in the STEP-based kit.
PROXY_ONLY = {"roll_offset", "bridge_height", "sole_depth", "sole_length", "sole_width"}
TARGET = check.ROOT / "runs/cad"


def parameters(path):
    raw = json.loads(path.read_text()) if path else {}
    if not isinstance(raw, dict) or raw.keys() - PARAMETERS.keys():
        raise ValueError("Unknown section. Expected interface, legs, torso or upper")
    values = {}
    for name, cls in PARAMETERS.items():
        fields = raw.get(name, {})
        if not isinstance(fields, dict) or any(
            type(v) not in (int, float) or not math.isfinite(v) for v in fields.values()
        ):
            raise ValueError(f"Invalid mm dimension in {name}")
        if name == "interface" and PROXY_ONLY.intersection(fields):
            raise ValueError("Legacy ankle dimensions cannot move the original Microban sole")
        values[name] = cls(**fields)
    return values


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def make_kit(params):
    p = params["interface"]
    kit = Kit(p)
    for module in (legs, torso, upper):
        section = module.__name__.split(".")[-1]
        module.build(kit, p, params[section])
        print(f"CAD · {section} · {len(kit.parts)} shapes", flush=True)
    return kit


def bom(record):
    lines = [
        "# Microban Zero · 试印件清单",
        "",
        "**仅限断电试装，每行一件。** 先打 00 号量规盘。舵机、电路板、线材和紧固件另备。",
        "尺寸为 STL 在打印方向的包围盒，单位 mm。STEP 保留装配坐标。3MF 各物体已平铺，未包含打印机配置。",
        "",
        "| 盘号 | STL 与 STEP 同名 | 说明 | 长 × 宽 × 高 |",
        "|---|---|---|---|",
    ]
    for name, row in sorted(record.items(), key=lambda item: (item[1]["plate"], item[0])):
        dims = " × ".join(f"{n:.2f}" for n in row["print_xyz_mm"])
        page = row["plate"]
        lines.append(
            f"| [{page[:-4]}](3mf/{page}) | [{name}](stl/{name}.stl) | {row['note']} | {dims} |"
        )
    return "\n".join(lines + ["", formats.LICENSE, ""])


def dimensions(params):
    values = {k: asdict(v) for k, v in params.items()}
    for key in PROXY_ONLY:
        del values["interface"][key]
    return values


def generate(root, params, chain, only_gauges):
    write_json(root / "dimensions.json", dimensions(params))
    kit = Kit(params["interface"]) if only_gauges else make_kit(params)
    placements = check.axes(kit, chain) if not only_gauges else {}
    models = {k: check.mesh(v.shape, k) for k, v in kit.parts.items()}
    print(f"Meshed {len(models)} solids and envelopes", flush=True)
    samples = check.collisions(kit, chain, models) if models else []
    blocked = [r for r in samples if r["overlaps_mm3"]]
    report = dict(
        stage="TRIAL_ONLY",
        production_allowed=False,
        hardware="NOT_RUN",
        upstream=json.loads((HERE / "sources.json").read_text())["Rhoban/microban"]["commit"],
        unit="mm",
        original_parts=original.changes(models),
        axes=placements,
        overlap_threshold_mm3=check.VOLUME_TOL,
        poses_checked=len(samples),
        poses_with_overlap=len(blocked),
        samples=samples,
    )
    write_json(root / "inspection.json", report)
    if any(r["overlaps_mm3"] for r in samples[:3]):
        raise ValueError(f"Nominal fit failed. First collision: {blocked[0]}")
    if samples:
        from hardware.cad.viewer import color, preview

        assembly = cq.Assembly(name="microban_zero_trial")
        for name, part in kit.parts.items():
            rgb = color(name, part)
            assembly.add(part.shape, name=name, color=cq.Color(*(c / 255 for c in rgb)))
        assembly.export(str(root / "assembly.step"))
        preview(root, kit, models, chain, report)
    tools = Kit(params["interface"])
    gauges.build(tools, params["interface"])
    models.update({k: check.mesh(v.shape, k) for k, v in tools.parts.items()})
    items = {k: v for k, v in kit.parts.items() if v.up} | tools.parts
    summary = formats.kit_files(root, items, models)
    write_json(root / "parts.json", summary)
    (root / "BOM.md").write_text(bom(summary))
    print(
        f"TRIAL_ONLY · {len(summary) - len(tools.parts)} parts + {len(tools.parts)} gauges · "
        f"{len(blocked)}/{len(samples)} poses with overlaps · hardware NOT_RUN"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fetch", action="store_true", help="按 SHA-256 下载缺失的原版 STEP 和 URDF"
    )
    parser.add_argument("--dimensions", type=Path, help="JSON 局部覆写，按模块分组")
    parser.add_argument("--gauges", action="store_true", help="只生成量规，不需要上游模型")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    dest = args.out or (TARGET.with_name("gauges") if args.gauges else TARGET)
    params = parameters(args.dimensions)
    chain = None if args.gauges else check.tree(args.fetch)
    if not args.gauges:
        original.source(args.fetch)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and (dest.is_symlink() or not (dest / ".trial-kit").is_file()):
        raise ValueError(f"Refusing to replace unrelated directory {dest}")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staging = Path(tmp) / "new"
        staging.mkdir()
        generate(staging, params, chain, args.gauges)
        bundle(staging)
        (staging / ".trial-kit").write_text("microban-zero generated trial kit\n")
        if dest.exists():
            dest.rename(Path(tmp) / "previous")
        try:
            staging.rename(dest)
        except OSError:
            if (Path(tmp) / "previous").exists():
                (Path(tmp) / "previous").rename(dest)
            raise
    print(dest.resolve())


if __name__ == "__main__":
    main()
