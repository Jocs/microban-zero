"""Offline wire simulation and authorization checks for the diagnostic-only daemon."""

import os
import socket
import stat
import subprocess
import sys
import termios
import time
from contextlib import nullcontext

import pytest

from mb import board
from mb.board_mock import IdentityBus, Serial
from mb.files import decode, encode
from mb.joints import JOINTS, ROOT


@pytest.fixture(autouse=True)
def no_hardware(monkeypatch):
    def reject(path):
        pytest.fail(f"unexpected access to {path}")

    monkeypatch.setattr(board.diagnostics, "i2c", reject)
    monkeypatch.setattr(board.diagnostics, "serial_port", reject)


def setup_board(root, scenario="healthy", *, target="simulation", **options):
    cfg = dict(
        schema="mb.board.config.v1",
        unit="desk",
        bus="/dev/i2c-3",
        port="/dev/ttyS2",
        scenario=scenario,
    )
    (root / "config.json").write_bytes(encode(cfg | options))
    release = root / ("a" * 64)
    release.mkdir(exist_ok=True)
    (release / "manifest.json").write_bytes(
        encode(dict(schema="mb.board.v1", version="test", target=target, files={}))
    )
    return release


def start(root, *args, **kwargs):
    return board.Board(root, setup_board(root, *args, **kwargs))


def confirmed(call, task, **params):
    ticket = call(dict(op="prepare", task=task, **params))
    assert not ticket["motion_enabled"] and ticket["state"] == "DISARMED"
    return dict(op="run", task=task, **params, ticket=ticket["ticket"], confirm=True)


def test_wire_simulation(tmp_path):
    service = start(tmp_path)
    status = service.request({"op": "doctor"})
    assert not status["issues"] and status["simulation"] and not status["devices_rw"]
    probe = service.request(confirmed(service.request, "probe"))
    assert probe["result"] == "MATCH" and probe["actual"]["matches_bmi088"]
    assert [row["address"] for row in probe["raw"]] == ["0x19", "0x68"]
    ids = [joint.id for joint in JOINTS]
    reply = service.request(confirmed(service.request, "inspect", ids=ids, unique=True))
    assert reply["result"] == "CAPTURED" and reply["simulation"]
    assert [servo["id"] for servo in reply["actual"]["servos"]] == ids
    assert len(encode(reply)) < board.RESPONSE_MAX
    assert len(reply["raw"]) == 19 * 3 + 1
    assert all(raw["valid"] for raw in reply["raw"])
    opcodes = [bytes.fromhex(raw["tx"])[4] for raw in reply["raw"]]
    assert opcodes == [2] * (19 * 3) + [0x82]
    # Only the 19 configured devices exist on the simulated bus.
    assert service.request(confirmed(service.request, "inspect", ids=[99]))["result"] == "FAIL"


@pytest.mark.parametrize(
    ("scenario", "task"),
    [
        ("no-hat", "probe"),
        ("no-hat", "inspect"),
        ("wrong-imu", "probe"),
        ("corrupt-bus", "inspect"),
    ],
)
def test_failure_preserves_raw(tmp_path, scenario, task):
    service = start(tmp_path, scenario)
    if scenario == "no-hat":
        assert service.status()["issues"]
    message = confirmed(service.request, task, **({"ids": [15]} if task == "inspect" else {}))
    reply = service.request(message)
    assert reply["simulation"] and reply["reason"] and not reply["motion_enabled"]
    assert reply["result"] == "FAIL" and reply["raw"] and "ticket" not in reply
    if task == "inspect":
        assert reply["raw"][0]["valid"] is False
        assert bool(reply["raw"][0]["rx"]) is (scenario == "corrupt-bus")
    else:
        assert reply["actual"]["matches_bmi088"] is False


def test_serial_disconnect_records_failure_and_continues(tmp_path, monkeypatch):
    service = start(tmp_path)
    monkeypatch.chdir(tmp_path)

    def disconnected(self):
        raise termios.error(5, "Input/output error")

    monkeypatch.setattr(Serial, "reset_input_buffer", disconnected)
    request = confirmed(service.request, "inspect", ids=[15])
    server, peer = socket.socketpair()
    with server, peer, peer.makefile("rb") as stream:
        peer.sendall(encode(request) + b"\n")
        board.handle(server, service)
        reply = decode(stream.readline())
    assert reply["result"] == "FAIL" and "Input/output error" in reply["reason"]
    assert not reply["raw"] and not reply["motion_enabled"]
    assert decode((tmp_path / "diagnostics.jsonl").read_bytes()) == reply
    assert service.request({"op": "status"})["state"] == "DISARMED"
    assert service.request(confirmed(service.request, "probe"))["result"] == "MATCH"


