"""A console selects one simulator or SSH host at startup, never via HTTP."""

import re
import subprocess
import sys
from pathlib import Path

from .files import decode, encode

REMOTE_ROOT = ".local/share/microban-zero"


def ssh_args(host):
    if not re.fullmatch(r"(?:[a-zA-Z0-9_][\w.-]*@)?[a-zA-Z0-9][a-zA-Z0-9_.-]*", host, re.ASCII):
        raise ValueError("请指定 SSH 主机名、配置别名或 user@host")
    return [
        "ssh",
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=6",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ClearAllForwardings=yes",
        host,
    ]


class BoardClient:
    def __init__(self, *, host=None, simulation=None):
        if (host is None) == (simulation is None):
            raise ValueError("必须指定唯一板端")
        self.simulation = simulation is not None
        self.host = host
        if self.simulation:
            self.command = [
                sys.executable,
                "-B",
                "-m",
                "mb.board",
                "rpc",
                "--root",
                str(Path(simulation).resolve()),
            ]
        else:
            self.command = [
                *ssh_args(host),
                f'cd "$HOME/{REMOTE_ROOT}/current" && '
                'PYTHONNOUSERSITE=1 PYTHONPATH="$PWD/src" '
                f'./python/bin/python3 -B -P -m mb.board rpc --root "$HOME/{REMOTE_ROOT}"',
            ]

    def call(self, request):
        if request.get("op") not in {"status", "doctor", "prepare", "run"}:
            raise ValueError("仅支持台架状态和只读诊断")
        try:
            result = subprocess.run(
                self.command,
                cwd=Path(__file__).resolve().parents[1] if self.simulation else None,
                input=encode(request) + b"\n",
                capture_output=True,
                timeout=20,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError("板端通信中断，状态未知，请重新连接") from exc
        if not result.stdout or len(result.stdout) > 1024 * 1024:
            raise ValueError("未收到有效响应，检查目标、SSH 与板端服务")
        reply = decode(result.stdout)
        if not isinstance(reply, dict):
            raise ValueError("板端回执格式错误")
        if result.returncode or "error" in reply:
            raise ValueError(str(reply.get("error", "板端服务无法连接"))[:512])
        if (
            reply.get("simulation") is not self.simulation
            or reply.get("motion_enabled") is not False
        ):
            raise ValueError("板端来源或禁用状态异常")
        return reply
