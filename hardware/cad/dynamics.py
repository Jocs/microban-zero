# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["cadquery==2.6.1", "cadquery-ocp==7.8.1.1.post1", "numpy==2.3.5",
#                 "trimesh==4.9.0", "manifold3d==3.3.2"]
# ///
"""Generate neutral-frame simulation meshes and estimated spatial inertias from the trial CAD."""

import argparse
import hashlib
import json
import math
import tempfile
from pathlib import Path

import numpy as np

from hardware.cad.fingerprint import geometry_id
from hardware.compare import HERE

# Provisional mass budgets, not a calibration. Each includes its subcomponents.
DEFAULTS = {
    "print_density_g_cm3": 0.9,
    "servo_g": 21,
    "disc_g": 0.5,
    "zero_g": 20,
    "c1_g": 16,
    "battery_g": 95,
    "bms_g": 5,
    "switch_g": 3,
    "board_screws_g": 2,
    "wires_g": 20,
}
INERTIA_INDEX = ((0, 1, 2, 0, 0, 1), (0, 1, 2, 1, 2, 2))


def budgets(path):
    values = json.loads(path.read_text()) if path else {}
    if not isinstance(values, dict) or values.keys() - DEFAULTS.keys():
        raise ValueError(f"Expected a JSON object with keys from {list(DEFAULTS)}")
    m = DEFAULTS | values
    if not all(type(v) in (float, int) and math.isfinite(v) and v > 0 for v in m.values()):
        raise ValueError("All masses and density must be positive finite numbers")
    if m["servo_g"] <= 2 * m["disc_g"]:
        raise ValueError("servo_g includes both discs and must leave positive housing mass")
    return m


def category(name, part):
    if part.up:
        return "print", "print_density_g_cm3"
    for prefixes, kind, key in (
        (("hd_",), "housing", "servo_g"),
        (("drive_", "idler_"), "disc", "disc_g"),
        (("radxa_", "zero_"), "board", "zero_g"),
        (("pollen_", "c1_", "pins_"), "board", "c1_g"),
        (("lead_space_", "wire_", "j14_ttl_"), "wire", "wires_g"),
        (("board_screw_",), "hardware", "board_screws_g"),
        (("battery_",), "battery", "battery_g"),
        (("bms_",), "hardware", "bms_g"),
        (("switch_",), "hardware", "switch_g"),
    ):
        if name.startswith(prefixes):
            return kind, key
    raise ValueError(f"Missing mass assignment for {name}")


def contact_hulls(name, obj):
    """Keep open forks open. Partition the CAD before taking small convex contact hulls."""
    from hardware.cad.check import manifold

    x, y, z = np.eye(3)
    solid = manifold(obj, name)
    lo, hi = obj.bounds
    if name.endswith(("_hip", "_foot")):
        # Base plate, then front and rear ears on opposite sides of the roll shaft.
        if name.endswith("_foot"):
            ears, base = solid.split_by_plane(z, lo[2] + 5.25)
            regions = [base]
        else:
            base, rest = solid.split_by_plane(z, hi[2] - 4.05)
            web, ears = rest.split_by_plane(z, hi[2] - 10.5)
            # The upper web straddles the circular boss and the narrower tab.
            regions = [base, *web.split_by_plane(x, 17.5)]
        regions.extend(ears.split_by_plane(x, (lo[0] + hi[0]) / 2))
    else:
        # Separate both cheeks of the pitch fork and the tapered middle section.
        regions = []
        for rail in solid.split_by_plane(y, (lo[1] + hi[1]) / 2):
            top, rest = rail.split_by_plane(z, hi[2] - 19)
            middle, bottom = rest.split_by_plane(z, lo[2] + 19)
            regions.extend([top, middle, bottom])
    if not math.isclose(sum(r.volume() for r in regions), solid.volume(), rel_tol=1e-6):
        raise ValueError(f"Bad collision decomposition: {name}")
    hulls = []
    for region in regions:
        for piece in region.decompose():
            vertices = piece.hull().simplify(0.015).to_mesh64().vert_properties[:, :3]
            if len(vertices) < 4:
                raise ValueError(f"Degenerate contact hull: {name}")
            hulls.append(" ".join(f"{v:.8g}" for v in np.unique(vertices, axis=0).flat))
    return hulls


