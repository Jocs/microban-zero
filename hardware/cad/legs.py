"""Local HD-1910 cuts on the pinned Microban leg solids, in assembly mm."""

from dataclasses import dataclass
from math import degrees, sqrt

import cadquery as cq

from hardware.cad.common import bore, box
from hardware.cad.original import solid

# Keep the STEP ordinate rather than the rounded URDF field at coplanar interfaces.
HIP = (18.5, -21.4)
KNEE = (23.5, -83.4)
ANKLE = (15.5, -144.613057907)


@dataclass(frozen=True)
class Params:
    roll_shift: float = 2.6  # Move only the rear mount along its axis.
    nut_flats: float = 4.2
    case_gap: float = 0.1
    wire_diameter: float = 3

    def __post_init__(self):
        if not (2.0 <= self.roll_shift <= 3.5 and 3.6 <= self.nut_flats <= 4.5):
            raise ValueError("Check HD passive disc and front pivot nut clearance")
        if not (0 <= self.case_gap <= 0.25 and 0 < self.wire_diameter <= 3.2):
            raise ValueError("Check shell fit and connector exit")


def _extend(part, x, shift):
    """Move the rear end, extruding its original section, including the chamfers."""
    mid = part.Center()
    rear = part.intersect(box((x - 50, mid.y, mid.z), (100, 100, 100)))
    (section,) = [
        f for f in rear.Faces() if abs(f.Center().x - x) < 1e-5 and f.normalAt().x > 0.9999
    ]
    delta = (-shift, 0, 0)
    addition = cq.Solid.extrudeLinear(section.outerWire(), section.innerWires(), delta)
    return part.cut(rear).fuse(rear.translate(delta), addition).clean()


def _case(x, y, z, tail, p, d, roll=False):
    # Remove the original XL corner chamfers where the rectangular HD housing seats.
    width, depth = p.width + 2 * d.case_gap, p.depth + 2 * d.case_gap
    size = (depth, width) if roll else (width, depth)
    return box((x, y, z + tail * (p.length / 2 - p.shaft_offset)), (*size, p.length))


def _block(part, x, y, z, tail, p, d):
    rx = x - 24 - d.roll_shift
    part = _extend(part, x - 32, d.roll_shift)
    # Retain the original independent front bearing. The original long screw runs
    # into the XL case. A captive thin nut here keeps the new screw outside the HD.
    front = x + 10
    nut = (
        cq.Workplane("YZ", origin=(front - 0.1, y, z))
        .polygon(6, 2 * d.nut_flats / sqrt(3))
        .extrude(1.4)
        .val()
    )
    tools = [
        _case(x, y, z, tail, p, d),
        _case(rx, y, z, tail, p, d, roll=True),
        nut,
        bore((front + 3.25, y, z), "x", 5, 2.4),
    ]
    for off in (-p.bolt_width / 2, p.bolt_width / 2):
        row = z + tail * ((p.length + p.bolt_span) / 2 - p.shaft_offset)
        tools.append(bore((rx - 12.75, y + off, row), "x", p.pass_hole, 3))
        tools.append(bore((x + off, y, row), "y", p.pass_hole, 30))
    return part.cut(*tools).clean()


def _spacer(part, x, y, z, tail, p, d):
    # The two locating pins for the XL recesses cannot enter HD case holes.
    # Use flush fasteners and clear the additional rotating idler.
    sx = x - 12.5 - d.roll_shift
    part = _extend(part, x - 11.5, d.roll_shift)
    tools = [bore((sx, y, z), "x", p.disc_diameter + 0.6, 6.6)]
    for off in (-p.bolt_width / 2, p.bolt_width / 2):
        row = z - tail * 7.5
        tools.append(bore((sx + 1, y + off, row), "x", p.pass_hole, 10))
        tools.append(bore((x - 10.6, y + off, row), "x", 3.3, 1.6))
    return part.cut(*tools).clean()


def _disc(x, y, z, axis, span, p):
    holes = [bore((x, y, z), axis, p.center_clearance, span)]
    for v in (-p.pcd / 2, p.pcd / 2):
        if axis != "x":
            holes.append(bore((x + v, y, z), axis, p.pass_hole, span))
        if axis != "y":
            holes.append(bore((x, y + v, z), axis, p.pass_hole, span))
        if axis != "z":
            holes.append(bore((x, y, z + v), axis, p.pass_hole, span))
    return holes


def _fork(part, x, y, z, tail, p, d):
    # Keep the entire sole / pelvis face and front cheeks. Shift only the rear tab.
    face = x - 38.5 - d.roll_shift
    mid = face - 1.5 + d.roll_shift / 2
    width = 3 + d.roll_shift
    lip = box((mid, y, z - tail * 7.5), (width, 18, 15))
    hub = bore((mid, y, z), "x", 18, width)
    tools = [
        box((face + width / 2, y, z + tail * 3), (width, 20, 25)),
        box(
            (face - p.front_projection / 2, y, z + tail * 6),
            (p.front_projection + 0.6, p.head_od + 0.45, 12),
        ),
        *_disc(face - 1.5, y, z, "x", 4, p),
    ]
    if tail < 0:
        tools.extend(_disc(0, y, -1.5, "z", 4, p))
        # The square HD pitch case grazes the original crown at +/-0.5 rad.
        # Relieve just the two corners, without trimming the bearing surface.
        for side in (-1, 1):
            corner = box((x + 9.5, y + side * 10.75, z + 8.75), (1.5, 2, 2))
            tools.append(corner.rotate((0, y, z), (1, y, z), side * degrees(0.5)))
    return part.fuse(lip, hub).cut(*tools).clean()


