"""Bind two read-only chip IDs to the operator's evidence for one specific HAT."""

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image

from . import imu

C1 = "Pollen RPI_Robot_HAT C1"
JOY = "JoyandAI Zero_Robot_HAT v1.6"
C1_BOM = "329f78533e4d0cc7a066cc430cdc8605aa0ab78a279db33baf716f31bc38bbd9"
TEMPLATE = {
    "unit": "",
    "operator": "",
    "board": "",
    "board_photo": "",
    "u11_photo": "",
    "u11_first_line": "",
    "bom_file": "",
    "bom_u11": "",
    "route": "",
    "bus": "",
    "routing_verified": False,
    "logic_only": False,
    "external_imus_disconnected": False,
}


def save_new(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2, allow_nan=False)
        out.write("\n")


def bind(path, board, bus=None):
    """Validate the declared observations and fingerprint their local sources."""
    if not isinstance(board, dict) or board.keys() != TEMPLATE.keys():
        raise ValueError("请按 imu identify --template 生成并填写完整板卡记录")
    for key, blank in TEMPLATE.items():
        value = board[key]
        if blank is False:
            if value is not True:
                raise ValueError(f"未确认 {key}")
        elif not isinstance(value, str) or not value.strip():
            raise ValueError(f"缺少 {key}")
    if board["board"] not in (JOY, C1):
        raise ValueError(f"未支持的板号，仅核对 {JOY} 或 {C1}")
    if board["u11_first_line"] != "365" or board["bom_u11"] != "BMI088":
        raise ValueError("U11 顶标或物料清单与量产 BMI088 不符")
    if not re.fullmatch(r"/dev/i2c-[0-9]+", board["bus"]) or (
        bus is not None and bus != board["bus"]
    ):
        raise ValueError("I²C 节点与板卡记录不匹配")
    hashes = {}
    base = Path(path).resolve().parent
    for key in ("bom_file", "board_photo", "u11_photo"):
        file = (base / board[key]).resolve()
        if not file.is_relative_to(base) or not file.is_file() or not file.stat().st_size:
            raise ValueError(f"{key} 应为记录目录下的非空文件")
        if key.endswith("_photo"):
            with Image.open(file, formats=["JPEG", "PNG", "WEBP"]) as image:
                image.verify()
        with file.open("rb") as source:
            hashes[key] = hashlib.file_digest(source, "sha256").hexdigest()
    if (board["board"] == C1) != (hashes["bom_file"] == C1_BOM):
        raise ValueError("C1 生产 BOM 与所选板卡不匹配，见 docs/hat.md")
    return {"record": board, "sha256": hashes}


def read(binding, device):
    result = imu.probe(device)
    return {
        "kind": "hat-identity-v1",
        "utc": datetime.now(UTC).isoformat(),
        "binding": binding,
        "register": "0x00",
        "chip_ids": result["chip_ids"],
        "result": "MATCH" if result["matches_bmi088"] else "BLOCKED",
        "motion_enabled": False,
    }


def verify(binding, evidence):
    if (
        not isinstance(evidence, dict)
        or evidence.get("kind") != "hat-identity-v1"
        or evidence.get("binding") != binding
        or evidence.get("register") != "0x00"
        or evidence.get("chip_ids") != imu.CHIP_IDS
        or evidence.get("result") != "MATCH"
        or evidence.get("motion_enabled") is not False
        or not isinstance(evidence.get("utc"), str)
        or datetime.fromisoformat(evidence["utc"]).tzinfo != UTC
    ):
        raise ValueError("板卡记录、附件或双地址身份不符，禁止初始化")
