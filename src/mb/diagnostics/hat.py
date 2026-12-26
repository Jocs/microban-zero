"""Bind two read-only chip IDs to the operator's evidence for one specific HAT."""

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image

from . import imu
from .files import load

C1 = "Pollen RPI_Robot_HAT C1"
JOY = "JoyandAI Zero_Robot_HAT v1.6"
SILK = {C1: "ASE01187-C1", JOY: "Zero_Robot_HAT v1.6"}
C1_BOM = "329f78533e4d0cc7a066cc430cdc8605aa0ab78a279db33baf716f31bc38bbd9"
D1_BOM = "b690d0800a1b6c33ebc3b8ca3fb1824aeb54c26340dff26e0323cba8d3bd2e37"
TEMPLATE = {
    "unit": "",
    "operator": "",
    "board": C1,
    "silkscreen": "",
    "board_photo": "",
    "u11_photo": "",
    "u11_first_line": "",
    "bom_file": "",
    "bom_u11": "",
    "route": "",
    "sda_pin": None,
    "scl_pin": None,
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


def local_file(base, name):
    if not isinstance(name, str) or not name.strip() or Path(name).is_absolute():
        raise ValueError("请填写相对于本记录的附件路径")
    file = (base / name).resolve()
    if not file.is_relative_to(base) or not file.is_file() or not file.stat().st_size:
        raise ValueError(f"{name} 应为记录目录下的非空文件")
    return file


def bind(path, board, bus=None):
    """Validate the declared observations and fingerprint their local sources."""
    if not isinstance(board, dict) or board.keys() != TEMPLATE.keys():
        raise ValueError("请按 imu identify --template 生成并填写完整板卡记录")
    for key, blank in TEMPLATE.items():
        value = board[key]
        if blank is False:
            if value is not True:
                raise ValueError(f"未确认 {key}")
        elif blank is None:
            if type(value) is not int or not 1 <= value <= 40:
                raise ValueError(f"未核实排针脚号 {key}")
        elif not isinstance(value, str) or not value.strip():
            raise ValueError(f"缺少 {key}")
    if SILK.get(board["board"]) != board["silkscreen"]:
        raise ValueError("板型与实物丝印不符或未知版本，D1 不支持 BMI088")
    pins = board["sda_pin"], board["scl_pin"]
    if pins[0] == pins[1] or (board["board"] == C1 and pins != (3, 5)):
        raise ValueError("SDA/SCL 排针不符，C1 应为 J4.3 和 J4.5")
    if board["u11_first_line"] != "365" or board["bom_u11"] != "BMI088":
        raise ValueError("U11 顶标或物料清单与量产 BMI088 不符")
    if not re.fullmatch(r"/dev/i2c-[0-9]+", board["bus"]) or (
        bus is not None and bus != board["bus"]
    ):
        raise ValueError("I²C 节点与板卡记录不匹配")
    hashes = {}
    base = Path(path).resolve().parent
    for key in ("bom_file", "board_photo", "u11_photo"):
        file = local_file(base, board[key])
        if key.endswith("_photo"):
            with Image.open(file, formats=["JPEG", "PNG", "WEBP"]) as image:
                image.verify()
        with file.open("rb") as source:
            hashes[key] = hashlib.file_digest(source, "sha256").hexdigest()
    if hashes["bom_file"] == D1_BOM:
        raise ValueError("D1 的 U12 为 LSM6DSV16XTR，禁止使用 BMI088 驱动")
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


def verify_profile(record, directory):
    """Bind a calibration to one board and its original readout, without device I/O."""
    if record.get("hat_revision") not in (C1, JOY):
        raise ValueError("未知板型，默认 C1，备选 JoyandAI v1.6，禁止 D1")
    digest = record.get("hat_evidence_sha256")
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("缺少逐板双读结果的 SHA-256")
    base = Path(directory).resolve()
    path = local_file(base, record.get("hat_board"))
    board = load(path)
    binding = bind(path, board, record.get("bus"))
    for key, source in (("hat_revision", "board"), ("hat_unit", "unit"), ("bus", "bus")):
        if record.get(key) != board[source]:
            raise ValueError(f"标定 {key} 与逐板记录不符")
    evidence = local_file(base, record.get("hat_evidence"))
    verify(binding, load(evidence, sha256=digest))
