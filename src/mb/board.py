"""Disarmed diagnostics service. One JSON request per private Unix socket connection."""

import argparse
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import termios
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

from . import diagnostics
from .diagnostics import feetech, imu
from .files import decode, encode, local, replace_bytes
from .joints import JOINTS
from .locking import locked

SOCKET = "board.sock"
REQUEST_MAX = 4096
RESPONSE_MAX = 128 * 1024
TTL_SECONDS = 60
SCENARIOS = ("no-hat", "healthy", "wrong-imu", "corrupt-bus")


def configuration(path):
    cfg = decode(path.read_bytes())
    if (
        not isinstance(cfg, dict)
        or cfg.keys() != {"schema", "unit", "bus", "port", "scenario"}
        or cfg["schema"] != "mb.board.config.v1"
        or not isinstance(cfg["unit"], str)
        or not 1 <= len(cfg["unit"]) <= 64
        or not cfg["unit"].isprintable()
        or not cfg["unit"].strip()
        or cfg["scenario"] not in (*SCENARIOS, "real")
    ):
        raise ValueError("无效的板端配置")
    for node, pattern in (
        ("bus", r"/dev/i2c-[0-9]+"),
        ("port", r"/dev/tty(?:S|AMA|USB|ACM)[0-9]+"),
    ):
        value = cfg[node]
        if value is not None and (not isinstance(value, str) or not re.fullmatch(pattern, value)):
            raise ValueError(f"无效的 {node} 设备节点")
    return cfg


def check_uart(port, boot_consoles):
    """Reject unresolved serial aliases as well as an explicit UART console."""
    tty = Path(port).name
    names = [tty]
    if tty == "ttyS2":
        names.append("ttyFIQ0")
    active = Path("/sys/class/tty/console/active").read_text().split()
    if not active:
        raise ValueError("无法确认活动控制台")
    for arg in boot_consoles:
        if arg.startswith("earlycon"):
            raise ValueError(f"存在 {arg}，先核对串口引导输出")
        active.append(arg.partition("=")[2].partition(",")[0])
    for name in active:
        # tty0 and other virtual consoles do not own the serial bus. A serial
        # alias or MMIO console cannot safely be mapped to a different header.
        name = name.removeprefix("/dev/")
        if name in names or name.startswith(("serial", "uart", "mmio")):
            raise ValueError(f"串口控制台 {name} 可能占用 {port}")
    units = [f"{kind}@{name}.service" for name in names for kind in ("serial-getty", "getty")]
    result = subprocess.run(
        ["systemctl", "--system", "show", "--property=ActiveState", "--value", *units],
        capture_output=True,
        text=True,
        timeout=2,
    )
    states = result.stdout.split()
    if result.returncode or len(states) != len(units):
        raise ValueError("无法核对 serial-getty 状态")
    for unit, state in zip(units, states, strict=True):
        if state != "inactive":
            raise ValueError(f"{unit} 状态为 {state}，串口访问已禁用")


def doctor(bus=None, port=None):
    result = diagnostics.doctor_report(
        SimpleNamespace(bus=bus, port=port, profile=None, policy=None)
    )
    if port and result["devices_rw"].get(port):
        try:
            check_uart(port, result["kernel_console"])
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            result["issues"].append(f"不能确认 {port} 空闲，{exc}")
    return result


