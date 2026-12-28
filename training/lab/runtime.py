"""Entry point for one console-owned, headless experiment process."""

import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import mujoco
import numpy as np

from mb.console.files import local
from mb.joints import ROOT
from mb.policy import digest
from mb.sim import load_model
from training.task import Velocity, describe

from . import state
from .clips import checked
from .environment import platform_info
from .physics import CONDITIONS, rollout
from .spec import ACTUATOR, ORIGINAL, STANDARD, TRAIN, physical_id
from .storage import evidence_index, read, write, write_episode


def failure(exc):
    if isinstance(exc, (BrokenPipeError, EOFError, TimeoutError)):
        return "工作进程退出或超时，请减少进程数后重新开始"
    if isinstance(exc, OSError):
        return "本地读写失败，请检查剩余空间、文件与权限后重试"
    if isinstance(exc, ImportError):
        return "训练依赖不完整，请执行 make lab-setup 后重试"
    detail = str(exc).replace(str(ROOT), "<项目>")[:300]
    return f"运行失败 · {detail}。请检查运行日志和模型版本后重试"


class Job:
    def __init__(self, folder):
        self.folder = folder
        self.spec = read(local(folder, "manifest.json"))
        if self.spec["run_id"] != folder.name:
            raise ValueError("运行编号不符")
        self.abandoned = threading.Event()
        self.started = time.monotonic()
        self.model = None
        self.ref = None
        self.keys = []

    def update(self, transition=None, **fields):
        return state.update(
            self.folder, transition, elapsed_s=time.monotonic() - self.started, **fields
        )

    def check(self):
        if self.abandoned.is_set() or state.current(self.folder)["state"] == "stopping":
            raise state.Stopped

    def setup(self):
        self.update(
            "starting", phase="校验资产与物理场景", pid=os.getpid(), config_sha256=digest(self.spec)
        )
        self.check()
        spec = self.spec
        original = spec["task"] in ORIGINAL
        if spec["physics"] != physical_id(spec["task"]) or (
            not original
            and (spec["actuator"] != ACTUATOR or spec["actuator_sha256"] != digest(ACTUATOR))
        ):
            raise ValueError("模型或执行器摘要不符")
        if spec["clip"]:
            clip = read(local(self.folder, "clip.json"))
            if digest(clip) != spec["clip"]["sha256"]:
                raise ValueError("动作摘要不匹配")
            self.ref = checked(clip, spec["physics"], tracking=spec["recipe"] == "track")
            self.keys = [k["frame"] for k in clip["keys"]]
        if original:
            info = spec["physics"]
        else:
            self.model = load_model(free=True)
            info = describe(self.model)
            for k in ("path", "cad_path"):
                del info[k]

        def git(*args):
            result = subprocess.run(
                ["git", *args], cwd=ROOT, timeout=5, capture_output=True, text=True
            )
            return result.stdout.strip() if result.returncode == 0 else None

        env = dict(
            **platform_info(),
            mujoco=mujoco.__version__,
            numpy=np.__version__,
            commit=git("rev-parse", "HEAD"),
            dirty=bool(git("status", "--porcelain")),
            model=info,
            threads=1,
        )
        if spec["task"] in TRAIN | {"bench"}:
            self.update(phase="加载 PyTorch CPU")
            import torch

            env["torch"] = str(torch.__version__)
        write(local(self.folder, "environment.json"), env)
        self.check()
        self.update("running", phase="开始计算")
        self.check()

    def trial(self):
        env = Velocity(self.model)
        episodes = []
        for domain in CONDITIONS:
            self.update(phase=f"物理试跑 · 延迟 {domain.delay * 20} ms")
            result, frames = rollout(
                self.folder.name,
                "trial",
                "reference",
                domain,
                self.spec["options"]["seed"],
                ref=self.ref,
                env=env,
                keys=self.keys,
                clip_hash=self.spec["clip"]["sha256"],
                stop=self.check,
            )
            episodes.append(write_episode(self.folder, result, frames)["eval_id"])
            self.update(evaluations=list(episodes))
        return dict(episodes=episodes)

    def run(self):
        task = self.spec["task"]
        self.setup()
        if task == "trial":
            return self.trial()
        if task in TRAIN:
            from .trainer import train

            return train(self)
        if task == "retest":
            from .evaluation import retest

            return retest(self)
        if task in STANDARD:
            from .standard import verify

            return verify(self)
        if task == "bench":
            from .benchmark import benchmark

            return benchmark(self)
        if task in ORIGINAL:
            from .original import compare

            return compare(self)
        raise ValueError("未知任务")

    def finish(self, result):
        self.check()
        index = evidence_index(self.folder, state.current(self.folder))
        write(local(self.folder, "evidence.json"), index)
        write(local(self.folder, "result.json"), result)
        while True:
            self.check()
            row = state.current(self.folder)
            if row["state"] == "pausing":
                self.update("paused", phase="已暂停，等待结束确认")
            elif row["state"] == "paused":
                time.sleep(0.08)
            elif (
                self.update(
                    "completed",
                    phase="计算完成",
                    complete_evidence=True,
                    result_sha256=digest(result),
                    evidence_sha256=digest(index),
                    reason="已完成计划计算",
                )["state"]
                == "completed"
            ):
                return


def main(folder):
    job = Job(folder)

    # This pipe is owned only by the console. EOF is also delivered on SIGKILL of the parent.
    def lifeline():
        try:
            os.read(0, 1)
        finally:
            job.abandoned.set()

    threading.Thread(target=lifeline, daemon=True).start()
    try:
        job.finish(job.run())
    except state.Stopped:
        if job.abandoned.is_set():
            job.update(
                "interrupted",
                reason="中控进程意外退出，已保留完整文件，请从有效检查点新建",
                complete_evidence=False,
            )
        else:
            job.update(
                "stopped",
                phase="已停止",
                reason="用户停止，保留已完成的结果",
                complete_evidence=False,
            )
    except Exception as exc:
        traceback.print_exc()
        job.update("failed", reason=failure(exc), complete_evidence=False)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
