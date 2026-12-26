"""Check the new solids in the original mechanism's coordinate system, in mm."""

import json
from itertools import product

import manifold3d as mf
import numpy as np
import trimesh

from hardware.cad.common import direction
from hardware.compare import HERE, verified_files
from hardware.kinematics import fk, mirrored, parse_tree, rotation

ROOT = HERE.parent
LIMITS = {r["name"]: r for r in json.loads((ROOT / "configs/joints.json").read_text())}
VOLUME_TOL = 0.001  # mm^3; excludes numerical slivers, not a physical fit allowance.


def tree(fetch=False):
    (path,) = verified_files(ROOT / "local/mech", fetch, ("robot.urdf",))
    return parse_tree(path)


def axes(kit, chain, *, partial=False):
    anchors, vectors, _ = fk(chain, {})
    if not partial and kit.motors.keys() != LIMITS.keys():
        raise ValueError("HD-1910 placements do not match the 19 axes in configs/joints.json")
    rows = {}
    for name, motor in kit.motors.items():
        base = next(parent for parent, key, *_ in chain.values() if key == name)
        parent = "torso" if base == "trunk" else chain[base][1]
        if {motor["link"], motor["shaft"]} != {parent, name}:
            raise ValueError(f"{name}: expected shell/disc on {parent} and {name}, got {motor}")
        delta = np.array(motor["center"]) - anchors[name]
        axis = vectors[name]
        off = float(np.linalg.norm(np.cross(delta, axis)))
        if abs(axis @ direction(motor["axis"])) < 0.99999 or off > 0.01:
            raise ValueError(
                f"{name} disagrees with the original joint axis by {off:.4f} mm or direction"
            )
        rows[name] = dict(
            motor,
            radial_error_mm=round(off, 6),
            urdf_axis=axis.round(7).tolist(),
            urdf_anchor_mm=anchors[name].round(5).tolist(),
        )
    return rows


def mesh(shape, name):
    # Round vertex coordinates before indexing to weld the seams of adjoining CAD faces.
    vertices, triangles = shape.tessellate(0.025, 0.18)
    xyz = np.round(np.array([v.toTuple() for v in vertices]), 6)
    result = trimesh.Trimesh(vertices=xyz, faces=triangles, process=True)
    # The upstream chest and radius have seam triangles with coincident vertices.
    # Drop only duplicate/degenerate faces. Never fill holes in a printable solid.
    result.update_faces(result.unique_faces() & result.nondegenerate_faces())
    result.remove_unreferenced_vertices()
    if not result.is_volume:
        raise ValueError(f"{name}: non-watertight or inconsistent tessellation")
    return result


def poses():
    yield "neutral", {}
    yield "squat", mirrored({"hip_pitch": -0.19, "knee": 0.38, "ankle_pitch": -0.19})
    yield (
        "compound",
        mirrored(
            {
                "hip_yaw": 0.1,
                "hip_roll": 0.12,
                "hip_pitch": -0.18,
                "knee": 0.32,
                "ankle_pitch": -0.12,
                "ankle_roll": -0.08,
                "shoulder_pitch": 0.2,
                "shoulder_roll": 0.15,
                "elbow": -0.15,
            }
        ),
    )
    for pitch, roll in product(range(-20, 21, 5), repeat=2):
        if pitch or roll:
            yield (
                f"ankles_{pitch}_{roll}",
                mirrored({"ankle_pitch": np.deg2rad(pitch), "ankle_roll": np.deg2rad(roll)}),
            )
    for name, row in LIMITS.items():
        for limit in ("lower", "upper"):
            if row[limit]:
                yield name + "_" + limit, {name: row[limit]}


def transforms(chain, angles, motors):
    """Use the URDF hierarchy and signs, rotating about the *actual* CAD shaft lines.

    The published URDF has rounded RPY fields. Applying those directly can skew
    flat, contacting CAD interfaces by microns. axes() checks the two lines first.
    """
    anchors, vectors, _ = fk(chain, {})
    result = {"torso": np.eye(4)}

    def solve(child):
        if child == "trunk":
            return result["torso"]
        parent, key, *_ = chain[child]
        if key not in result:
            delta = np.eye(4)
            if angle := angles.get(key, 0):
                origin = np.array(motors[key]["center"]) if key in motors else anchors[key]
                axis = vectors[key].round()
                delta[:3, :3] = rotation(axis, angle)
                delta[:3, 3] = origin - delta[:3, :3] @ origin
            result[key] = solve(parent) @ delta
        return result[key]

    for child in chain:
        solve(child)
    return result


def manifold(obj, name):
    body = mf.Manifold(
        mf.Mesh64(
            np.ascontiguousarray(obj.vertices, float),
            np.ascontiguousarray(obj.faces, np.uint64),
        )
    )
    if body.status() != mf.Error.NoError:
        raise ValueError(f"{name}: invalid surface for interference check")
    return body


def intersection(a, b, label):
    overlap = a ^ b
    if overlap.status() != mf.Error.NoError:
        raise ValueError(f"Boolean failed {label}")
    return abs(overlap.volume())


def collision_query(kit, chain, meshes):
    """Return a query that reuses the solids and cache for all sampled angles."""
    bodies = {n: manifold(obj, n) for n, obj in meshes.items()}
    bounds = {n: obj.bounds for n, obj in meshes.items()}
    names = list(meshes)
    centers = np.array([bounds[n].mean(axis=0) for n in names])
    radii = np.array([np.diff(bounds[n], axis=0)[0] / 2 for n in names])
    cache = {}

    def query(angles):
        moves = transforms(chain, angles, kit.motors)
        transforms_by_part = np.array([moves[kit.parts[n].link] for n in names])
        m = transforms_by_part[:, :3, :3]
        mid = np.einsum("ijk,ik->ij", m, centers) + transforms_by_part[:, :3, 3]
        half = np.einsum("ijk,ik->ij", abs(m), radii)
        span = half[:, None, :] + half - abs(mid[:, None, :] - mid)
        hits = []
        for i, j in zip(*np.triu(np.all(span > 1e-6, axis=2), k=1).nonzero(), strict=True):
            a, b = names[i], names[j]
            relative = np.linalg.inv(transforms_by_part[i]) @ transforms_by_part[j]
            key = (a, b, tuple(relative[:3].round(7).flat))
            if key not in cache:
                # Reject new AABB pairs caused only by a shared rigid rotation.
                r = relative[:3, :3]
                separation = abs(centers[i] - (r @ centers[j] + relative[:3, 3]))
                if np.any(separation >= radii[i] + abs(r) @ radii[j] - 1e-6):
                    cache[key] = 0
                else:
                    moving = bodies[b].transform(relative[:3])
                    cache[key] = intersection(bodies[a], moving, f"{a}/{b}")
            volume = cache[key]
            if volume > VOLUME_TOL:
                hits.append([a, b, round(volume, 5)])
        return hits

    return query


def collisions(kit, chain, meshes, samples=None):
    query = collision_query(kit, chain, meshes)
    return [
        {"pose": label, "angles_rad": angles, "overlaps_mm3": query(angles)}
        for label, angles in (poses() if samples is None else samples)
    ]
