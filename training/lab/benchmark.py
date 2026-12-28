"""Fixed-work Mac benchmark. Timing includes inference, MuJoCo, IPC and PPO."""

import threading
import time
from contextlib import nullcontext
from hashlib import sha256
from statistics import median

import numpy as np

from mb.console.files import local
from training.ppo import PPO

from .environment import platform_info
from .spec import SAMPLES
from .storage import encode, read
from .trainer import Sampler
from .vector import Vector

WARMUP = 2
REPEATS = 3
UPDATES = 16
LANES = 8


class Reader:
    """Emulate one active, local viewer. Measure snapshot reads separately from browser paints."""

    def __init__(self, folder):
        self.path = local(folder, "live.json")
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.read_ms = []
        self.age_ms = []

    def run(self):
        seq = 0
        while not self.done.wait(0.08):
            start = time.monotonic()
            row = read(self.path, 512_000)["frames"][0]
            encode(row)
            self.read_ms.append((time.monotonic() - start) * 1000)
            if row["seq"] != seq:
                self.age_ms.append((time.monotonic() - row["stamp"]) * 1000)
                seq = row["seq"]

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.done.set()
        self.thread.join()


def profile(job, workers, monitor):
    seed = job.spec["options"]["seed"]
    learner = PPO(seed)
    values = []
    reader = Reader(job.folder)
    it = 0
    with Vector(LANES, workers, seed, "velocity") as vector:
        sampler = Sampler(job.folder, vector, monitor)
        count = UPDATES * REPEATS + WARMUP

        def update():
            nonlocal it
            job.check()
            it += 1
            return sampler.update(learner, it, count)

        for _ in range(WARMUP):
            update()
        with reader if monitor else nullcontext():
            for k in range(REPEATS):
                job.update(
                    phase=f"8 环境 · {str(workers) + ' 进程' if workers else '串行'} · 监看{'开' if monitor else '关'} · 第 {k + 1}/{REPEATS} 次"
                )
                started = time.monotonic()
                for _ in range(UPDATES):
                    last = update()
                values.append(UPDATES * SAMPLES * LANES / (time.monotonic() - started))

        if monitor and not reader.age_ms:
            raise RuntimeError("测速期间没有收到实时快照")
        weights = sha256()
        for tensor in learner.actor.parameters():
            weights.update(tensor.detach().cpu().numpy().tobytes())
        return dict(
            workers=workers,
            monitor=monitor,
            samples_per_s=values,
            median=median(values),
            minimum=min(values),
            maximum=max(values),
            peak_rss_bytes=last["peak_rss_bytes"],
            snapshots=len(reader.age_ms),
            age_ms_p95=float(np.percentile(reader.age_ms, 95)) if monitor else None,
            read_ms_p95=float(np.percentile(reader.read_ms, 95)) if monitor else None,
            weight_sha256=weights.hexdigest(),
        )


def benchmark(job):
    table = []
    for workers in (0, 2, 4, 8):
        off = profile(job, workers, False)
        on = profile(job, workers, True)
        if off["weight_sha256"] != on["weight_sha256"] or (
            table and off["weight_sha256"] != table[0]["off"]["weight_sha256"]
        ):
            raise ValueError("相同种子的策略参数不一致，请先核对并行采样")
        table.append(dict(workers=workers, off=off, on=on, loss=1 - on["median"] / off["median"]))
        job.update(bench=table)
    best = max(r["on"]["median"] for r in table)
    return dict(
        rows=table,
        envs=LANES,
        warmup=WARMUP,
        repeats=REPEATS,
        updates=UPDATES,
        samples_per_repeat=UPDATES * LANES * SAMPLES,
        platform=platform_info(),
        threads=1,
        recommendation=min(r["workers"] for r in table if r["on"]["median"] >= best * 0.95),
        rss_method="训练器与工作进程各自峰值 RSS 之和，包含共享页，非同时峰值",
        monitoring="14 Hz 最新采样快照，80 ms 本地读取与序列化；浏览器另测",
        release_eligible=False,
    )
