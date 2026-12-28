"""Free-base trajectories. Targets pass through policy.limit, never through qpos."""

import math
from dataclasses import asdict

import numpy as np

from mb.joints import FEEDBACK_TOLERANCE, JOINTS, LOWER, NAMES, RATE, UPPER
from mb.policy import digest, limit, vector
from mb.sim import load_model
from training.task import Domain, Velocity

from .clips import active_mask

ZERO = np.zeros(3)
HOLD = 25
LOOKAHEAD = 5
RESIDUAL = 0.08
FAULTS = ("fall", "collision", "feedback_limit", "controller")
CONDITIONS = (Domain(), Domain(delay=2, backlash=0.012))
EVAL_SEEDS = (101, 102, 103)
TRACK_REWARD = {
    "version": "mb.lab.track-reward.v1",
    "track": "4 exp(-mean(active_error_rad^2)/0.08^2)",
    "hold": "0.5 exp(-mean(inactive_error_rad^2)/0.08^2)",
    "upright": "R[2,2]",
    "finish": "2 at last stable control step",
    "slip": "-2 slip_m / 0.02",
    "residual": "-0.1 sum(clipped_action^2)",
    "action_change": "-0.04 sum(diff(clipped_action)^2)",
    "collision": -4,
    "limit": -2,
    "fall": -10,
    "saturation": -0.05,
}
SPEED_PLAN = (
    ("stand", 50, 0, 0),
    ("forward", 100, 0.08, 0),
    ("stop", 50, 0, 0),
    ("left", 75, 0, 0.35),
    ("pause", 25, 0, 0),
    ("right", 75, 0, -0.35),
    ("rest", 25, 0, 0),
)


def track_observation(env, ref, frame):
    end = len(ref) - 1
    return np.concatenate(
        (
            env.observe(ZERO),
            ref[min(frame, end), :-1],
            ref[min(frame + LOOKAHEAD, end), :-1],
            [min(1, frame / end)],
        )
    ).astype(np.float32)


def track_target(ref, action):
    raw = vector(action, 18)
    return np.r_[ref[:-1] + RESIDUAL * np.clip(raw, -1, 1), ref[-1]]


def stable(env):
    return bool(
        env.ground.all()
        and env.rotation[2, 2] > 0.95
        and np.linalg.norm(env.data.qvel[:3]) < 0.02
        and abs(env.data.qvel[5]) < 0.08
    )


def track_terms(env, active, ref, action, previous, final):
    error = (env.data.qpos[env.plant.q][:-1] - ref[:-1]) ** 2
    clipped = np.clip(action, -1, 1)
    base = env.reward_terms
    return dict(
        track=float(4 * np.exp(-error[active].mean() / 0.08**2)) if active.any() else 0.0,
        hold=float(0.5 * np.exp(-error[~active].mean() / 0.08**2)) if not active.all() else 0.0,
        upright=base["upright"],
        finish=2.0 if final and stable(env) else 0.0,
        residual=float(-0.1 * np.square(clipped).sum()),
        action_change=float(-0.04 * np.square(clipped - np.clip(previous, -1, 1)).sum()),
        **{key: base[key] for key in ("slip", "fall", "limit", "collision", "saturation")},
    )


def advance(env, action, command, *, ref=None, active=None, final=False, neutral=False):
    previous = env.previous
    if neutral:
        desired = np.zeros(19)
    elif ref is not None:
        desired = track_target(ref, action)
    else:
        desired = np.r_[env.reference + env.scale * np.clip(action, -env.clip, env.clip), 0.0]
    last = env.last
    guard = limit(desired, last)
    _, stats = env.step(action, command, guarded_target=guard)
    terms = (
        env.reward_terms if ref is None else track_terms(env, active, ref, action, previous, final)
    )
    return stats, terms, desired, last


def axis_events(code, values, low, high, tolerance):
    outside = np.flatnonzero((values < low - tolerance) | (values > high + tolerance))
    return [
        dict(
            code=code,
            id=JOINTS[i].id,
            joint=NAMES[i],
            value=float(values[i]),
            unit="rad",
            bounds=[float(low[i]), float(high[i])],
            tolerance_rad=tolerance,
        )
        for i in outside
    ]


