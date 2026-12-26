"""Read regular local JSON files and reject ambiguous duplicate fields."""

import hashlib
import json
from pathlib import Path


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
