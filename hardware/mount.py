"""Upper rear carrier for the Pollen RPI Robot HAT C1. Geometry-only screen, in torso mm, no device access."""

import argparse
import json
import math
from dataclasses import asdict, dataclass
from itertools import product
from pathlib import Path

import mujoco as mj
import numpy as np

from mb.assets import verify as verify_reference
from mb.joints import ROOT, SCAN_DOMAIN
from mb.records import metadata, save

from .mount_c1_step import ARCHIVE_SHA, BOUNDS
from .mount_drawing import render

BOARD = "Pollen RPI_Robot_HAT C1"
EPS = 1e-8  # mm, floating-point roundoff only


@dataclass(frozen=True)
class Profile:
    # mm. Replace estimates with installed dimensions before any physical fit test.
    board: str = BOARD
    hat_length: float = 65
    hat_width: float = 30.9
    hat_hole_pitch_y: float = 58
    hat_hole_pitch_z: float = 23
    zero_hole_pitch_y: float = 58
    zero_hole_pitch_z: float = 23
    hat_center_y: float = 0.005
    hat_center_z: float = -0.455
    zero_back_clearance: float = 8
    zero_thickness: float = 1.6
    zero_underside: float = 3
    zero_components: float = 5.5
    header_gap: float = 13
    pin_reach: float = 11.5
    header_body: float = 4
    hat_thickness: float = 1
    hat_underside: float = 3
    # C1 production STEP and KiCad F.Fab centers relative to the hole pattern.
    hat_components: float = 10
    edge_overhang: float = 0.5
    j14_y: float = -24.945
    j14_z: float = 3.445
    j13_y: float = -29.745
    j13_z: float = 3.445
    j11_y: float = -20.095
    j11_z: float = 7.745
    j3_y: float = -15.295
    j3_z: float = 7.745
    socket_width: float = 3.8
    socket_height: float = 10
    rs485_height: float = 12.5
    plug_width: float = 3.8
    plug_height: float = 9.5
    # Common pressure strips contact only the outboard quadrant at each hole.
    strip_inner_y: float = 29
    plug_reach: float = 16
    molded_exit: bool = False
    guard_depth: float = 57
    wire_diameter: float = 4
    bend_radius: float = 8
    usb_reach: float = 26
    usb_width: float = 14
    tf_pull: float = 18
    servo_span: float = 30.2
    # Added-load sensitivity only. The actual board and bracket masses are unknown.
    trial_electronics_g: float = 40
    trial_frame_g: float = 20

    def __post_init__(self):
        for key, value in asdict(self).items():
            if key == "board":
                if value != BOARD:
                    raise ValueError("Only Pollen C1 is supported")
                continue
            if key == "molded_exit" and type(value) is bool:
                continue
            if key == "molded_exit":
                raise ValueError("molded_exit requires a boolean")
            signed = key.startswith(("j3_", "j11_", "j13_", "j14_", "hat_center_"))
            if (
                type(value) not in (int, float)
                or not math.isfinite(value)
                or not -100 < value < 100
                or (not signed and value <= 0)
            ):
                raise ValueError(f"Invalid mm dimension {key}")


def interface(chest, lid):
    """Locate four actual through-hole rims and check bearing patches on the lid."""
    holes = []
    for sy, z in product((-1, 1), (29.5, 85.8)):
        for x in (-33, -30.5):
            p = chest[np.all(np.abs(chest - [x, sy * 24.73, z]) < [0.01, 1.3, 1.3], axis=1), 1:]
            if len(p) < 24:
                raise ValueError("Rear attachment rim missing")
            center = (p.max(0) + p.min(0)) / 2
            if not np.allclose(np.linalg.norm(p - center, axis=1), 1.1, atol=0.01):
                raise ValueError("Rear hole diameter mismatch")
            if x == -33:
                holes.append(center.round(3).tolist())
            elif not np.allclose(holes[-1], center, atol=0.01):
                raise ValueError("Rear hole axes disagree")
    tri = lid[np.all(np.abs(lid[:, :, 2] - 107.5) < 0.01, axis=1), :, :2]
    # Barycentric coordinates of the two top support patches, sampled at 0.5 mm.
    basis = (tri[:, 1:] - tri[:, :1]).transpose(0, 2, 1)
    good = np.abs(np.linalg.det(basis)) > 1e-10
    inv = np.linalg.inv(basis[good])
    for x, y, sign in product(np.linspace(-25.8, -23.8, 5), np.linspace(3, 9, 13), (-1, 1)):
        uv = (inv @ ((x, y * sign) - tri[good, 0])[..., None])[:, :, 0]
        if not np.any((uv.min(1) >= -1e-6) & (uv.sum(1) <= 1.000001)):
            raise ValueError("Missing support under top finger")
    return holes


