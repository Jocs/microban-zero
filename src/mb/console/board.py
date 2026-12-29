"""One launch-time board target, independent of editable local robot profiles."""

import secrets
import time
import uuid

from mb.diagnostics import feetech, imu
from mb.files import encode, local, replace_bytes
from mb.joints import JOINTS
from mb.policy import digest

IDENTITY = ("unit", "version", "release_id", "scenario", "simulation", "bus", "port", "pid")


def request(task, ids=None, unique=False):
    if task == "probe" and ids is None and unique is False:
        return dict(task=task)
    if task != "inspect" or not isinstance(ids, list) or type(unique) is not bool:
        raise ValueError("只允许读取 BMI088 身份或检查指定舵机")
    feetech.read_request(ids, feetech.FEEDBACK)
    if len(ids) > 1 and (not unique or not set(ids) <= {j.id for j in JOINTS}):
        raise ValueError("多轴只允许已核对唯一 ID 和同步读支持的本机关节")
    return dict(task=task, ids=ids, unique=unique)


def board_target(result):
    if (
        not isinstance(result, dict)
        or not set(IDENTITY).issubset(result)
        or result.get("state") != "DISARMED"
        or result.get("motion_enabled") is not False
        or not all(
            isinstance(result[k], str) and result[k]
            for k in ("unit", "version", "release_id", "scenario")
        )
        or any(result[k] is not None and not isinstance(result[k], str) for k in ("bus", "port"))
        or type(result["pid"]) is not int
        or result["simulation"] is not (result["scenario"] != "real")
    ):
        raise ValueError("板端身份或禁用状态异常，请刷新后重新核对")
    return {key: result[key] for key in IDENTITY}


def valid_servo(row):
    if not isinstance(row, dict) or type(row.get("id")) is not int:
        return False
    if not all(isinstance(row.get(key), str) for key in ("firmware", "model_code")):
        return False
    # An unrecognized memory map has no decoded feedback.
    if "candidate_feedback" not in row:
        return True
    feedback = row["candidate_feedback"]
    return isinstance(feedback, dict) and all(
        type(feedback.get(key)) in (int, float) for key in ("tick", "voltage_v", "temperature_c")
    )


def validate_reply(op, result, params):
    if op != "prepare" and "ticket" in result:
        raise ValueError("板端回执意外包含授权票据")
    if op == "status":
        issues = result.get("issues")
        if not isinstance(issues, list) or not all(isinstance(i, str) for i in issues):
            raise ValueError("板端状态回执无效")
        return

    echoed = {k: result[k] for k in ("task", "ids", "unique") if k in result}
    if digest(echoed) != digest(params):
        raise ValueError("板端回执与本次请求不符")
    if op == "prepare":
        ticket, ttl = result.get("ticket"), result.get("expires_in")
        if not isinstance(ticket, str) or not ticket or type(ttl) is not int or ttl <= 0:
            raise ValueError("板端授权回执无效")
        return

    actual, raw = result.get("actual"), result.get("raw")
    if (
        not isinstance(result.get("run_id"), str)
        or not result["run_id"]
        or result.get("source") != ("synthetic" if result["simulation"] else "device")
        or not isinstance(actual, dict)
        or not isinstance(raw, list)
        or not all(isinstance(event, dict) for event in raw)
        or not isinstance(result.get("reason", ""), str)
    ):
        raise ValueError("板端诊断回执无效")
    probe = params["task"] == "probe"
    failed = result.get("result") == "FAIL"
    # An unavailable device can fail before the first transaction.
    if failed and not actual:
        return
    if not failed and result.get("result") != ("MATCH" if probe else "CAPTURED"):
        raise ValueError("板端诊断结果与本次读取不符")
    if probe:
        chips = actual.get("chip_ids")
        valid = (
            "servos" not in actual
            and isinstance(chips, dict)
            and all(isinstance(v, str) for v in chips.values())
            and (failed or (actual.get("matches_bmi088") is True and chips == imu.CHIP_IDS))
        )
    else:
        rows = actual.get("servos")
        valid = (
            "chip_ids" not in actual
            and isinstance(rows, list)
            and all(valid_servo(row) for row in rows)
            and [row["id"] for row in rows] == params["ids"]
        )
    if not valid or not raw:
        raise ValueError("板端诊断结果与本次读取不符")


class BoardDiagnostics:
    def __init__(self, runs, client):
        self.runs = runs
        self.client = client
        self.pending = {}
        self.target = None
        self.identity = None

    def _call(self, op, params=None, **authorization):
        params = params or {}
        try:
            result = self.client.call(dict(op=op, **params, **authorization))
            target = board_target(result)
            if op != "status" and self.target != target:
                raise ValueError("板端身份或禁用状态已变化，请刷新后重新核对")
            validate_reply(op, result, params)
            if self.target != target:
                # A new connection requires a fresh status snapshot in each tab.
                self.pending.clear()
                self.target = target
                self.identity = secrets.token_hex(32)
            return dict(result, identity=self.identity)
        except (OSError, ValueError, KeyError, TypeError):
            # No outstanding authorization survives a lost connection or unexpected reply.
            self.pending.clear()
            self.target = self.identity = None
            raise

    def status(self):
        return self._call("status")

    def prepare(self, task, expected, ids=None, unique=False):
        if not isinstance(expected, str) or expected != self.identity:
            raise ValueError("请先核对板端身份")
        params = request(task, ids, unique)
        start = time.monotonic()
        result = self._call("prepare", params)
        deadline = start + min(60, result["expires_in"])
        remaining = int(deadline - time.monotonic())
        if remaining <= 0:
            raise ValueError("板端授权已过期，请重新确认")
        ticket = secrets.token_hex(24)
        # Expose only this console's one-use handle, never the board ticket.
        if len(self.pending) >= 16:
            self.pending.pop(next(iter(self.pending)))
        self.pending[ticket] = (deadline, expected, digest(params), result["ticket"])
        return dict(ticket=ticket, expires_in=remaining)

    def run(self, task, expected, ticket, confirm=False, ids=None, unique=False):
        pending = self.pending.pop(ticket, None) if isinstance(ticket, str) else None
        params = request(task, ids, unique)
        if (
            confirm is not True
            or not pending
            or time.monotonic() >= pending[0]
            or pending[1:3] != (expected, digest(params))
        ):
            raise ValueError("板端访问未授权或已过期，请重新确认")
        result = self._call("run", params, ticket=pending[3], confirm=True)
        name = uuid.uuid4().hex + ".json"
        record = dict(result, request=params, file=name, received_at=time.time())
        replace_bytes(local(self.runs, "board-diagnostics", name), encode(record))
        return record
