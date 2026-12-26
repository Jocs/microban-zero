"""Local entry points for task validation, optimization, export, and independent replay."""

import argparse
import json
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path

import mujoco as mj
import numpy as np

from mb.sim import load_model

from . import upstream
from .export import export
from .task import TASK, TASKS, Domain, describe


def smoke(m, seed):
    env = TASKS[TASK](m)
    rng = np.random.default_rng(seed)
    rewards = []
    for i in range(3):
        domain = Domain.sample(rng) if i else Domain()
        env.reset(seed, domain)
        if np.any(env.previous) or any(np.any(cmd) for cmd in env.queue):
            raise ValueError("Reset failed to clear history")
        for _ in range(12):
            cmd = np.array([0.06, 0.0, 0.1]) if i else np.zeros(3)
            obs = env.observe(cmd)
            if obs.shape != (63,) or obs.dtype != np.float32 or not np.isfinite(obs).all():
                raise ValueError("Invalid observation")
            action = rng.uniform(-0.05, 0.05, 18) if i else np.zeros(18)
            val, stats = env.step(action, cmd)
            if not np.isfinite(val) or stats["fall"]:
                raise ValueError("Unstable task")
            rewards.append(val)
    return {
        "frames": len(rewards),
        "resets": 3,
        "reward_min": min(rewards),
        "reward_max": max(rewards),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=(
            "train-smoke",
            "train",
            "export",
            "sim-accept",
            "zero-speed",
            "fetch",
            "baseline",
            "identify",
        ),
    )
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", type=Path, default=Path("runs/training"))
    parser.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    parser.add_argument("--iterations", type=int)
    parser.add_argument("--envs", type=int, default=2)
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--trace", type=Path)
    parser.add_argument("--short", action="store_true")
    parser.add_argument("--workers", type=int, default=1, choices=range(1, 9))
    args = parser.parse_args()
    if args.action == "fetch":
        upstream.fetch()
        return 0
    if args.short and args.action != "sim-accept":
        parser.error("--short requires sim-accept")
    run_id = args.action + "-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    directory = args.out / run_id
    directory.mkdir(parents=True)
    report = directory / "summary.json"
    spec = {
        "run_id": run_id,
        "scenario": args.action,
        "seed": args.seed,
        "backend": "native MuJoCo CPU",
        "version": {
            "python": platform.python_version(),
            "mujoco": mj.__version__,
            "numpy": np.__version__,
        },
        "evidence": str(report),
        "timebase": "MuJoCo 2ms / control 20ms",
        "command": sys.argv,
    }
    rc = 0
    try:
        if args.action == "baseline":
            spec["actual"] = upstream.baseline()
            spec["expected"] = "original asset identity and finite simulation"
        elif args.action == "identify":
            from .identify import compare, synthetic

            spec["backend"] = "pendulum ODE"
            spec["timebase"] = "input trace seconds"
            spec["expected"] = "finite estimates, no hardware certification"
            spec["actual"] = compare(
                json.loads(args.trace.read_text()) if args.trace else synthetic()
            )
        else:
            m = load_model()
            spec["model"] = describe(m)
            print(json.dumps(spec["model"]), flush=True)
            if args.action == "train-smoke":
                spec["expected"] = "36 frames, finite FP32 observations and rewards"
                spec["actual"] = smoke(m, args.seed)
            elif args.action == "train":
                from .ppo import train

                spec["expected"] = "PPO update and local checkpoint"
                n = (
                    args.iterations
                    if args.iterations is not None
                    else (2 if args.device == "cpu" else 15000)
                )
                spec["actual"] = train(directory, args.seed, n, args.envs, args.device)
            elif args.action == "export":
                spec["expected"] = "FP32 max error < 1e-4"
                spec["backend"] = "ONNX Runtime CPU"
                policy = directory / "policy"
                spec["actual"] = export(policy, args.checkpoint, args.seed)
                spec["policy"] = str(policy)
                (args.out / "last-export.txt").write_text(str(policy))
            elif args.action == "zero-speed":
                from .accept import zero_speed

                if not args.policy:
                    raise ValueError("Select an explicit verified policy via --policy")
                spec["policy"] = str(args.policy)
                spec["expected"] = (
                    "1500 zero-command ONNX inferences, no fall/fault/collision/limit, drift <5 cm"
                )
                spec["actual"] = zero_speed(m, args.policy, args.seed, directory / "vectors.npz")
                rc = int(not spec["actual"]["passed"])
            else:
                from .accept import matrix

                if args.policy:
                    policy = args.policy
                elif (args.out / "last-export.txt").exists():
                    policy = Path((args.out / "last-export.txt").read_text())
                else:
                    policy = directory / "mock"
                    export(policy, seed=args.seed)
                spec["policy"] = str(policy)
                spec["expected"] = (
                    "30 short rollouts only" if args.short else "all 30 motion checks"
                )
                spec["actual"] = matrix(policy, directory / "cases.jsonl", args.short, args.workers)
                rc = int(
                    not (
                        spec["actual"]["completed"] == 30 and spec["actual"]["cycle_checks"]
                        if args.short
                        else spec["actual"]["metrics_pass"]
                    )
                )
        spec["status"] = "FAIL" if rc else "PASS"
    except (
        ValueError,
        RuntimeError,
        OSError,
        ImportError,
        KeyError,
        TypeError,
        ArithmeticError,
    ) as exc:
        rc = 2
        spec["status"] = (
            "BLOCKED"
            if isinstance(exc, (FileNotFoundError, ImportError)) or "CUDA" in str(exc)
            else "FAIL"
        )
        spec["error"] = str(exc)
        print(f"{exc} Check docs/training.md and the selected inputs.", file=sys.stderr)
    report.write_text(json.dumps(spec, allow_nan=False, indent=2) + "\n")
    print(spec["status"], report)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
