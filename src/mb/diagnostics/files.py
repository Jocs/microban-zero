"""Read regular local JSON files and reject ambiguous duplicate fields."""

import hashlib
import json
import math
from pathlib import Path

from mb.files import strict_json


def load(path, *, sha256=None):
    def unique(items):
        if len(dict(items)) != len(items):
            raise ValueError("配置出现重复字段")
        return dict(items)

    path = Path(path)
    if not path.is_file():
        raise ValueError(f"需要普通 JSON 文件 {path}")
    raw = path.read_bytes()
    if sha256 is not None and hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError("实测凭据 SHA-256 已变化，请重新核对板卡与标定")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def number(x):
    if type(x) is int and x.bit_length() > 64:
        return None
    return x if type(x) in (int, float) and math.isfinite(x) else None


def document(path):
    if path.stat().st_size > 2_000_000:
        raise ValueError("JSON 摘要过大")
    result = load(path)
    if not isinstance(result, dict):
        raise ValueError("需要 JSON 对象")
    json.dumps(result, allow_nan=False)
    return result


def lines(path):
    with path.open("rb") as stream:
        while data := stream.readline(1_000_001):
            if len(data) > 1_000_000:
                raise ValueError("单帧记录过大")
            value = strict_json(data)
            if not isinstance(value, dict):
                raise ValueError("无效的日志行")
            yield value
