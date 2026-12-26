"""Microban torso trial parts. Origin at the midpoint of the hip drive faces, mm."""

from dataclasses import asdict, dataclass
from itertools import product
from math import isfinite

import cadquery as cq
import numpy as np

from hardware.cad.common import bore, box, direction
from hardware.mount_c1_step import BOUNDS


@dataclass(frozen=True)
class Params:
    """Provisional packaging in mm. Board gap requires compatible long male pins."""

    battery_depth: float = 30
    battery_width: float = 19
    battery_height: float = 52
    distribution_width: float = 22
    distribution_height: float = 40
    distribution_depth: float = 11
    header_gap: float = 13
    pin_reach: float = 11.5
    guard_depth: float = 57
    motor_wall: float = 3.2
    disc_gap: float = 0.8
    pilot: float = 1.7
    rail_hole: float = 2.8

    def __post_init__(self):
        for k, v in asdict(self).items():
            if type(v) not in (int, float) or not isfinite(v) or not 0 < v < 100:
                raise ValueError(f"Invalid {k} dimension")
        if not (
            18 <= self.battery_depth <= 31
            and 16 <= self.battery_width <= 21
            and 46 <= self.battery_height <= 52
        ):
            raise ValueError("Battery exceeds the front-access bay adjustment range")
        if not (
            18 <= self.distribution_width <= 23
            and 35 <= self.distribution_height <= 41
            and 6 <= self.distribution_depth <= 13
        ):
            raise ValueError("Distribution board is outside the rear cradle adjustment range")
        if not (12.5 <= self.header_gap <= 15 and 2 <= self.pin_reach + 4 - self.header_gap <= 3.5):
            raise ValueError("C1 header height or pin engagement")
        if not (56.4 + self.header_gap - 13 <= self.guard_depth <= 64):
            raise ValueError("Insufficient J14 wire clearance or excess rear projection")
        if not (
            2.8 <= self.motor_wall <= 3.8
            and 0.4 <= self.disc_gap <= 1.0
            and 1.5 <= self.pilot <= 1.9
            and 2.6 <= self.rail_hole <= 3
        ):
            raise ValueError("Check motor wall, disc gap and fastener sizes")


def block(x0, x1, y0, y1, z0, z1):
    return box(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), (x1 - x0, y1 - y0, z1 - z0))


def rounded(shape, axis, r):
    """Round corners in the print bed plane without rounding either mating face."""
    return cq.Workplane(obj=shape).edges("|" + axis.upper()).fillet(r).val()


def holes(case, p, d, center, axis, width, tail):
    """Cut the idler aperture and the four 30 x 16 case fastening holes."""
    c = cq.Vector(*center)
    pitch = p.shaft_offset - (p.length - p.bolt_span) / 2
    cuts = [bore(center, axis, p.disc_diameter + 2 * d.disc_gap, d.motor_wall + 2)]
    for across, along in product(
        (-p.bolt_width / 2, p.bolt_width / 2), (-pitch, p.bolt_span - pitch)
    ):
        q = c + cq.Vector(*width) * across + cq.Vector(*tail) * along
        cuts.append(bore(q.toTuple(), axis, p.pass_hole, d.motor_wall + 2))
    # Candidate STEP: two receptacles flank the idler. Open both windows even
    # on an end servo so the connector can be inspected before closing the bay.
    spans = abs(direction(axis)) * (d.motor_wall + 2) + np.abs(width) * 6.4 + np.abs(tail) * 9.8
    for across in (-6.9, 6.9):
        window = np.array(center) + np.array(width) * across + np.array(tail) * 8.75
        cuts.append(rounded(box(window, spans), axis, 0.9))
    return case.cut(*cuts).clean()


def motor(a, p, name, center, axis, tail):
    a.motor(name, center, axis, tail)
    normal = direction(axis)
    along = direction(tail)
    mid = np.array(center) - normal * (p.depth + p.plug_length) / 2 + along * 8.75
    # Straight wire allowance only. Neither the mating plug nor a bend model.
    leads = [bore(mid + np.cross(normal, along) * v, axis, 3.6, p.plug_length) for v in (-6.9, 6.9)]
    a.ref("lead_space_" + name, cq.Compound.makeCompound(leads))


