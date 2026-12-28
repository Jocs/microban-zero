"""Deterministic mock I/O, independent acceptance checks and input-driven replay."""

import json
import math
import time
from pathlib import Path

import numpy as np

from .assets import CAD_HASH, MODEL_HASH
from .control import Controller, MockBus, demo_request, imu_sample
from .joints import CONFIG_HASH, JOINTS, NAMES
from .records import JsonLog, metadata, save

DEMO = Path("runs/demo")
TAMPER_FRAME = 175
FIELDS = ("state", "reason", "imu_age_ms", "imu_fresh", "bus_errors", "velocity", "ticks", "target")


def validate(rows):
    if len(rows) != 600 or [r["frame"] for r in rows] != list(range(600)):
        raise ValueError("Expected frames 0..599")
    stale = [r["frame"] for r in rows if not r["imu_fresh"]]
    locked = [r["frame"] for r in rows if r["state"] == "FAULT"]
    if stale != list(range(400, 405)) or locked != list(range(401, 600)):
        raise ValueError("Bad stale/lock timing")
    if (
        any(r["ticks"] is not None or r["target"] is not None for r in rows[400:])
        or any(r["ticks"] is None for r in rows[1:400])
        or rows[0]["ticks"] is not None
        or rows[400]["reason"] != "imu_stale"
        or rows[401]["reason"] != "imu_timeout"
    ):
        raise ValueError("Unexpected control output or fault cause")
    if (
        any(r["input"]["imu"] != rows[399]["input"]["imu"] for r in rows[400:405])
        or rows[405]["input"]["imu"]["sample_ms"] != 8100
    ):
        raise ValueError("Invalid IMU injection")
    if [rows[i]["state"] for i in (0, 1, 2, 99, 100, 250, 350, 399)] != [
        "DISARMED",
        "HOLD",
        "NEUTRAL",
        "STAND",
        "SQUAT",
        "WALK",
        "STOPPING",
        "STAND",
    ]:
        raise ValueError("Unexpected mode transitions")
    return dict(detection=stale[0], lock=locked[0], recovery=stale[-1] + 1, frames=len(rows))


def transitions(rows):
    return [
        [r["frame"], r["state"]]
        for i, r in enumerate(rows)
        if not i or r["state"] != rows[i - 1]["state"]
    ]


def mock_imu(frame):
    pitch = 0.06 * math.sin(frame * math.pi / 100)
    return imu_sample(
        20 * frame,
        (0, 0.03 * math.pi * math.cos(frame * math.pi / 100), 0),
        (math.sin(pitch), 0, -math.cos(pitch)),
    )


def demo(directory=DEMO, seed=1910, *, physics=False):
    directory = Path(directory)
    ctrl = Controller(simulation=True)
    bus = MockBus(seed)
    report = metadata("MuJoCo CPU" if physics else "MOCK", "imu_freeze", seed)
    report.update(
        timebase="virtual monotonic ms",
        period_ms=20,
        expected=dict(detection=400, lock=401, recovery=405, frames=600),
        policy="MOCK",
        evidence=["ticks.jsonl", "report.html"],
        simulation=dict(zero_tick=2048, sign=1, tracking=0.6),
    )
    if physics:
        import mujoco

        from .sim import MODEL_NAME, Plant, dynamics_hash, load_model

        plant = Plant(load_model())
        report.update(
            simulation=dict(
                xml_sha256=dynamics_hash(),
                model=MODEL_NAME,
                free=True,
                physics_ms=2,
                mujoco=mujoco.__version__,
            ),
            walking="NOT_RUN",
        )
    with JsonLog(directory / "ticks.jsonl") as log:
        for frame in range(600):
            start = time.monotonic_ns()
            ms = frame * 20
            extra = {}
            if physics:
                snapshot, latest = plant.observe(ms)
                extra = dict(
                    torso_xyz=plant.data.body("torso").xpos.tolist(), contacts=int(plant.data.ncon)
                )
            else:
                snapshot, latest = bus.read(), mock_imu(frame)
            if not 400 <= frame < 405:
                imu = latest
            sample = dict(rows=snapshot, imu=imu, req=demo_request(frame))
            read = time.monotonic_ns()
            out = ctrl.tick(ms, **sample)
            control = time.monotonic_ns()
            if physics:
                plant.apply(out)
                extra["actuation_enabled"] = not bool(
                    plant.model.opt.disableflags & int(mujoco.mjtDisableBit.mjDSBL_ACTUATION)
                )
            else:
                bus.apply(out["ticks"])
            end = time.monotonic_ns()
            log.write(
                dict(
                    run_id=report["run_id"],
                    frame=frame,
                    start_ms=ms,
                    input=sample,
                    work_ms=(end - start) / 1e6,
                    read_ms=(read - start) / 1e6,
                    control_ms=(control - read) / 1e6,
                    inference_ms=ctrl.inference_ms,
                    write_ms=(end - control) / 1e6,
                    **extra,
                    **out,
                )
            )
    rows = read_ticks(directory / "ticks.jsonl")
    report.update(
        actual=validate(rows),
        transitions=transitions(rows),
        work_p99_ms=float(np.percentile([r["work_ms"] for r in rows], 99)),
        overrun_frames=[r["frame"] for r in rows if r["work_ms"] >= 20],
        result="PASS",
    )
    if physics:
        if any(r["actuation_enabled"] != (1 <= r["frame"] <= 400) for r in rows):
            raise ValueError("Actuator gate mismatch")
        report.update(
            physics_steps=round(plant.data.time / 0.002),
            torso_height_m={
                str(i): rows[i]["torso_xyz"][2] for i in (0, 99, 175, 399, 401, 405, 599)
            },
            first_tilt_frame=next(
                (r["frame"] for r in rows if r["input"]["imu"]["gravity"][2] > -0.5), None
            ),
        )
    save(directory / "summary.json", report)
    html = Path(__file__).with_name("report.html").read_text()

    def positions(row):
        by_id = {j["id"]: j["q"] for j in row["input"]["rows"]}
        return [by_id[j.id] for j in JOINTS]

    series = [
        dict(
            frame=r["frame"],
            state=r["state"],
            target=r["target"],
            q=positions(r),
            reason=r["reason"],
            gravity=r["input"]["imu"]["gravity"],
            age=r["imu_age_ms"],
            work=r["work_ms"],
        )
        for r in rows
    ]
    payload = dict(summary=report, data=series, names=NAMES, ids=[j.id for j in JOINTS])
    (directory / "report.html").write_text(
        html.replace("__DATA__", json.dumps(payload, separators=(",", ":")))
    )
    print(report["backend"], "| PASS", report["actual"], directory / "report.html")
    return report


