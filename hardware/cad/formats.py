"""Write trial-only CAD, STL and plain Core 3MF. No printer profiles or G-code."""

import io
import zipfile

import numpy as np
import trimesh

from hardware.cad.common import direction

LICENSE = "CC BY-NC-SA 4.0 · Microban by Marc Duclusaud © 2026 · microban-zero adaptation"
BED = 180
GAP = 6


def orient(source, up):
    """Use proper rotations only. The original assembly stays in torso coordinates."""
    z = direction(up)
    x = direction("y" if z[0] else "x")
    mesh = source.copy()
    mesh.vertices = mesh.vertices @ np.array([x, np.cross(z, x), z]).T
    if mesh.extents[1] > mesh.extents[0]:
        mesh.vertices = mesh.vertices @ np.array([[0, 1, 0], [-1, 0, 0], [0, 0, 1]])
    mesh.apply_translation(-mesh.bounds[0])
    return mesh


def pack(objects):
    """Shelf packing of separate AABBs with a fixed perimeter and interpart gap."""
    pages, shelves = [], []
    for name in sorted(objects, key=lambda k: -objects[k].extents[1]):
        w, h, _ = objects[name].extents
        if max(w, h) > BED - 2 * GAP:
            raise ValueError(f"{name} too large for the {BED} mm plate")
        for shelf in shelves:
            if shelf[0] + w <= BED - GAP and h <= shelf[2]:
                break
        else:
            y = shelves[-1][1] + shelves[-1][2] + GAP if shelves else GAP
            if not pages or y + h > BED - GAP:
                pages.append([])
                y = GAP
            shelf = [GAP, y, h, len(pages) - 1]
            shelves.append(shelf)
        x, y, _, page = shelf
        shelf[0] += w + GAP
        pages[page].append((name, x, y, w, h))
    return pages


def write_plate(path, layout, objects):
    """Each part gets an independent object, already placed in printer coordinates."""
    rows = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">',
        '<metadata name="Title">microban-zero · TRIAL FIT ONLY</metadata>',
        f'<metadata name="Copyright">{LICENSE}</metadata><resources>',
    ]
    build = []
    occupied = []
    for index, (name, left, top, width, height) in enumerate(layout, 1):
        if any(
            x + w + GAP > left + 1e-5
            and left + width + GAP > x + 1e-5
            and y + h + GAP > top + 1e-5
            and top + height + GAP > y + 1e-5
            for x, y, w, h in occupied
        ):
            raise ValueError(f"{name} overlaps another part on {path}")
        occupied.append((left, top, width, height))
        obj = objects[name]
        rows.append(f'<object id="{index}" type="model" name="{name}"><mesh><vertices>')
        rows.extend(f'<vertex x="{x:.6f}" y="{y:.6f}" z="{z:.6f}"/>' for x, y, z in obj.vertices)
        rows.append("</vertices><triangles>")
        rows.extend(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in obj.faces)
        rows.append("</triangles></mesh></object>")
        build.append(
            f'<item objectid="{index}" transform="1 0 0 0 1 0 0 0 1 {left:.6f} {top:.6f} 0"/>'
        )
    rows.extend(["</resources><build>", *build, "</build></model>"])
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>',
        )
        archive.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="r1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
        )
        archive.writestr("3D/3dmodel.model", "".join(rows))


def write_part(root, name, part, obj):
    """STEP retains global origin. STL is an independent bed-aligned solid in mm."""
    cad = root / "step" / (name + ".step")
    part.shape.exportStep(str(cad))
    stl = root / "stl" / (name + ".stl")
    obj.export(stl)
    reopened = trimesh.load_mesh(io.BytesIO(stl.read_bytes()), file_type="stl")
    volume = part.shape.Volume()
    if (
        not reopened.is_volume
        or not np.isclose(reopened.volume, volume, rtol=0.005)
        or not np.allclose(reopened.bounds[0], 0, atol=1e-5)
    ):
        raise ValueError(f"STL verification failed for {name}, {volume}, {reopened.volume}")
    return dict(
        note=part.note,
        link=part.link,
        up=part.up,
        print_xyz_mm=obj.extents.round(3).tolist(),
        solid_mm3=round(volume, 3),
        triangles=len(obj.faces),
    )


def kit_files(root, printed, meshes):
    for folder in ("step", "stl", "3mf"):
        (root / folder).mkdir(exist_ok=True)
    items = {name: orient(meshes[name], part.up) for name, part in printed.items()}
    record = {name: write_part(root, name, printed[name], obj) for name, obj in items.items()}
    for first, prefix in [(True, "00_gauges"), (False, "trial")]:
        group = {n: m for n, m in items.items() if n.startswith("gauge_") == first}
        for number, layout in enumerate(pack(group), 1):
            plate = f"{prefix}_{number:02}.3mf"
            write_plate(root / "3mf" / plate, layout, items)
            for name, *_ in layout:
                record[name]["plate"] = plate
    return record