def meshes(model, state):
    """Wrap every moving mesh in its neutral AABB, then move the boxes with the links."""
    bodies = []
    centers = []
    halves = []
    names = []
    torso = state.body("trunk").xpos
    fixed = {}
    for i, kind in enumerate(model.geom_type):
        if kind != mj.mjtGeom.mjGEOM_MESH:
            continue
        mid, bid = model.geom_dataid[i], model.geom_bodyid[i]
        name = model.mesh(mid).name.split("__")[0]
        first = model.mesh_vertadr[mid]
        vertices = model.mesh_vert[first : first + model.mesh_vertnum[mid]]
        xyz = vertices @ state.geom_xmat[i].reshape(3, 3).T + state.geom_xpos[i]
        if model.body(bid).name == "trunk":
            if name == "chest":
                chest = (xyz - torso) * 1000
            if name == "trunk_top":
                a = model.mesh_faceadr[mid]
                lid = ((xyz - torso) * 1000)[model.mesh_face[a : a + model.mesh_facenum[mid]]]
            fixed.setdefault(name, []).append(
                np.array([xyz.min(0) - torso, xyz.max(0) - torso]) * 1000
            )
            continue
        bodies.append(bid)
        names.append(f"{model.body(bid).name}/{name}")
        centers.append(((xyz.min(0) + xyz.max(0)) / 2 - state.xpos[bid]) * 1000)
        halves.append(np.ptp(xyz, axis=0) * 500)
    return (
        interface(chest, lid),
        fixed,
        names,
        np.array(bodies),
        np.array(centers),
        np.array(halves),
    )


def sweep(model, p):
    """Union per moving mesh across a Cartesian product for each independent link chain."""
    state = mj.MjData(model)
    mj.mj_forward(model, state)
    holes, fixed, names, ids, centers, halves = meshes(model, state)
    motor_pad = max(30.2, p.servo_span) - 26
    for i, name in enumerate(names):
        if "/xl330" in name:
            halves[i] += motor_pad
    rot0 = state.xmat[ids].reshape(-1, 3, 3).transpose(0, 2, 1)
    origin = state.body("trunk").xpos.copy()
    q = state.qpos
    neutral = centers + 1000 * (state.xpos[ids] - origin)
    rest = np.stack([neutral - halves, neutral + halves], axis=1)
    swept = rest.copy()
    counts = {}
    for chain, n in (("leg", 5), ("arm", 9), ("head", 31)):
        # Left/right subtrees move independently against a rigid torso.
        def category(name):
            if name == "head":
                return "head"
            return "arm" if "shoulder" in name or "elbow" in name else "leg"

        joints = [
            j for j in SCAN_DOMAIN if not j.name.startswith("right_") and category(j.name) == chain
        ]
        values = [np.linspace(j.lower, j.upper, n) for j in joints]
        counts[chain] = n ** len(joints)
        left = [model.joint(j.name).qposadr[0] for j in joints]
        right = [model.joint(j.name.replace("left_", "right_")).qposadr[0] for j in joints]
        signs = np.array([-1 if j.name.endswith(("yaw", "roll")) else 1 for j in joints])
        q[:] = model.qpos0
        for angles in product(*values):
            q[left] = angles
            q[right] = angles * signs
            mj.mj_kinematics(model, state)
            r = state.xmat[ids].reshape(-1, 3, 3) @ rot0
            c = (r @ centers[..., None])[..., 0] + 1000 * (state.xpos[ids] - origin)
            h = (np.abs(r) @ halves[..., None])[..., 0]
            swept[:, 0] = np.minimum(swept[:, 0], c - h)
            swept[:, 1] = np.maximum(swept[:, 1], c + h)
    return holes, fixed, names, swept, rest, counts


