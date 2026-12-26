"""Path and JSON boundaries shared by console operations."""

import json
import math
from pathlib import Path

from mb.diagnostics.files import load


def local(root, *names):
    """Reject absolute paths, parent traversal and symlinked files or directories."""
    path = Path(root).absolute()
    if path.is_symlink():
        raise ValueError("存储根目录不能是符号链接")
    for name in names:
        part = Path(name)
        if part.is_absolute() or ".." in part.parts:
            raise ValueError("路径越界")
        for node in part.parts:
            path /= node
            if path.is_symlink():
                raise ValueError("禁止访问符号链接")
    return path


def listed(root, pattern):
    if not root.is_dir() or root.is_symlink():
        return
    for path in root.glob(pattern):
        try:
            if local(root, path.relative_to(root)).is_file():
                yield path
        except (ValueError, OSError):
            continue


def document(path):
    if path.stat().st_size > 2_000_000:
        raise ValueError("JSON 摘要过大")
    result = load(path)
    if not isinstance(result, dict):
        raise ValueError("需要 JSON 对象")
    json.dumps(result, allow_nan=False)
    return result


def finite(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("日志含非有限数值")
    return value


def unique(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("日志字段重复")
    return record


def lines(path):
    with path.open("rb") as stream:
        while data := stream.readline(1_000_001):
            if len(data) > 1_000_000:
                raise ValueError("单帧记录过大")
            value = json.loads(
                data, parse_constant=finite, parse_float=finite, object_pairs_hook=unique
            )
            if not isinstance(value, dict):
                raise ValueError("无效的日志行")
            yield value
