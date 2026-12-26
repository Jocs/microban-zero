"""Shared, torso-centred coordinates for the microban-zero trial fit kit (mm)."""

import re
from dataclasses import dataclass

import cadquery as cq
import numpy as np

from hardware.ankle import Fit


def direction(axis):
    if axis not in ("x", "y", "z", "-x", "-y", "-z"):
        raise ValueError(f"Invalid axis {axis}")
    return np.eye(3)["xyz".index(axis[-1])] * (-1 if axis.startswith("-") else 1)


def box(center, size):
    if min(size) <= 0:
        raise ValueError(f"Invalid box {size}")
    return cq.Solid.makeBox(*map(float, size), tuple(np.array(center) - np.array(size) / 2))


def bore(center, axis, diameter, length):
    if min(diameter, length) <= 0:
        raise ValueError("Negative or zero hole dimension")
    u = direction(axis)
    return cq.Solid.makeCylinder(diameter / 2, length, tuple(center - u * length / 2), tuple(u))


@dataclass
class Part:
    shape: cq.Shape
    link: str
    up: str | None
    note: str


class Kit:
    def __init__(self, p: Fit):
        self.p = p
        self.parts = {}
        self.motors = {}

    def add(self, name, shape, link="torso", *, up="z", note=""):
        if not re.fullmatch(r"[a-z][a-z0-9_]*", name) or name in self.parts:
            raise ValueError(f"Invalid or duplicate part name {name}")
        if isinstance(shape, cq.Workplane):
            (shape,) = shape.vals()
        if up is not None:
            direction(up)
            if len(shape.Solids()) != 1:
                raise ValueError(f"{name} must be one solid, found {len(shape.Solids())}")
            shape = shape.Solids()[0]
        if not shape.isValid() or shape.Volume() <= 0:
            raise ValueError(f"Invalid solid {name}")
        self.parts[name] = Part(shape, link, up, note)

    def ref(self, name, shape, link="torso"):
        self.add(name, shape, link, up=None, note="参考件，不打印")

    def motor(self, joint, center, axis, tail, link="torso", *, shaft=None):
        """Envelope from HD drawing. No imported servo mesh or inferred threads."""
        p = self.p
        u, v = direction(axis), direction(tail)
        if u @ v or joint in self.motors:
            raise ValueError(f"Invalid motor placement {joint}")
        c = np.array(center, float)
        sizes = abs(u) * p.depth + abs(v) * p.length + abs(np.cross(u, v)) * p.width
        shell = box(c + v * (p.length / 2 - p.shaft_offset), sizes)
        shaft = shaft or joint
        if shaft == link:
            raise ValueError(f"Provide shaft=parent link for an inverted motor {joint}")
        self.motors[joint] = dict(center=c.tolist(), axis=axis, tail=tail, link=link, shaft=shaft)
        self.ref("hd_" + joint, shell, link)
        for sign, protrusion in [(1, p.front_projection), (-1, p.rear_projection)]:
            offset = sign * u
            disc = bore(
                c + offset * (p.depth + p.face_span) / 4,
                axis,
                p.disc_diameter,
                (p.face_span - p.depth) / 2,
            )
            cap = bore(c + offset * (p.face_span + protrusion) / 2, axis, p.head_od, protrusion)
            # Housings can move with the distal link on an inverted joint.
            self.ref(("drive_" if sign > 0 else "idler_") + joint, disc.fuse(cap), shaft)
