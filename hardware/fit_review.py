"""Cross-check a pinned URDF against proxy MJCF, then screen packaging in torso coordinates."""

import argparse
import json
import re
import xml.etree.ElementTree as ET

import mujoco as mj
import numpy as np

from mb.assets import ORIGIN
from mb.joints import NAMES, ROOT
from mb.records import metadata, save
from mb.sim import load_model

from .ankle import Fit
from .compare import HERE, verified_files
from .drawing import draw
from .hat_review import photo_estimate, production_check
from .mount import Profile

REFLECT = np.diag([1, -1, 1])
LEN_TOL_MM = 0.01
DIR_TOL = 5e-5
PROBES = {
    "zero": {},
    "squat": {"hip_pitch": -0.19, "knee": 0.38, "ankle_pitch": -0.19},
    "compound": {
        "hip_yaw": 0.1,
        "hip_roll": 0.12,
        "hip_pitch": -0.18,
        "knee": 0.32,
        "ankle_pitch": -0.12,
        "ankle_roll": -0.08,
        "shoulder_pitch": 0.2,
        "shoulder_roll": 0.15,
        "elbow": -0.15,
    },
}


def mirrored(left):
    angles = {}
    for name, value in left.items():
        angles["left_" + name] = value
        angles["right_" + name] = -value if name.endswith(("roll", "yaw")) else value
    return angles


def rotation(axis, angle):
    x, y, z = axis
    skew = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + np.sin(angle) * skew + (1 - np.cos(angle)) * (skew @ skew)


def parse_tree(urdf):
    tree = {}
    for joint in ET.parse(urdf).iter("joint"):
        node = joint.find("origin")
        x, y, z = np.fromstring(node.get("rpy"), sep=" ")
        rx, ry, rz = [rotation(a, b) for a, b in zip(np.eye(3), (x, y, z), strict=True)]
        tree[joint.find("child").get("link")] = (
            joint.find("parent").get("link"),
            joint.get("name"),
            np.fromstring(node.get("xyz"), sep=" ") * 1000,
            rz @ ry @ rx,
            np.fromstring(joint.find("axis").get("xyz"), sep=" "),
        )
    return tree


def fk(tree, angles):
    frames = {"trunk": (np.zeros(3), np.eye(3))}
    anchors, axes = {}, {}

    def solve(name):
        if name not in frames:
            parent, joint, offset, rest, axis = tree[name]
            origin, transform = solve(parent)
            point = origin + transform @ offset
            basis = transform @ rest
            anchors[joint], axes[joint] = point, basis @ axis
            frames[name] = point, basis @ rotation(axis, angles.get(joint, 0))
        return frames[name]

    for child in tree:
        solve(child)
    return anchors, axes, frames


def check_pose(model, state, tree, angles):
    anchors, axes, frames = fk(tree, angles)
    for name in NAMES:
        state.joint(name).qpos[0] = angles.get(name, 0)
    # Pure FK samples, never a controlled run or a locomotion test.
    mj.mj_forward(model, state)
    origin = state.body("torso").xpos
    offsets, lengths, directions, reflection = {}, [], [], []
    points = {}
    for name in NAMES:
        idx = model.joint(name).id
        xyz = (state.xanchor[idx] - origin) * 1000
        lengths.append(np.linalg.norm(anchors[name] - xyz))
        directions.append(np.linalg.norm(axes[name] - state.xaxis[idx]))
        points[name] = xyz.round(5).tolist()
        if name.startswith("left_"):
            other = name.replace("left_", "right_")
            delta = REFLECT @ anchors[name] - anchors[other]
            # Some joints use opposite ends of a shaft as their URDF origin.
            offsets[name] = round(float(axes[other] @ delta), 3)
            reflection.append(np.linalg.norm(np.cross(delta, axes[other])))
            axis_sign = -1 if name.endswith(("roll", "yaw")) else 1
            directions.append(np.linalg.norm(REFLECT @ axes[name] + axis_sign * axes[other]))
    for side in ("left", "right"):
        point, basis = frames[side + "_foot"]
        site = state.site(side + "_sole")
        xyz = (site.xpos - origin) * 1000
        lengths.append(np.linalg.norm(xyz - point))
        directions.append(np.linalg.norm(basis - site.xmat.reshape(3, 3)))
        points[side + "_sole"] = xyz.round(5).tolist()
    left, right = frames["left_foot"], frames["right_foot"]
    reflection.append(np.linalg.norm(REFLECT @ left[0] - right[0]))
    directions.append(np.linalg.norm(REFLECT @ left[1] @ REFLECT - right[1]))
    lengths.append(np.linalg.norm(frames["imu"][0] - 1000 * (state.site("imu").xpos - origin)))
    return {
        "q_rad": angles,
        "xyz_mm": points,
        "axis_offset_mm": offsets,
        "max_fk_mm": float(max(lengths)),
        "max_mirror_mm": float(max(reflection)),
        "max_direction_error": float(max(directions)),
    }


