"""Parametric HD-1910 lower limbs. Origin is the torso, dimensions in mm."""

from dataclasses import dataclass
from itertools import product
from math import isfinite, sqrt

import cadquery as cq

from hardware.cad.common import bore, box, direction


@dataclass(frozen=True)
class Params:
    spacing: float = 72.0
    hip_z: float = -21.4
    hip_x: float = 18.5
    roll_x: float = -23.5  # Along the X hinge, clear of the vertical yaw fasteners.
    knee_z: float = -83.4
    knee_x: float = 23.5
    ankle_z: float = -144.6131
    ankle_x: float = 15.5
    sole_bias: float = 3.5
    pad_diameter: float = 19.0
    web: float = 14.0
    sink: float = 3.9
    tie: float = 2.6
    brace: float = 4.0
    tie_height: float = 32.5
    cable_lift: float = 3.5  # Integral annular idler standoff, not a separate washer.

    def check(self, p):
        if not all(isfinite(v) for v in vars(self).values()):
            raise ValueError("腿部尺寸必须是有限数")
        if not 0 < self.cable_lift <= 4:
            raise ValueError("复核从动盘隔台与螺钉啮合")
        if not (self.ankle_z < self.knee_z < self.hip_z < 0 and self.spacing > p.sole_width):
            raise ValueError("足距或腿部轴线顺序异常")
        if not (p.depth + 2 * p.plate < p.face_span and p.pass_hole < self.sink < p.bolt_width):
            raise ValueError("壳体夹耳或沉头超出安装空间")
        if max(p.front_projection, p.rear_projection) + 1.2 >= p.plate:
            raise ValueError("中心螺钉导槽会削弱叉板，复核凸出量与板厚")
        if self.roll_x + p.face_span / 2 + p.plate + p.pcd / sqrt(8) + self.sink / 2 >= 0:
            raise ValueError("髋横滚叉会挡住偏航舵盘紧固件")
        if (
            p.roll_offset + p.face_span / 2 + p.plate + self.cable_lift + self.sole_bias
            <= p.sole_length / 2
        ):
            raise ValueError("后跟支撑已落入足底，需改为直撑")


def rounded(center, size, axis, radius):
    return cq.Workplane(obj=box(center, size)).edges("|" + axis.upper()).fillet(radius).val()


def panel(y, thickness, outline):
    return (
        cq.Workplane("XZ", origin=(0, y + thickness / 2, 0))
        .polyline(outline)
        .close()
        .extrude(thickness)
        .val()
    )


def tapers(center, axis, p, d):
    """Through bore and a 90 degree recess for a measured flush head."""
    u = direction(axis)
    depth = (d.sink - p.pass_hole) / 2
    return [
        bore(center, axis, p.pass_hole, p.plate + 2),
        cq.Solid.makeCone(
            d.sink / 2 + 0.1,
            p.pass_hole / 2,
            depth + 0.1,
            tuple(center + u * (p.plate / 2 + 0.1)),
            tuple(-u),
        ),
    ]


def face_holes(center, axis, p, insertion=0, sign=1, lift=0):
    """Four diagonal PCD fasteners. Optional blind track admits the centre screw."""
    x, y, z = center
    mid = center - direction(axis) * sign * lift / 2
    holes = [bore(mid, axis, p.center_clearance, p.plate + lift + 2)]
    r = p.pcd / sqrt(8)
    for a, b in product((-r, r), repeat=2):
        shift = {"x": (0, a, b), "y": (a, 0, b), "z": (a, b, 0)}[axis]
        pos = tuple(u + v for u, v in zip(mid, shift, strict=True))
        holes.append(bore(pos, axis, p.pass_hole, p.plate + lift + 2))
    if insertion:
        depth = max(p.front_projection, p.rear_projection) + 0.3
        start = direction(axis) * sign * ((p.plate - depth) / 2 + lift)
        width = p.head_od + 0.45
        sizes = (depth + 0.2, width, 12) if axis == "x" else (width, depth + 0.2, 12)
        holes.append(box((x, y, z + insertion * 6) - start, sizes))
    return holes


def cheek_offset(p, d, sign):
    return sign * ((p.face_span + p.plate) / 2 + (d.cable_lift if sign < 0 else 0))


def hub(arms, tools, center, axis, p, d, sign, entry):
    """Offset the passive cheek locally so leads can exit around the original disc."""
    arms.append(bore(center, axis, d.pad_diameter, p.plate))
    lift = d.cable_lift if sign < 0 else 0
    if lift:
        mid = center + direction(axis) * (p.plate + lift) / 2
        arms.append(bore(mid, axis, p.disc_diameter, lift))
    tools.extend(face_holes(center, axis, p, entry, sign, lift))


