"""Guarded adapter to the same diagnostics as the CLI. No shell, scanning or servo writes."""

import json
import secrets
import shutil
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path

from mb.diagnostics import feetech, fixtures, hat
from mb.joints import JOINTS, ROOT
from mb.policy import digest, physics_identity

from .evidence import check_export, exports
from .files import document, local
from .profiles import POSES, atomic, pose_folder, revision

DEVICE_TASKS = {"probe", "identify", "inspect", "static", "pose", "shadow"}
CONFIRM_SECONDS = 60


def invoke(*args, timeout=15):
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "mb", *map(str, args)],
            capture_output=True,
            cwd=ROOT,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("诊断超时，请检查总线和设备占用") from exc
    if not proc.stdout.strip() or proc.returncode not in (0, 2):
        raise ValueError(proc.stderr.strip() or "诊断未完成")
    return json.loads(proc.stdout)


def doctor(bus=None, port=None):
    args = ["doctor"]
    if bus:
        args.extend(["--bus", bus])
    if port:
        args.extend(["--port", port])
    report = invoke(*args)
    report["free_bytes"] = shutil.disk_usage(ROOT).free
    if sys.platform == "linux":
        mem = Path("/proc/meminfo")
        if mem.is_file():
            values = {
                row.split(":")[0]: int(row.split()[1]) for row in mem.read_text().splitlines()
            }
            report.update(
                memory_total_kib=values.get("MemTotal"),
                memory_available_kib=values.get("MemAvailable"),
            )
        temp = Path("/sys/class/thermal/thermal_zone0/temp")
        if temp.is_file():
            report["thermal_zone0_c"] = float(temp.read_text()) / 1000
        report["load_1m"] = float(Path("/proc/loadavg").read_text().split()[0])
    return report