class Board:
    """A daemon instance owns its configuration and short-lived one-use tickets."""

    def __init__(self, root, release):
        self.config_path = local(root, "config.json")
        cfg = configuration(self.config_path)
        manifest = decode(local(release, "manifest.json").read_bytes())
        simulation = cfg["scenario"] != "real"
        if (
            not isinstance(manifest, dict)
            or manifest.get("schema") != "mb.board.v1"
            or not isinstance(manifest.get("version"), str)
            or not manifest["version"]
            or not re.fullmatch("[0-9a-f]{64}", release.name)
            or manifest.get("target") != ("simulation" if simulation else "linux-aarch64")
        ):
            raise ValueError("安装包与设备模式不符，模拟与实机不能混用")
        self.cfg = cfg
        self.simulation = simulation
        self.identity = dict(
            unit=cfg["unit"],
            bus=cfg["bus"],
            port=cfg["port"],
            scenario=cfg["scenario"],
            simulation=simulation,
            version=manifest["version"],
            release_id=release.name,
            state="DISARMED",
            motion_enabled=False,
            pid=os.getpid(),
        )
        self.pending = {}
        self.stopping = False

    def verify_configuration(self):
        try:
            if configuration(self.config_path) != self.cfg:
                raise ValueError("板端配置已变化，请重启服务后重新确认")
        except (ValueError, OSError):
            self.pending.clear()
            raise

    def status(self):
        cfg = self.cfg
        report = doctor() if self.simulation else doctor(cfg["bus"], cfg["port"])
        for key in ("bus", "port"):
            if not cfg[key]:
                report["issues"].append(f"未指定 {key} 设备，相关诊断关闭")
        if cfg["scenario"] == "no-hat":
            report["issues"].append("模拟 HAT 未连接")
        try:
            self.verify_configuration()
        except (ValueError, OSError) as exc:
            report["issues"].append(str(exc))
        return report | self.identity

    def request(self, data):
        if data in ({"op": "status"}, {"op": "doctor"}):
            return self.status()
        if self.simulation and data == {"op": "shutdown"}:
            self.stopping = True
            return self.identity | {"stopping": True}
        if not isinstance(data, dict) or data.get("op") not in ("prepare", "run"):
            raise ValueError("不支持此操作，板端仅提供只读诊断")
        request = data.copy()
        operation = request.pop("op")
        if operation == "run":
            token = request.pop("ticket", None)
            pending = self.pending.pop(token, None) if isinstance(token, str) else None
            if (
                request.pop("confirm", None) is not True
                or pending is None
                or time.monotonic() >= pending[0]
                or pending[1] != encode(dict(sorted(request.items())))
            ):
                raise ValueError("单次确认无效或已过期，请重新核对设备")
        self.verify_configuration()
        self.validate(request)
        if operation == "prepare":
            if len(self.pending) >= 16:
                self.pending.pop(next(iter(self.pending)))
            token = secrets.token_hex(24)
            self.pending[token] = (
                time.monotonic() + TTL_SECONDS,
                encode(dict(sorted(request.items()))),
            )
            return self.identity | request | {"ticket": token, "expires_in": TTL_SECONDS}
        return self.measure(request)

    def validate(self, request):
        task = request.get("task")
        ids, unique = request.get("ids", []), request.get("unique", False)
        if (
            request.keys() - {"task", "ids", "unique"}
            or task not in ("probe", "inspect")
            or not isinstance(ids, list)
            or not all(type(i) is int for i in ids)
            or type(unique) is not bool
        ):
            raise ValueError("只允许 IMU 身份读取或指定 ID 的舵机检查")
        if task == "probe":
            if ids or unique or not self.cfg["bus"]:
                raise ValueError("请确认 IMU 总线，身份读取不接受舵机参数")
        else:
            if not self.cfg["port"]:
                raise ValueError("请先配置串口")
            feetech.read_request(ids, feetech.FEEDBACK)
            if len(ids) > 1 and (not unique or not set(ids) <= {j.id for j in JOINTS}):
                raise ValueError("仅支持逐颗核对唯一 ID 和同步读后的本机关节组")

    def endpoint(self, task):
        if self.simulation:
            from .board_mock import IdentityBus, Serial

            device = IdentityBus if task == "probe" else Serial
            return nullcontext(device(self.cfg["scenario"]))
        bus, port = self.cfg["bus"], self.cfg["port"]
        checks = doctor(bus=bus) if task == "probe" else doctor(port=port)
        if checks["issues"]:
            raise ValueError(" · ".join(checks["issues"]))
        return diagnostics.i2c(bus) if task == "probe" else diagnostics.serial_port(port)

    def measure(self, request):
        task = request["task"]
        raw = []
        reply = (
            self.identity
            | request
            | dict(
                run_id=secrets.token_hex(16),
                timebase="monotonic ns",
                source="synthetic" if self.simulation else "device",
                result="FAIL",
                actual={},
                raw=raw,
                start_ns=time.monotonic_ns(),
            )
        )
        try:
            with self.endpoint(task) as device:
                if task == "probe":
                    result = imu.probe(device)
                    reply["actual"] = result
                    for address, value in result["chip_ids"].items():
                        raw.append(dict(address=address, register="0x00", value=value))
                    if not result["matches_bmi088"]:
                        raise ValueError("BMI088 身份读取失败或不匹配，驱动保持禁用")
                    reply["result"] = "MATCH"
                else:
                    bus = feetech.ReadBus(device, raw.append)
                    servos = feetech.inspect(bus, request["ids"], request.get("unique", False))
                    reply.update(result="CAPTURED", actual={"servos": servos})
        except (OSError, ValueError, ImportError, termios.error) as exc:
            reply.update(result="FAIL", reason=str(exc))
        reply["end_ns"] = time.monotonic_ns()
        return reply