def events_for(env, stats, desired, last, command, prev, *, end=False):
    events = []
    if prev.get("feet") != env.ground.tolist():
        events.append(dict(code="contact", feet=env.ground.tolist()))
    if prev.get("command") != command.tolist():
        events.append(dict(code="command", command=command.tolist()))
    if desired is not None:
        events.extend(axis_events("target_limit", desired, LOWER, UPPER, 1e-6))
        events.extend(axis_events("rate_limit", desired, last - RATE / 50, last + RATE / 50, 1e-6))
    if stats.get("limit"):
        events.extend(
            axis_events(
                "feedback_limit", env.data.qpos[env.plant.q], LOWER, UPPER, FEEDBACK_TOLERANCE
            )
        )
    for key in ("collision", "fall", "saturation"):
        if stats.get(key):
            events.append(dict(code=key, value=stats[key]))
    if end:
        events.append(dict(code="end"))
    return events


def snapshot(env):
    d = env.data
    torso = d.body("torso")
    return dict(
        root_xyz_m=torso.xpos.tolist(),
        root_quat_wxyz=torso.xquat.tolist(),
        q_rad=d.qpos[env.plant.q].tolist(),
        dq_rad_s=d.qvel[env.plant.v].tolist(),
        gyro=d.sensor("imu_ang_vel").data.tolist(),
        gravity=(-env.rotation[2]).tolist(),
        feet=env.ground.tolist(),
        touchdown_n=env.touchdown_n,
        velocity_m_s=(env.rotation.T @ d.qvel[:3]).tolist(),
        yaw_rad_s=float(d.qvel[5]),
        stable=stable(env),
    )


def record(
    env,
    context,
    index,
    *,
    ref=None,
    action=None,
    desired=None,
    last=None,
    command=ZERO,
    stats=None,
    terms=None,
    prev=None,
    end=False,
):
    stats = stats or {}
    events = events_for(env, stats, desired, last, command, prev or {}, end=end)
    return dict(
        context,
        **snapshot(env),
        frame=index,
        sim_ms=index * 20,
        seq=index,
        ref_rad=None if ref is None else ref.tolist(),
        desired_rad=None if desired is None else desired.tolist(),
        target_rad=env.last.tolist() if desired is not None else None,
        applied_rad=env.applied.tolist() if desired is not None else None,
        command=command.tolist(),
        raw_action=None if action is None else action.tolist(),
        reward_terms=terms,
        slip_m=stats.get("slip_m"),
        saturation=stats.get("saturation"),
        flags=[e["code"] for e in events],
        events=events,
    )


def velocity_command(frame):
    for _, count, vx, wz in SPEED_PLAN:
        if frame <= count:
            return np.array([vx, 0, wz], dtype=float)
        frame -= count
    return ZERO.copy()


