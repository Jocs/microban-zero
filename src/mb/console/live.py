"""One explicitly started, fixed-base MuJoCo session. No hardware transport here."""

import math
import os
import secrets
import threading
import time
from collections import deque

from mb.control import ZERO, Controller, request
from mb.records import JsonLog, metadata, save

from .files import local
from .history import changes, event, key, snapshot

ACTIONS = {
    "forward": ("WALK", (0.08, 0, 0)),
    "left": ("WALK", (0, 0, 0.35)),
    "right": ("WALK", (0, 0, -0.35)),
    "squat": ("SQUAT", ZERO),
    "stand": ("STAND", ZERO),
    "center": ("CENTER", ZERO),
    "stop": ("STOP", ZERO),
    "arm": ("SIM_ARM", ZERO),
    "disarm": ("DISARM", ZERO),
}
HELD = {"forward", "left", "right", "squat"}
TTL_MS = 60
LEASE_MS = 500


def clock():
    return time.monotonic_ns() / 1e6


class Session:
    """The worker alone advances physics. Requests replace one intent, never a backlog."""

    def __init__(self):
        self.controller = Controller(simulation=True)
        self.owner = None
        self.owner_until = self.expires = 0
        self.seen_seq = self.accepted_seq = 0
        self.press = None
        self.action = "stop"
        self.freeze = 0
        self.last_imu = None
        self.fault_frame = None
        self.pending = []
        self.retiring = False

    def note(self, code, level="info"):
        if len(self.pending) < 64:
            self.pending.append(dict(code=code, level=level))

    def retire(self, reason):
        self.owner = None
        self.action = "stop"
        self.press = None
        self.retiring = True
        self.note(reason)

    def expire(self, now):
        if self.owner and now >= self.owner_until:
            self.retire("lease_expired")
        if self.action != "stop" and now >= self.expires:
            self.note("command_expired", "warn")
            self.action = "stop"
            self.press = None

    def check(self, token, now):
        self.expire(now)
        return bool(
            self.owner
            and type(token) is str
            and token.isascii()
            and secrets.compare_digest(self.owner, token)
        )

    def claim(self, now):
        self.expire(now)
        if self.owner or self.retiring:
            raise ValueError("已有控制方或仍在停步，请保持只读")
        self.owner = secrets.token_hex(24)
        self.owner_until = now + LEASE_MS
        self.seen_seq = self.accepted_seq = 0
        self.note("claim")
        return self.owner

    def submit(self, token, seq, issued, action, now, press=None):
        if not self.check(token, now):
            raise ValueError("会话无效，请重新申请控制")
        if type(seq) is not int or not self.seen_seq < seq <= 2**53 - 1:
            raise ValueError("重复或逆序请求")
        # Consume rejected sequence numbers without acknowledging them in telemetry.
        self.seen_seq = seq
        self._accept(seq, issued, action, now, press)
        self.accepted_seq = seq

    def _accept(self, seq, issued, action, now, press):
        if action == "release":
            self.retire("release")
            return
        if (
            type(issued) not in (int, float)
            or not math.isfinite(issued)
            or not 0 <= now - issued < TTL_MS
        ):
            raise ValueError("指令已过期或时钟不符")
        state = self.controller.state
        if action == "reset":
            if state != "FAULT" or self.freeze or self.controller.misses:
                raise ValueError("须先恢复反馈并确认故障")
            self.controller.reset()
            self.fault_frame = None
            self.action = "stop"
            self.note(action)
            return
        if action == "freeze":
            if self.freeze or not self.last_imu or state in ("DISARMED", "FAULT"):
                raise ValueError("请在已使能仿真中注入故障")
            self.freeze = 5
            self.note(action, "warn")
            return
        if action not in ACTIONS:
            raise ValueError("未知操作")
        if action in HELD:
            # Repeated packets refer to the first sequence number of a single press.
            # Neither telemetry nor a delayed renewal can restart an expired press.
            if press is None:
                press = seq
            if type(press) is not int or (
                press != seq and (press != self.press or action != self.action)
            ):
                raise ValueError("持续输入已失效，请重新按下")
        if action == "arm" and (state != "DISARMED" or not self.last_imu or self.controller.misses):
            raise ValueError("未就绪，不能使能")
        if action not in ("stop", "arm", "disarm") and (
            state not in ("STAND", "SQUAT", "WALK", "STOPPING") or self.controller.misses
        ):
            raise ValueError("请先使能并等待站立")
        if (action == "squat" and state in ("WALK", "STOPPING")) or (
            action in ("left", "forward", "right") and state == "SQUAT"
        ):
            raise ValueError("请先停步，浅蹲与行走互斥")
        if self.action == "disarm" and action != "disarm":
            raise ValueError("等待卸力回执")
        if self.action != action or action not in HELD:
            self.note(action)
        self.action = action
        self.press = press if action in HELD else None
        self.expires = issued + TTL_MS

    def cycle(self, frame, plant, now):
        self.expire(now)
        start = clock()
        ms = frame * 20
        rows, imu = plant.observe(ms)
        if self.freeze:
            imu = self.last_imu
            self.freeze -= 1
        else:
            self.last_imu = imu
        ctrl = self.controller
        if self.retiring and not any(ctrl.velocity):
            self.action = "disarm"
        mode, velocity = ACTIONS[self.action]
        req = request(ms, mode, velocity, depth=1.0 if mode == "SQUAT" else 0)
        read = clock()
        out = ctrl.tick(ms, rows, imu, req)
        control = clock()
        plant.apply(out)
        end = clock()
        if out["state"] == "FAULT":
            if self.fault_frame is None:
                self.fault_frame = frame
            self.action = "stop"
        if self.retiring and out["state"] in ("DISARMED", "FAULT"):
            self.retiring = False
        if self.action not in HELD:
            self.action = "stop"
        events, self.pending = self.pending, []
        return dict(
            frame=frame,
            start_ms=ms,
            input=dict(rows=rows, imu=imu, req=req),
            **out,
            events=events,
            accepted_seq=self.accepted_seq,
            work_ms=end - start,
            read_ms=read - start,
            control_ms=control - read,
            write_ms=end - control,
            inference_ms=ctrl.inference_ms,
            actuation_enabled=out["state"] not in ("DISARMED", "FAULT"),
        )