def read_ticks(path):
    with Path(path).open() as stream:
        return [json.loads(line) for line in stream]


def compare(rows, report):
    physics = report["backend"] == "MuJoCo CPU"
    if physics:
        from .sim import dynamics_hash

        cfg = report["simulation"]
        if (
            cfg["xml_sha256"] != dynamics_hash()
            or cfg["free"] is not True
            or cfg["physics_ms"] != 2
            or report["physics_steps"] != 6000
        ):
            raise ValueError("Simulation mismatch")
    if (
        report["joint_sha256"] != CONFIG_HASH
        or report.get("cad_sha256") != CAD_HASH
        or report["asset_sha256"] != MODEL_HASH
        or report["period_ms"] != 20
        or report["policy"] != "MOCK"
        or (
            not physics
            and (
                report["backend"] != "MOCK"
                or report["simulation"] != dict(zero_tick=2048, sign=1, tracking=0.6)
            )
        )
    ):
        raise ValueError("Replay configuration mismatch")
    ctrl = Controller(simulation=True)
    bus = MockBus(report["seed"])
    peak = 0.0
    for frame, r in enumerate(rows):
        if (
            frame != r["frame"]
            or r["start_ms"] != frame * 20
            or r["run_id"] != report["run_id"]
            or (not physics and r["input"]["rows"] != bus.read())
        ):
            raise ValueError(f"frame {frame}: clock, feedback or run mismatch")
        actual = ctrl.tick(frame * report["period_ms"], **r["input"])
        if physics and r.get("actuation_enabled") is not (
            actual["state"] not in ("DISARMED", "FAULT")
        ):
            raise ValueError(f"frame {frame}: actuation_enabled mismatch")
        for field in FIELDS:
            if field == "target" and actual[field] is not None and r[field] is not None:
                saved = np.asarray(r[field], dtype=float)
                if saved.shape == (19,) and np.isfinite(saved).all():
                    peak = max(peak, float(np.max(np.abs(saved - actual[field]))))
                    if peak <= 1e-8:
                        continue
            if actual[field] != r[field]:
                raise ValueError(f"frame {frame}: {field} mismatch")
        if not physics:
            bus.apply(actual["ticks"])
    if (
        validate(rows) != report["actual"]
        or report["expected"] != report["actual"]
        or transitions(rows) != report["transitions"]
    ):
        raise ValueError("Summary mismatch")
    return peak


def verify_replay(rows, report, *, missed_tamper):
    """Check the original recording, then change only the right knee in a private copy."""
    peak = compare(rows, report)
    modified = rows.copy()
    target = rows[TAMPER_FRAME]["target"].copy()
    target[NAMES.index("right_knee")] += 0.01
    modified[TAMPER_FRAME] = dict(rows[TAMPER_FRAME], target=target)
    try:
        compare(modified, report)
    except ValueError as exc:
        if str(exc) != f"frame {TAMPER_FRAME}: target mismatch":
            raise
        return peak
    raise ValueError(missed_tamper)


def replay(path=DEMO / "ticks.jsonl"):
    path = Path(path)
    report = json.loads((path.parent / "summary.json").read_text())
    rows = read_ticks(path)
    peak = verify_replay(rows, report, missed_tamper="Failed tampering test")
    report.update(
        scenario="replay",
        max_target_error_rad=peak,
        tamper_detected_frame=TAMPER_FRAME,
        evidence=[path.name, "summary.json"],
    )
    save(path.parent / "replay.json", report)
    print(f"PASS | 600 frames | max error {peak:.2g} rad | detected modified frame {TAMPER_FRAME}")
    return report