def yaw_cradle(p, d):
    """Fork open below. The yaw horn attaches before fitting the roll housing."""
    t, x, z = p.plate, d.roll_x, d.hip_z
    left, right = x - p.face_span / 2 - t - d.cable_lift, d.pad_diameter / 2
    plate = rounded(((left + right) / 2, 0, -t / 2), (right - left, d.pad_diameter, t), "z", 2)
    tools = face_holes((0, 0, -t / 2), "z", p)
    arms = []
    for sign in (-1, 1):
        xc = x + cheek_offset(p, d, sign)
        arms.append(box((xc, 0, z / 2), (t, d.web, -z)))
        root = xc - sign * t / 2
        arms.append(
            panel(0, d.web, [(root, -t), (root, -t - d.brace), (root - sign * d.brace, -t)])
        )
        hub(arms, tools, (xc, 0, z), "x", p, d, sign, -1)
    for off in (-4.5, 4.5):
        tools.append(box((x, off, 0), (12, d.tie, 3 * t)))
    return plate.fuse(*arms).cut(*tools).clean()


def double_block(p, d, pitch, roll, z, tail):
    """Paired housings fastened at the long-end holes from both sides."""
    t = p.plate
    end = p.length - p.shaft_offset
    case = p.depth / 2
    row = (p.length + p.bolt_span) / 2 - p.shaft_offset
    start, stop = roll - case - t, pitch + p.width / 2 + 1.5
    plate = box(
        ((start + stop) / 2, 0, z + tail * (end + t / 2)), (stop - start, p.depth + 2 * t, t)
    )
    ears, tools = [], []
    for sign in (-1, 1):
        y = sign * (case + t / 2)
        h = z + tail * (end - 3.5)
        ears.append(box((pitch, y, h), (p.width + 3, t, 7)))
        ears.append(box((roll + y, 0, h), (t, p.width + 3, 7)))
        # Stiffen the unsupported span, keeping the axial driver path at +/-8 mm open.
        lo, hi = roll + case + t, pitch - p.width / 2 - 1.5
        ears.append(
            box(
                ((lo + hi) / 2, sign * (case + 0.25), z + tail * (end - d.brace / 2)),
                (hi - lo, t, d.brace),
            )
        )
        for u in (-p.bolt_width / 2, p.bolt_width / 2):
            tools.extend(tapers((pitch + u, y, z + tail * row), "y" if sign > 0 else "-y", p, d))
            tools.extend(tapers((roll + y, u, z + tail * row), "x" if sign > 0 else "-x", p, d))
        tools.append(box((pitch, 5.2 * sign, z + tail * end), (12, 4.4, 3 * t)))
        tools.append(box((roll + sign * 5.2, 0, z + tail * end), (4.4, 12, 3 * t)))
    tools.append(box(((pitch + roll) / 2, 0, z + tail * end), (d.tie, 12, 3 * t)))
    return plate.fuse(*ears).cut(*tools).clean()


def femur(p, d, sign):
    """Hip fork transitions inward onto the four knee housing holes."""
    t, a = p.plate, d.web / 2
    x, z = d.hip_x, d.hip_z
    k, h = d.knee_x, d.knee_z
    upper, lower = abs(cheek_offset(p, d, sign)), (p.depth + t) / 2
    wide = p.width + 4
    top = h + p.length - p.shaft_offset + 1.5
    bottom = h - p.shaft_offset - 2.5
    bend = top + 7
    pad = rounded((k, sign * lower, (top + bottom) / 2), (wide, t, top - bottom), "y", 2)
    tools = [bore((k, sign * lower, h), "y", p.disc_diameter + 1.2, t + 2)]
    for u, v in product((-1, 1), repeat=2):
        center = (
            k + u * p.bolt_width / 2,
            sign * lower,
            h + p.length / 2 - p.shaft_offset + v * p.bolt_span / 2,
        )
        tools.extend(tapers(center, "y" if sign > 0 else "-y", p, d))
    hubs = []
    hub(hubs, tools, (x, sign * upper, z), "y", p, d, sign, 0)
    if sign < 0:
        # STEP recesses are at x=+/-[5.1,8.7], 4.85-12.65 from the spindle.
        for dx in (-6.9, 6.9):
            tools.append(rounded((k + dx, -lower, h + 8.75), (5, t + 2, 9.2), "y", 0.7))
    bar = box((x, sign * upper, (z + bend) / 2), (2 * a, t, z - bend))
    path = [
        (sign * (u + w), v)
        for u, v, w in (
            (upper, bend, t / 2),
            (upper, bend, -t / 2),
            (lower, top, -t / 2),
            (lower, top, t / 2),
        )
    ]
    jog = cq.Workplane("YZ", origin=(x - a, 0, 0)).polyline(path).close().extrude(2 * a).val()
    for dz in (13, 23):
        tools.append(box((x, sign * upper, z - dz), (7, t + 2, d.tie)))
    tools.append(box((k, sign * lower, h + 16.5), (9, t + 2, d.tie)))
    return pad.fuse(bar, *hubs, jog).cut(*tools).clean()