def _cheeks(x, y, z, entry, p):
    """Blind tracks for the two central screw heads, preserving the countersinks."""
    holes = _disc(x, y, z, "y", 40, p)
    for sign, tip in ((1, p.front_projection), (-1, p.rear_projection)):
        reach = p.face_span / 2 + tip + 0.25
        holes.append(box((x, y + sign * (reach - 1), z + entry * 6), (p.head_od + 0.45, 2, 12)))
    return holes


def _port(x, y, z, tail):
    """Local lead window on the inboard cheek, leaving the circular boss intact."""
    boss = bore((x, y, z), "y", 18.6, 40)
    main = box((x - tail * 6.5, y - 16, z + tail * 8.5), (10.5, 8, 9))
    second = box((x + tail * 3.25, y - 16, z + tail * 10.5), (3.3, 8, 5))
    return main.cut(boss), second.cut(boss)


def _femur(part, y, p):
    x, z = HIP
    k, h = KNEE
    return part.cut(
        *_cheeks(x, y, z, 1, p),
        *_cheeks(k, y, h, -1, p),
        *_port(x, y, z, -1),
        box((k + 11.1, y - 16, h - 2.8), (5.2, 8, 4.4)).cut(bore((k, y, h), "y", 18.6, 40)),
    ).clean()


def _tibia(part, y, p, d):
    x, z = ANKLE
    k, h = KNEE
    tools = [_case(k, y, h, -1, p, d), *_cheeks(x, y, z, -1, p), *_port(x, y, z, 1)]
    for off in (-p.bolt_width / 2, p.bolt_width / 2):
        tools.append(bore((k + off, y, h - 22.5), "y", p.pass_hole, 31))
    return part.cut(*tools).clean()


def build(a, p, d=Params()):
    if (
        p.pcd,
        p.bolt_span,
        p.bolt_width,
        p.width,
        p.depth,
        p.face_span,
        p.length,
        p.shaft_offset,
    ) != (12, 30, 16, 20, 23, 29, 34, 9.5):
        raise ValueError("Leg seats require the HD-1910 case and PCD 12 hole centres")
    for side, sign, out in (("left_", 1, "y"), ("right_", -1, "-y")):
        y = 36 * sign
        yaw, hr, hp, knee, ap, ar = [
            side + n
            for n in ("hip_yaw", "hip_roll", "hip_pitch", "knee", "ankle_pitch", "ankle_roll")
        ]
        a.motor(knee, (KNEE[0], y, KNEE[1]), out, "-z", knee, shaft=hp)
        for name, link, up, change, note in (
            ("femur", hp, out, lambda s: _femur(s, 36, p), "原大腿 · 双盘导槽与出线"),
            ("tibia", knee, out, lambda s: _tibia(s, 36, p, d), "原小腿 · 膝壳座、踝盘导槽与出线"),
        ):
            src = solid(side + name)
            shape = change(src if sign > 0 else src.mirror("XZ"))
            a.add(side + name, shape if sign > 0 else shape.mirror("XZ"), link, up=up, note=note)
        for name, (x, z), tail, pitch, roll, block_link, fork_link in (
            ("hip", HIP, -1, hp, hr, hr, yaw),
            ("ankle", ANKLE, 1, ap, ar, ap, ar),
        ):
            prefix = side + name + "_"
            rx = x - 24 - d.roll_shift
            along = "-z" if tail < 0 else "z"
            a.motor(roll, (rx, y, z), "-x", along, block_link, shaft=fork_link)
            a.motor(pitch, (x, y, z), out, along, block_link, shaft=hp if tail < 0 else knee)
            args = x, y, z, tail, p, d
            fork = side + ("hip" if tail < 0 else "foot")
            block = prefix + "dbl_block"
            spacer = prefix + "spacer"
            a.add(
                fork,
                _fork(solid(fork), *args),
                fork_link,
                up="z",
                note="原髋叉 · 后耳移位" if tail < 0 else "原足底 · 后耳移位",
            )
            a.add(
                block,
                _block(solid(block), *args),
                block_link,
                up="z" if tail < 0 else "-z",
                note="原双机座 · 横滚轴向调位",
            )
            a.add(
                spacer,
                _spacer(solid(spacer), *args),
                block_link,
                up="-x",
                note="原隔片 · 从动盘避空",
            )
            for suffix, link, label in (
                ("idle_horn", fork_link, "原前端独立轴套盘"),
                ("idle_cap", block_link, "原前端轴套盖"),
            ):
                a.add(prefix + suffix, solid(prefix + suffix), link, up="-x", note=label)
            leads = [
                bore((rx + 13.9, y + off, z + tail * 8.75), "x", d.wire_diameter, 4.8)
                for off in (-6.9, 6.9)
            ]
            a.ref("wire_" + roll, cq.Compound.makeCompound(leads), block_link)
        for key, (x, z), tail, link in (
            (hp, HIP, -1, hr),
            (knee, KNEE, -1, knee),
            (ap, ANKLE, 1, ap),
        ):
            leads = [
                bore((x + off, y - sign * 15.5, z + tail * 8.75), "y", d.wire_diameter, 8)
                for off in (-6.9, 6.9)
            ]
            a.ref("wire_" + key, cq.Compound.makeCompound(leads), link)
