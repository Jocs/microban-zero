"""Advisory file locks shared by the console and offline jobs."""

import fcntl
import os
from contextlib import contextmanager

from .files import local


def acquire(path, blocking=False):
    """Hold the descriptor for the lifetime of the operation, including live control."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        return fd
    except BaseException:
        os.close(fd)
        raise


@contextmanager
def locked(path, blocking=False):
    fd = acquire(path, blocking)
    try:
        yield
    finally:
        os.close(fd)


def workspace_lock(root):
    return local(root, "runs", ".mb-work.lock")


def exclusive(root):
    try:
        return acquire(workspace_lock(root))
    except BlockingIOError as exc:
        raise ValueError("已有任务执行中，请先结束训练、实时仿真或台架操作") from exc