def pelvis(a, p, d, deck):
    base = rounded(block(-33, 18, -48, 48, deck - d.motor_wall, deck), "z", 4)
    for side, s in (("left", 1), ("right", -1)):
        motor(a, p, side + "_hip_yaw", (0, s * 36, p.face_span / 2), "-z", "-y" if s > 0 else "y")
        base = holes(base, p, d, (0, s * 36, deck - d.motor_wall / 2), "z", (1, 0, 0), (0, -s, 0))
        # Leads leave the inward-facing servo tails through the rear openings.
        base = base.cut(rounded(box((-16, s * 22, deck), (7, 30, 10)), "z", 2.8))
    cuts = [bore((-26, y, deck), "z", p.pass_hole, 10) for y in (-27, 0, 27)]
    cuts += [bore((x, y, deck), "z", p.pass_hole, 10) for x, y in product((-5, 8), (-7, 7))]
    a.add("pelvis_deck", base.cut(*cuts), note="骨盆承力板 · 双髋从动盘避空")


def shoulders_and_neck(a, p, d):
    for side, s in (("left", 1), ("right", -1)):
        face = 50.5 - (p.face_span + p.depth) / 2
        motor(
            a,
            p,
            side + "_shoulder_pitch",
            (0, s * (50.5 - p.face_span / 2), 81),
            "y" if s > 0 else "-y",
            "-z",
        )
        inner = face - d.motor_wall
        plate = rounded(block(-30, 13, inner, face, 54, 94), "y", 2)
        heel = block(-30, -22, inner, 32, 57, 91)
        # A lateral window above the lower fastening boss also passes the J14 lead.
        bracket = plate.fuse(heel).cut(block(-32, -14, 17, 34, 69, 81))
        bracket = bracket.cut(*[bore((-26, 24.732, z), "x", d.pilot, 12) for z in (61, 85.8)])
        bracket = holes(bracket, p, d, (0, face - d.motor_wall / 2, 81), "y", (1, 0, 0), (0, 0, -1))
        if s < 0:
            bracket = bracket.mirror("XZ")
        a.add(
            side + "_shoulder_seat",
            bracket,
            up="y" if s > 0 else "-y",
            note="肩俯仰座 · 先固定电机",
        )
    neck_x = -2.04165
    base = 126 - (p.face_span + p.depth) / 2
    motor(a, p, "head", (neck_x, 0, 126 - p.face_span / 2), "z", "x")
    bracket = rounded(block(-30, 26, -13, 13, base - d.motor_wall, base), "z", 2)
    bracket = bracket.fuse(block(-30, -22, -12, 12, base - 1, 107.5))
    bracket = bracket.cut(*[bore((-26, y, 102.5), "x", d.pilot, 12) for y in (-8, 8)])
    bracket = holes(bracket, p, d, (neck_x, 0, base - d.motor_wall / 2), "z", (0, 1, 0), (1, 0, 0))
    a.add("neck_shelf", bracket, note="颈部顶托 · 盘朝上")


def rear_fasteners(p):
    return [
        bore((-33, y, z), "x", p.pass_hole, 9)
        for y, z in ((-24.732, 85.8), (24.732, 85.8), (-8, 102.5), (8, 102.5))
    ]


def spine_and_power(a, p, d, deck):
    wall = rounded(block(-33, -30, -34, 34, deck, 107.5), "x", 2)
    shoe = block(-30, -22, -32, 32, deck, deck + 6.6)
    cuts = rear_fasteners(p)
    cuts += [bore((-26, y, deck + 3), "z", d.pilot, 11) for y in (-27, 0, 27)]
    for s in (-1, 1):
        cuts += [bore((-31.5, s * 24.732, 61), "x", p.pass_hole, 8)]
        for z in (44, 75):
            cuts.append(rounded(box((-31.5, s * 24.732, z), (8, 9, 12)), "x", 1.6))
    # Two replaceable straps retain the distribution board against an insulated pad.
    w = d.distribution_width / 2
    h = d.distribution_height / 2
    rails = [shoe, block(-30, -21, -w - 2, w + 2, 58 - h - 2.4, 58 - h)]
    for s in (-1, 1):
        rails.append(box((-26, s * (w + 1.5), 58), (8, 2, 2 * h)))
        for z in (47, 69):
            cuts.append(box((-31.5, s * 16, z), (8, 2.8, 7)))
    a.add(
        "thorax_spine", wall.fuse(*rails).cut(*cuts).clean(), up="x", note="后胸梁 · 分电托和线束窗"
    )
    a.ref("distribution_envelope", block(-29, -29 + d.distribution_depth, -w, w, 58 - h, 58 + h))


