"""Ordered batched IPC. One outstanding batch per persistent spawn worker."""

import copy
import multiprocessing as mp
import sys
import time
from resource import RUSAGE_SELF, getrusage

import numpy as np

from mb.sim import load_model
from training.ppo import curriculum
from training.task import Domain, Velocity

from .clips import active_mask
from .physics import CONDITIONS, HOLD, ZERO, advance, events_for, record, track_observation

CONTEXT = mp.get_context("spawn")


def peak_bytes():
    return getrusage(RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)


def close_process(process, grace=2):
    process.join(grace)
    if process.is_alive():
        process.terminate()
        process.join(2)
    if process.is_alive():
        process.kill()
        process.join(2)
    process.close()


def category(cmd):
    if cmd[0] > 0:
        return "forward"
    if cmd[2]:
        return "left" if cmd[2] > 0 else "right"
    return "stand"


class Lane:
    def __init__(self, model, i, seed, task, domain, ref):
        self.env = Velocity(model)
        self.index = i
        self.rng = np.random.default_rng(np.random.SeedSequence([seed, i]))
        self.task, self.domain, self.ref = task, domain, ref
        if task == "track" and ref is None:
            raise ValueError("跟踪训练缺少参考动作")
        self.active = active_mask(ref) if ref is not None else None
        self.episode = -1
        self.reset()

    def reset(self):
        self.age = 0
        self.episode += 1
        self.command = ZERO
        self.previous = {}
        self.origin = None
        domain = (
            Domain.sample(self.rng)
            if self.domain == "random"
            else CONDITIONS[int(self.domain == "delay")]
        )
        self.env.reset(int(self.rng.integers(2**31)), domain)
        self.origin = self.env.data.qpos[:2].copy()

    def observe(self):
        if self.ref is None:
            return self.env.observe(self.command)
        return track_observation(self.env, self.ref, self.age + 1)

    def step(self, action, progress, message, fixed):
        env = self.env
        self.age += 1
        cmd = self.command if fixed is None else fixed
        goal = None if self.ref is None else self.ref[min(len(self.ref) - 1, self.age)]
        final = self.age >= (600 if self.ref is None else len(self.ref) - 1 + HOLD)
        stats, terms, desired, last = advance(
            env, action, cmd, ref=goal, active=self.active, final=final
        )
        fault = stats["fall"] or stats["collision"] or stats["limit"]
        done = final or stats["fall"] or (fault and self.ref is not None)
        reward = sum(terms.values())
        step = dict(
            **stats,
            age=self.age,
            episode=self.episode,
            env_id=self.index,
            command=category(cmd),
            terms=terms,
            done=done,
            complete=bool(done and not fault),
            touchdown_n=env.touchdown_n,
            drift_mm=float(np.linalg.norm(env.data.qpos[:2] - self.origin) * 1000),
            velocity_error=float(abs((env.rotation.T @ env.data.qvel[:3])[0] - cmd[0])),
            yaw_error=float(abs(env.data.qvel[5] - cmd[2])),
        )
        if goal is not None:
            step["mae"] = float(
                np.abs(env.data.qpos[env.plant.q][:-1] - goal[:-1])[self.active].mean()
            )
        if message is not None:
            row = record(
                env,
                dict(
                    source="sample",
                    run_id=message["run_id"],
                    iteration=message["iteration"],
                    total_samples=message["total_samples"],
                    episode_id=self.episode,
                    env_id=self.index,
                ),
                self.age,
                ref=goal,
                action=action,
                desired=desired,
                last=last,
                command=cmd,
                stats=stats,
                terms=terms,
                prev=self.previous,
                end=done,
            )
            row.update(seq=message["seq"], stamp=time.monotonic())
            step["snapshot"] = row
        if fault:
            step["events"] = events_for(env, stats, desired, last, cmd, self.previous, end=done)
        self.previous = {"feet": env.ground.tolist(), "command": cmd.tolist()}
        if done:
            self.reset()
        elif self.task == "velocity" and self.age % 75 == 0:
            self.command = curriculum(self.rng, progress)
        return self.observe(), reward, float(not done), step


def make_group(indices, settings):
    model = load_model(free=True)
    # mj_copyModel via copy.copy: mass, friction and gains must never be shared.
    models = [model] + [copy.copy(model) for _ in indices[1:]]
    return [Lane(m, i, **settings) for m, i in zip(models, indices, strict=True)]


def batch(lanes, actions, progress, message, commands):
    return [
        lane.step(actions[i], progress, message, None if commands is None else commands[i])
        for i, lane in enumerate(lanes)
    ]


def worker(pipe, indices, settings):
    try:
        lanes = make_group(indices, settings)
        pipe.send(([lane.observe() for lane in lanes], peak_bytes()))
        while True:
            args = pipe.recv()
            if args is None:
                return
            pipe.send((batch(lanes, *args), peak_bytes()))
    except (EOFError, BrokenPipeError):
        return
    except Exception as exc:
        pipe.send(str(exc)[:300])
        raise
    finally:
        pipe.close()


class Vector:
    def __init__(self, envs, workers, seed, task, domain="random", ref=None):
        if not 0 <= workers <= min(envs, 8) or not 1 <= envs <= 16:
            raise ValueError("环境与工作进程数不符")
        self.envs = envs
        self.groups = []
        self.peak = [0] * workers
        self.lanes = []
        settings = dict(seed=seed, task=task, domain=domain, ref=ref)
        if not workers:
            self.lanes = make_group(list(range(envs)), settings)
            self.obs = np.stack([lane.observe() for lane in self.lanes])
            return
        try:
            for group in np.array_split(np.arange(envs), workers):
                ids = group.tolist()
                local, remote = CONTEXT.Pipe()
                process = CONTEXT.Process(target=worker, args=(remote, ids, settings), daemon=True)
                process.start()
                remote.close()
                self.groups.append((process, local, slice(ids[0], ids[-1] + 1)))
            self.obs = np.stack(self.receive(60))
        except BaseException:
            self.close()
            raise

    def receive(self, timeout):
        end = time.monotonic() + timeout
        rows = []
        for i, (process, pipe, _) in enumerate(self.groups):
            if not pipe.poll(max(0, end - time.monotonic())):
                raise TimeoutError("等待环境进程超时")
            try:
                item = pipe.recv()
            except (EOFError, ConnectionError) as exc:
                raise RuntimeError(f"采样进程 {i} 意外退出，退出码 {process.exitcode}") from exc
            if isinstance(item, str):
                raise RuntimeError(f"采样进程 {i} 报错 · {item}")
            part, self.peak[i] = item
            rows.extend(part)
        return rows

    def step(self, actions, progress, message=None, commands=None):
        if actions.shape != (self.envs, 18) or not np.isfinite(actions).all():
            raise ValueError("采样动作必须为每环境 18 个有限数")
        if self.groups:
            for _, pipe, ids in self.groups:
                pipe.send(
                    (actions[ids], progress, message, None if commands is None else commands[ids])
                )
            rows = self.receive(15)
        else:
            rows = batch(self.lanes, actions, progress, message, commands)
        obs, reward, alive, info = zip(*rows, strict=True)
        self.obs = np.stack(obs)
        return (
            self.obs,
            np.asarray(reward, dtype=np.float32),
            np.asarray(alive, dtype=np.float32),
            info,
        )

    def close(self):
        for _, pipe, _ in self.groups:
            try:
                pipe.send(None)
            except (BrokenPipeError, OSError):
                pass
            pipe.close()
        for process, _, _ in self.groups:
            close_process(process)
        self.groups.clear()
        self.lanes.clear()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