def hat_outline(pcb):
    text = pcb.read_text()
    edges = [s.split("\n\t)")[0] for s in text.split("\n\t(gr_")[1:]]
    edges = [s for s in edges if '(layer "Edge.Cuts")' in s]
    ends = re.findall(r"\((?:start|end) ([\d.]+) ([\d.]+)\)", "".join(edges))
    holes = re.findall(
        r'\(pad "MP" thru_hole circle\s+\(at ([\d.-]+) ([\d.-]+).*?\(drill ([\d.]+)\)', text, re.S
    )
    if len(ends) != 16 or len(holes) != 4:
        raise ValueError("Unexpected HAT PCB geometry")
    pads = np.array(holes, dtype=float)
    edge = np.array(ends, dtype=float)
    center = (edge.max(0) + edge.min(0)) / 2

    def placement(ref):
        footprint = next(
            f for f in text.split('(footprint "') if f'(property "Reference" "{ref}"' in f
        )
        match = re.search(r"\(at ([\d.]+) ([\d.]+) (-?[\d.]+)\)", footprint)
        if not match:
            raise ValueError(f"Missing KiCad placement {ref}")
        return np.array(match.groups(), dtype=float)

    j4 = placement("J4")
    # KiCad stores board locations with +y down. J4 is on B.Cu at -90 degrees.
    if j4[2] != -90:
        raise ValueError("Unexpected 40-pin connector orientation")
    mounts = j4[:2] - center + pads[:, :2] @ np.array([[0, 1], [-1, 0]])
    return {
        "mount_origin_mm": (center + mounts.mean(0)).round(5).tolist(),
        "outline_mm": np.ptp(edge, axis=0).round(3).tolist(),
        "mount_centers_mm": mounts.round(3).tolist(),
        "u11_from_center_mm": (placement("U11")[:2] - center).round(3).tolist(),
        "holes_mm": sorted(np.ptp(pads[:, :2], axis=0).round(3).tolist()),
        "drill_mm": float(pads[0, 2]),
    }


def bounds(model, state):
    """Neutral-pose visual mesh bounds, including the mesh compiler's rotation."""
    groups = {}
    for gid in range(model.ngeom):
        geom = model.geom(gid)
        if geom.type[0] != mj.mjtGeom.mjGEOM_MESH:
            continue
        mid = geom.dataid[0]
        name = model.mesh(mid).name.split("__")[0]
        a = model.mesh_vertadr[mid]
        verts = model.mesh_vert[a : a + model.mesh_vertnum[mid]]
        xyz = verts @ state.geom_xmat[gid].reshape(3, 3).T + state.geom_xpos[gid]
        xyz = (xyz - state.body("torso").xpos) * 1000
        group = (
            "torso_motor"
            if name.startswith("xl330") and model.body(geom.bodyid[0]).name == "torso"
            else name
        )
        groups.setdefault(group, []).append(np.stack([xyz.min(0), xyz.max(0)]).round(3))
    return groups


def margins(boxes, hat):
    motors = boxes["torso_motor"]
    hips = [m for m in motors if m[0, 2] < 1]
    shoulders = [m for m in motors if 50 < m[0, 2] < 60]
    neck = [m for m in motors if m[0, 2] > 90]
    if (len(hips), len(shoulders), len(neck)) != (2, 2, 1):
        raise ValueError("Unexpected torso motor placement")
    width = max(m[0, 1] for m in shoulders) - min(m[1, 1] for m in shoulders)
    low = max(m[1, 2] for m in hips)
    high = neck[0][0, 2]
    # Upper bound in projection only. The actual cavity, headers and leads are unknown.
    original = np.array([width, high - low])
    axial = np.array(
        [m[1, 1] - m[0, 1] for m in shoulders] + [m[1, 2] - m[0, 2] for m in hips + neck]
    )
    if not np.allclose(axial, axial[0], atol=0.02):
        raise ValueError("Inconsistent original shaft envelopes")
    stack = np.maximum([30, 65], hat["outline_mm"][::-1])
    stress = original - 2 * (Fit().installed_span - axial[0])

    def spans(values):
        return values.round(3).tolist()

    return {
        "original_yz_mm": spans(original),
        "stress_yz_mm": spans(stress),
        "center_z_mm": float((low + high) / 2),
        "stack_yz_mm": spans(stack),
        "stress_vertical_slack_mm": spans(stress - stack),
        "stress_horizontal_slack_mm": spans(stress - stack[::-1]),
        "battery_to_chest_outer_x_mm": round(
            float(boxes["chest"][0][1, 0] - boxes["battery"][0][1, 0]), 3
        ),
        "foot_gap_mm": float(
            max(m[0, 1] for m in boxes["foot"]) - min(m[1, 1] for m in boxes["foot"])
        ),
        "fit": "BLOCKED",
    }