def summarize(frames, planned, active, keys=()):
    end = frames[-1]["frame"]
    pts = np.array([f["root_xyz_m"] for f in frames])
    q = np.array([f["q_rad"] for f in frames])
    xy = pts[:, :2] - pts[0, :2]
    flags = [f["flags"] for f in frames]
    faults = [f for f in frames if any(k in f["flags"] for k in FAULTS)]
    quat = np.array([f["root_quat_wxyz"] for f in frames])
    w, x, y, z = quat.T
    yaw = np.unwrap(np.arctan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)))
    mae, poses = None, []
    if active.any() and frames[0]["ref_rad"] is not None and end:
        ref = np.array([f["ref_rad"] for f in frames])
        errors = np.abs((ref - q)[:, :-1][:, active])
        mae = float(errors[1:].mean())
        poses = [dict(frame=k, mae_rad=float(errors[k].mean()) if k <= end else None) for k in keys]
    issue = faults[0] if faults else None
    steps = frames[1:]
    return dict(
        planned_frames=planned,
        frames=end,
        complete=end == planned and not faults,
        first_fault=None if issue is None else dict(frame=issue["frame"], events=issue["events"]),
        fall=sum("fall" in f for f in flags),
        limit=sum("feedback_limit" in f for f in flags),
        collision=sum("collision" in f for f in flags),
        both_feet=sum(all(f["feet"]) for f in steps),
        max_touchdown_n=max(
            (f["touchdown_n"] for f in steps if f["touchdown_n"] is not None), default=None
        ),
        active_ids=[j.id for i, j in enumerate(JOINTS[:-1]) if active[i]],
        active_mae_rad=mae,
        key_poses=poses,
        slip_mm=1000 * sum(f["slip_m"] or 0 for f in steps),
        peak_drift_mm=float(1000 * np.linalg.norm(xy, axis=1).max()),
        drop_mm=float(1000 * (pts[0, 2] - pts[:, 2].min())),
        dx_m=float(xy[-1, 0]),
        dy_m=float(xy[-1, 1]),
        yaw_deg=math.degrees(yaw[-1] - yaw[0]),
        saturation_ratio=sum(bool(f["saturation"]) for f in steps) / end if end else None,
        stable_last_25=sum(f["stable"] for f in steps[-HOLD:]),
        velocity_mae_m_s=float(
            np.mean([abs(f["velocity_m_s"][0] - f["command"][0]) for f in steps])
        )
        if end
        else None,
        yaw_mae_rad_s=float(np.mean([abs(f["yaw_rad_s"] - f["command"][2]) for f in steps]))
        if end
        else None,
    )


def rollout(
    run_id,
    task,
    source,
    domain,
    seed,
    *,
    ref=None,
    actor=None,
    iteration=0,
    total_samples=0,
    env=None,
    keys=(),
    clip_hash=None,
    stop=None,
):
    """One non-exploratory episode in an independent environment, including reset frame 0."""
    env = env or Velocity(load_model(free=True))
    env.reset(seed, domain)
    if source == "policy" and actor is None:
        raise ValueError("缺少策略，无法评估")
    active = active_mask(ref) if ref is not None else np.zeros(18, dtype=bool)
    plan = (
        (len(ref) - 1 + (0 if task == "trial" else HOLD))
        if ref is not None
        else (sum(p[1] for p in SPEED_PLAN) if task == "velocity" else 250)
    )
    conditions = dict(
        seed=seed,
        domain=asdict(domain),
        task=task,
        clip_sha256=clip_hash,
        plan=plan,
        rules="mb.lab.eval.v1",
    )
    ident = f"{source}-{iteration}-{digest(conditions)[:16]}"
    context = dict(
        source=source,
        run_id=run_id,
        eval_id=ident,
        checkpoint_id=iteration or None,
        iteration=iteration,
        total_samples=total_samples,
        episode_id=0,
        env_id=0,
        age_ms=None,
    )
    frames = [record(env, context, 0, ref=None if ref is None else ref[0])]
    for k in range(1, plan + 1):
        if stop and k % 25 == 0:
            stop()
        goal = None if ref is None else ref[min(k, len(ref) - 1)]
        cmd = velocity_command(k) if task == "velocity" else ZERO
        action = np.zeros(18, dtype=np.float32)
        if actor is not None:
            obs = env.observe(cmd) if goal is None else track_observation(env, ref, k)
            action = vector(actor(obs), 18)
        stats, terms, desired, last = advance(
            env,
            action,
            cmd,
            ref=goal,
            active=active,
            final=k == plan,
            neutral=source == "neutral",
        )
        end = k == plan or stats["fall"] or stats["limit"] or stats["collision"]
        frames.append(
            record(
                env,
                context,
                k,
                ref=goal,
                action=action if source == "policy" else None,
                desired=desired,
                last=last,
                command=cmd,
                stats=stats,
                terms=terms,
                prev=frames[-1],
                end=end,
            )
        )
        if end:
            break
    metrics = summarize(frames, plan, active, keys)
    if task == "trial" and len(frames) > 75:
        metrics["drop_25_to_75_mm"] = 1000 * (
            frames[25]["root_xyz_m"][2] - frames[75]["root_xyz_m"][2]
        )
    return dict(context, conditions=conditions, metrics=metrics), frames
