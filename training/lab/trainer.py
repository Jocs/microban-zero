"""The same PPO update for the native CLI, lab benchmarks and experiments."""

import shutil
import time
from collections import Counter, deque

from mb.console.files import local
from training.ppo import PPO

from . import checkpoints, state
from .evaluation import Queue
from .spec import SAMPLES
from .storage import encode, write
from .vector import Vector, peak_bytes


class Sampler:
    def __init__(self, folder, vector, monitor=True):
        self.folder = folder
        self.vector = vector
        self.monitor = monitor
        self.seq = self.total = self.longest = 0
        self.next_sample = 0
        self.coverage = Counter(dict.fromkeys(("stand", "forward", "left", "right"), 0))
        self.counts = Counter()
        self.events = deque(maxlen=20)
        self.first_fault = None
        self.durations = deque(maxlen=30)
        self.iteration = 0

    def step(self, actions):
        self.total += self.vector.envs
        message = None
        now = time.monotonic()
        if self.monitor and now >= self.next_sample:
            self.next_sample = now + 1 / 14
            self.seq += 1
            message = dict(
                seq=self.seq,
                run_id=self.folder.name,
                iteration=self.iteration,
                total_samples=self.total,
            )
        obs, rewards, alive, rows = self.vector.step(actions, self.progress, message)
        if message:
            write(
                local(self.folder, "live.json"),
                dict(frames=[r.pop("snapshot") for r in rows]),
                sync=False,
            )
        for r in rows:
            self.coverage[r["command"]] += 1
            self.longest = max(self.longest, r["age"])
            self.terms.update(r["terms"])
            if r["touchdown_n"] is not None:
                self.touchdowns.append(r["touchdown_n"])
            self.counts.update(
                episodes=int(r["done"]),
                completed=int(r["complete"]),
                falls=int(r["fall"]),
                collisions=int(r["collision"]),
                limits=int(r["limit"]),
                saturation=int(r["saturation"] > 0),
            )
            self.values.update(
                slip_mm=r["slip_m"] * 1000,
                drift_mm=r["drift_mm"],
                mae_rad=r.get("mae", 0),
                velocity_mae_m_s=r["velocity_error"],
                yaw_mae_rad_s=r["yaw_error"],
            )
            if "events" in r:
                event = dict(
                    env_id=r["env_id"],
                    episode_id=r["episode"],
                    frame=r["age"],
                    total_samples=self.total,
                    iteration=self.iteration,
                    events=r["events"],
                )
                if not self.first_fault:
                    self.first_fault = event
                self.events.append(event)
        return obs, rewards, alive

    def update(self, learner, iteration, iterations):
        self.iteration = iteration
        self.progress = (iteration - 1) / iterations
        self.terms = Counter()
        self.touchdowns = []
        self.values = Counter()
        coverage = self.coverage.copy()
        started = time.monotonic()
        update = learner.update(self.vector.obs, self.step, SAMPLES)
        duration = time.monotonic() - started
        self.durations.append(duration)
        n = SAMPLES * self.vector.envs
        means = {k: v / n for k, v in self.values.items()}
        if self.vector.obs.shape[1] != 100:
            means["mae_rad"] = None
        return dict(
            iteration=iteration,
            total_samples=self.total,
            reward=update.pop("reward_mean"),
            **update,
            duration_s=duration,
            throughput=n * len(self.durations) / sum(self.durations),
            terms={k: v / n for k, v in self.terms.items()},
            **means,
            **self.counts,
            coverage=dict(self.coverage),
            round_coverage={k: v - coverage[k] for k, v in self.coverage.items()},
            longest=self.longest,
            max_touchdown_n=max(self.touchdowns, default=None),
            touchdowns=len(self.touchdowns),
            peak_rss_bytes=peak_bytes() + sum(self.vector.peak),
        )


