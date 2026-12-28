"""The only job types and numeric options accepted by the Lab."""

import math
import time
from dataclasses import asdict

from mb.assembly import MOTOR, PASSIVE
from mb.policy import CONTRACT, digest, physics_identity

from .physics import CONDITIONS, EVAL_SEEDS, HOLD, LOOKAHEAD, RESIDUAL, SPEED_PLAN, TRACK_REWARD
from .storage import integer

ORIGINAL = {"original", "baseline", "weights"}
TRAIN = {"stand", "velocity", "track"}
STANDARD = {"export", "zero", "short", "full"}
TASKS = TRAIN | STANDARD | ORIGINAL | {"trial", "retest", "bench"}
BUDGETS = {"quick": 96, "first": 98_304, "long": 999_936}
ACTUATOR = dict(
    version="mb.lab.hd1910.v1",
    estimated=True,
    motor=MOTOR,
    passive=PASSIVE,
    embedded_delay_s=0,
    voltage_v=7.4,
    physics_ms=2,
    substeps=10,
)
SAMPLES = 24
SETTINGS = {"budget", "envs", "workers", "lr", "seed", "save_every", "domain"}


def parameters(task, options):
    if not isinstance(options, dict) or options.keys() - SETTINGS:
        raise ValueError("未知训练选项")
    if task not in TRAIN and options.keys() - {"seed"}:
        raise ValueError("此任务不支持训练选项")
    seed = integer(options.get("seed", 7), 0, 2**31 - 1, "种子")
    if task not in TRAIN:
        return dict(seed=seed)
    budget = options.get("budget", "first")
    if budget not in BUDGETS:
        raise ValueError("请选择快速验证、第一次实验或长实验")
    envs = integer(options.get("envs", 2 if budget == "quick" else 8), 1, 16, "环境数")
    workers = integer(options.get("workers", min(4, envs)), 0, min(envs, 8), "工作进程")
    lr = options.get("lr", 0.001)
    if type(lr) not in (int, float) or not 0.00001 <= lr <= 0.003:
        raise ValueError("学习率须在 0.00001 至 0.003 之间")
    iterations = math.ceil(BUDGETS[budget] / (envs * SAMPLES))
    every = integer(options.get("save_every", 50), 1, 1000, "保存间隔")
    if math.ceil(iterations / every) > 256:
        raise ValueError("本次最多 256 个定期检查点，请增大保存间隔")
    domain = options.get("domain", "random")
    if domain not in ("nominal", "random", "delay"):
        raise ValueError("请选择已定义的模拟条件")
    return dict(
        seed=seed,
        budget=budget,
        envs=envs,
        workers=workers,
        lr=lr,
        save_every=every,
        domain=domain,
        rollout=SAMPLES,
        iterations=iterations,
        samples=iterations * envs * SAMPLES,
        gamma=0.99,
        lam=0.95,
        clip=0.2,
        epochs=5,
        minibatches=4,
    )


def estimate_bytes(task, options, end=150):
    # Include the two extra checkpoints, the final full comparison and numeric optimizer files.
    if task in TRAIN:
        saves = 2 + math.ceil(options["iterations"] / options["save_every"])
        frames = end + HOLD if task == "track" else 400
        return int((saves * 6 + 12) * frames * 3500 + saves * 1_000_000 + 32_000_000)
    return 360_000_000 if task == "full" else 50_000_000


def manifest(run_id, task, options, *, clip=None, parent=None, origin=None):
    recipe = origin or task
    track = recipe == "track"
    result = dict(
        schema="mb.lab.run.v1",
        run_id=run_id,
        created=time.time(),
        task=task,
        recipe=recipe,
        options=options,
        parent=parent,
        clip=clip,
        physics=physical_id(task),
        actuator=ACTUATOR,
        actuator_sha256=digest(ACTUATOR),
        release_eligible=False,
        backend="MuJoCo CPU · PyTorch CPU" if task in TRAIN or task == "bench" else "MuJoCo CPU",
        interface="mb.lab.track.v1" if track else CONTRACT["schema"] if recipe in TRAIN else None,
        reward=TRACK_REWARD if track else dict(version="mb.velocity.v1"),
        course="mb.velocity.step75.v1" if recipe == "velocity" else "zero",
        evaluation=dict(
            version="mb.lab.eval.v1",
            conditions=[asdict(d) for d in CONDITIONS],
            seeds=list(EVAL_SEEDS),
            distinct_domains=len(CONDITIONS),
            exploration=False,
            hold_frames=HOLD if track else 0,
            command_plan=SPEED_PLAN if recipe == "velocity" else "zero",
        ),
        residual_rad=RESIDUAL if track else None,
        lookahead=LOOKAHEAD if track else None,
    )
    if task in ORIGINAL:
        from .original import PARAM_HASH

        motor = (
            dict(
                version="mb.lab.xl330-approx.v1",
                params_sha256=PARAM_HASH,
                physics_ms=5,
                substeps=4,
                kp=125,
                voltage_v=[7, 8],
                current_limit_a=1.75,
                lag_steps=[3, 6],
            )
            if task == "original"
            else None
        )
        result.update(
            actuator=motor,
            actuator_sha256=digest(motor) if motor else None,
            reward=None,
            course=None,
            evaluation=dict(
                version="mb.lab.original.v1",
                seeds=[7, 8, 9],
                seconds=5,
                commands=[[0, 0, 0], [0.15, 0, 0], [0, 0, 0.5], [0, 0, -0.5]],
            )
            if task == "original"
            else None,
        )
    elif task == "trial":
        result["evaluation"]["seeds"] = [options["seed"]]
    elif task in STANDARD:
        from mb.trials import PLAN, SHORT, TRIALS, ZERO_SPEED

        result["evaluation"] = dict(
            version="mb.trials.v1",
            plan={"zero": ZERO_SPEED, "short": SHORT, "full": PLAN}.get(task),
            trials=TRIALS if task in ("short", "full") else None,
        )
    return result


def physical_id(task):
    if task not in ORIGINAL:
        return physics_identity()
    from .original import MICROBAN, MJLAB, TREE_HASH, WALK_HASH

    return dict(
        model="Rhoban Microban XL330",
        mjlab_commit=MJLAB,
        microban_commit=MICROBAN,
        scene_sha256=TREE_HASH,
        walk_sha256=WALK_HASH,
    )