def part_records(kit, meshes, settings, directory):
    groups = {name: category(name, part) for name, part in kit.parts.items()}
    volumes = {key: 0.0 for key in settings}
    for name, (_, key) in groups.items():
        volumes[key] += meshes[name].volume
    if min(volumes.values()) <= 0:
        raise ValueError("Missing components for one or more mass budgets")
    parts = {}
    for name, (kind, key) in groups.items():
        obj = meshes[name]
        if kind == "print":
            grams = obj.volume * settings[key] / 1000
        elif kind == "housing":
            grams = settings[key] - 2 * settings["disc_g"]
        elif kind == "disc":
            grams = settings[key]
        else:
            grams = settings[key] * obj.volume / volumes[key]
        kg = grams / 1000
        # Trimesh provides inertia about the COM with unit density in mm coordinates.
        inertia = obj.moment_inertia * (kg / obj.volume * 1e-6)
        filename = f"meshes/{name}.stl"
        data = obj.export(file_type="stl")
        header = b"Microban Zero | Marc Duclusaud 2026 | CC BY-NC-SA 4.0 | torso mm | simulation"
        data = header.ljust(80, b" ") + data[80:]
        (directory / filename).write_bytes(data)
        parts[name] = dict(
            mesh=filename,
            sha256=hashlib.sha256(data).hexdigest(),
            link=kit.parts[name].link,
            kind=kind,
            budget=key,
            volume_mm3=round(obj.volume, 6),
            mass_kg=round(kg, 13),
            com_m=(obj.center_mass * 0.001).round(12).tolist(),
            inertia_kg_m2=inertia[INERTIA_INDEX].round(17).tolist(),
            bounds_m=(obj.bounds * 0.001).round(10).tolist(),
        )
        if name.endswith(("_hip", "_foot", "_femur", "_tibia")):
            parts[name]["hulls_mm"] = contact_hulls(name, obj)
        if name in ("left_foot", "right_foot"):
            bottom = obj.vertices[obj.vertices[:, 2] == obj.bounds[0, 2]]
            if len(bottom) != 8:
                raise ValueError(f"Recheck the original Microban sole outline on {name}")
            x, y = (bottom[:, :2] - bottom[:, :2].mean(axis=0)).T
            order = np.argsort(np.arctan2(y, x))
            parts[name]["sole_outline_m"] = (bottom[order] * 0.001).round(10).tolist()
    return parts


def aggregate(pieces):
    mass = sum(p["mass_kg"] for p in pieces)
    com = sum(np.array(p["com_m"]) * p["mass_kg"] for p in pieces) / mass
    total = np.zeros((3, 3))
    for p in pieces:
        offset = p["com_m"] - com
        xx, yy, zz, xy, xz, yz = p["inertia_kg_m2"]
        total += np.array([[xx, xy, xz], [xy, yy, yz], [xz, yz, zz]])
        total += p["mass_kg"] * (offset @ offset * np.eye(3) - np.outer(offset, offset))
    a, b, c = np.linalg.eigvalsh(total)
    if not 0 < a <= b <= c < a + b:
        raise ValueError(f"Invalid principal moments {a}, {b}, {c}")
    return dict(
        mass_kg=round(mass, 13),
        com_m=com.round(12).tolist(),
        inertia_kg_m2=total[INERTIA_INDEX].round(17).tolist(),
    )


def generate(directory, chain, params, settings):
    from hardware.cad import build, check, formats

    kit = build.make_kit(params)
    axes = check.axes(kit, chain)
    meshes = {name: check.mesh(part.shape, name) for name, part in kit.parts.items()}
    (directory / "meshes").mkdir()
    parts = part_records(kit, meshes, settings, directory)
    links = {"torso": dict(parent=None, origin_m=[0, 0, 0], axis=None)}
    for parent, name, *_ in chain.values():
        if name not in axes:  # URDF's four fixed indicator frames carry no CAD parts.
            continue
        row = axes[name]
        links[name] = dict(
            parent="torso" if parent == "trunk" else chain[parent][1],
            origin_m=(np.array(row["center"]) * 0.001).round(12).tolist(),
            axis=np.rint(row["urdf_axis"]).astype(int).tolist(),
        )
    if {p["link"] for p in parts.values()} != links.keys():
        raise ValueError("CAD and URDF link sets differ")
    for name, link in links.items():
        link.update(aggregate([p for p in parts.values() if p["link"] == name]))
    dimensions = build.dimensions(params)
    result = dict(
        version=1,
        status="ESTIMATED",
        hardware="NOT_RUN",
        license=formats.LICENSE,
        upstream=json.loads((HERE / "sources.json").read_text())["Rhoban/microban"]["commit"],
        dimensions=dimensions,
        geometry_id=geometry_id(dimensions),
        mass_settings=settings,
        frame="torso_zero",
        mesh_unit="mm",
        imu_m=parts["c1_u11"]["com_m"],
        assembly=aggregate(list(parts.values())),
        links=links,
        parts=parts,
    )
    build.write_json(directory / "parts.json", result)
    print(f"{len(links)} links · {len(parts)} meshes · {result['assembly']['mass_kg']:.6f} kg EST")


def main():
    from hardware.cad import build, check, original

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Fetch missing pinned STEP and URDF")
    parser.add_argument("--dimensions", type=Path, help="Same mm overrides as make cad")
    parser.add_argument("--mass", type=Path, help="JSON overrides for nominal mass budgets")
    parser.add_argument("--out", type=Path, default=check.ROOT / "runs/dynamics")
    args = parser.parse_args()
    settings = budgets(args.mass)
    params = build.parameters(args.dimensions)
    chain = check.tree(args.fetch)
    original.source(args.fetch)
    dest = args.out
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        staging = Path(tmp)
        generate(staging, chain, params, settings)
        (dest / "meshes").mkdir(exist_ok=True)
        for path in (staging / "meshes").iterdir():
            path.replace(dest / "meshes" / path.name)
        (staging / "parts.json").replace(dest / "parts.json")
    print(dest.resolve())


if __name__ == "__main__":
    main()