def review(urdf, pcb):
    tree = parse_tree(urdf)
    model = load_model(False)
    state = mj.MjData(model)
    poses = {
        name: check_pose(model, state, tree, mirrored(angles)) for name, angles in PROBES.items()
    }
    mj.mj_resetData(model, state)
    mj.mj_forward(model, state)
    boxes, hat = bounds(model, state), hat_outline(pcb)
    envelope = margins(boxes, hat)
    zero = poses["zero"]["xyz_mm"]

    def distance(a, b):
        return float(np.linalg.norm(np.subtract(zero[a], zero[b])))

    dims = {
        "hip": distance("left_hip_yaw", "right_hip_yaw"),
        "shoulder": distance("left_shoulder_pitch", "right_shoulder_pitch"),
        "thigh": distance("left_hip_pitch", "left_knee"),
        "shin": distance("left_knee", "left_ankle_pitch"),
        "ankle_height": zero["left_ankle_pitch"][2] - zero["left_sole"][2],
    }
    ok = all(
        p["max_fk_mm"] < LEN_TOL_MM
        and p["max_mirror_mm"] < LEN_TOL_MM
        and p["max_direction_error"] < DIR_TOL
        for p in poses.values()
    )
    reference = {
        "hip": 72,
        "shoulder": 101,
        "thigh": 62.2,
        "shin": 61.73,
        "ankle_height": Fit().sole_depth,
    }
    ok &= all(abs(dims[k] - v) < LEN_TOL_MM for k, v in reference.items())
    report = metadata("URDF + MuJoCo FK", "mirrored poses and torso packaging")
    report.update(
        timebase="static",
        result="PASS" if ok else "FAIL",
        expected={"xyz_mm": LEN_TOL_MM, "direction": DIR_TOL, "dimensions_mm": reference},
        observed_mm=dims,
        hat_geometry=hat,
        envelope=envelope,
        poses=poses,
        visual_aabb_mm={k: [b.tolist() for b in group] for k, group in boxes.items()},
        evidence=["summary.json", "index.html"],
        hardware="NOT_RUN",
    )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--c1", action="store_true", help=argparse.SUPPRESS)  # Legacy invocation.
    parser.add_argument("--compare-joy", action="store_true", help="另附 v1.4 板框及 v1.6 照片估位")
    args = parser.parse_args()
    sources = json.loads((HERE / "sources.json").read_text())
    if sources["Rhoban/microban"]["commit"] != ORIGIN["commit"]:
        raise ValueError("URDF and MJCF commits differ")
    joy = "elec_Zero_Robot_HAT_JoyandAI2_v1.4.kicad_pcb"
    prefix = "ASE01187-C1_elec_RPI_Robot_HAT_"
    parts = ("robot.urdf", "elec_RPI_Robot_HAT.kicad_pcb", prefix + "BOM.csv", prefix + "POS.csv")
    if args.compare_joy:
        parts += (joy,)
    files = {f.name: f for f in verified_files(ROOT / "local/mech", args.fetch, parts)}
    pcb = files["elec_RPI_Robot_HAT.kicad_pcb"]
    report = review(files["robot.urdf"], pcb)
    report["hat_commit"] = sources["pollen-robotics/elec_RPI_Robot_HAT"]["commit"]
    report["pollen_c1"] = production_check(
        pcb, files[prefix + "BOM.csv"], files[prefix + "POS.csv"], report["hat_geometry"], Profile()
    )
    if args.compare_joy:
        report["joy_comparison"] = {
            "commit": sources["JoyandAI/OpenMicroDuck"]["commit"],
            "v14_geometry": hat_outline(files[joy]),
            "v16_photo": photo_estimate(),
        }
    print("ASE01187-C1 · PCB/BOM/POS + mount profile · PASS · hardware NOT_RUN")
    path = ROOT / "runs/fit"
    save(path / "summary.json", report)
    print(report["result"], report["observed_mm"], report["envelope"], path, flush=True)
    (path / "index.html").write_text(draw(report), encoding="utf-8")
    return int(report["result"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
