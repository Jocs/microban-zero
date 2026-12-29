"""The local console can only use a board selected on startup, never via an HTTP target."""

import json
import os
from unittest.mock import Mock

import pytest

from mb.__main__ import main
from mb.board import Board
from mb.console.server import Console
from mb.locking import exclusive
from mb.records import save


def test_empty_ssh_host_cannot_start_a_local_console(monkeypatch, capsys):
    serve = Mock()
    monkeypatch.setattr("mb.console.server.serve", serve)
    assert main(["console", "--bench", "--board", ""]) == 1
    assert "SSH" in capsys.readouterr().err
    serve.assert_not_called()


def client(path, scenario="healthy", version="test-1"):
    release = path / ("a" * 64)
    save(
        path / "config.json",
        dict(
            schema="mb.board.config.v1",
            unit="mock-01",
            scenario=scenario,
            bus="/dev/i2c-3",
            port="/dev/ttyS2",
        ),
    )
    save(
        release / "manifest.json", dict(schema="mb.board.v1", target="simulation", version=version)
    )
    return Mock(call=Mock(side_effect=Board(path, release).request))


@pytest.mark.parametrize("mode", [{"read_only": True}, {"lab": True}, {"board": None}])
def test_no_board_access_in_restricted_sessions(tmp_path, mode):
    service = client(tmp_path / "board")
    app = Console(tmp_path, **({"board": service} | mode))
    assert not app.call("config")["board"]
    for op in ("boardstatus", "boardprepare", "boardrun"):
        with pytest.raises(PermissionError):
            app.call(op)
    service.call.assert_not_called()


def test_board_target_and_ownership(tmp_path):
    service = client(tmp_path / "board")
    app = Console(tmp_path, board=service)
    assert app.call("config")["board"]
    with pytest.raises(TypeError):
        app.call("boardstatus", host="elsewhere")
    with pytest.raises(ValueError):
        app.call("boardprepare", task="write", expected="arbitrary")
    for op in ("benchprepare", "bench"):
        with pytest.raises(PermissionError):
            app.call(op, task="probe")
    fd = exclusive(tmp_path)
    try:
        with pytest.raises(ValueError, match="任务"):
            app.call("boardstatus")
    finally:
        os.close(fd)
    service.call.assert_not_called()
    with pytest.raises(ValueError, match="身份"):
        app.call("boardprepare", task="probe", expected="stale")
    assert not app.board.pending


def test_console_authorization_bound_to_service_and_request(tmp_path):
    service = client(tmp_path / "board")
    app = Console(tmp_path, board=service, bench=True)
    params = dict(
        task="inspect", ids=[15, 16], unique=True, expected=app.call("boardstatus")["identity"]
    )
    for bad in (dict(ids=[15, 15]), dict(unique=False), dict(ids=[15, 98])):
        with pytest.raises(ValueError):
            app.call("boardprepare", **(params | bad))
    for change in (dict(ids=[16]), dict(expected="changed"), dict(confirm=False)):
        run = dict(params, ticket=app.call("boardprepare", **params)["ticket"], confirm=True)
        with pytest.raises(ValueError):
            app.call("boardrun", **(run | change))
        with pytest.raises(ValueError):
            app.call("boardrun", **run)
    run = dict(params, ticket=app.call("boardprepare", **params)["ticket"], confirm=True)
    with pytest.raises(ValueError):
        Console(tmp_path, board=service).call("boardrun", **run)
    out = app.call("boardrun", **run)
    assert out["simulation"] and not out["motion_enabled"]
    assert [row["id"] for row in out["actual"]["servos"]] == [15, 16]
    assert out["raw"] and len(out["raw"]) >= 7
    saved = tmp_path / "runs/board-diagnostics" / out["file"]
    assert json.loads(saved.read_bytes()) == out and "ticket" not in saved.read_text()
    assert not (tmp_path / "local").exists() and app.call("list") == []
    with pytest.raises(ValueError):
        app.call("boardrun", **run)
    assert sum(c.args[0]["op"] == "run" for c in service.call.call_args_list) == 1


def test_board_disconnect_invalidates_confirmation(tmp_path):
    service = client(tmp_path / "board")
    app = Console(tmp_path, board=service)
    params = dict(task="probe", expected=app.call("boardstatus")["identity"])
    ticket = app.call("boardprepare", **params)["ticket"]
    request = service.call.side_effect
    service.call.side_effect = ValueError("设备离线")
    with pytest.raises(ValueError, match="离线"):
        app.call("boardstatus")
    service.call.side_effect = request
    with pytest.raises(ValueError, match="未授权"):
        app.call("boardrun", **params, ticket=ticket, confirm=True)
    with pytest.raises(ValueError, match="身份"):
        app.call("boardprepare", **params)
    fresh = app.call("boardstatus")["identity"]
    # Another tab's refresh cannot revive the old snapshot.
    with pytest.raises(ValueError, match="身份"):
        app.call("boardprepare", **params)
    assert app.call("boardprepare", task="probe", expected=fresh)["ticket"]