def tibia(p, d):
    """Double-sided knee-to-ankle fork with a transverse tie and centre reliefs."""
    x, z = d.knee_x, d.knee_z
    a, b = d.ankle_x, d.ankle_z
    t, w = p.plate, d.web / 2
    span = p.face_span + t + d.cable_lift
    cross = (a + 5.5, -d.cable_lift / 2, b + d.tie_height)
    tie = box(cross, (8, span, t + 0.4))
    tools = [box(cross, (d.tie, 9, t + 3))]
    arms = []
    for sign in (-1, 1):
        y = cheek_offset(p, d, sign)
        arms.append(panel(y, t, [(x - w, z), (x + w, z), (a + w, b), (a - w, b)]))
        for xx, zz, entry in ((x, z, 1), (a, b, -1)):
            hub(arms, tools, (xx, y, zz), "y", p, d, sign, entry)
        for dz in (15, 24, 41, 50):
            mid = a + (x - a) * dz / (z - b)
            tools.append(box((mid, y, b + dz), (7, t + 2, d.tie)))
    return tie.fuse(*arms).cut(*tools).clean()


def foot(p, d):
    """Flat original contact rectangle plus raised rear support for the second horn."""
    t, z = p.plate, d.ankle_z
    roll = d.ankle_x - p.roll_offset
    sole = d.ankle_x + d.sole_bias
    bottom = z - p.sole_depth
    heel = sole - p.sole_length / 2
    rear = roll - p.face_span / 2 - t - d.cable_lift
    rise = heel - rear
    floor = rounded((sole, 0, bottom + t / 2), (p.sole_length, p.sole_width, t), "z", 4)
    slope = panel(
        0,
        d.web,
        [
            (rear, bottom + rise),
            (heel, bottom),
            (heel + t, bottom + t),
            (rear + t, bottom + rise + t),
        ],
    )
    ribs, tools = [slope], []
    for x, sign in ((roll + p.face_span / 2, -1), (roll + p.face_span / 2 + t, 1)):
        ribs.append(
            panel(
                0,
                d.web,
                [(x, bottom + t), (x + sign * d.brace, bottom + t), (x, bottom + t + d.brace)],
            )
        )
    for sign in (-1, 1):
        xc = roll + cheek_offset(p, d, sign)
        start = bottom + (rise if sign < 0 else t)
        ribs.append(box((xc, 0, (z + start) / 2), (t, d.web, z - start)))
        hub(ribs, tools, (xc, 0, z), "x", p, d, sign, 1)
        y = sign * (p.sole_width / 2 - 4.5)
        ribs.append(rounded((sole, y, bottom + t + 0.75), (p.sole_length - 9, 3, 1.5), "z", 1.4))
        for offset in (-20, 20):
            tools.append(box((sole + offset, y * 0.72, bottom + t / 2), (12, d.tie, 3 * t)))
    return floor.fuse(*ribs).cut(*tools).clean()


def build(a, p, d=Params()):
    """Both sides use the same physical fixtures. Mirror the inner/outer plate labels."""
    d.check(p)
    hip = yaw_cradle(p, d)
    upper = double_block(p, d, d.hip_x, d.roll_x, d.hip_z, -1)
    plates = [femur(p, d, sign) for sign in (-1, 1)]
    shin = tibia(p, d)
    roll = d.ankle_x - p.roll_offset
    lower = double_block(p, d, d.ankle_x, roll, d.ankle_z, 1)
    sole = foot(p, d)
    for side, sign in (("left_", 1), ("right_", -1)):
        y = sign * d.spacing / 2
        yaw, hr, hp, knee, ap, ar = [
            side + name
            for name in ("hip_yaw", "hip_roll", "hip_pitch", "knee", "ankle_pitch", "ankle_roll")
        ]
        outward = "y" if sign > 0 else "-y"
        a.motor(hr, (d.roll_x, y, d.hip_z), "x", "-z", hr, shaft=yaw)
        a.motor(hp, (d.hip_x, y, d.hip_z), outward, "-z", hr)
        a.motor(knee, (d.knee_x, y, d.knee_z), outward, "z", hp)
        a.motor(ap, (d.ankle_x, y, d.ankle_z), outward, "z", ap, shaft=knee)
        a.motor(ar, (roll, y, d.ankle_z), "x", "z", ap)
        for suffix, shape, link, up, note in (
            ("yaw_cradle", hip, yaw, "-z", "髋偏航盘至横滚双叉"),
            ("hip_block", upper, hr, "z", "双髋舵机下桥"),
            ("femur_inner", plates[0], hp, "y" if sign > 0 else "-y", "大腿内夹板"),
            ("femur_outer", plates[1], hp, "-y" if sign > 0 else "y", "大腿外夹板"),
            ("tibia", shin, knee, "y", "小腿双叉与横撑"),
            ("ankle_block", lower, ap, "-z", "双踝舵机上桥"),
            ("foot", sole, ar, "z", "带抬高后跟的足底"),
        ):
            if sign < 0:
                shape = shape.mirror("XZ")
            a.add(side + suffix, shape.translate((0, y, 0)), link, up=up, note=note)
