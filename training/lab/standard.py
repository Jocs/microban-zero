"""Bridge an explicitly selected Zero PPO checkpoint into the existing M2 evidence."""

from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from mb.diagnostics import acceptance
from mb.files import local
from mb.joints import JOINTS, NAMES
from mb.policy import digest
from mb.trials import TRIALS
from training import accept
from training.export import export, file_hash

from .checkpoints import initial
from .physics import record, summarize
from .storage import read, write, write_episode


class Trace:
    """Observe the actual controller calls. Never step a second approximate controller."""

    def __init__(self, job):
        self.job = job
        self.ids = []

    def begin(self, env, seed, domain, plan):
        self.job.check()
        spec = self.job.spec
        parent = spec["parent"]
        self.conditions = dict(
            seed=seed,
            domain=asdict(domain),
            task=spec["task"],
            plan=sum(p[1] for p in plan),
            rules="mb.trials.v1",
            commands=plan,
        )
        self.context = dict(
            source="onnx",
            run_id=self.job.folder.name,
            eval_id="onnx-" + digest(self.conditions)[:20],
            iteration=parent["checkpoint"],
            checkpoint_id=parent["checkpoint"],
            total_samples=parent["total_samples"],
            env_id=0,
            episode_id=len(self.ids),
            age_ms=None,
        )
        self.rows = [record(env, self.context, 0)]
        self.last = env.last.copy()
        self.job.update(
            phase="独立零速策略推理"
            if spec["task"] == "zero"
            else f"标准矩阵 · {len(self.ids) + 1}/{len(TRIALS)}"
        )

    def step(self, env, controller, command, out, stats, frame, phase):
        if frame % 25 == 0:
            self.job.check()
        action = controller.previous if out["state"] in ("WALK", "STOPPING") else None
        desired = (
            np.r_[env.reference + env.scale * np.clip(action, -env.clip, env.clip), env.last[-1]]
            if action is not None
            else None
        )
        row = record(
            env,
            self.context,
            frame,
            action=action,
            desired=desired,
            last=self.last,
            command=command,
            stats=stats,
            terms=env.reward_terms,
            prev=self.rows[-1],
        )
        row.update(
            target_rad=env.last.tolist(),
            applied_rad=env.applied.tolist(),
            command_applied=out["velocity"],
            phase=phase,
            controller_state=out["state"],
        )
        self.last = env.last.copy()
        self.rows.append(row)

    def finish(self, result):
        last = self.rows[-1]
        if result["fault"]:
            # Failure occurs while examining the measurement at t = completed_steps * 20 ms.
            last["events"].append(dict(code="controller", reason=result["fault"]))
            for issue in result["limit_feedback"]:
                name = issue["name"]
                last["events"].append(
                    dict(
                        code="feedback_limit",
                        joint=name,
                        id=JOINTS[NAMES.index(name)].id,
                        unit="rad",
                        value=issue["measured_rad"],
                        bounds=issue["bounds_rad"],
                        tolerance_rad=issue["tolerance_rad"],
                    )
                )
        last["events"].append(dict(code="end"))
        last["flags"] = [e["code"] for e in last["events"]]
        metrics = summarize(self.rows, self.conditions["plan"], np.zeros(18, dtype=bool))
        meta = dict(self.context, conditions=self.conditions, metrics=metrics)
        self.ids.append(write_episode(self.job.folder, meta, self.rows)["eval_id"])
        self.job.update(evaluations=self.ids)


def names(spec):
    task = spec["task"]
    name = "lab-" + spec["run_id"]
    if task == "zero":
        return name, "zero-speed-" + spec["run_id"]
    if task == "export":
        return name, None
    return name, "sim-accept-" + spec["run_id"]


def files(spec):
    _, temp = names(spec)
    paths = [
        "policy/manifest.json",
        "policy/policy.onnx",
        "policy/verification.json",
        "policy/vectors.npz",
    ]
    if temp:
        paths += [
            temp + "/summary.json",
            temp + ("/vectors.npz" if spec["task"] == "zero" else "/cases.jsonl"),
        ]
    return paths


def intact(folder, spec, result):
    name, _ = names(spec)
    base = local(folder.parent.parent, "training", name)
    if not result.get("artifacts"):
        return False
    for ident in files(spec):
        path = local(base, ident)
        if (
            not path.is_file()
            or path.stat().st_size > 16_000_000
            or file_hash(path) != result["artifacts"].get(ident)
        ):
            return False
    return True


def verify(job):
    spec = job.spec
    task = spec["task"]
    if spec["recipe"] not in ("stand", "velocity") or not spec["parent"]:
        raise ValueError("请明确选择标准飞特 PPO 检查点")
    initial(job.folder, spec)
    root = local(job.folder.parent.parent, "training")
    root.mkdir(exist_ok=True)
    name, report_name = names(spec)
    dest = local(root, name)
    if dest.exists():
        raise ValueError("标准验证记录已存在")
    job.update(phase="校验 FP32 模型与训练向量")
    with TemporaryDirectory(dir=job.folder, prefix=".verify-") as tmp:
        stage = Path(tmp) / "output"
        policy = stage / "policy"
        verified = export(policy, local(job.folder, "initial.npz"), spec["options"]["seed"])
        info = acceptance.check_export(policy, spec["physics"])
        if verified["checkpoint_sha256"] != spec["parent"]["sha256"] or info["kind"] != "PPO":
            raise ValueError("标准策略与指定检查点不匹配")
        outcome = dict(
            policy="runs/training/" + name + "/policy",
            verification=verified,
            parent=spec["parent"],
            release_eligible=False,
        )
        if report_name:
            trace = Trace(job)
            report = stage / report_name
            report.mkdir()
            scenario = "zero-speed" if task == "zero" else "sim-accept"
            if task == "zero":
                actual = accept.zero_speed(
                    job.model, policy, spec["options"]["seed"], report / "vectors.npz", trace=trace
                )
                actual["evidence"] = "vectors.npz"
                passed = actual["passed"]
            else:
                actual = accept.matrix(
                    policy, report / "cases.jsonl", short=task == "short", trace=trace
                )
                actual["log"] = "cases.jsonl"
                actual["checkpoint_sha256"] = spec["parent"]["sha256"]
                passed = (
                    (actual["completed"] == len(TRIALS) and actual["cycle_checks"])
                    if task == "short"
                    else actual["metrics_pass"]
                )
            summary = report / "summary.json"
            write(
                summary,
                dict(
                    scenario=scenario,
                    evidence_sha256=file_hash(
                        report / ("vectors.npz" if task == "zero" else "cases.jsonl")
                    ),
                    run_id=job.folder.name,
                    parent=spec["parent"],
                    model=read(job.folder / "environment.json")["model"],
                    actual=actual,
                    status="PASS" if passed else "FAIL",
                    release_eligible=False,
                    policy=outcome["policy"],
                ),
            )
            check = acceptance.zero_speed if task == "zero" else acceptance.matrix
            review = check(summary, spec["physics"], [info])
            outcome.update(
                report="runs/training/" + name + "/" + report_name,
                review=review,
                actual=actual,
                assessment_passed=bool(passed) if task != "short" else None,
                procedure_complete=bool(passed),
            )
        job.check()
        outcome["artifacts"] = {p: file_hash(stage / p) for p in files(spec)}
        stage.rename(dest)
        return outcome