class Bench:
    def __init__(self, root, profiles, enabled):
        self.root = root
        self.profiles = profiles
        self.enabled = enabled
        # Console.task serializes preparation and consumption. A confirmation
        # belongs to one exact request, never to every tab of the console.
        self._pending = {}

    def _record(self, unit, expected):
        record = self.profiles.current(unit)
        if revision(record) != expected:
            raise ValueError("档案已变化，重新加载后再检查")
        return record

    @staticmethod
    def _nodes(task, record):
        need_bus = task != "inspect"
        need_port = task in ("inspect", "shadow")
        bus, port = record["bus"], record["port"]
        if (need_bus and not bus) or (need_port and not port):
            raise ValueError("请先保存本次任务需要的明确设备节点")
        return bus if need_bus else None, port if need_port else None

    def prepare(self, task, unit, expected, **options):
        if not self.enabled or task not in DEVICE_TASKS:
            raise ValueError("不支持该台架操作")
        record = self._record(unit, expected)
        self._nodes(task, record)
        # Discard abandoned dialogs without keeping an unbounded request log.
        if len(self._pending) >= 16:
            self._pending.pop(next(iter(self._pending)))
        ticket = secrets.token_hex(24)
        self._pending[ticket] = (
            time.monotonic() + CONFIRM_SECONDS,
            digest(dict(task=task, unit=unit, expected=expected, **options)),
        )
        return dict(ticket=ticket, expires_in=CONFIRM_SECONDS)

    def run(self, *, confirm=False, ticket=None, **request):
        if request.get("task") in DEVICE_TASKS:
            pending = self._pending.pop(ticket, None) if isinstance(ticket, str) else None
            if (
                not self.enabled
                or confirm is not True
                or not pending
                or time.monotonic() >= pending[0]
                or pending[1] != digest(request)
            ):
                raise ValueError("台架访问未授权或确认已过期，请重新核对本次操作")
        return self._execute(**request)

    def _execute(
        self,
        task,
        unit,
        expected,
        ids=None,
        unique=False,
        pose=None,
        policy=None,
        model_sha256=None,
        frames=50,
    ):
        base = self.profiles.base(unit)
        record = self._record(unit, expected)
        if task == "doctor":
            return doctor(record["bus"], record["port"])
        if task == "verify":
            folder = pose_folder(base, record)
            for name in POSES:
                local(folder, name + ".jsonl")
            return fixtures.verify(folder)
        if task == "board":
            hat.verify_profile(record, base)
            path = local(base, record["hat_evidence"])
            return dict(result="MATCH", chip_ids=document(path)["chip_ids"], motion_enabled=False)
        if task == "template":
            path = local(base, "hat", "board.json")
            hat.save_new(path, hat.TEMPLATE)
            return dict(result="NOT_RUN", file="hat/board.json")
        if task not in DEVICE_TASKS:
            raise ValueError("不支持该台架操作")
        bus, port = self._nodes(task, record)
        issues = doctor(bus, port)["issues"]
        if issues:
            raise ValueError(" · ".join(issues))
        if task == "probe":
            return invoke("imu", "probe", "--bus", bus)
        if task == "identify":
            board = local(base, record["hat_board"] or "hat/board.json")
            binding = hat.bind(board, document(board), bus)
            if binding["record"]["board"] != hat.C1:
                raise ValueError("本机只支持已核实的 C1")
            evidence = local(base, "hat", f"id-{time.time_ns()}.json")
            result = invoke("imu", "identify", board, "--bus", bus, "--output", evidence)
            return dict(
                result=result["result"],
                chip_ids=result["chip_ids"],
                hat_unit=binding["record"]["unit"],
                hat_board=str(board.relative_to(base)),
                hat_evidence=str(evidence.relative_to(base)),
                hat_evidence_sha256=sha256(evidence.read_bytes()).hexdigest(),
            )
        out = local(self.root, "diagnostics", f"{task}-{time.time_ns()}.jsonl")
        if task == "inspect":
            feetech.read_request(ids, feetech.FEEDBACK)
            if len(ids) > 1 and unique is not True:
                raise ValueError("多轴检查前请逐颗确认唯一 ID 和同步读支持")
            if len(ids) > 1 and not set(ids) <= {j.id for j in JOINTS}:
                raise ValueError("多轴仅允许核对本机关节表中的 ID")
            return invoke(
                "bus",
                "inspect",
                "--port",
                port,
                "--ids",
                ",".join(map(str, ids)),
                "--output",
                out,
                *(["--confirmed-unique"] if len(ids) > 1 else []),
            )
        hat.verify_profile(record, base)
        if task in ("static", "pose"):
            if task == "pose" and pose not in POSES:
                raise ValueError("未知夹具姿态")
            result = invoke(
                "imu",
                "bench",
                "--bus",
                bus,
                "--driver",
                "bmi088",
                "--board",
                local(base, record["hat_board"]),
                "--evidence",
                local(base, record["hat_evidence"]),
                "--seconds",
                60 if task == "static" else 4,
                "--output",
                out,
                timeout=80,
            )
            if task == "pose" and result["result"] == "CAPTURED":
                fixtures.capture(out)
                atomic(local(pose_folder(base, record), pose + ".jsonl"), out.read_bytes())
            return dict(
                result=result["result"],
                actual=result["actual"],
                file=out.name,
                run_id=result.get("run_id"),
            )
        if type(frames) is not int or frames not in (50, 30001):
            raise ValueError("请选 50 帧或 30001 帧")
        signed = local(base, f"reviewed-all-{expected}.json")
        profile = self.profiles.view(unit)
        if profile["revision"] != expected or "all" not in profile["signed"]:
            raise ValueError("整机未复核，禁止影子采集")
        folder = next((p for id_, p in exports(self.root) if id_ == policy), None)
        selected = check_export(folder, physics_identity()) if folder else None
        if not selected or not selected["shadow_candidate"]:
            raise ValueError("仅接受已验证的 PPO 导出")
        if selected["hash"] != model_sha256:
            raise ValueError("策略摘要已变化，请刷新后重新选择")
        return invoke(
            "shadow",
            "--policy",
            folder,
            "--profile",
            signed,
            "--frames",
            frames,
            "--output",
            out,
            timeout=30 + frames / 50,
        )
