"""Passive analysis of already captured FT-SCS traffic. No device access."""

import json

from . import feetech
from .calibration import finite


def transaction(packet):
    if len(packet) < 8 or packet[:2] != b"\xff\xff" or packet[3] != len(packet) - 4:
        raise ValueError("指令头或长度错误")
    if sum(packet[2:]) & 255 != 255:
        raise ValueError("指令校验错误")
    destination, op = packet[2], packet[4]
    address, width = packet[5:7]
    payload = packet[7:-1]
    if op in (2, 0x82):
        ids = list(payload) if op == 0x82 else [destination]
        if packet != feetech.read_request(ids, (address, width)):
            raise ValueError("非法读请求")
        return ids, width
    if op != 0x83 or destination != 0xFE or (address, width) not in ((41, 7), (42, 6), (42, 2)):
        raise ValueError("未知指令或写入块，按固件内存表复核")
    # Only validate framing and candidate single-turn positions. Address 44 is firmware-specific.
    if not payload or len(payload) % (width + 1):
        raise ValueError("同步写数据不完整")
    ids = payload[:: width + 1]
    if len(ids) > 19 or len(set(ids)) != len(ids) or max(ids) > 253:
        raise ValueError("同步写 ID 非法或重复")
    for k in range(1 + 42 - address, len(payload), width + 1):
        if int.from_bytes(payload[k : k + 2], "little") > 4095:
            raise ValueError("候选单圈位置越界")
    return [], 0


def analyse(stream):
    pending = set()
    previous = None
    turns = []
    end = 0.0
    reads = writes = 0
    for line_no, line in enumerate(stream, 1):
        row = json.loads(line)
        side, start, stop = row["direction"], row["start_us"], row["end_us"]
        raw = bytes.fromhex(row["hex"])
        if not finite(start) or not finite(stop) or start < end or stop - start < len(raw) * 10 - 1:
            raise ValueError(f"第 {line_no} 行换向重叠或线时不足，按 1 Mbps、8N1 核对")
        if previous and previous != side:
            turns.append(start - end)
        if side == "tx":
            if pending:
                raise ValueError(f"缺少回包 ID {sorted(pending)}")
            ids, width = transaction(raw)
            pending = set(ids)
            if pending:
                reads += 1
            else:
                writes += 1
        elif side == "rx" and pending:
            if len(raw) < 6 or raw[2] not in pending:
                raise ValueError(f"第 {line_no} 行意外或重复回包")
            feetech.replies(raw, [raw[2]], width)
            pending.remove(raw[2])
        else:
            raise ValueError(f"第 {line_no} 行方向异常或无对应请求")
        end, previous = stop, side
    if pending or not previous:
        raise ValueError(f"采集不完整，缺少回包 ID {sorted(pending)}")
    return {
        "reads": reads,
        "sync_writes_seen": writes,
        "min_turn_us": min(turns, default=None),
        "max_turn_us": max(turns, default=None),
        "motion_enabled": False,
        "scope": "FT-SCS framing only, firmware semantics unverified",
    }