def nearest(box, others, names):
    """Positive AABB separation is a lower bound. Negative denotes a screening flag."""
    delta = np.maximum(others[:, 0] - box[1], box[0] - others[:, 1])
    distances = np.linalg.norm(np.maximum(delta, 0), axis=1) + np.minimum(delta.max(1), 0)
    i = int(distances.argmin())
    return {"gap_mm": float(distances[i]), "nearest": names[i]}


def geometry(p, holes):
    """Dimension the rear yoke and board stack. No print-ready or drill exports."""
    plate_x = -35.4
    zero_x = plate_x - p.zero_back_clearance
    hat_inner = zero_x - p.zero_thickness - p.header_gap
    hat_x = hat_inner - p.hat_thickness
    z = 104
    anchors = [(y, h) for y, h in holes if h > 80]
    posts = list(product((-29, 29), (z - 11.5, z + 11.5)))
    tip = hat_x - p.plug_reach
    lead_z = z + p.j14_z
    bend = p.bend_radius
    first_bend = 0 if p.molded_exit else bend
    outer = tip - first_bend
    guard = -33 - p.guard_depth
    if guard >= -37.8:
        raise ValueError("Guard depth must clear both walls")
    wire = p.wire_diameter / 2
    tail = 76
    # No circular fastener heads above C1. Four insulating strips reach in from
    # the rails, matching four outboard inter-board spacers behind the HAT.
    strips = [
        [[a, h], [b, h + 2]]
        for a, b in ((-36.5, -p.strip_inner_y), (p.strip_inner_y, 36.5))
        for h in (90.5, 115.5)
    ]
    left_edge = p.hat_center_y - p.hat_length / 2 - p.edge_overhang
    right_edge = p.hat_center_y + p.hat_length / 2 + p.edge_overhang
    upper_edge = z + p.hat_center_z + p.hat_width / 2 + p.edge_overhang
    lower_edge = z + p.hat_center_z - p.hat_width / 2 - p.edge_overhang
    # YZ plane of the plate, sockets on the rear face, USB and TF service at rest.
    boxes = {
        "plate": [[-35.4, -39, 81.5], [-33, 39, 119.5]],
        "top_lips": [[-33, -9, 107.5], [-23.8, 9, 109.9]],
        "guard": [[guard, -39, 72], [guard + 2.4, 39, 122.5]],
        "side_rails": [[guard + 2.4, -39, 82], [-35.4, 39, 118]],
        "zero": [
            [zero_x - p.zero_thickness - p.zero_components, -32.5, z - 15],
            [zero_x + p.zero_underside, 32.5, z + 15],
        ],
        "hat": [
            [hat_x - p.hat_components, left_edge, lower_edge],
            [hat_inner + p.hat_underside, right_edge, upper_edge],
        ],
        "posts_header": [[hat_x - 2, -36.5, z - 15], [plate_x, 36.5, z + 15]],
        "wire": [
            [outer - wire, p.j14_y - wire, tail - wire],
            [max(tip, -48), p.j14_y + wire, lead_z + wire],
        ],
        "strain_relief": [[-52, p.j14_y - 6, 78], [-33, p.j14_y + 6, 81.5]],
        "usb_service": [
            [zero_x - 9, 9 - p.usb_width / 2, z + 15],
            [zero_x + 3, 9 + p.usb_width / 2, z + 15 + p.usb_reach],
        ],
        "tf_service": [[zero_x - 1, -32.5 - p.tf_pull, z - 7], [zero_x + 5, -32.5, z + 7]],
    }
    outlines = {key: [[a, z + b], [c, z + d]] for key, (a, b, c, d, _, _) in BOUNDS.items()}
    for ref in ("J13", "J14", "J11", "J3"):
        key = ref.lower()
        y = getattr(p, key + "_y")
        h = z + getattr(p, key + "_z")
        w = p.socket_width / 2
        half = (p.socket_height if ref in ("J13", "J14") else p.rs485_height) / 2
        outlines[ref] = [[y - w, h - half], [y + w, h + half]]
        # Include the mating EHR-3 plug in the J14 keep-out only.
        if ref == "J14":
            w = max(w, p.plug_width / 2)
            half = max(half, p.plug_height / 2)
        reach = p.plug_reach if ref == "J14" else 6
        boxes[key] = [[hat_x - reach, y - w, h - half], [hat_x, y + w, h + half]]

    def strip_gap(outline):
        return nearest(np.array(outline), np.array(strips), list(range(4)))["gap_mm"]

    # Neighbor gaps are fixed on the source board and distinct from carrier clearances.
    adjacent = {}
    for left, right in (("j13", "j14"), ("j14", "j11"), ("j11", "j3")):
        adjacent[f"{left}_{right}"] = boxes[right][0][1] - boxes[left][1][1]
    # The JST SH sockets below the TTL bank limit the height of any larger plug.
    for key in ("J5", "J6"):
        adjacent[f"j14_{key.lower()}"] = nearest(
            np.array(boxes["j14"])[:, 1:], np.array([outlines[key]]), [key]
        )["gap_mm"]

    def cap_gap(ref, post):
        bound = np.array(outlines[ref])
        return round(float(np.linalg.norm(np.clip(post, *bound) - post)) - 2.5, 3)

    def post_distance(key):
        # USB and TF occupied only during maintenance. Header lies on the lower edge.
        (_, y1, z1), (_, y2, z2) = boxes[key]
        return (
            min(math.hypot(max(0, y1 - y, y - y2), max(0, z1 - h, h - z2)) for y, h in posts) - 2.5
        )

    checks = {
        "zero_to_plate": p.zero_back_clearance - p.zero_underside - 1.6,
        "between_pcbs": p.header_gap - p.zero_components - p.hat_underside,
        "driver_to_post": min(math.dist(a, b) for a in anchors for b in posts) - 3 - 2.5,
        "clip_to_bend": lead_z - tail - bend - first_bend,
        "strip_to_parts": min(strip_gap(box) for box in outlines.values()),
        "strip_to_plug": strip_gap(np.array(boxes["j14"])[:, 1:]),
        "strip_to_j13": strip_gap(outlines["J13"]),
        "strip_to_j9": strip_gap(outlines["J9"]),
        "strip_to_j4": strip_gap(outlines["J4"]),
        "bend_to_tie": -48 - outer - bend,
        "plate_to_cable": 81.5 - tail - wire,
        "wire_to_hat": p.plug_reach - p.hat_components - wire,
        "wire_to_guard": outer - wire - guard - 2.4,
        "board_to_rails": 36.5 - max(32.5, -left_edge, right_edge),
        "board_to_clip": lower_edge - 81.5,
        "guard_top_margin": 122.5 - upper_edge,
        "components_to_guard": hat_x - p.hat_components - guard - 2.4,
        "tf_to_plate": plate_x - boxes["tf_service"][1][0],
        "tf_to_posts": post_distance("tf_service"),
        "usb_to_plate": plate_x - boxes["usb_service"][1][0],
        "usb_to_posts": post_distance("usb_service"),
        "usb_to_rails": 36.5 - 9 - p.usb_width / 2,
        "card_to_rails": min((z - 7) - 93.5, 114 - (z + 7)),
        "usb_to_hat": zero_x - 9 - hat_inner - p.hat_underside,
    }
    # Guard the existing hole pattern, tray edge, cable exit and socket footprint.
    failures = [key for key, gap in checks.items() if gap < 2 - EPS]
    for board in ("hat", "zero"):
        error = (
            math.hypot(
                getattr(p, board + "_hole_pitch_y") - 58, getattr(p, board + "_hole_pitch_z") - 23
            )
            / 2
        )
        if error > 0.1 + EPS:
            failures.append(board + "_holes")
    if min(adjacent.values()) < 0.5 - EPS:
        failures.append("socket_pitch")
    if p.strip_inner_y > 29.5:
        failures.append("strip_overlap")
    if p.hat_components < 7.7 or p.hat_underside < 2.24 or p.plug_reach < 8.1:
        failures.append("component_height")
    engagement = p.pin_reach + p.header_body - p.header_gap
    if not 2 - EPS <= engagement <= min(3.5, p.header_body - 0.5) + EPS:
        failures.append("pin_engagement")
    if wire > 2 or p.j14_y - 6 < -33.5 or p.j14_y + 6 > 33.5:
        failures.append("strain_relief")
    if bend < p.wire_diameter or tip > -50:
        failures.append("bend_geometry")
    for key in ("j3", "j11", "j13", "j14"):
        if any(
            boxes[key][0][i] < a - EPS or boxes[key][1][i] > b + EPS
            for i, a, b in [
                (1, left_edge + p.edge_overhang, right_edge - p.edge_overhang),
                (2, lower_edge + p.edge_overhang, upper_edge - p.edge_overhang),
            ]
        ):
            failures.append(key + "_outline")
    if any(
        abs(y - p.hat_center_y) + 2.5 > p.hat_length / 2
        or abs(h - z - p.hat_center_z) + 2.5 > p.hat_width / 2
        for y, h in posts
    ):
        failures.append("hat_edge")
    return {
        "zones_mm": boxes,
        "body_holes_yz": anchors,
        "board_holes_yz": posts,
        "board": p.board,
        "ttl_outlet": "J14",
        "unused_rs485": ["J3", "J11"],
        "step_sha256_zip": ARCHIVE_SHA,
        "outlines_yz": outlines,
        "strips_yz": strips,
        "header_engagement_mm": round(engagement, 3),
        "neighbor_gaps_mm": {k: round(v, 3) for k, v in adjacent.items()},
        "rejected_cap_gaps_mm": {
            "J13": cap_gap("J13", (-29, 115.5)),
            "J9": cap_gap("J9", (29, 115.5)),
            "R12": cap_gap("R12", (-29, 92.5)),
        },
        "zero_inner_x": zero_x,
        "hat_outer_x": hat_x,
        "rear_projection_mm": round(-33 - min(b[0][0] for b in boxes.values()), 2),
        "wire_to_clip_mm": round(
            (math.pi / 2 - 1) * (first_bend + bend) + lead_z - tail - 48 - outer - bend, 2
        ),
        "minimum_guard_depth_mm": round(-outer + wire + 2.4 + 2 - 33, 3),
        "internal_gaps_mm": {k: round(v, 3) for k, v in checks.items()},
        "failures": failures,
    }