@pytest.mark.parametrize(
    "op,change",
    [
        ("status", dict(issues="invalid")),
        ("status", dict(ticket="private")),
        ("prepare", dict(pid=os.getpid() + 1)),
        ("prepare", dict(expires_in=True)),
        ("prepare", dict(ticket="")),
        ("prepare", dict(ids=[16, 15])),
        ("prepare", dict(unique=1)),
        ("run", dict(task="probe")),
        ("run", dict(ticket="private")),
        ("run", dict(result="MATCH")),
        ("run", dict(source="device")),
        ("run", dict(raw=[])),
        ("run", dict(result="FAIL", actual={"servos": {}})),
        ("run", dict(actual={"servos": [{"id": 15}, {"id": 16}]})),
    ],
)
def test_invalid_reply_revokes_all_confirmations_without_saving(tmp_path, op, change):
    service = client(tmp_path / "board")
    app = Console(tmp_path, board=service)
    params = dict(
        task="inspect", ids=[15, 16], unique=True, expected=app.call("boardstatus")["identity"]
    )
    abandoned = app.call("boardprepare", **params)["ticket"]
    args = {} if op == "status" else params.copy()
    if op == "run":
        args.update(ticket=app.call("boardprepare", **params)["ticket"], confirm=True)
    request = service.call.side_effect
    service.call.side_effect = lambda data: request(data) | change
    with pytest.raises(ValueError):
        app.call("board" + op, **args)
    service.call.side_effect = request
    with pytest.raises(ValueError, match="未授权"):
        app.call("boardrun", **params, ticket=abandoned, confirm=True)
    with pytest.raises(ValueError, match="身份"):
        app.call("boardprepare", **params)
    assert not (tmp_path / "runs/board-diagnostics").exists()


@pytest.mark.parametrize("change", ["order", "model_code", "tick"])
def test_malformed_servo_feedback_is_not_saved(tmp_path, change):
    service = client(tmp_path / "board")
    app = Console(tmp_path, board=service)
    params = dict(
        task="inspect", ids=[15, 16], unique=True, expected=app.call("boardstatus")["identity"]
    )
    ticket = app.call("boardprepare", **params)["ticket"]
    request = service.call.side_effect

    def corrupt(data):
        result = request(data)
        rows = result["actual"]["servos"]
        if change == "order":
            rows.reverse()
        elif change == "tick":
            rows[0]["candidate_feedback"]["tick"] = {}
        else:
            rows[0]["model_code"] = {}
        return result

    service.call.side_effect = corrupt
    with pytest.raises(ValueError, match="诊断结果"):
        app.call("boardrun", **params, ticket=ticket, confirm=True)
    assert not (tmp_path / "runs/board-diagnostics").exists()


def test_prepare_deducts_communication_time(tmp_path, monkeypatch):
    app = Console(tmp_path, board=client(tmp_path / "board"))
    params = dict(task="probe", expected=app.call("boardstatus")["identity"])
    clock = Mock()
    clock.monotonic.side_effect = [100, 105.4, 160, 180, 241]
    monkeypatch.setattr("mb.console.board.time", clock)
    prompt = app.call("boardprepare", **params)
    assert prompt["expires_in"] == 54
    with pytest.raises(ValueError, match="过期"):
        app.call("boardrun", **params, ticket=prompt["ticket"], confirm=True)
    with pytest.raises(ValueError, match="过期"):
        app.call("boardprepare", **params)
    assert not app.board.pending


def test_failed_read_without_raw_data_is_recorded(tmp_path, monkeypatch):
    app = Console(tmp_path, board=client(tmp_path / "board"))
    params = dict(task="probe", expected=app.call("boardstatus")["identity"])
    ticket = app.call("boardprepare", **params)["ticket"]
    monkeypatch.setattr(Board, "endpoint", Mock(side_effect=OSError("模拟设备不可用")))
    out = app.call("boardrun", **params, ticket=ticket, confirm=True)
    assert out["result"] == "FAIL" and out["actual"] == {} and out["raw"] == []
    saved = tmp_path / "runs/board-diagnostics" / out["file"]
    assert json.loads(saved.read_bytes()) == out


def test_no_hat_returns_simulated_failure(tmp_path):
    app = Console(tmp_path, board=client(tmp_path / "board", "no-hat"))
    status = app.call("boardstatus")
    assert status["issues"] and status["scenario"] == "no-hat"
    params = dict(task="probe", expected=status["identity"])
    ticket = app.call("boardprepare", **params)["ticket"]
    result = app.call("boardrun", **params, ticket=ticket, confirm=True)
    assert result["result"] == "FAIL" and result["simulation"]
    assert app.call("journal")["rows"][-1]["result"] == "FAIL"
    assert not (tmp_path / "local").exists()
