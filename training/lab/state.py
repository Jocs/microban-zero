"""Compact job state, serialized across the console and its child at transition boundaries."""

import time

from mb.console.files import local

from .spec import TRAIN
from .storage import TERMINAL, identifier, integer, locked, read, write

LEGAL = {
    "queued": {"starting", "stopping"},
    "starting": {"running", "stopping"},
    "running": {"pausing", "stopping", "completed"},
    "pausing": {"paused", "stopping"},
    "paused": {"running", "stopping"},
    "stopping": {"stopped"},
}
COMMAND = {"labpause": "pausing", "labresume": "running", "labstop": "stopping"}


class Stopped(Exception):
    """Shared cancellation type, including when runtime is executed as __main__."""


def initial(run_id):
    return dict(
        run_id=run_id,
        state="queued",
        revision=0,
        updated=time.time(),
        iteration=0,
        total_samples=0,
        checkpoint=None,
        evaluations=[],
        checkpoints=[],
        phase="等待启动",
        requests={},
        complete_evidence=False,
        release_eligible=False,
        reason=None,
    )


def current(folder):
    data = read(local(folder, "status.json"))
    if data["run_id"] != folder.name or data["state"] not in LEGAL.keys() | TERMINAL:
        raise ValueError("运行状态文件不匹配")
    return data


def store(folder, row, transition=None, **fields):
    if transition:
        before = row["state"]
        if before in TERMINAL or transition not in LEGAL[before] | {"failed", "interrupted"}:
            raise ValueError("任务状态已变更，请刷新")
        row.update(state=transition, revision=row["revision"] + 1)
        if transition in TERMINAL:
            row["ended"] = time.time()
    row.update(fields, updated=time.time())
    write(local(folder, "status.json"), row, sync=bool(transition))
    return row


def update(folder, transition=None, **fields):
    with locked(local(folder, ".state.lock"), blocking=True):
        row = current(folder)
        if row["state"] in TERMINAL:
            return row
        if row["state"] == "stopping" and transition in (
            "running",
            "starting",
            "paused",
            "completed",
        ):
            return row
        if row["state"] == "pausing" and transition == "completed":
            return row
        return store(folder, row, transition, **fields)


def command(folder, op, request_id, revision):
    identifier(request_id)
    integer(revision, 0, 10**9, "状态版本")
    manifest = read(local(folder, "manifest.json"))
    if manifest["task"] not in TRAIN and op != "labstop":
        raise ValueError("此任务不能暂停")
    with locked(local(folder, ".state.lock"), blocking=True):
        row = current(folder)
        remembered = row["requests"].get(request_id)
        if remembered is not None:
            if remembered != op:
                raise ValueError("重复请求编号与操作不符")
            return row
        if row["revision"] != revision:
            raise ValueError("任务状态已变更，请刷新")
        target = COMMAND[op]
        if op == "labresume" and row["state"] != "paused":
            raise ValueError("只能继续已暂停的训练")
        row["requests"] = dict(list(row["requests"].items())[-31:])
        row["requests"][request_id] = op
        if row["state"] not in ("running", "paused") and op in ("labpause", "labresume"):
            raise ValueError("仅在采样或暂停期间可以操作训练")
        return store(
            folder,
            row,
            target,
            phase={
                "pausing": "等待本轮更新结束",
                "running": "恢复训练",
                "stopping": "等待安全停止",
            }[target],
        )
