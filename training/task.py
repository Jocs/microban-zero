"""A native MuJoCo velocity task sharing the deployment observation and target path."""

from dataclasses import dataclass

import mujoco as mj
import numpy as np

from mb import assets
from mb.joints import FEEDBACK_TOLERANCE, JOINTS, LOWER, UPPER, WALK
from mb.policy import CONTRACT, observation, physics_identity, targets
from mb.sim import MODEL_NAME, SOLES, Plant, validate_limits

TASK = "Microban-Zero-HD1910-Velocity"
PERIOD = 1 / CONTRACT["control_hz"]


def identity():
    return {
        "task": TASK,
        **physics_identity(),
        "control_hz": CONTRACT["control_hz"],
        "action_order": list(WALK),
        "scale": Velocity.scale,
        "clip": Velocity.clip,
        "reference": Velocity.reference.tolist(),
    }


def validate(model):
    if model.names.split(b"\0")[0].decode() != MODEL_NAME:
        raise ValueError(f"Wrong model identity, expected {MODEL_NAME}")
    if (
        model.nv != 25
        or model.nu != 19
        or model.opt.timestep != 0.002
        or model.joint("root").id != 0
    ):
        raise ValueError("Expected free base and 2 ms physics")
    validate_limits(model)


def describe(m):
    validate(m)
    return dict(
        **identity(),
        path=str(assets.verify()),
        cad_path=str(assets.CAD_MANIFEST),
        joint_limits_rad={j.name: [j.lower, j.upper] for j in JOINTS},
        mass_kg=float(m.body_mass.sum()),
        joints=[m.joint(i).name for i in range(1, m.njnt)],
        sole_sites=list(SOLES),
        gravity=m.opt.gravity.tolist(),
        physics_s=m.opt.timestep,
        control_s=PERIOD,
        actuator="estimated position servo",
        kp=m.actuator_gainprm[:, 0].tolist(),
        kv=(-m.actuator_biasprm[:, 2]).tolist(),
        force_limit_nm=m.actuator_forcerange.tolist(),
        embedded_delay_s=0.0,
    )


@dataclass(frozen=True)
class Domain:
    delay: int = 0  # complete control periods, applied once at command input
    backlash: float = 0.0  # full play in radians
    mass_scale: float = 1.0
    friction_scale: float = 1.0
    voltage: float = 7.4
    bias: float = 0.0
    noise: float = 0.0

    @classmethod
    def sample(cls, rng):
        return cls(
            int(rng.integers(3)),
            rng.uniform(0, 0.012),
            rng.uniform(0.97, 1.03),
            rng.uniform(0.8, 1.2),
            rng.uniform(7.0, 7.8),
            0.003,
            0.001,
        )