def read_message(line, limit):
    if not line or len(line) > limit:
        raise ValueError("板端消息为空或超长")
    data = decode(line.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("板端消息必须为 JSON 对象")
    return data


def rpc(request):
    data = encode(request)
    if len(data) >= REQUEST_MAX:
        raise ValueError("板端请求过大")
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(5)
        client.connect(SOCKET)
        client.sendall(data + b"\n")
        with client.makefile("rb") as stream:
            return read_message(stream.readline(RESPONSE_MAX + 1), RESPONSE_MAX)


def record(reply):
    # Store only completed reads, including malformed replies. No authorization tokens.
    path = local(Path.cwd(), "diagnostics.jsonl")
    if path.exists() and path.stat().st_size >= 2 * 1024 * 1024:
        path.replace(path.with_suffix(".jsonl.1"))
    with path.open("ab") as stream:
        stream.write(encode(reply) + b"\n")


def receive(client):
    # Bound total receive time even for a peer sending one byte per timeout.
    deadline = time.monotonic() + 2
    data = bytearray()
    while len(data) < REQUEST_MAX:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("板端请求超时")
        client.settimeout(remaining)
        chunk = client.recv(REQUEST_MAX - len(data))
        if not chunk:
            break
        data.extend(chunk)
        if b"\n" in chunk:
            break
    if not data.endswith(b"\n") or data.count(b"\n") != 1:
        raise ValueError("需要单行 JSON 请求")
    return read_message(data, REQUEST_MAX)


def handle(client, board):
    try:
        request = receive(client)
        reply = board.request(request)
        if "run_id" in reply:
            record(reply)
            print(
                encode({k: reply[k] for k in ("run_id", "task", "result", "scenario")}).decode(),
                flush=True,
            )
        data = encode(reply)
        if len(data) >= RESPONSE_MAX:
            raise ValueError("板端响应过大")
    except (ValueError, OSError, RecursionError) as exc:
        data = encode({"error": str(exc)})
    client.settimeout(2)
    client.sendall(data + b"\n")


def serve(board):
    def stop(*_):
        board.stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    path, pid = Path(SOCKET), Path("board.pid")
    with locked(Path("board.lock")), socket.socket(socket.AF_UNIX) as server:
        if path.is_socket():
            path.unlink()
        server.bind(SOCKET)
        try:
            path.chmod(0o600)
            server.listen(4)
            server.settimeout(0.25)
            replace_bytes(pid, f"{os.getpid()}\n".encode())
            print(encode(board.identity | {"event": "ready"}).decode(), flush=True)
            while not board.stopping:
                try:
                    client, _ = server.accept()
                except TimeoutError:
                    continue
                with client:
                    try:
                        handle(client, board)
                    except OSError:
                        continue
        finally:
            path.unlink(missing_ok=True)
            pid.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("serve", "rpc"))
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        # AF_UNIX limits absolute path length. Only this dedicated process changes cwd.
        root = args.root.absolute()
        state = local(root, "state")
        if args.command == "serve":
            board = Board(root, Path.cwd())
            state.mkdir(mode=0o700, exist_ok=True)
            os.chdir(state)
            serve(board)
            return 0
        os.chdir(state)
        result = rpc(read_message(sys.stdin.buffer.readline(REQUEST_MAX + 1), REQUEST_MAX))
    except (OSError, ValueError, RecursionError) as exc:
        result = {"error": str(exc)}
    sys.stdout.buffer.write(encode(result) + b"\n")
    return int("error" in result)


if __name__ == "__main__":
    sys.exit(main())
