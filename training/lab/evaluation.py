"""No exploration, no use of the training random streams, one pending actor at most."""

import time
from statistics import mean

from mb.console.files import local
from mb.policy import digest
from mb.sim import load_model
from training.task import Velocity

from . import checkpoints
from .physics import CONDITIONS, EVAL_SEEDS, rollout
from .storage import read, write, write_episode
from .vector import CONTEXT, close_process


def average(rows, key):
    data = [m[key] for m in rows if m.get(key) is not None]
    return mean(data) if data else None


def summarize(rows):
    metrics = [r["metrics"] for r in rows]
    return dict(
        count=len(rows),
        complete=sum(m["complete"] for m in metrics),
        falls=sum(bool(m["fall"]) for m in metrics),
        collisions=sum(bool(m["collision"]) for m in metrics),
        limits=sum(bool(m["limit"]) for m in metrics),
        mae_rad=average(metrics, "active_mae_rad"),
        drift_mm=average(metrics, "peak_drift_mm"),
        slip_mm=average(metrics, "slip_mm"),
        yaw_mae_rad_s=average(metrics, "yaw_mae_rad_s"),
        velocity_mae_m_s=average(metrics, "velocity_mae_m_s"),
        stable_last_25=average(metrics, "stable_last_25"),
        saturation_ratio=average(metrics, "saturation_ratio"),
    )


def compare(a, b, task):
    """Compare b against a. An early failure must never buy a better mean."""

    def index(rows):
        return {digest(r["conditions"]): r["metrics"] for r in rows}

    left, right = index(a), index(b)
    if not left or left.keys() != right.keys() or len(left) != len(a) or len(right) != len(b):
        raise ValueError("条件集不一致，不能自动比较")
    completed = [sum(m["complete"] for m in d.values()) for d in (left, right)]
    keys = [k for k in left if left[k]["complete"] and right[k]["complete"]]
    result = dict(
        common=len(keys),
        complete=completed,
        improvement=None,
        drift_change_mm=None,
        better=False,
        conclusion="尚未优于参考控制",
    )
    if completed[0] != completed[1]:
        if completed[1] > completed[0]:
            result.update(better=True, conclusion="完整执行例数增加")
        return result
    if not keys:
        result["conclusion"] = "尚未优于参考控制 · 没有共同完成例"
        return result
    one, two = ([d[k] for k in keys] for d in (left, right))
    drift = average(two, "peak_drift_mm") - average(one, "peak_drift_mm")
    result["drift_change_mm"] = drift
    if task == "track":
        mae = average(one, "active_mae_rad")
        gain = 1 - average(two, "active_mae_rad") / mae if mae else 0
        result["improvement"] = gain
        if gain >= 0.05 and drift <= 5:
            result.update(better=True, conclusion="跟踪更准")
    elif task == "stand" and drift < 0:
        result.update(better=True, conclusion="水平漂移减小")
    elif task == "velocity":

        def score(metrics):
            return (
                average(metrics, "velocity_mae_m_s") / 0.08
                + average(metrics, "yaw_mae_rad_s") / 0.35
            )

        if score(two) < score(one):
            result.update(better=True, conclusion="速度与转向综合误差减小")
    return result