class Velocity:
    scale, clip = 0.25, 1.0
    reference = np.zeros(18)

    def __init__(self, model):
        validate(model)
        self.plant = Plant(model)
        self.data, self.model = self.plant.data, model
        self.torso = model.body("torso").id
        self.soles = [model.site(n).id for n in SOLES]
        self.feet = model.site_bodyid[self.soles]
        self.floor = model.geom("floor").id
        self.nominal = [
            v.copy()
            for v in (
                model.body_mass,
                model.body_inertia,
                model.geom_friction,
                model.actuator_gainprm[:, 0],
                model.actuator_forcerange,
            )
        ]
        self.reset()

    def reset(self, seed=0, domain=Domain()):
        if domain.delay < 0 or domain.backlash < 0:
            raise ValueError("Invalid play or delay")
        self.domain = domain
        self.rng = np.random.default_rng(seed)
        self.bias = self.rng.uniform(-domain.bias, domain.bias, 19)
        m = self.model
        mass, inertia, friction, kp, force = self.nominal
        m.body_mass[:] = mass * domain.mass_scale
        m.body_inertia[:] = inertia * domain.mass_scale
        m.geom_friction[:, 0] = friction[:, 0] * domain.friction_scale
        # A supply sensitivity probe for the estimated position servo, not a BAM fit.
        m.actuator_gainprm[:, 0] = kp * (domain.voltage / 7.4)
        m.actuator_biasprm[:, 1] = -m.actuator_gainprm[:, 0]
        m.actuator_forcerange[:] = force * (domain.voltage / 7.4)
        mj.mj_setConst(m, self.data)
        self.plant.reset()
        self.last = self.data.qpos[self.plant.q].copy()
        self.applied = self.last.copy()
        self.queue = [self.last.copy() for _ in range(domain.delay)]
        self.previous = np.zeros(18)
        self.ground = np.zeros(2, dtype=bool)
        self.touchdown_n = None

    @property
    def rotation(self):
        return self.data.xmat[self.torso].reshape(3, 3)

    def sense(self):
        """Use the same simulated C1 gyro as the interactive control loop."""
        q = self.data.qpos[self.plant.q] + self.bias
        gyro = self.data.sensor("imu_ang_vel").data + self.rng.normal(0, self.domain.noise, 3)
        return q, gyro

    def observe(self, command):
        q, gyro = self.sense()
        return observation(
            gyro,
            -self.rotation[2],
            q,
            self.data.qvel[self.plant.v],
            self.previous,
            command,
            self.reference,
        )

    def step(self, action, command, guarded_target=None):
        d, m = self.data, self.model
        start = d.site_xpos[self.soles, :2].copy()
        self.last = targets(self, action, self.last) if guarded_target is None else guarded_target
        self.queue.append(self.last)
        target = self.queue.pop(0)
        half = self.domain.backlash / 2
        self.applied = np.clip(self.applied, target - half, target + half)
        self.plant.advance(self.applied)
        # MuJoCo derived transforms normally refer to the previous substep.
        mj.mj_forward(m, d)
        old_ground = self.ground.copy()
        self.ground[:] = False
        collision = False
        # A 50 Hz diagnostic at first foot contact. The original reward does not
        # use impact force. Do not infer a substep peak or impulse from this sample.
        self.touchdown_n = None
        for index, (a, b) in enumerate(d.contact.geom):
            if self.floor in (a, b):
                foot = m.geom_bodyid[b if a == self.floor else a]
                mask = self.feet == foot
                self.ground |= mask
                collision |= not mask.any()
                if (mask[0] and not old_ground[0]) or (mask[1] and not old_ground[1]):
                    force = np.empty(6)
                    mj.mj_contactForce(m, d, index, force)
                    self.touchdown_n = (self.touchdown_n or 0.0) + float(force[0])
            else:
                collision = True
        slip = np.linalg.norm(d.site_xpos[self.soles, :2] - start, axis=1)[
            old_ground & self.ground
        ].sum()
        velocity = self.rotation.T @ d.qvel[:3]
        track = np.sum((velocity[:2] - command[:2]) ** 2)
        angular = (d.qvel[5] - command[2]) ** 2
        upright = self.rotation[2, 2]
        fallen = upright < 0.65 or d.qpos[2] < 0.085
        q = d.qpos[self.plant.q]
        limit = bool(((q < LOWER - FEEDBACK_TOLERANCE) | (q > UPPER + FEEDBACK_TOLERANCE)).any())
        saturation = int(np.sum(np.abs(d.actuator_force) >= m.actuator_forcerange[:, 1] - 1e-6))
        # Keep the original scalar and expose the same terms to the local lab.
        self.reward_terms = {
            "linear": float(2 * np.exp(-track / 0.0025)),
            "angular": float(2 * np.exp(-angular / 0.1)),
            "upright": float(upright),
            "action_change": float(-0.04 * np.sum((action - self.previous) ** 2)),
            "slip": float(-2 * slip / PERIOD),
            "collision": -4 * int(collision),
            "limit": -2 * int(limit),
            "saturation": -0.05 * saturation,
            "fall": -10 * int(fallen),
            "stand": 0.0
            if np.any(command)
            else float(self.ground.all() - 2 * np.linalg.norm(velocity)),
        }
        reward = sum(self.reward_terms.values())
        self.previous = np.array(action, copy=True)
        return float(reward), {
            "fall": bool(fallen),
            "collision": bool(collision),
            "slip_m": float(slip),
            "limit": limit,
            "saturation": saturation,
        }


TASKS = {TASK: Velocity}