class Simulation:
    def __init__(self, root):
        self.root = root
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.worker = None
        self.session = None
        self.error = None
        self.run = None
        self.last_seen = 0

    @property
    def running(self):
        return bool(self.worker and self.worker.is_alive() and not self.stop.is_set())

    def start(self):
        from .lab import exclusive

        with self.lock:
            if self.worker and self.worker.is_alive():
                if self.running:
                    return
                raise ValueError("正在归档，请稍后再试")
            fd = exclusive(self.root.parent)
            try:
                self._start(fd)
            except BaseException:
                os.close(fd)
                raise

    def _start(self, fd):
        from mb.sim import Plant, load_model

        self.plant = Plant(load_model(False))
        self.report = metadata("MuJoCo CPU", "console")
        self.report.update(
            policy="MOCK",
            period_ms=20,
            expected={
                "control_hz": 50,
                "command_ttl_ms": TTL_MS,
                "lease_ms": LEASE_MS,
                "hardware": False,
            },
            timebase="fixed base · virtual ms / wall ms",
            motion_enabled=False,
            simulation={"free": False},
        )
        self.path = local(self.root, "console", self.report["run_id"], "ticks.jsonl")
        self.path.parent.mkdir(parents=True, exist_ok=False)
        self.run = key(self.root, self.path, self.report["run_id"])
        self.report["evidence"] = str(self.path.relative_to(self.root))
        self.session = Session()
        self.session.note("start")
        self.stop.clear()
        self.events = deque(maxlen=150)
        self.recent = deque(maxlen=30)
        self.error = None
        self.last_seen = clock()
        self.worker = threading.Thread(
            target=self._owned_run, args=(fd,), name="mb-console-simulation", daemon=True
        )
        self.worker.start()

    def _owned_run(self, fd):
        try:
            self._run()
        finally:
            os.close(fd)

    def _run(self):
        frame = dropped = 0
        first = deadline = clock()
        try:
            with JsonLog(self.path) as log:
                while not self.stop.wait(max(0, (deadline - clock()) / 1000)):
                    with self.lock:
                        now = clock()
                        if now - self.last_seen > 15000 and not self.session.owner:
                            break
                        skipped = max(0, int((now - deadline) // 20))
                        dropped += skipped
                        deadline += 20 * (skipped + 1)
                        row = self.session.cycle(frame, self.plant, now)
                        row.update(
                            run_id=self.report["run_id"], wall_ms=now - first, dropped=dropped
                        )
                        snap = snapshot(row)
                        self.events.extend(changes(snap, self.recent[-1] if self.recent else {}))
                        self.events.extend(
                            event(snap, e["code"], "session", e["level"]) for e in row["events"]
                        )
                        self.recent.append(snap)
                    log.write(row)
                    frame += 1
        except Exception as exc:
            self.error = f"仿真中断，记录不完整 · {exc}"
        finally:
            self.stop.set()
            self.report.update(
                frames=frame,
                dropped=dropped,
                result="INCOMPLETE" if self.error else "CAPTURED",
                reason=self.error,
                actual=dict(
                    frames=frame,
                    dropped=dropped,
                    final_state=self.session.controller.state,
                    fault_frame=self.session.fault_frame,
                    elapsed_ms=clock() - first,
                ),
            )
            try:
                save(self.path.with_name("summary.json"), self.report)
            except OSError as exc:
                self.error = f"无法保存摘要 · {exc}"

    def state(self, token=None, after=-1):
        with self.lock:
            now = clock()
            if not self.running:
                return dict(running=False, now=now, error=self.error, run=self.run)
            s = self.session
            owned = s.check(token, now)
            self.last_seen = now
            if owned:
                s.owner_until = now + LEASE_MS
            frames = [f for f in self.recent if f["frame"] > after]
            return dict(
                running=True,
                now=now,
                owned=owned,
                busy=bool(s.owner or s.retiring),
                run=self.run,
                run_id=self.report["run_id"],
                frames=frames,
                events=list(self.events),
                fault=s.fault_frame,
                seq=s.accepted_seq,
                action=s.action,
                error=self.error,
            )

    def command(self, action, token=None, seq=None, issued=None, press=None):
        with self.lock:
            if not self.running:
                raise ValueError("仿真未运行")
            s = self.session
            now = clock()
            if action == "claim":
                return dict(token=s.claim(now), now=now)
            if (
                action == "finish"
                and not s.owner
                and not s.retiring
                and s.controller.state in ("DISARMED", "FAULT")
            ):
                self.stop.set()
                return dict(now=now)
            try:
                s.submit(token, seq, issued, action, now, press)
            except ValueError:
                s.note("rejected", "warn")
                raise
            return dict(now=now, seq=seq, action=action)

    def close(self):
        self.stop.set()
        if self.worker:
            self.worker.join()