def fixed_clearances(zones, fixed, p):
    # The plate and clip touch the back wall, and the two fingers seat on trunk_top.
    mating = {"plate", "strain_relief", "top_lips"}
    pad = max(30.2, p.servo_span) - 26
    bounds = {}
    for key, box in zones.items():
        names, others = [], []
        for name, shapes in fixed.items():
            if key in mating and name in ("chest", "trunk_top"):
                continue
            for shape in shapes:
                margin = pad if name.startswith("xl330") else 0
                names.append(name)
                others.append([shape[0] - margin, shape[1] + margin])
        bounds[key] = nearest(np.array(box), np.array(others), names)
    return bounds


def review(p):
    # Historical rear carrier study uses the unmodified upstream assembly only.
    model = mj.MjModel.from_xml_path(str(verify_reference()))
    holes, fixed, names, swept, rest, counts = sweep(model, p)
    result = geometry(p, holes)
    zones = result["zones_mm"]
    gaps = {}
    for key, box in zones.items():
        service = key.endswith("_service")
        gaps[key] = nearest(np.array(box), rest if service else swept, names)
        if gaps[key]["gap_mm"] < 3 - EPS:
            result["failures"].append(key + "_moving_clearance")
        gaps[key]["gap_mm"] = round(gaps[key]["gap_mm"], 3)
    stationary = fixed_clearances(zones, fixed, p)
    for key, item in stationary.items():
        if item["gap_mm"] < 2 - EPS:
            result["failures"].append(key + "_fixed_clearance")
        item["gap_mm"] = round(item["gap_mm"], 3)
    fixed_gap = -33 - max(
        zones[k][1][0] for k in ("zero", "hat", "wire", "tf_service", "usb_service")
    )
    if fixed_gap < 2 - EPS:
        result["failures"].append("back_plane")
    state = mj.MjData(model)
    mj.mj_forward(model, state)
    torso = state.body("trunk")
    baseline_x = float((torso.subtree_com[0] - torso.xpos[0]) * 1000)
    old_mass = float(model.body_mass.sum() * 1000)
    # Deliberately add loads without subtracting unmeasured electronics in the original.
    new_x = (result["zero_inner_x"] + result["hat_outer_x"]) / 2
    frame_x = -33 - p.guard_depth / 2
    moment = (p.trial_electronics_g * (new_x + 33) + p.trial_frame_g * (frame_x + 33)) * 9.81e-6
    delta = (
        p.trial_electronics_g * (new_x - baseline_x) + p.trial_frame_g * (frame_x - baseline_x)
    ) / (old_mass + p.trial_electronics_g + p.trial_frame_g)
    report = metadata("MuJoCo FK + swept AABB", "Pollen C1 upper rear carrier")
    report.update(result)
    report.update(
        result="FAIL" if result["failures"] else "PASS",
        timebase="static",
        stage="PROXY",
        production_allowed=False,
        hardware="NOT_RUN",
        profile=asdict(p),
        added_load_only={
            "proxy_g": old_mass,
            "proxy_com_x_mm": baseline_x,
            "electronics_x_mm": new_x,
            "frame_x_mm": frame_x,
            "delta_com_x_mm": delta,
            "static_moment_magnitude_nm": abs(moment),
        },
        expected={"moving_or_service_mm": 3, "internal_mm": 2, "connector_neighbors_mm": 0.5},
        effective_servo_span_mm=max(30.2, p.servo_span),
        grid=counts,
        gap_bounds=gaps,
        stationary_bounds=stationary,
        back_plane_gap_mm=round(fixed_gap, 3),
        low_rear_alternative=nearest(np.array([[-65, -16, 25], [-40, 16, 90]]), swept, names),
        chest_vertical_height_slack_mm=round(
            74 - 2 * (max(30.2, p.servo_span) - 26) - max(65, p.hat_length), 3
        ),
        battery_to_plate_mm=round(float(fixed["battery"][0][0, 0]) + 33, 3),
        evidence=["summary.json", "index.html", "pattern.svg", "profile.json"],
    )
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--profile", type=Path, help="JSON dimension overrides in mm")
    cli.add_argument("--out", type=Path, default=ROOT / "runs/mount")
    args = cli.parse_args()
    values = json.loads(args.profile.read_text()) if args.profile else {}
    if args.profile and (not isinstance(values, dict) or values.get("board") != BOARD):
        cli.error(f"Profile must specify board = {BOARD}")
    p = Profile(**values)
    report = review(p)
    save(args.out / "summary.json", report)
    save(args.out / "profile.json", report["profile"])
    render(report, args.out)
    print(
        report["result"],
        ", ".join(report["failures"]),
        f"rear +{report['rear_projection_mm']} mm",
        f"{sum(report['grid'].values()):,} FK samples",
        "PROXY · hardware NOT_RUN",
        args.out / "index.html",
    )
    return int(report["result"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