def battery_bay(a, p, d, deck):
    floor = deck + 3.6
    w = d.battery_width / 2 + 1
    ceiling = floor + d.battery_height + 2
    front = -7 + d.battery_depth + 2
    # One open-ended tray. Hook-and-loop straps thread through both side walls.
    tray = block(-11.4, front, -w - 2.4, w + 2.4, deck, ceiling + 2.4)
    tray = tray.cut(block(-9, front + 1, -w, w, floor, ceiling))
    cuts = [bore((x, y, deck + 2), "z", d.pilot, 6) for x, y in product((-5, 8), (-7, 7))]
    for z in (floor + 12, ceiling - 12):
        cuts.append(box((-7.4, 0, z), (2.6, 44, 11)))
    for z in (floor + 10, ceiling - 10):
        cuts.append(rounded(box((-10, 0, z), (8, 2 * w - 7, 12)), "x", 2.8))
    cuts.append(rounded(box((2, 0, ceiling + 1), (12, 15, 6)), "z", 2.5))
    a.add("battery_cassette", tray.cut(*cuts).clean(), up="x", note="前抽电池托 · 穿两条可拆软带")
    a.ref("battery_envelope", block(-7, front - 2, 1 - w, w - 1, floor + 1, ceiling - 1))


# Rigid C1 stack. Four tie bolts pass through the outboard rails, not through C1.
POST_Y = 29
POST_Z = (92.5, 115.5)
RAIL_Y = 39.25
RAIL_Z = (90, 116.5)
J14_Y = -24.945
J14_Z = 107.445


def carrier(a, p, d):
    plate = rounded(block(-35.4, -33, -42, 42, 81.5, 119.5), "x", 2)
    cover_x = -33 - d.guard_depth
    cover = rounded(block(cover_x, cover_x + 2.4, -42, 42, 72, 122.5), "x", 3)
    lips = [box((-28.4, s * 6, 108.7), (9.2, 6, 2.4)) for s in (-1, 1)]
    # Two small tabs must share a face with the backplate.
    plate = plate.fuse(*lips).cut(*rear_fasteners(p))
    for s, h in product((-1, 1), RAIL_Z):
        bolt = bore((-60, s * RAIL_Y, h), "x", d.rail_hole, 100)
        plate = plate.cut(bolt)
        cover = cover.cut(bolt)
    cuts = [rounded(box((cover_x + 1, y, 98), (6, 5, 31)), "x", 2) for y in range(-28, 29, 8)]
    cover = cover.cut(*cuts)
    plate = plate.cut(*[rounded(box((-34, y, 101), (6, 6, 25)), "x", 2.5) for y in (-18, 0, 18)])
    a.add("controller_backplate", plate.clean(), up="x", note="上胸背板 · 双定位舌")
    a.add("controller_guard", cover.clean(), up="x", note="后护板 · 通风格栅")