@pytest.mark.parametrize(
    "request_data",
    [
        {"op": "arm"},
        {"op": "status", "bus": "/dev/i2c-0"},
        {"op": "prepare", "task": "write"},
        {"op": "prepare", "task": "probe", "bus": "/dev/i2c-0"},
        {"op": "prepare", "task": "probe", "ids": [0]},
        {"op": "prepare", "task": "inspect"},
        {"op": "prepare", "task": "inspect", "ids": [True]},
        {"op": "prepare", "task": "inspect", "ids": [15, 16]},
        {"op": "prepare", "task": "inspect", "ids": [15, 15], "unique": True},
        {"op": "prepare", "task": "inspect", "ids": [15, 200], "unique": True},
        {"op": "prepare", "task": "inspect", "ids": [15, 16], "unique": 1},
        {"op": "run", "task": "probe", "confirm": True},
    ],
)
def test_narrow_request_schema(tmp_path, request_data):
    with pytest.raises(ValueError):
        start(tmp_path).request(request_data)


def test_single_use_bound_ticket(tmp_path, monkeypatch):
    service = start(tmp_path)
    for change in ({"confirm": 1}, {"ids": [16]}, {"unique": True}, {"task": "probe"}):
        msg = confirmed(service.request, "inspect", ids=[15])
        with pytest.raises(ValueError):
            service.request(msg | change)
        with pytest.raises(ValueError):
            service.request(msg)

    message = confirmed(service.request, "probe")
    with pytest.raises(ValueError):
        start(tmp_path).request(message)
    monkeypatch.setattr(board.time, "monotonic", lambda: 1e18)
    with pytest.raises(ValueError):
        service.request(message)


def test_target_invalidation(tmp_path):
    service = start(tmp_path)
    message = confirmed(service.request, "probe")
    setup_board(tmp_path, bus="/dev/i2c-4")
    with pytest.raises(ValueError):
        service.request(message)
    assert service.status()["issues"]
    for config in (
        {"scenario": "real"},
        {"scenario": "unknown"},
        {"scenario": "healthy", "target": "linux-aarch64"},
        {"port": "/dev/disk1"},
        {"bus": "/dev/i2c-3/../../other"},
        {"motion_enabled": True},
    ):
        with pytest.raises(ValueError):
            start(tmp_path, **config)


@pytest.mark.parametrize("op", ["prepare", "run", "status"])
@pytest.mark.parametrize("failure", ["changed", "invalid", "missing"])
def test_config_errors_revoke_other_tickets(tmp_path, op, failure):
    service = start(tmp_path)
    previous = confirmed(service.request, "probe")
    request = {"op": op}
    if op == "run":
        request = confirmed(service.request, "probe")
    elif op == "prepare":
        request["task"] = "probe"
    if failure == "changed":
        setup_board(tmp_path, bus="/dev/i2c-4")
    elif failure == "invalid":
        service.config_path.write_bytes(b"{")
    else:
        service.config_path.unlink()

    if op == "status":
        assert service.request(request)["issues"]
    else:
        with pytest.raises((ValueError, OSError)):
            service.request(request)
    setup_board(tmp_path)
    with pytest.raises(ValueError, match="单次确认"):
        service.request(previous)


@pytest.mark.parametrize(
    "message", [b"x" * (board.REQUEST_MAX + 1), b"{}\n{}\n", b'{"op":"run","op":"status"}\n']
)
def test_reject_malformed_wire_message(message):
    service, peer = socket.socketpair()
    with service, peer:
        peer.sendall(message)
        with pytest.raises(ValueError):
            board.receive(service)


def test_no_nodes_and_no_simulation_fallback(tmp_path, monkeypatch):
    service = start(tmp_path, "real", target="linux-aarch64", bus=None, port=None)
    status = service.status()
    assert len(status["issues"]) >= 2 and status["simulation"] is False
    with pytest.raises(ValueError):
        service.request({"op": "shutdown"})
    with pytest.raises(ValueError):
        service.request({"op": "prepare", "task": "probe"})

    # Stand in for Linux's device node checks and inject mock read-only endpoints.
    service = start(tmp_path, "real", target="linux-aarch64")
    monkeypatch.setattr(board, "doctor", lambda **kw: {"issues": ["UART console"]})
    request = confirmed(service.request, "inspect", ids=[15])
    assert "UART console" in service.request(request)["reason"]

    monkeypatch.setattr(board, "doctor", lambda **kw: {"issues": []})
    calls = []

    def capture(path):
        calls.append(path)
        return nullcontext(Serial("healthy") if path == "/dev/ttyS2" else IdentityBus("healthy"))

    monkeypatch.setattr(board.diagnostics, "serial_port", capture)
    monkeypatch.setattr(board.diagnostics, "i2c", capture)
    assert service.request(confirmed(service.request, "probe"))["result"] == "MATCH"
    request = confirmed(service.request, "inspect", ids=[15])
    assert service.request(request)["result"] == "CAPTURED"
    assert calls == ["/dev/i2c-3", "/dev/ttyS2"]


