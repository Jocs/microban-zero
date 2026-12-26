"""Local GLFW inspector. All motion is produced by MuJoCo actuator forces."""

import json
import math
import time
from pathlib import Path

import glfw
import mujoco as mj
import numpy as np

from .control import Controller, demo_request, request
from .demo import DEMO, compare, demo, read_ticks
from .joints import JOINTS
from .sim import Plant, load_model, step_control


class Inspector:
    def __init__(self, mode="inspect", directory=DEMO):
        self.models = {}
        self.directory = Path(directory)
        self.index = 6
        self.paused = False
        self.once = False
        self.mode = mode
        self.reset(mode)

    def reset(self, mode):
        self.mode = mode
        self.frame = 0
        self.once = False
        self.paused = False
        self.controller = Controller(simulation=True)
        self.out = dict(state="DISARMED", reason=None, target=None)
        self.imu = None
        free = mode == "free"
        if mode == "replay":
            if self.directory == DEMO and not (DEMO / "ticks.jsonl").exists():
                demo()
            self.rows = read_ticks(self.directory / "ticks.jsonl")
            report = json.loads((self.directory / "summary.json").read_text())
            compare(self.rows, report)
            free = report["backend"] == "MuJoCo CPU"
        self.free = free
        if free not in self.models:
            model = load_model(free, studio=True)
            model.vis.headlight.ambient[:] = 0.39
            model.vis.headlight.diffuse[:] = 0.32
            model.light_diffuse[:] = 0.55
            model.vis.rgba.haze[:] = [0.17, 0.24, 0.31, 1]
            self.models[free] = model
        self.plant = Plant(self.models[free])
        self.plant.model.opt.disableflags = 0

    def select(self, delta):
        self.index = (self.index + delta) % 19

    def step(self, keys=()):
        if self.paused and not self.once:
            return
        self.once = False
        i = self.frame
        t = i * 20
        if self.mode == "replay":
            self.out = self.controller.tick(t, **self.rows[i]["input"])
            self.plant.apply(self.out)
        else:
            joint = JOINTS[self.index]
            if self.mode == "free":
                req = demo_request(i)
            elif i == 0:
                req = request(t, "SIM_ARM")
            elif self.mode == "inspect":
                phase = math.sin(i * math.pi / 60)
                if joint.upper == 0 or joint.lower == 0:
                    phase = math.copysign(abs(phase), -1 if joint.upper == 0 else 1)
                available = joint.upper if phase > 0 else -joint.lower
                angle = min(0.30, 0.8 * available) * phase
                req = request(t, "INSPECT", joint=joint.name, angle=angle)
            elif "S" in keys:
                req = request(t, "SQUAT", depth=1.0)
            elif any(k in keys for k in "WAD"):
                req = request(
                    t, "WALK", (0.08 * ("W" in keys), 0.0, 0.35 * (("A" in keys) - ("D" in keys)))
                )
            else:
                req = request(t, "CENTER" if "C" in keys else "STOP")
            frozen = self.imu if self.mode == "free" and 400 <= i < 405 else None
            self.out, self.imu = step_control(self.plant, self.controller, i, req, frozen)
        self.frame += 1
        if self.mode in ("replay", "free") and self.frame == 600:
            self.paused = True

    def seek(self, frame):
        """Rebuild from actuator inputs to preserve physics and controller history."""
        if not 0 <= frame < 600:
            raise ValueError("Frame must be in [0,599]")
        if self.mode not in ("free", "replay"):
            self.reset("replay")
        elif self.frame > frame + 1:
            self.reset(self.mode)
        self.paused = False
        while self.frame <= frame:
            self.step()
        self.paused = True

    def overlay(self):
        joint = JOINTS[self.index]
        q = self.plant.data.joint(joint.name).qpos[0]
        tgt = self.out["target"]
        target = "off" if tgt is None else f"{tgt[self.index]:+.3f}"
        mode = {
            "inspect": "AXIS CHECK",
            "replay": "LOG REPLAY",
            "free": "FREE BASE",
            "manual": "KEYBOARD",
        }[self.mode]
        state = self.out["state"]
        lines = [
            "MICROBAN   /   ZERO",
            f"{mode}    {'PAUSED' if self.paused else 'LIVE'}",
            f"{state}   #{max(0, self.frame - 1):03d}",
            self.out["reason"] or " ",
            f"{self.index + 1:02d} / 19     ID {joint.id}",
            joint.name,
            f"q   {q:+.3f}     ref   {target} rad",
            f"sim limits   {joint.lower:+.2f} to {joint.upper:+.2f} rad",
        ]
        return "\n".join(lines)


