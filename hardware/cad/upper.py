"""Local HD-1910 interface edits to the original Microban arm and head solids, mm."""

from dataclasses import dataclass
from math import hypot

from hardware.cad.common import bore, box
from hardware.cad.original import solid
from hardware.cad.torso import NECK_X


@dataclass(frozen=True)
class Params:
    gap: float = 0.1  # Each fork face and housing side, not the whole width.
    elbow_shift: float = 1.0  # Along the original hinge, split 33 - 29 mm evenly.
    wire_diameter: float = 3
    wire_length: float = 4.5

    def __post_init__(self):
        if not (0 <= self.gap <= 0.25 and 0.8 <= self.elbow_shift <= 1.2):
            raise ValueError("Check original arm cheek thickness and bearing clearance")
        if not (0 < self.wire_diameter <= 4 and 0 < self.wire_length <= 12):
            raise ValueError("Check HD connector clearance")


def _ports(p, c, axis, span):
    """PCD 12 already matches four of the eight holes. Keep the existing counterbores."""
    x, y, z = c
    holes = [bore(c, axis, p.center_clearance, span)]
    for off in (-p.pcd / 2, p.pcd / 2):
        if axis != "x":
            holes.append(bore((x + off, y, z), axis, p.pass_hole, span))
        if axis != "y":
            holes.append(bore((x, y + off, z), axis, p.pass_hole, span))
        if axis != "z":
            holes.append(bore((x, y, z + off), axis, p.pass_hole, span))
    return holes


def _shoulder(src, p, d):
    # Pitch mounting boss and roll fork. The centre screws enter along blind tracks.
    tools = _ports(p, (0, 52.5, 81), "y", 5)
    tools.extend(_ports(p, (0, 70, 81), "x", 38))
    half = p.face_span / 2 + d.gap
    tools.append(box((0, 71, 81), (2 * half, 21, 26)))
    for side, depth in ((1, p.front_projection), (-1, p.rear_projection)):
        reach = p.face_span / 2 + depth + 0.3
        tools.append(box((side * (reach - 1), 75, 81), (2, 10, p.head_od + 0.45)))
    # The inboard lead sweeps past the rear cheek. Preserve the circular land.
    keep = 2 * (hypot(6.9, 8.75) - d.wire_diameter / 2 - 0.3)
    notch = box((-15.5, 68.5, 71), (7, 15, 8)).cut(bore((0, 70, 81), "x", keep, 40))
    return src.cut(*tools, notch).clean()


def _humerus(src, p, d):
    # Preserve the crosspiece. Offset just the lower mounting surfaces to
    # centre the HD discs between the asymmetric cheeks of the original radius.
    y = 70 + d.elbow_shift
    tabs = [
        box((0, edge + d.elbow_shift / 2 - 0.1, 51.5), (20, d.elbow_shift + 0.2, 5))
        for edge in (58.5, 83.9)
    ]
    depth, width = p.depth + 2 * d.gap, p.width + 2 * d.gap
    tail = p.length - p.shaft_offset
    holes = [
        box((0, 70, 85 - tail), (depth, width, 8)),
        box((0, y, 25.5 + tail), (width, depth, 8)),
    ]
    row = (p.length + p.bolt_span) / 2 - p.shaft_offset
    for off in (-p.bolt_width / 2, p.bolt_width / 2):
        holes.append(bore((0, 70 + off, 81 - row), "x", p.pass_hole, 32))
        holes.append(bore((off, y, 29.5 + row), "y", p.pass_hole, 32))
    return src.fuse(*tabs).cut(*holes).clean()


def _radius(src, p, d):
    # Replace the XL idle bearing recess with a flat driven face. Nothing is
    # changed below the elbow pocket or on the tapered palm.
    y = 70 + d.elbow_shift
    hub = bore((0, 56, 29.5), "y", 8, 3)
    tools = _ports(p, (0, y, 29.5), "y", 38)
    half = p.face_span / 2 + d.gap
    tools.append(box((0, y, 35), (20, 2 * half, 34)))
    for side, depth in ((1, p.front_projection), (-1, p.rear_projection)):
        reach = p.face_span / 2 + depth + 0.3
        tools.append(box((0, y + side * (reach - 1), 34.5), (p.head_od + 0.45, 2, 10)))
    return src.fuse(hub).cut(*tools).clean()


def build(a, p, d=Params()):
    if (p.pcd, p.bolt_width, p.bolt_span, p.length, p.shaft_offset) != (12, 16, 30, 34, 9.5):
        raise ValueError("Changing existing hole centres requires plugging the original holes")
    if not (2.2 <= p.pass_hole <= 2.5 and 6 <= p.center_clearance <= 7):
        raise ValueError("Check existing through holes and remaining material on the forks")
    thin = 16.5 - abs(1 - d.elbow_shift) - p.face_span / 2
    if thin - max(p.front_projection, p.rear_projection) - 0.3 < 0.65:
        raise ValueError("Centre screw guide leaves too little material")
    for side, sign, out in (("left", 1, "y"), ("right", -1, "-y")):
        pitch, roll, elbow = (side + "_" + n for n in ("shoulder_pitch", "shoulder_roll", "elbow"))
        y = 70 + d.elbow_shift
        a.motor(roll, (0, sign * 70, 81), "x", "-z", roll, shaft=pitch)
        a.motor(elbow, (0, sign * y, 29.5), out, "z", roll)
        run = (p.depth + d.wire_length) / 2
        for name, offset in (("inner", -6.9), ("outer", 6.9)):
            center = (-run, sign * (70 + offset), 81 - 8.75)
            a.ref(f"wire_{roll}_{name}", bore(center, "x", d.wire_diameter, d.wire_length), roll)
        center = (-6.9, sign * (y - run), 29.5 + 8.75)
        a.ref(f"wire_{elbow}", bore(center, "y", d.wire_diameter, d.wire_length), roll)
        for name, modify, link, up, note in (
            (
                "shoulder",
                _shoulder,
                pitch,
                "-y" if sign > 0 else "y",
                "原肩叉 · 飞特盘孔、导槽及出线",
            ),
            ("humerus", _humerus, roll, "z", "原上臂十字座 · 壳体配合面"),
            ("radius", _radius, elbow, out, "原前臂 · 改双盘接口"),
        ):
            key = side + "_" + name
            part = solid(key)
            if sign < 0:
                part = part.mirror("XZ")
            part = modify(part, p, d)
            a.add(key, part if sign > 0 else part.mirror("XZ"), link, up=up, note=note)
    # Keep the original head, including its four top access bores. Only the
    # underside needs a blind pocket for the protruding HD centre screw.
    holes = _ports(p, (NECK_X, 0, 127.5), "z", 4)
    holes[0] = bore((NECK_X, 0, 126), "z", p.center_clearance, 2 * (p.front_projection + 0.3))
    head = solid("head").cut(*holes)
    a.add("head", head, "head", up="z", note="原装饰头 · 仅底座孔及中心帽避空")