def corner(a, s, index, d):
    # Positive Y geometry, mirrored at the very end. Seat, spacer and pressure
    # strip each print on a flat face, so the small bearing lips need no bridges.
    h = POST_Z[index]
    rail_z = RAIL_Z[index]
    lo, hi = (86.5, 93.5) if not index else (114, 119)
    strip0 = h if index else h - 2
    hat_x = -46 - d.header_gap
    pilot = bore((-60, RAIL_Y, rail_z), "x", d.rail_hole, 100)

    def rail(start, end):
        return block(start, end, 36.5, 42, lo, hi)

    def pad(start, end):
        return block(start, end, POST_Y, 36.5, strip0, strip0 + 2)

    zero = rail(-45, -35.4).fuse(
        pad(-43.4, -35.4),
        bore((-39.4, POST_Y, h), "x", 5, 8),
        bore((-42.85, POST_Y, h), "x", 2.25, 1.1),
    )
    if s < 0 and not index:
        # Low right rail supports the J14 tie-down without touching the cable.
        zero = zero.fuse(
            block(-43.4, -35.4, 36.5, 42, 78.3, 87),
            block(-43.4, -35.4, 18, 36.6, 78.3, 81.5),
            block(-52, -43.4, 18, 31, 78.3, 81.5),
        )
        zero = zero.cut(*[box((-48, -J14_Y + v, 80), (4, 2.4, 6)) for v in (-4, 4)])
    spacer = rail(hat_x, -45).fuse(pad(hat_x + 1, -45))
    clamp = rail(-33 - d.guard_depth + 2.4, hat_x).fuse(pad(hat_x - 2.4, hat_x))
    name = ("left" if s > 0 else "right") + ("_upper" if index else "_lower")
    for tag, solid, up, label in [
        ("zero_seat", zero, "-x", "ZERO 定位柱"),
        ("board_gap", spacer, "-x", "板间绝缘垫"),
        ("hat_clamp", clamp, "-x", "C1 外角压条"),
    ]:
        part = solid.cut(pilot).clean()
        if s < 0:
            part = part.mirror("XZ")
        a.add(name + "_" + tag, part, up=up, note=label)


def electronics(a, d):
    hat_x = -46 - d.header_gap

    def pcb(solid, drill):
        seats = [bore((-52, y, z), "x", drill, 42) for y, z in product((-POST_Y, POST_Y), POST_Z)]
        return rounded(solid, "x", 3.5).cut(*seats)

    zero = pcb(block(-45, -43.4, -32.5, 32.5, 89, 119), 2.8)
    a.ref("radxa_zero_3w", zero)
    a.ref("zero_component_zone", block(-50.5, -45, -21, 22, 97, 118))
    a.ref("zero_tf_slot", block(-43.4, -41, -32.5, -18, 97, 111))
    hat = pcb(block(hat_x, hat_x + 1, -32.495, 32.505, 88.095, 118.995), 2.7)
    a.ref("pollen_c1", hat)
    # Reserve the whole pin stack and explicitly model the production keep-outs.
    for key, (yl, zl, yr, zr, _, height) in BOUNDS.items():
        if key == "J4":
            start, end = hat_x + 1, -45
        else:
            start = hat_x - (16 if key == "J14" else height - 0.96)
            end = hat_x
        a.ref("c1_" + key.lower(), block(start, end, yl, yr, zl + 104, zr + 104))


def harness(a, d):
    # Three tangent R8 centreline bends: down, forward through the shoulder seat,
    # then inward. Ends before the separately sized power and signal junctions.
    x = -46 - d.header_gap - 16
    y = J14_Y
    z = J14_Z
    r = 8
    diag = r / 2**0.5
    start = (x, y, z)
    first = (x - r, y, z - r)
    second = (x - r, y, 76 + r)
    third = (x, y, 76)
    fourth = (-26, y, 76)
    fifth = (-18, y + r, 76)
    curve = cq.Edge.makeThreePointArc
    line = cq.Edge.makeLine
    path = cq.Wire.assembleEdges(
        [
            curve(start, (x - diag, y, z - r + diag), first),
            line(first, second),
            curve(second, (x - diag, y, 76 + r - diag), third),
            line(third, fourth),
            curve(fourth, (-26 + diag, y + r - diag, 76), fifth),
            line(fifth, (-18, -14, 76)),
        ]
    )
    lead = cq.Workplane("YZ", origin=start).circle(2).sweep(path)
    a.ref("j14_ttl_harness", lead)


def build(a, p, d=Params()):
    deck = (p.face_span + p.depth) / 2 + d.motor_wall
    straight = (p.face_span + p.depth) / 2 + p.plug_length
    if (
        50.5 - straight < d.battery_width / 2 + 4.4
        or 126 - straight < deck + d.battery_height + 8.6
    ):
        raise ValueError("Shoulder or neck lead clearance at the battery bay")
    pelvis(a, p, d, deck)
    shoulders_and_neck(a, p, d)
    spine_and_power(a, p, d, deck)
    battery_bay(a, p, d, deck)
    carrier(a, p, d)
    for s, i in product((-1, 1), range(2)):
        corner(a, s, i, d)
    electronics(a, d)
    harness(a, d)
