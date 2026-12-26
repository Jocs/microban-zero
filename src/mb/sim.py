"""Adapt the pinned Microban assembly at load time. All actuator parameters are estimates."""

import xml.etree.ElementTree as ET
from pathlib import Path

import mujoco as mj
import numpy as np

from .assets import verify
from .joints import JOINTS, NAMES

MODEL_NAME = "microban-zero-HD1910-proxy"
SOLES = ("left_sole", "right_sole")


def scene(free=True, studio=False):
    source = verify()
    xml = ET.parse(source).getroot()
    xml.set("model", MODEL_NAME)
    xml.find("compiler").set("meshdir", str(source.parent / "assets"))
    ET.SubElement(xml, "option", timestep="0.002", integrator="implicitfast", cone="elliptic")
    world = xml.find("worldbody")
    torso = world.find("body")
    torso.set("name", "torso")
    torso.set("pos", "0 0 " + ("0.172" if free else "0.225"))
    xml.find(".//subtreeangmom").set("body", "torso")
    if free:
        torso.find("freejoint").set("name", "root")
    else:
        torso.remove(torso.find("freejoint"))
    for site in world.iter("site"):
        site.set("rgba", "0 0 0 0")
        if site.get("name").endswith("_foot"):
            site.set("name", site.get("name").replace("_foot", "_sole"))
        if site.get("name") == "imu":
            site.set("quat", "1 0 0 0")
    # Add 3 g per visual servo on its own housing link, retaining the local COM.
    motors = 0
    for body in world.iter("body"):
        n = sum(g.get("mesh", "").startswith("xl330") for g in body.findall("geom"))
        if n:
            motors += n
            inertia = body.find("inertial")
            mass = float(inertia.get("mass"))
            factor = (mass + n * 0.003) / mass
            inertia.set("mass", str(mass * factor))
            inertia.set(
                "fullinertia",
                " ".join(str(factor * float(x)) for x in inertia.get("fullinertia").split()),
            )
    if motors != 19:
        raise ValueError("Unexpected source assembly")
    xml.find("default").remove(xml.find('./default/default[@class="xl330"]'))
    for joint in world.iter("joint"):
        joint.attrib.pop("class")
        joint.attrib.update(armature="0.0004", damping="0.015", frictionloss="0.003")
    actuators = xml.find("actuator")
    actuators.clear()
    for j in JOINTS:
        ET.SubElement(
            actuators,
            "position",
            name=j.name,
            joint=j.name,
            kp="8",
            kv="0.13",
            ctrlrange=f"{j.lower} {j.upper}",
            forcerange="-0.85 0.85",
        )
    # Separate dark servos, porcelain covers and orange end effectors.
    asset = xml.find("asset")
    if studio:
        ET.SubElement(
            asset,
            "texture",
            type="skybox",
            builtin="gradient",
            rgb1="0.06 0.10 0.16",
            rgb2="0.22 0.30 0.37",
            width="512",
            height="3072",
        )
    for mat in asset.iter("material"):
        name = mat.get("name")
        color = "0.81 0.87 0.90 1"
        if name.startswith(("xl330", "battery", "switch", "dc15", "bts2", "hip_dbl", "ankle_dbl")):
            color = "0.10 0.15 0.20 1"
        if name.startswith(("foot", "shoulder", "spacer", "arm_bearing")):
            color = "0.99 0.36 0.075 1"
        mat.set("rgba", color)
    for geom in world.iter("geom"):
        if geom.get("class") == "collision":
            geom.set("rgba", "0 0 0 0")
    ET.SubElement(
        asset,
        "texture",
        type="2d",
        name="tile",
        builtin="checker",
        width="256",
        height="256",
        rgb1=".19 .26 .33",
        rgb2=".21 .28 .35",
        mark="edge",
        markrgb=".29 .37 .44",
    )
    ET.SubElement(
        asset, "material", name="floor", texture="tile", texrepeat="5 5", texuniform="true"
    )
    ET.SubElement(world, "geom", name="floor", type="plane", size="0 0 .05", material="floor")
    ET.SubElement(
        world,
        "light",
        pos=".55 -.4 .95",
        dir="-.5 .4 -.9",
        cutoff="50",
        diffuse=".8 .8 .8",
        specular=".22 .22 .22",
    )
    visual = ET.SubElement(xml, "visual")
    ET.SubElement(
        visual, "headlight", ambient=".42 .42 .45", diffuse=".45 .45 .45", specular=".18 .18 .18"
    )
    ET.SubElement(
        visual, "global", offwidth="1440", offheight="1080", azimuth="140", elevation="-12"
    )
    ET.SubElement(visual, "quality", shadowsize="2048")
    ET.SubElement(xml, "statistic", extent=".46", center="0 0 .19")
    return ET.tostring(xml, encoding="unicode")


def dynamics_hash():
    """Bind exported policies to the same portable physics scene as training."""
    from hashlib import sha256

    xml = scene().replace(str(verify().parent), "$ASSETS")
    return sha256(xml.encode()).hexdigest()


def load_model(free=True, *, path=None, studio=False):
    model = (
        mj.MjModel.from_xml_string(scene(free, studio))
        if path is None
        else mj.MjModel.from_xml_path(str(Path(path)))
    )
    if (model.nv, model.nu, model.opt.timestep) != (25 if free else 19, 19, 0.002):
        raise ValueError("Unexpected DOFs, actuator count or timestep")
    for name in NAMES:
        joint = model.joint(name)
        if model.actuator(name).trnid[0] != joint.id or joint.type[0] != mj.mjtJoint.mjJNT_HINGE:
            raise ValueError(f"Incorrect transmission for {name}")
    for site in SOLES:
        model.site(site)
    return model