def wait(job, queue, phase):
    row = state.current(job.folder)
    if row["state"] == "pausing":
        row = job.update("paused", phase="训练已暂停，保留环境与优化器")
    if row["state"] == "paused":
        while state.current(job.folder)["state"] == "paused":
            job.check()
            queue.poll()
            time.sleep(0.08)
        job.update(phase=phase)
    job.check()


def train(job):
    spec = job.spec
    opt = spec["options"]
    total = opt["iterations"]
    expected = checkpoints.contract(spec)
    job.update(phase="初始化 PPO 参数与优化器")
    learner = PPO(opt["seed"], width=100 if job.ref is not None else 63, lr=opt["lr"])
    if spec["parent"]:
        checkpoints.initial(job.folder, spec).initialize(learner)
    saved = []
    hashes = {}
    task = spec["task"]
    job.check()
    job.update(phase="准备独立采样环境与评估进程")
    phase = "采样与 PPO 更新"
    with (
        Vector(opt["envs"], opt["workers"], opt["seed"], task, opt["domain"], job.ref) as vector,
        Queue(job) as queue,
        local(job.folder, "metrics.jsonl").open("xb", buffering=0) as log,
    ):
        sampler = Sampler(job.folder, vector)

        def save(it, evaluate=True):
            if it in saved or not it:
                return
            meta = checkpoints.save(job.folder, spec, learner, it, expected)
            saved.append(it)
            hashes[str(it)] = meta["actor_sha256"]
            job.update(checkpoint=it, checkpoints=saved, checkpoint_sha256=meta["actor_sha256"])
            if evaluate:
                queue.dispatch(it, sampler.total)

        job.update(
            phase=phase,
            worker_pids=[p.pid for p, _, _ in vector.groups],
            evaluator_pid=queue.process.pid,
        )
        completed = 0
        changed = False
        try:
            for it in range(1, total + 1):
                wait(job, queue, phase)
                row = sampler.update(learner, it, total)
                completed = it
                changed |= row["weight_delta"] > 0
                queue.poll()
                row["checkpoint"] = it in (1, total) or it % opt["save_every"] == 0
                if row["checkpoint"]:
                    save(it)
                row["evaluated"] = queue.scores[-1]["iteration"] if queue.scores else None
                row["free_bytes"] = shutil.disk_usage(job.folder).free
                log.write(encode(row) + b"\n")
                if row["free_bytes"] < 64_000_000:
                    raise OSError("磁盘可用空间不足")
                elapsed = max(0, time.monotonic() - queue.started) if queue.current else 0
                eval_time = queue.scores[-1]["duration_s"] if queue.scores else None
                eta = (total - it) * opt["envs"] * SAMPLES / row["throughput"]
                if eval_time is not None:
                    eta += (
                        max(0, eval_time - elapsed)
                        if queue.current == total
                        else eval_time
                        if it < total or queue.pending
                        else 0
                    )
                job.update(
                    iteration=it,
                    total_samples=sampler.total,
                    latest=row,
                    first_fault=sampler.first_fault,
                    recent=list(sampler.events),
                    eta_s=eta,
                    weight_delta=row["weight_delta"],
                    weights_updated=changed,
                )
            if not changed:
                raise ValueError("未发生有效策略参数更新")
            phase = "正在完成独立评估"
            job.update(phase=phase)
            while queue.current:
                wait(job, queue, phase)
                queue.poll()
                if queue.current:
                    time.sleep(0.035)
            if queue.scores[-1]["iteration"] != total:
                raise ValueError("缺少最终检查点评估")
            wait(job, queue, phase)
        except state.Stopped:
            if completed and not job.abandoned.is_set():
                save(completed, evaluate=False)
            job.update(evaluating=None, pending=None)
            raise
        return dict(
            scores=queue.scores,
            checkpoints=hashes,
            coverage=sampler.coverage,
            total_samples=sampler.total,
            weights_updated=changed,
            best=queue.scores[-1]["best"],
            release_eligible=False,
        )
