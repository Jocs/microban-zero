"""Use the stock Microban torso and its internal board posts. All distances in mm."""

from dataclasses import dataclass
from itertools import product
from math import isfinite, sqrt

import cadquery as cq
import numpy as np

from hardware.cad.common import bore, box, direction
from hardware.cad.original import solid
from hardware.mount_c1_step import BOUNDS

NECK_X = -2.04165243
BOARD_X = 26.5  # The four internal post ends of the unmodified Rhoban chest.
BOARD_Z = 59.0
BOARD_HOLES = tuple(product((-11.5, 11.5), (30, 88)))


@dataclass(frozen=True)
class Params:
    """Local clearances and fit samples. Pin length and cable exit are provisional."""

    case_gap: float = 0.15
    disc_gap: float = 0.8
    header_gap: float = 10
    pin_reach: float = 8.5
    j14_exit: float = 12
    bend_radius: float = 8
    battery_depth: float = 18.5
    battery_width: float = 40
    battery_height: float = 75

    def __post_init__(self):
        if not all(isfinite(v) and v > 0 for v in vars(self).values()):
            raise ValueError("Invalid torso dimension")
        if not 0.05 <= self.case_gap <= 0.4 or not 0.5 <= self.disc_gap <= 1:
            raise ValueError("Check HD case and idler clearances")
        if self.battery_depth > 19 or self.battery_width > 40 or self.battery_height > 76:
            raise ValueError("Use the existing rear battery bay")
        if self.header_gap < 9.7 or not 2 <= self.pin_reach + 4 - self.header_gap <= 3.5:
            raise ValueError("Check C1 solder tails and header engagement")
        if self.j14_exit < 10 or not 8 <= self.bend_radius <= 10:
            raise ValueError("Check J14 plug and lead curvature")
        if self.hat_x - self.j14_exit - self.bend_radius - 2 < -9:
            raise ValueError("J14 lead would crowd the battery bay")

    @property
    def hat_x(self):
        return BOARD_X - 1.6 - self.header_gap - 1


def motor(a, p, name, center, axis, tail):
    a.motor(name, center, axis, tail)
    normal, along = direction(axis), direction(tail)
    mid = np.array(center) - normal * (p.depth + p.plug_length) / 2 + along * 8.75
    leads = [bore(mid + np.cross(normal, along) * v, axis, 3.6, p.plug_length) for v in (-6.9, 6.9)]
    a.ref("lead_space_" + name, cq.Compound.makeCompound(leads))


def housings(a, p, d):
    # The five stock front seats and paired case screw locations coincide with
    # the HD drawing. Reject other batches that would silently miss those holes.
    if not (
        (p.face_span - p.depth) / 2 == 3
        and p.width == 20
        and p.length == 34
        and p.shaft_offset == 9.5
        and p.bolt_span == 30
        and p.bolt_width == 16
    ):
        raise ValueError("HD datum changed. Recheck the original torso sockets and screw holes")
    chest = solid("chest")
    cup = p.disc_diameter + 2 * d.disc_gap
    g = d.case_gap
    # Keep the original pelvis, including its bearing seats. Cut only the
    # overhanging chest ribs above the two additional HD idler discs.
    a.add("pelvis", solid("pelvis"), up="-z", note="原版骨盆 · 保留止推垫片座")
    for side, s in (("left", 1), ("right", -1)):
        motor(a, p, side + "_hip_yaw", (0, s * 36, p.face_span / 2), "-z", "-y" if s > 0 else "y")
        motor(
            a,
            p,
            side + "_shoulder_pitch",
            (0, s * (50.5 - p.face_span / 2), 81),
            "y" if s > 0 else "-y",
            "-z",
        )
        # Relieve the square lower case corners at the existing shoulder shelf.
        chest = chest.cut(
            bore(
                (0, s * 36, 26), "z", cup, 2 * (p.face_span + p.rear_projection + d.disc_gap - 26)
            ),
            box((0, s * (36 - g / 2), 59.5), (p.width + 2 * g, p.depth + g, 6)),
            # With the bearing support removed, the fixed drive disc must
            # slide down past the inner 1 mm shoulder lip.
            box((0, s * 48, 90), (p.disc_diameter + 2 * g, 2, 18)),
            *(
                bore((x, s * 49, 58.5), "y", p.pass_hole, 5)
                for x in (-p.bolt_width / 2, p.bolt_width / 2)
            ),
        )
        name = side + "_arm_bearing_support"
        a.add(name, solid(name), up="y" if s > 0 else "-y", note="原版肩轴承托 · 槽朝上")
    a.add("chest", chest.clean(), note="原胸壳 · 髋从动盘及肩壳局部让位")
    motor(a, p, "head", (NECK_X, 0, 126 - p.face_span / 2), "z", "x")
    lid = solid("trunk_top").cut(
        box(
            (NECK_X + p.length / 2 - p.shaft_offset, 0, 105),
            (p.length + 2 * g, p.width + 2 * g, 10),
        ),
        bore((NECK_X, 0, 99), "z", cup, 10),
        *(box((NECK_X + 8.75, y, 99), (9.8, 6.4, 10)) for y in (-6.9, 6.9)),
    )
    a.add("trunk_top", lid.clean(), up="-z", note="原上盖 · 颈从动盘与双引线窗")