def test_daemon_lifecycle_and_rpc(tmp_path):
    root = tmp_path / ("test" * 32)
    root.mkdir()
    release = setup_board(root)
    state = root / "state"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    args = [sys.executable, "-B", "-m", "mb.board"]
    start_args = [*args, "serve", "--root", str(root)]
    rpc_args = [*args, "rpc", "--root", str(root)]

    def call(message):
        raw = message if isinstance(message, bytes) else encode(message)
        p = subprocess.run(rpc_args, input=raw, capture_output=True, env=env, timeout=10)
        reply = decode(p.stdout)
        assert p.returncode == int("error" in reply)
        return reply

    with subprocess.Popen(start_args, cwd=release, env=env, stdout=subprocess.PIPE) as proc:
        try:
            end = time.monotonic() + 10
            while not (state / "board.pid").exists():
                assert proc.poll() is None and time.monotonic() < end
                time.sleep(0.01)
            assert stat.S_IMODE((state / "board.sock").stat().st_mode) == 0o600
            assert call({"op": "status"})["pid"] == proc.pid
            assert subprocess.run(start_args, cwd=release, env=env, timeout=5).returncode == 1
            for bad in (b'{"op":"run","op":"probe"}', b'{"op":NaN}', b"x" * 4097):
                assert "error" in call(bad)
            req = confirmed(call, "inspect", ids=[16])
            result = call(req)
            assert result["result"] == "CAPTURED"
            assert "error" in call(req)
            assert decode((state / "diagnostics.jsonl").read_bytes()) == result
            assert call({"op": "shutdown"})["stopping"]
            assert proc.wait(3) == 0
            assert not (state / "board.pid").exists()
            assert not (state / "board.sock").exists()
        finally:
            if proc.poll() is None:
                proc.terminate()


@pytest.mark.parametrize(
    ("cmdline", "active", "states", "issue"),
    [
        (["console=ttyS2,1500000"], "tty0", "", "ttyS2"),
        (["console=ttyFIQ0,1500000"], "tty0", "", "ttyFIQ0"),
        (["console=serial0,115200"], "tty0", "", "serial0"),
        (["console=/dev/serial0,115200"], "tty0", "inactive inactive inactive inactive", "serial0"),
        (["earlycon=uart8250,mmio32,0x0"], "tty0", "", "earlycon"),
        (["earlycon"], "tty0", "", "earlycon"),
        ([], "tty0 ttyFIQ0", "", "ttyFIQ0"),
        ([], "tty0 ttyS2", "", "ttyS2"),
        ([], "tty0", "active inactive inactive inactive", "serial-getty@ttyS2"),
        ([], "tty0", "inactive inactive activating inactive", "serial-getty@ttyFIQ0"),
        ([], "tty0", "inactive", "serial-getty"),
        ([], "tty0", None, "空闲"),
        ([], None, "", "空闲"),
        (["console=tty0"], "tty0", "inactive inactive inactive inactive", None),
    ],
)
def test_uart_console_guard_before_open(tmp_path, monkeypatch, cmdline, active, states, issue):
    service = start(tmp_path, "real", target="linux-aarch64")

    def active_ttys(path):
        assert str(path) == "/sys/class/tty/console/active"
        if active is None:
            raise PermissionError("sysfs inaccessible")
        return active

    def query(command, **kwargs):
        assert command[:3] == ["systemctl", "--system", "show"]
        assert "serial-getty@ttyS2.service" in command and "serial-getty@ttyFIQ0.service" in command
        if states is None:
            raise subprocess.TimeoutExpired(cmd=command, timeout=2)
        return subprocess.CompletedProcess(command, 0, stdout=states)

    def report(args):
        return dict(devices_rw={args.port: True}, kernel_console=cmdline, issues=[])

    monkeypatch.setattr(board.Path, "read_text", active_ttys)
    monkeypatch.setattr(board.subprocess, "run", query)
    monkeypatch.setattr(board.diagnostics, "doctor_report", report)
    if not issue:
        monkeypatch.setattr(
            board.diagnostics, "serial_port", lambda _: nullcontext(Serial("healthy"))
        )
    status = service.status()
    result = service.request(confirmed(service.request, "inspect", ids=[15]))
    if issue:
        assert issue in status["issues"][0]
        assert issue in result["reason"] and result["result"] == "FAIL"
        assert not result["raw"]
    else:
        assert not status["issues"] and result["result"] == "CAPTURED"