class Plant:
    def __init__(self, model):
        self.model = model
        self.data = mj.MjData(model)
        self.q = [model.joint(n).qposadr[0] for n in NAMES]
        self.v = [model.joint(n).dofadr[0] for n in NAMES]
        self.u = [model.actuator(n).id for n in NAMES]
        self.reset()

    def reset(self):
        mj.mj_resetData(self.model, self.data)
        mj.mj_forward(self.model, self.data)

    def advance(self, target=None):
        if target is not None:
            self.data.ctrl[self.u] = target
        mj.mj_step(self.model, self.data, nstep=10)
        if not np.isfinite(np.r_[self.data.qpos, self.data.qvel, self.data.qacc]).all() or any(
            self.data.warning.number
        ):
            raise ValueError("Non-finite or unstable simulation")

    def observe(self, ms):
        from .control import imu_sample, packet

        data = self.data
        mj.mj_forward(self.model, data)
        gravity = -data.body("torso").xmat.reshape(3, 3)[2]
        imu = imu_sample(ms, data.sensor("imu_ang_vel").data, gravity)
        return packet(data.qpos[self.q], data.qvel[self.v]), imu

    def apply(self, out):
        mask = int(mj.mjtDisableBit.mjDSBL_ACTUATION)
        if out["state"] in ("FAULT", "DISARMED"):
            self.model.opt.disableflags |= mask
        else:
            self.model.opt.disableflags &= ~mask
        self.advance(out["target"])


def step_control(plant, controller, frame, req, frozen_imu=None):
    t = frame * 20
    rows, measured = plant.observe(t)
    imu = frozen_imu or measured
    out = controller.tick(t, rows, imu, req)
    plant.apply(out)
    return out, imu


def smoke(directory=Path("runs/sim")):
    from .assets import verify
    from .control import Controller, request
    from .records import metadata, save

    plant = Plant(load_model(False))
    model = plant.model
    original = mj.MjModel.from_xml_path(str(verify()))
    report = metadata("MuJoCo CPU", "19 individual pulses + unsupported drop")
    report.update(
        model=MODEL_NAME,
        xml_sha256=dynamics_hash(),
        mujoco=mj.__version__,
        timebase="2 ms physics / 20 ms control",
        expected={"signed_response_rad": ">0.05", "both_feet_touch": True, "gravity_drop": True},
        estimates=[
            "3 g per housing, inertia scaled, original CoM",
            "PD gains & torque cap",
            "joint limits, friction, armature, original IMU position and torso alignment",
        ],
        original_kg=float(original.body_mass.sum()),
        mass_kg=float(model.body_mass.sum()),
        joints=[],
        evidence="summary.json",
    )
    dest = Path(directory) / "summary.json"
    for j in JOINTS:
        plant.reset()
        ctrl = Controller(simulation=True)
        axis = plant.data.xaxis[model.joint(j.name).id]
        expected = (
            0 if j.name.endswith("roll") else 2 if j.name.endswith("yaw") or j.name == "head" else 1
        )
        angle = -0.10 if j.upper == 0 else 0.10
        for i in range(16):
            command = request(i * 20, "SIM_ARM" if i == 0 else "INSPECT", joint=j.name, angle=angle)
            out, _ = step_control(plant, ctrl, i, command)
            if out["state"] == "FAULT":
                raise ValueError(f"{j.name}: {out}")
        value = float(plant.data.joint(j.name).qpos[0])
        # Compare against the independent zero-pose world axis, not just the encoder sign.
        plant.reset()
        ok = bool(np.allclose(axis, np.eye(3)[expected], atol=1e-5) and value * angle > 0.005)
        report["joints"].append(
            dict(name=j.name, id=j.id, axis=axis.tolist(), target=angle, q=value, ok=ok)
        )
    free = Plant(load_model(True))
    data = free.data
    initial = float(data.body("torso").xpos[2])
    feet = np.array([data.site(s).xpos.copy() for s in SOLES])
    contact = set()
    for _ in range(50):
        free.advance(np.zeros(19))
        for c in data.contact:
            names = [free.model.geom(k).name for k in c.geom]
            if "floor" in names:
                contact.update(n.split("_")[0] for n in names if "_foot_collision" in n)
    final = float(data.body("torso").xpos[2])
    report.update(
        initial_soles=feet.tolist(),
        drop_m=initial - final,
        foot_contacts=sorted(contact),
        fixed_nv=model.nv,
        free_nv=free.model.nv,
        free_steps=round(data.time / 0.002),
    )
    ok = (
        all(j["ok"] for j in report["joints"])
        and contact == {"left", "right"}
        and initial - final > 0.002
        and np.allclose(feet, [[0.019, 0.036, 0.0043869], [0.019, -0.036, 0.0043869]], atol=1e-5)
    )
    report["result"] = "PASS" if ok else "FAIL"
    save(dest, report)
    if not ok:
        raise ValueError(f"Physics check failed, see {dest}")
    print(f"PASS | {MODEL_NAME} | 19/19 | free drop {(initial - final) * 1000:.2f} mm | {dest}")
