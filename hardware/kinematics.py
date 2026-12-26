"""URDF kinematics in torso millimetres, shared by CAD and simulation checks."""

import xml.etree.ElementTree as ET

import numpy as np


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