def electronics(a, d):
    # Rotate the original C1 drawing axes (u,v) to torso (Z,-Y), so J14
    # faces inwards low in the chest. No exterior support or extra case.
    def zone(x0, x1, u0, v0, u1, v1):
        return box(
            ((x0 + x1) / 2, -(v0 + v1) / 2, BOARD_Z + (u0 + u1) / 2), (x1 - x0, v1 - v0, u1 - u0)
        )

    def pcb(body, diameter):
        plate = cq.Workplane(obj=body).edges("|X").fillet(3.5).val()
        return plate.cut(*(bore((20, y, z), "x", diameter, 40) for y, z in BOARD_HOLES))

    zero_x = BOARD_X - 1.6
    a.ref("radxa_zero_3w", pcb(zone(zero_x, BOARD_X, -32.5, -15, 32.5, 15), 2.8))
    a.ref("zero_component_zone", zone(zero_x - 5.5, zero_x, -21, -7, 22, 14))
    a.ref("zero_tf_slot", zone(BOARD_X, BOARD_X + 2.4, -32.5, -7, -18, 7))
    x = d.hat_x
    a.ref("pollen_c1", pcb(zone(x, x + 1, -32.495, -15.905, 32.505, 14.995), 2.7))
    for key, (u0, v0, u1, v1, bottom, height) in BOUNDS.items():
        if key == "J4":
            start, end = x + 1, zero_x
        else:
            start = x - (d.j14_exit if key == "J14" else height - 0.96)
            end = x
            if bottom < 0:
                a.ref("pins_" + key.lower(), zone(x + 1, x + 1 - bottom, u0, v0, u1, v1))
        a.ref("c1_" + key.lower(), zone(start, end, u0, v0, u1, v1))
    # Stock Ø6 posts would leave only 0.055 at J13. Keep the original Ø2.7
    # bore, narrowing the sleeve for 0.555 nominal clearance to the pin envelope.
    for i, (y, z) in enumerate(BOARD_HOLES, 1):
        c = (zero_x - d.header_gap / 2, y, z)
        spacer = bore(c, "x", 5, d.header_gap).cut(bore(c, "x", 2.7, d.header_gap + 2))
        a.add(f"board_spacer_{i}", spacer, up="x", note="ZERO 与 C1 板间绝缘隔柱")
        a.ref(f"board_screw_head_{i}", bore((x - 0.8, y, z), "x", 3.8, 1.6))
    # Short free lead to the lower right empty volume, not an electrical connection.
    r = d.bend_radius
    x -= d.j14_exit
    y, z = -3.445, BOARD_Z - 24.945
    start = (x, y, z)
    middle = (x - r / sqrt(2), y - r + r / sqrt(2), z)
    end = (x - r, y - r, z)
    path = cq.Wire.assembleEdges(
        [cq.Edge.makeThreePointArc(start, middle, end), cq.Edge.makeLine(end, (x - r, -18, z))]
    )
    a.ref("j14_ttl_harness", cq.Workplane("YZ", origin=start).circle(2).sweep(path))


def build(a, p, d=Params()):
    housings(a, p, d)
    electronics(a, d)
    # The original rear pocket and switch opening remain in place.
    a.ref(
        "battery_envelope",
        box(
            (-10 - d.battery_depth / 2, 0, 13 + d.battery_height / 2),
            (d.battery_depth, d.battery_width, d.battery_height),
        ),
    )
    a.ref("bms_envelope", box((-7.5, 0, 63.15), (5, 16, 41)))
    switch = box((-14, 20, 102.5), (16.8, 11.8, 10))
    a.ref(
        "switch_envelope",
        switch.fuse(box((-14, 20, 108.5), (21, 15, 2)), box((-14, 20, 111.5), (16, 10, 4))),
    )
