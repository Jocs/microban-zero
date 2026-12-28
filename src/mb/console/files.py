"""Path and JSON boundaries shared by console operations."""

import json

from mb.diagnostics.files import load
from mb.files import finite as finite
from mb.files import local as local
from mb.files import strict_json
from mb.files import unique as unique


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


def lines(path):
    with path.open("rb") as stream:
        while data := stream.readline(1_000_001):
            if len(data) > 1_000_000:
                raise ValueError("单帧记录过大")
            value = strict_json(data)
            if not isinstance(value, dict):
                raise ValueError("无效的日志行")
            yield value
