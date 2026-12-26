"""Compare two independent control laws against the same known-load shaft trace."""

import itertools
import math

import numpy as np

from .upstream import HASHES, parameters


def friction(p, motor, load, speed):
    """M6 dry friction magnitude. Viscous damping is applied separately."""
    slow = math.exp(-((abs(speed) / p["dtheta_stribeck"]) ** p["alpha"]))
    base = p["friction_base"] + abs(
        load * p["load_friction_external"] - motor * p["load_friction_motor"]
    )
    extra = p["friction_stribeck"] + abs(
        load * p["load_friction_external_stribeck"] - motor * p["load_friction_motor_stribeck"]
    )
    if load * motor < 0:
        if abs(load) < abs(motor):
            extra += p["load_friction_external_quad"] * load**2
        elif abs(load) > abs(motor):
            extra += p["load_friction_motor_quad"] * motor**2
    return base + slow * extra


def simulate(name, p, cfg, time, target, initial):
    """Integrate a pendulum about its downward vertical with zero-order-hold commands."""
    mozi = name == "mozi_rl"
    gain = 0.166 if mozi else 0.163
    q, dq = initial
    smooth = q
    inertia = cfg["load_inertia_kg_m2"] + p["armature"]
    mg_r = cfg["load_kg"] * 9.81 * cfg["com_m"]
    predicted, saturated, steps = [(q, dq)], 0, 0
    index = 0
    for t0, t1 in itertools.pairwise(time):
        count = math.ceil((t1 - t0) / 0.00025)
        h = (t1 - t0) / count
        for n in range(count):
            t = t0 + n * h - p["command_delay"]
            while index + 1 < len(time) and time[index + 1] <= t:
                index += 1
            goal = target[index] if t >= time[0] else initial[0]
            if mozi:
                dv = p["max_velocity"] * h
                smooth += min(dv, max(-dv, goal - smooth))
            else:
                smooth = goal
            pwm = cfg["kp"] * gain * (smooth - q)
            saturated += int(abs(pwm) >= 0.97)
            steps += 1
            volts = cfg["voltage"] * min(0.97, max(-0.97, pwm))
            tau = p["kt"] * (volts - p["kt"] * dq) / p["R"]
            load = -mg_r * math.sin(q - cfg["vertical_rad"])
            dry = friction(p, tau, load, dq)
            dv = (tau + load - p["friction_viscous"] * dq) * h / inertia
            trial = dq + dv
            dq = math.copysign(max(0, abs(trial) - dry * h / inertia), trial)
            q += h * dq
        predicted.append((q, dq))
    return np.asarray(predicted), saturated / steps


def compare(cfg):
    for k in ("load_kg", "com_m", "load_inertia_kg_m2", "kp", "voltage"):
        if not math.isfinite(cfg[k]) or cfg[k] <= 0:
            raise ValueError(f"Invalid {k}")
    if cfg["load_inertia_kg_m2"] < cfg["load_kg"] * cfg["com_m"] ** 2:
        raise ValueError("Load inertia must be about the pivot")
    if not math.isfinite(cfg["vertical_rad"]) or not cfg["firmware"]:
        raise ValueError("Specify firmware and vertical reference")
    matrix = np.asarray(cfg["samples"], dtype=float)
    if matrix.ndim != 2 or matrix.shape[1] != 4 or len(matrix) < 3 or not np.isfinite(matrix).all():
        raise ValueError("Expected finite t_s, target_rad, q_rad, dq_rad_s")
    t, target, q, dq = matrix.T
    if not np.all((np.diff(t) > 0) & (np.diff(t) <= 0.1)):
        raise ValueError("Expected increasing timestamps without large gaps")
    report = {"metadata": {k: v for k, v in cfg.items() if k != "samples"}, "samples": len(t)}
    for name in HASHES:
        p = parameters(name)
        pred, sat = simulate(name, p, cfg, t, target, (q[0], dq[0]))
        err = abs(pred - matrix[:, 2:])
        # Delay diagnostic only. Never shift the scoring timeline.
        lag = (
            np.argmax(np.correlate(pred[:, 0] - pred[:, 0].mean(), q - q.mean(), "full"))
            - len(q)
            + 1
        )
        report[name] = {
            "parameters_sha256": HASHES[name],
            "command_delay_s": p["command_delay"],
            "position_mae_rad": float(err[:, 0].mean()),
            "speed_mae_rad_s": float(err[:, 1].mean()),
            "peak_error_rad": float(err[:, 0].max()),
            "pwm_saturation": sat,
            "lag_samples": int(lag) if q.std() > 1e-8 and pred[:, 0].std() > 1e-8 else None,
            "reversal_error_rad": float(np.ptp((pred[:, 0] - q)[abs(dq) < 0.03]))
            if (abs(dq) < 0.03).any()
            else None,
        }
    return report


def synthetic():
    t = np.arange(0, 2, 0.005)
    target = 0.09 * np.sin(2 * np.pi * t)
    return {
        "source": "SYNTHETIC",
        "load_kg": 0.05,
        "com_m": 0.04,
        "load_inertia_kg_m2": 0.0001,
        "voltage": 7.4,
        "kp": 32,
        "firmware": "hypothetical",
        "vertical_rad": 0,
        "samples": np.column_stack([t, target, target, np.gradient(target, t)]).tolist(),
    }