class Evaluator:
    def __init__(self, folder, ref, keys, model=None):
        self.folder, self.ref, self.keys = folder, ref, keys
        self.spec = read(local(folder, "manifest.json"))
        self.expected = checkpoints.contract(self.spec)
        self.env = Velocity(model if model is not None else load_model(free=True))
        self.task = self.spec["recipe"]
        self.baselines = {}
        self.best = None

    def cases(self, source, iteration=0, samples=0, actor=None, check=None):
        rows = []
        for domain in CONDITIONS:
            for seed in EVAL_SEEDS:
                if check:
                    check()
                meta, frames = rollout(
                    self.folder.name,
                    self.task,
                    source,
                    domain,
                    seed,
                    ref=self.ref,
                    actor=actor,
                    iteration=iteration,
                    total_samples=samples,
                    env=self.env,
                    keys=self.keys,
                    clip_hash=(self.spec["clip"] or {}).get("sha256"),
                    stop=check,
                )
                rows.append(write_episode(self.folder, meta, frames))
        return rows

    def evaluate(self, iteration, samples, check=None):
        started = time.monotonic()
        if self.spec["task"] == "retest":
            actor = checkpoints.initial(self.folder, self.spec)
            checksum = self.spec["parent"]["sha256"]
        else:
            raw, meta = checkpoints.verified(self.folder, iteration, self.spec, self.expected)
            actor = checkpoints.load_actor(raw, self.expected)
            checksum = meta["actor_sha256"]
        new = []
        if not self.baselines:
            for source in ("neutral", "reference") if self.task == "track" else ("neutral",):
                self.baselines[source] = self.cases(source, check=check)
                new.extend(self.baselines[source])
        policy = self.cases("policy", iteration, samples, actor, check)
        new.extend(policy)
        ref = self.baselines["reference" if self.task == "track" else "neutral"]
        comparison = compare(ref, policy, self.task)
        if self.best is None or compare(self.best, policy, self.task)["better"]:
            self.best = policy
        all_rows = dict(self.baselines, policy=policy)
        fault = next((r for r in policy if not r["metrics"]["complete"]), None)
        score = dict(
            iteration=iteration,
            checkpoint_sha256=checksum,
            total_samples=samples,
            groups={name: summarize(rows) for name, rows in all_rows.items()},
            best=self.best[0]["iteration"],
            duration_s=time.monotonic() - started,
            distinct_domains=len(CONDITIONS),
            first_fault=dict(eval_id=fault["eval_id"], **fault["metrics"]["first_fault"])
            if fault
            else None,
            episodes={name: [r["eval_id"] for r in rows] for name, rows in all_rows.items()},
            **comparison,
        )
        write(local(self.folder, "scores", f"{iteration:06d}.json"), score)
        return score, [r["eval_id"] for r in new]


def run_evaluator(pipe, folder, ref, keys):
    try:
        worker = Evaluator(folder, ref, keys)
        while True:
            args = pipe.recv()
            if args is None:
                return
            pipe.send(worker.evaluate(*args))
    except (BrokenPipeError, EOFError):
        return
    except Exception as exc:
        pipe.send(str(exc)[:400])
        raise
    finally:
        pipe.close()


class Queue:
    def __init__(self, job):
        self.job = job
        self.pipe, remote = CONTEXT.Pipe()
        self.process = CONTEXT.Process(
            target=run_evaluator, args=(remote, job.folder, job.ref, job.keys), daemon=True
        )
        self.process.start()
        remote.close()
        self.current = self.pending = None
        self.scores = []
        self.ids = []
        self.started = 0

    def dispatch(self, iteration, samples):
        if self.current:
            self.pending = (iteration, samples)
            self.job.update(pending=iteration)
            return
        self.pipe.send((iteration, samples))
        self.current = iteration
        self.started = time.monotonic()
        self.job.update(evaluating=iteration, pending=None)

    def poll(self):
        if not self.current:
            return
        if not self.pipe.poll(0):
            if time.monotonic() - self.started > 120 or not self.process.is_alive():
                raise RuntimeError("独立评估进程已退出或超时")
            return
        item = self.pipe.recv()
        if isinstance(item, str):
            raise RuntimeError("评估失败 · " + item)
        score, ids = item
        if score["iteration"] != self.current:
            raise ValueError("评估检查点乱序")
        self.scores.append(score)
        self.ids.extend(ids)
        self.current = None
        self.job.update(
            evaluations=self.ids,
            evaluated=[s["iteration"] for s in self.scores],
            evaluation=score,
            best=score["best"],
            evaluating=None,
        )
        if self.pending:
            args, self.pending = self.pending, None
            self.dispatch(*args)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        try:
            self.pipe.send(None)
        except OSError:
            pass
        self.pipe.close()
        close_process(self.process)


def retest(job):
    parent = job.spec["parent"]
    job.update(phase="按冻结条件独立复测")
    evaluator = Evaluator(job.folder, job.ref, job.keys, job.model)
    score, ids = evaluator.evaluate(parent["checkpoint"], parent.get("total_samples", 0), job.check)
    job.update(evaluations=ids, evaluation=score)
    return dict(scores=[score], parent=parent)
