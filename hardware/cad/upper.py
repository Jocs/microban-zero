"""Printable arms and head in the Microban zero pose. All dimensions in mm."""

from dataclasses import dataclass

import cadquery as cq

from hardware.cad.common import bore, box


@dataclass(frozen=True)
class Params:
    arm_y: float = 70
    shoulder_z: float = 81
    pitch_face: float = 50.5
    humerus: float = 51.5
    forearm: float = 71.5
    palm_offset: float = 10.5
    gap: float = 0.2  # per side on the two-sided forks
    head_x: float = -2.04165
    neck_z: float = 126
    head_length: float = 40
    head_width: float = 50
    head_height: float = 32.95
    shell: float = 1.4
    pilot: float = 1.6  # only the four shell-to-base screws
    wire_diameter: float = 3
    wire_length: float = 8

    def __post_init__(self):
        if self.gap < 0 or min(self.wire_diameter, self.wire_length, self.pilot) <= 0:
            raise ValueError("Check arm gap, wire and shell pilot dimensions")
        if not (
            0 < self.shell < 5
            and self.head_height > 30
            and self.head_width >= 40
            and self.head_length >= 39
        ):
            raise ValueError("The crown, vents and mounting ears need a larger head")
        if self.forearm <= 57 or self.arm_y <= self.pitch_face:
            raise ValueError("Check the forearm window length and shoulder plate spacing")


def _rounded(center, size, radius, axis="Z"):
    part = cq.Workplane("XY").box(*size).edges("|" + axis).fillet(radius)
    return part.val().translate(center)


def _flange(p, part, center, axis):
    """Fixed drive plate. Four screws on the cardinal holes of the 8-hole disc."""
    x, y, z = center
    holes = [bore(center, axis, p.center_clearance, p.plate + 2)]
    for offset in (-p.pcd / 2, p.pcd / 2):
        other = (x, y, z + offset) if axis == "y" else (x, y + offset, z)
        holes.append(bore((x + offset, y, z), axis, p.pass_hole, p.plate + 2))
        holes.append(bore(other, axis, p.pass_hole, p.plate + 2))
    return part.cut(*holes).clean()


def _fork(p, d, part, axis):
    """Open-ended slot admits the centre screw. Three screws on each cheek."""
    span = p.face_span + 2 * (d.gap + p.plate) + 2
    shoulder = axis == "x"
    slot = (span, 12, p.center_clearance) if shoulder else (p.center_clearance, span, 12)
    opening = (0, 6, 0) if shoulder else (0, 0, 6)
    r = p.pcd / 2
    holes = [(0, -r, 0), (0, 0, r), (0, 0, -r)] if shoulder else [(0, 0, -r), (r, 0, 0), (-r, 0, 0)]
    part = part.cut(box(opening, slot)).cut(bore((0, 0, 0), axis, p.center_clearance, span))
    return part.cut(*(bore(c, axis, p.pass_hole, span) for c in holes)).clean()


def _shoulder(p, d):
    # Roll shaft at the origin. Slide the humerus in from the outside.
    t = p.plate
    half = p.face_span / 2 + d.gap + t
    reach = d.arm_y - d.pitch_face
    center = (0, -reach + t / 2, 0)
    bridge = box(center, (2 * half, t, 19))
    # Open the lower rear edge towards the roll connector. A tie fits the front slot.
    bridge = bridge.cut(box((-9, center[1], -8), (8.5, t + 2, 7)))
    bridge = bridge.cut(_rounded((11, center[1], 0), (2.6, t + 2, 6), 1, "Y"))
    part = _flange(p, bridge, center, "y")
    for x in (-half + t / 2, half - t / 2):
        height = 18 if x < 0 else 19
        cheek = box((x, -reach / 2, 0), (t, reach, height))
        if x < 0:
            # Inner roll connector sweeps past the lower edge of the rear cheek.
            cheek = cheek.cut(_rounded((x, -7.8, -8), (t + 2, 9.6, 7.8), 1.4, "X"))
        part = part.fuse(cheek, bore((x, 0, 0), "x", height, t))
    return _fork(p, d, part, "x")


