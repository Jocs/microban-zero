"""Local paths, strict JSON and atomic replacement shared by training and the console."""

import json
import math
import os
import tempfile
from pathlib import Path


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


def strict_json(data):
    """Preserve JSONDecodeError locations for line-oriented readers."""
    return json.loads(data, parse_constant=finite, parse_float=finite, object_pairs_hook=unique)


def encode(value):
    return json.dumps(value, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode()


def decode(data):
    try:
        return strict_json(data)
    except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
        raise ValueError("JSON 格式错误，请检查编码、字段和括号") from exc


def replace_bytes(path, data, *, sync=True):
    """Publish a complete file at a caller-validated path on the same filesystem."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        try:
            stream.write(data)
            if sync:
                stream.flush()
                os.fsync(stream.fileno())
            stream.close()
            os.replace(stream.name, path)
        finally:
            Path(stream.name).unlink(missing_ok=True)