def view(mode="inspect", frames=0, capture=None, directory=DEMO, at=None):
    if frames < 0:
        raise ValueError("frames must be nonnegative")
    lab = Inspector(mode, directory)
    if at is not None:
        lab.seek(at)
    if not glfw.init():
        raise RuntimeError("GLFW initialization failed. Use make sim-smoke on a headless machine.")
    win = glfw.create_window(1140, 790, "microban-zero   /   MuJoCo     •     CAD", None, None)
    if not win:
        glfw.terminate()
        raise RuntimeError("No graphics context. Run in a local desktop session.")
    glfw.make_context_current(win)
    glfw.swap_interval(1)
    cam = mj.MjvCamera()
    cam.distance = 0.59
    cam.azimuth = 148
    cam.elevation = -14
    options = mj.MjvOption()
    renderer = None
    current = None
    last = None
    next_tick = time.monotonic()
    count = 0

    def press(win, key, scancode, action, mods):
        if action != glfw.PRESS:
            return
        if key == glfw.KEY_ESCAPE:
            glfw.set_window_should_close(win, True)
        elif key == glfw.KEY_R:
            lab.reset(lab.mode)
        elif key in (glfw.KEY_I, glfw.KEY_P, glfw.KEY_F, glfw.KEY_K):
            lab.reset(
                {
                    glfw.KEY_I: "inspect",
                    glfw.KEY_P: "replay",
                    glfw.KEY_F: "free",
                    glfw.KEY_K: "manual",
                }[key]
            )
        elif glfw.KEY_1 <= key <= glfw.KEY_4:
            lab.seek((175, 400, 401, 405)[key - glfw.KEY_1])
        elif key in (glfw.KEY_LEFT, glfw.KEY_RIGHT):
            lab.select(1 if key == glfw.KEY_RIGHT else -1)
        elif key in (glfw.KEY_SPACE, glfw.KEY_PERIOD):
            if lab.frame == 600 and lab.mode in ("free", "replay"):
                lab.reset(lab.mode)
            else:
                lab.paused = key == glfw.KEY_PERIOD or not lab.paused
                lab.once = key == glfw.KEY_PERIOD

    def orbit(win, x, y):
        nonlocal last
        if last and glfw.get_mouse_button(win, glfw.MOUSE_BUTTON_LEFT):
            cam.azimuth -= (x - last[0]) * 0.35
            cam.elevation = np.clip(cam.elevation - (y - last[1]) * 0.35, -85, 80)
        last = (x, y)

    def zoom(win, x, y):
        cam.distance = np.clip(cam.distance * math.exp(-0.075 * y), 0.2, 2.0)

    glfw.set_key_callback(win, press)
    glfw.set_cursor_pos_callback(win, orbit)
    glfw.set_scroll_callback(win, zoom)
    try:
        while not glfw.window_should_close(win):
            glfw.poll_events()
            now = time.monotonic()
            if now < next_tick and not frames:
                glfw.wait_events_timeout(next_tick - now)
                continue
            next_tick = next_tick + 0.02 if now < next_tick + 0.02 else now + 0.02
            keys = {c for c in "WSADC" if glfw.get_key(win, ord(c))}
            lab.step(keys)
            m, d = lab.plant.model, lab.plant.data
            if m is not current:
                if renderer:
                    renderer.free()
                current = m
                scene = mj.MjvScene(m, maxgeom=1500)
                w, h = glfw.get_framebuffer_size(win)
                renderer = mj.MjrContext(
                    m,
                    mj.mjtFontScale.mjFONTSCALE_200
                    if w > 1800
                    else mj.mjtFontScale.mjFONTSCALE_150,
                )
                cam.lookat[:] = [0, 0, 0.16 if lab.free else 0.215]
            w, h = glfw.get_framebuffer_size(win)
            if min(w, h) == 0:
                glfw.wait_events_timeout(0.1)
                continue
            rect = mj.MjrRect(0, 0, w, h)
            mj.mjv_updateScene(m, d, options, None, cam, mj.mjtCatBit.mjCAT_ALL, scene)
            joint = m.joint(JOINTS[lab.index].name).id
            for geom in scene.geoms[: scene.ngeom]:
                if (
                    geom.objtype == mj.mjtObj.mjOBJ_GEOM
                    and geom.objid >= 0
                    and m.geom_bodyid[geom.objid] == m.jnt_bodyid[joint]
                    and geom.rgba[3] > 0
                ):
                    geom.rgba[:3] = [0.08, 0.86, 0.76]
            mj.mjr_render(rect, scene, renderer)

            def overlay(where, text, rect=rect, renderer=renderer):
                mj.mjr_overlay(mj.mjtFont.mjFONT_NORMAL, where, rect, text, "", renderer)

            overlay(mj.mjtGridPos.mjGRID_TOPLEFT, lab.overlay())
            overlay(
                mj.mjtGridPos.mjGRID_TOPRIGHT,
                "HD-1910   /   CAD   /   MOCK\nEstimated dynamics\n"
                + ("Free base" if lab.free else "Fixed pelvis"),
            )
            overlay(
                mj.mjtGridPos.mjGRID_BOTTOMLEFT,
                "I   Inspect     Left / Right   Joint     P   Replay     F   Free drop + demo\n"
                "K   Keyboard     W   Forward request     A / D   Turn     S   Squat     C   Center\n"
                "1   Squat     2   Stale     3   Lock     4   IMU back     (replay / free)\n"
                "Space   Pause     .   Step     R   Reset     Drag   Orbit     Wheel   Zoom     Esc   Close",
            )
            count += 1
            if capture and count == max(1, frames):
                from PIL import Image

                pixels = np.empty((h, w, 3), dtype=np.uint8)
                mj.mjr_readPixels(pixels, None, rect, renderer)
                Path(capture).parent.mkdir(parents=True, exist_ok=True)
                Image.fromarray(pixels[::-1]).save(capture)
            glfw.swap_buffers(win)
            if frames and count >= frames:
                break
    finally:
        if renderer:
            renderer.free()
        glfw.destroy_window(win)
        glfw.terminate()
    print(f"MuJoCo viewer: {count} rendered frames")