def _humerus(p, d):
    # Two perpendicular sets of ears join the tail holes of the two housings.
    mid = -d.humerus / 2
    web = d.humerus - 2 * (p.length - p.shaft_offset + d.gap)
    if web < 1.6:
        raise ValueError("The gap between arm motors leaves less than 1.6 mm for the web")
    half = p.depth / 2 + d.gap + p.plate
    outer = (2 * half, 2 * half, web)
    part = _rounded((0, 0, mid), outer, 2.5)
    part = part.cut(_rounded((0, 0, mid), (14, 14, web + 2), 3))
    # Rear tie point for the short elbow-to-roll lead.
    part = part.fuse(_rounded((-half - 1.5, 0, mid), (7, 11, web), 2))
    part = part.cut(_rounded((-half - 2.5, 0, mid), (2.2, 6, web + 2), 0.9))
    tail_hole = (p.length + p.bolt_span) / 2 - p.shaft_offset
    dz = d.humerus / 2 - tail_hole
    height = dz + 3.2
    for sign in (-1, 1):
        offset = sign * (half - p.plate / 2)
        width = p.bolt_width + 6.4
        top = _rounded((offset, 0, mid + height / 2), (p.plate, width, height), 2, "X")
        bottom = _rounded((0, offset, mid - height / 2), (width, p.plate, height), 2, "Y")
        part = part.fuse(top, bottom)
    for off in (-p.bolt_width / 2, p.bolt_width / 2):
        part = part.cut(bore((0, off, mid + dz), "x", p.pass_hole, 2 * half + 2))
        part = part.cut(bore((off, 0, mid - dz), "y", p.pass_hole, 2 * half + 2))
    return part.clean()


def _forearm(p, d):
    # YZ profile. Narrow the distal fork to clear the outside of the hip.
    half = p.face_span / 2 + d.gap + p.plate
    end = -d.forearm
    width = 18
    t = p.plate
    grip = half - d.palm_offset
    if not (2 * t < grip < half):
        raise ValueError("Check palm width and forearm plate thickness")

    def cheek(sign):
        # Sweep only the inboard cheek out of the thigh's yaw envelope.
        outer = sign * half
        tip = d.palm_offset + sign * grip
        edge = [(outer, 0), (outer, -13), (tip, end + 31), (tip, end + 4)]
        section = edge + [(y - sign * t, z) for y, z in reversed(edge)]
        wall = cq.Workplane("YZ", origin=(-width / 2, 0, 0)).polyline(section).close()
        return wall.extrude(width).val().fuse(bore((0, outer - sign * t / 2, 0), "y", width, t))

    palm = _rounded((0, d.palm_offset, end + 3), (width, 2 * grip, 6), 1.8)
    part = palm.fuse(cheek(1), cheek(-1))
    # The inward idler face carries the plugs. Keep the rear lead clear at full flexion.
    inward = -half + t / 2
    part = part.cut(box((0, inward, 8), (width + 2, t + 2, 8)))
    part = part.cut(bore((-10, inward, -5.3), "y", 4.4, t + 2))
    for low, high in ((end + 10, -39), (-35, -11)):
        window = _rounded((0, 0, (low + high) / 2), (9, 2 * half + 2, high - low), 4, "Y")
        part = part.cut(window)
    return _fork(p, d, part, "y")


