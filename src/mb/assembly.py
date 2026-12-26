"""Build MuJoCo link frames from the CAD assembly. All generated coordinates use SI."""

import xml.etree.ElementTree as ET

import numpy as np

from .assets import CAD_MANIFEST, verify, verify_cad
from .joints import JOINTS

MODEL_NAME = "microban-zero-HD1910-C1-cad-estimated"
# Linearized FTServo HD1910 7.4 V reference, rounded. See docs/upstream.md.
# No bus delay, current protection, thermal or load-dependent friction model.
MOTOR = dict(kp="7.345", kv="0.10742", forcerange="-1.3659 1.3659")
PASSIVE = dict(armature="0.0018274", damping="0.004767", frictionloss="0.01195")
COLORS = {
    "print": "0.81 0.87 0.90 1",
    "housing": "0.10 0.15 0.20 1",
    "disc": "0.26 0.31 0.36 1",
    "board": "0.06 0.42 0.34 1",
    "battery": "0.16 0.19 0.23 1",
    "wire": "0.68 0.34 0.14 1",
    "hardware": "0.37 0.43 0.48 1",
    "accent": "0.99 0.36 0.075 1",
}


def vec(values):
    return " ".join(format(x, ".13g") for x in values)


def assembly(free):
    """Retain the pinned joint topology, body naming and sensors, replace all physical parts."""
    cad = verify_cad()
    xml = ET.parse(verify()).getroot()
    xml.set("model", MODEL_NAME)
    xml.find("compiler").set("meshdir", str(CAD_MANIFEST.parent))
    xml.remove(xml.find("default"))
    xml.find(".//subtreeangmom").set("body", "torso")
    asset, world, actuators = (xml.find(k) for k in ("asset", "worldbody", "actuator"))
    asset.clear()
    actuators.clear()
    for name, color in COLORS.items():
        ET.SubElement(asset, "material", name=name, rgba=color)
    original = world.find("body")
    world.clear()
    links = cad["links"]
    joints = {j.name: j for j in JOINTS}
    bodies = {}

    def attach(source, parent, key):
        link = links[key]
        origin = np.array(link["origin_m"])
        root = parent is None
        if link["parent"] != parent:
            raise ValueError(f"CAD and upstream parent disagree for {key}")
        pos = [0, 0, 0.172 if free else 0.225] if root else origin - links[parent]["origin_m"]
        body = bodies[key] = ET.SubElement(
            world if root else bodies[parent],
            "body",
            name="torso" if root else source.get("name"),
            pos=vec(pos),
        )
        ET.SubElement(
            body,
            "inertial",
            pos=vec(link["com_m"] - origin),
            mass=str(link["mass_kg"]),
            fullinertia=vec(link["inertia_kg_m2"]),
        )
        if root:
            if free:
                ET.SubElement(body, "freejoint", name="root")
            for name, point in (("body", origin), ("imu", cad["imu_m"])):
                ET.SubElement(body, "site", name=name, pos=vec(point), rgba="0 0 0 0")
        else:
            j = joints[key]
            hinge = ET.SubElement(
                body,
                "joint",
                name=key,
                type="hinge",
                axis=vec(link["axis"]),
                range=vec([j.lower, j.upper]),
                **PASSIVE,
            )
            # At neutral the shoulder fork touches the case. Activate the soft
            # stop slightly before its edge instead of relaxing the feedback check.
            if key.endswith("_shoulder_roll"):
                hinge.set("margin", "0.002")
        for child in source.findall("body"):
            attach(child, key, child.find("joint").get("name"))

    attach(original, None, "torso")
    if bodies.keys() != links.keys() or links.keys() != {*joints, "torso"}:
        raise ValueError("Missing or unexpected CAD links")
    for j in JOINTS:
        ET.SubElement(
            actuators,
            "position",
            name=j.name,
            joint=j.name,
            ctrlrange=vec([j.lower, j.upper]),
            **MOTOR,
        )
    for name, part in cad["parts"].items():
        key, kind = part["link"], part["kind"]
        origin = np.asarray(links[key]["origin_m"])
        ET.SubElement(asset, "mesh", name=name, file=part["mesh"], scale="0.001 0.001 0.001")
        material = (
            "accent" if name.endswith(("_foot", "_shoulder", "_spacer", "_dbl_block")) else kind
        )
        # Rigid exterior parts use per-part convex contact. Inner electronics, cable
        # clearances and mounting hardware are visual/inertial only.
        hulls = part.get("hulls_mm", [])
        collidable = kind in ("print", "housing") and not hulls
        ET.SubElement(
            bodies[key],
            "geom",
            name=name,
            mesh=name,
            pos=vec(-origin),
            material=material,
            type="mesh",
            group="2",
            contype=str(int(collidable)),
            conaffinity=str(int(collidable)),
        )
        for index, vertices in enumerate(hulls, 1):
            label = f"{name}_collision_{index}"
            ET.SubElement(asset, "mesh", name=label, vertex=vertices, scale="0.001 0.001 0.001")
            ET.SubElement(
                bodies[key],
                "geom",
                name=label,
                type="mesh",
                mesh=label,
                pos=vec(-origin),
                group="3",
                rgba="0 0 0 0",
            )
        if name in ("left_foot", "right_foot"):
            # The extended fork shifts the part AABB, not the contact patch.
            sole = np.mean(part["sole_outline_m"], axis=0)
            ET.SubElement(
                bodies[key],
                "site",
                name=name.replace("_foot", "_sole"),
                pos=vec(sole - origin),
                rgba="0 0 0 0",
            )
    if not free:
        contact = ET.SubElement(xml, "contact")
        # A world-welded torso loses MuJoCo's automatic parent filter.
        for child in bodies["torso"].findall("body"):
            ET.SubElement(contact, "exclude", body1="torso", body2=child.get("name"))
    return xml