def _head(p, d):
    # Work in the head frame. The envelope centre is 4.5 mm ahead of the yaw axis.
    length, width, h, t = d.head_length, d.head_width, d.head_height, d.shell
    base = _rounded((4.5, 0, p.plate / 2), (length, width, p.plate), 9)
    base = base.cut(_rounded((4.5, 0, p.plate / 2), (length - 6, width - 15, p.plate + 2), 6))
    base = base.fuse(bore((0, 0, p.plate / 2), "z", 20, p.plate))
    for x in (-4, 6):
        base = base.fuse(box((x, 0, p.plate / 2), (4, width - 12, p.plate)))
    base = _flange(p, base, (0, 0, p.plate / 2), "z")

    def crown(inset):
        body = cq.Workplane("XY").box(length - 2 * inset, width - 2 * inset, h - inset)
        body = body.edges("|Z").fillet(9 - inset).edges(">Z").fillet(5 - inset)
        return body.val().translate((4.5, 0, (h - inset) / 2))

    shell = crown(0).cut(crown(t))
    shell = shell.cut(box((4.5, 0, 0), (length + 2, width + 2, 2 * p.plate)))
    for x in (-3, 12):
        for sign in (-1, 1):
            y = sign * (width / 2 - t - d.gap - 2.5)
            ear = _rounded((x, y, p.plate + 2.8), (6, 5, 6.4), 0.8)
            base = base.fuse(ear)
        center = (x, 0, p.plate + 3)
        shell = shell.cut(bore(center, "y", p.pass_hole, width + 2))
        base = base.cut(bore(center, "y", d.pilot, width + 2))

    # Pill-shaped eyes and a round-ended smile on the +X side.
    face = 4.5 + length / 2 - t / 2
    for eye in (-9.5, 9.5):
        shell = shell.cut(_rounded((face, eye, 20.5), (t + 2, 5.2, 9), 2.5, "X"))
    smile = (
        cq.Workplane("YZ", origin=(face - t / 2 - 1, 0, 0))
        .moveTo(-5, 13.5)
        .threePointArc((0, 11.5), (5, 13.5))
        .threePointArc((6, 12.5), (5, 11.5))
        .threePointArc((0, 9.5), (-5, 11.5))
        .threePointArc((-6, 12.5), (-5, 13.5))
        .close()
        .extrude(t + 2)
    )
    shell = shell.cut(smile.val())
    for x, height in ((0, 8), (5, 13), (10, 8)):
        shell = shell.cut(_rounded((x, 0, 18.5), (3, width + 2, height), 1.4, "Y"))
    return base.clean(), shell.clean()


def build(a, p, d=Params()):
    elbow_z = d.shoulder_z - d.humerus
    shoulder = _shoulder(p, d).translate((0, d.arm_y, d.shoulder_z))
    bridge = _humerus(p, d).translate((0, d.arm_y, d.shoulder_z))
    forearm = _forearm(p, d).translate((0, d.arm_y, elbow_z))
    for side, sign, out in (("left", 1, "y"), ("right", -1, "-y")):
        pitch, roll, elbow = (side + "_" + n for n in ("shoulder_pitch", "shoulder_roll", "elbow"))
        a.motor(roll, (0, sign * d.arm_y, d.shoulder_z), "x", "-z", roll, shaft=pitch)
        a.motor(elbow, (0, sign * d.arm_y, elbow_z), out, "z", roll)
        # Straight cable stubs from the rear case face. The elbow ends this branch.
        run = (p.depth + d.wire_length) / 2
        for name, y in (("inner", -6.9), ("outer", 6.9)):
            center = (-run, sign * (d.arm_y + y), d.shoulder_z - 8.75)
            a.ref(f"wire_{roll}_{name}", bore(center, "x", d.wire_diameter, d.wire_length), roll)
        center = (-6.9, sign * (d.arm_y - run), elbow_z + 8.75)
        a.ref(f"wire_{elbow}", bore(center, "y", d.wire_diameter, d.wire_length), roll)
        for name, part, link, up, note in (
            ("shoulder", shoulder, pitch, out, "肩横滚双盘叉"),
            ("humerus", bridge, roll, "z", "上臂十字连接座，桥下加支撑"),
            ("forearm", forearm, elbow, "z", "前臂双盘叉，掌端贴床"),
        ):
            a.add(
                side + "_" + name, part if sign == 1 else part.mirror("XZ"), link, up=up, note=note
            )
    base, shell = _head(p, d)
    neck = (d.head_x, 0, d.neck_z)
    a.add("head_base", base.translate(neck), "head", note="头部舵盘座")
    a.add("head_shell", shell.translate(neck), "head", up="-z", note="笑脸薄壳，头顶贴床")
