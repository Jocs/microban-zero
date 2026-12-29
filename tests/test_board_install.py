"""No network or devices. Exercise real staged releases, processes and rollback."""

import errno
import io
import json
import subprocess
import tarfile
from pathlib import Path

import pytest

from board import cli, install, package
from mb.board_client import BoardClient, ssh_args


def bundle(tmp_path, name="first", *, broken=False):
    """Make a second content-addressed test version, optionally failing after selftest."""
    dest = tmp_path / (name + ".tar.gz")
    records = dict(package.contents(True))
    records["build.txt"] = name.encode()
    if broken:
        records["src/mb/board.py"] += b"\n"
        records["src/mb/board.py"] = records["src/mb/board.py"].replace(
            b"def serve(board):", b"def serve(board):\n    raise RuntimeError('startup failed')"
        )
    with tarfile.open(dest, "w:gz") as tar:
        import hashlib

        manifest = dict(
            schema="mb.board.v1",
            version=name,
            target="simulation",
            files={k: hashlib.sha256(v).hexdigest() for k, v in records.items()},
        )
        for key, data in records.items():
            package.add(tar, key, data)
        package.add(tar, "manifest.json", json.dumps(manifest).encode())
    return dict(package=str(dest), sha256=install.digest(dest))


@pytest.fixture
def sim(tmp_path):
    root = tmp_path / "board with spaces"
    cfg = cli.config(None, True, "healthy", None, None)
    options = dict(config=cfg)
    assert cli.invoke("provision", options, sim=root)["config"] == cfg
    assert not cli.invoke("provision", options, sim=root)["motion_enabled"]
    try:
        yield root
    finally:
        cli.invoke("stop", {}, sim=root)


def test_upgrade_and_rollback_restore_original_without_reusing_session(sim, tmp_path):
    original = cli.invoke("deploy", bundle(tmp_path), sim=sim)
    assert original["selftest"]["max_error"] == 0
    client = BoardClient(simulation=sim)
    ticket = client.call(dict(op="prepare", task="probe"))
    sentinel = sim / "state" / "operator-notes.txt"
    sentinel.write_text("preserve")
    before = (sim / "config.json").read_bytes()
    second = cli.invoke("deploy", bundle(tmp_path, "second"), sim=sim)
    assert second["version"] == "second" and second["release_id"] != original["release_id"]
    assert second["state"] == "DISARMED"
    restored = cli.invoke("rollback", {}, sim=sim)
    assert restored["release_id"] == original["release_id"]
    assert not restored["motion_enabled"]
    with pytest.raises(ValueError, match="确认"):
        client.call(dict(op="run", task="probe", ticket=ticket["ticket"], confirm=True))
    assert sentinel.read_text() == "preserve"
    assert before == (sim / "config.json").read_bytes()
    assert cli.invoke("logs", {}, sim=sim)["service"]["pid"] == restored["pid"]
    cli.invoke("stop", {}, sim=sim)
    with pytest.raises(ValueError):
        client.call({"op": "status"})


def test_auto_restore_after_failed_daemon_start(sim, tmp_path):
    old = cli.invoke("deploy", bundle(tmp_path), sim=sim)
    with pytest.raises(ValueError):
        cli.invoke("deploy", bundle(tmp_path, "bad", broken=True), sim=sim)
    now = install.rpc(sim)
    assert now["release_id"] == old["release_id"] and now["pid"] != old["pid"]
    assert now["state"] == "DISARMED"
    assert install.linked(sim, "current").name == old["release_id"]
    assert "startup failed" in (sim / "state/service.log").read_text()


def test_sim_switch_is_transactional(tmp_path, monkeypatch):
    root = tmp_path / "sim"

    def launch(archive, scenario):
        argv = ["board", "sim", "--sim", str(root), "--package", archive, "--scenario", scenario]
        monkeypatch.setattr(cli.sys, "argv", argv)
        return cli.main()

    first = bundle(tmp_path)["package"]
    assert launch(first, "no-hat") == 0
    try:
        before = (root / "config.json").read_bytes()
        old = install.rpc(root)
        assert launch(str(tmp_path / "missing.tar.gz"), "healthy") == 1
        assert install.rpc(root)["pid"] == old["pid"]
        assert launch(bundle(tmp_path, "bad", broken=True)["package"], "healthy") == 1
        restored = install.rpc(root)
        assert restored["release_id"] == old["release_id"]
        assert restored["scenario"] == "no-hat"
        assert (root / "config.json").read_bytes() == before
        assert launch(first, "healthy") == 0
        assert install.rpc(root)["scenario"] == "healthy"
    finally:
        cli.invoke("stop", {}, sim=root)


def test_link_allocation_failure_does_not_stop_service(sim, tmp_path, monkeypatch):
    old = cli.invoke("deploy", bundle(tmp_path), sim=sim)

    def no_space(*args):
        raise OSError(errno.ENOSPC, "disk full")

    monkeypatch.setattr(Path, "symlink_to", no_space)
    with pytest.raises(OSError, match="disk full"):
        install.apply(sim, True, "deploy", bundle(tmp_path, "second"))
    assert install.rpc(sim)["pid"] == old["pid"]
    assert install.linked(sim, "current").name == old["release_id"]


@pytest.mark.parametrize("failed_link", ["current", "previous"])
def test_failed_link_swap_restores_running_version(sim, tmp_path, monkeypatch, failed_link):
    old = cli.invoke("deploy", bundle(tmp_path), sim=sim)
    replace = Path.replace

    def fail_swap(path, dest):
        if dest == sim / failed_link:
            raise OSError(errno.ENOSPC, "disk full")
        return replace(path, dest)

    monkeypatch.setattr(Path, "replace", fail_swap)
    with pytest.raises(OSError, match="disk full"):
        install.apply(sim, True, "deploy", bundle(tmp_path, "second"))
    assert install.rpc(sim)["release_id"] == old["release_id"]
    assert install.linked(sim, "current").name == old["release_id"]
    assert install.linked(sim, "previous") is None


def test_bad_upload_disk_full_and_damaged_previous(sim, tmp_path, monkeypatch):
    a, b = bundle(tmp_path), bundle(tmp_path, "second")
    cli.invoke("deploy", a, sim=sim)
    working = cli.invoke("deploy", b, sim=sim)
    archive = Path(a["package"])
    archive.write_bytes(archive.read_bytes()[:500])
    with pytest.raises(ValueError, match="传输"):
        install.apply(sim, True, "deploy", a)
    with pytest.raises((EOFError, tarfile.ReadError)):
        install.stage(sim, archive, install.digest(archive), True)
    (install.linked(sim, "previous") / "src/mb/board.py").write_bytes(b"modified")
    with pytest.raises(ValueError, match="校验"):
        install.apply(sim, True, "rollback", {})

    def no_space(*args):
        raise OSError(errno.ENOSPC, "disk full")

    monkeypatch.setattr(install.shutil, "copyfileobj", no_space)
    with pytest.raises(OSError, match="disk full"):
        install.apply(sim, True, "deploy", b)
    assert install.rpc(sim)["pid"] == working["pid"]
    assert len(list((sim / "releases").iterdir())) == 2


def test_provision_refuses_unrelated_directory_with_similar_config(tmp_path):
    cfg = cli.config(None, True, "healthy", None, None)
    original = json.dumps(cfg | {"schema": "something.else"}).encode()
    (tmp_path / "config.json").write_bytes(original)
    with pytest.raises(ValueError, match="配置"):
        install.apply(tmp_path, True, "provision", dict(config=cfg))
    assert (tmp_path / "config.json").read_bytes() == original
    assert not (tmp_path / "state").exists()


def test_install_target_mismatch_lock_and_interrupted_init(tmp_path):
    root = tmp_path / "retry"
    cfg = cli.config(None, True, None, None, None)
    for bus in ("not-a-device", "/dev/i2c-３"):
        with pytest.raises(ValueError, match="设备节点"):
            install.apply(root, True, "provision", dict(config=cfg | {"bus": bus}))
    install.apply(root, True, "provision", dict(config=cfg))
    artifact = Path(bundle(tmp_path)["package"])
    with pytest.raises(ValueError, match="目标"):
        install.stage(root, artifact, install.digest(artifact), False)
    with install.exclusive(root), pytest.raises(ValueError, match="另一项"):
        install.apply(root, True, "rollback", {})
    with pytest.raises(ValueError, match="上一版"):
        install.apply(root, True, "rollback", {})
    with pytest.raises(ValueError, match="配置"):
        install.apply(root, True, "provision", dict(config=cfg | {"scenario": "real"}))
    assert install.linked(root, "current") is None
    with pytest.raises(ValueError, match="独立"):
        install.apply(tmp_path, True, "provision", dict(config=cfg))


@pytest.mark.parametrize(
    ("filename", "kind"),
    [
        ("../escape", tarfile.REGTYPE),
        ("/tmp/absolute", tarfile.REGTYPE),
        ("link", tarfile.SYMTYPE),
        ("hardlink", tarfile.LNKTYPE),
    ],
)
def test_reject_unsafe_members(sim, tmp_path, filename, kind):
    dest = tmp_path / "bad.tar.gz"
    with tarfile.open(dest, "w:gz") as tar:
        member = tarfile.TarInfo(filename)
        member.type = kind
        tar.addfile(member, io.BytesIO())
    with pytest.raises(ValueError):
        install.stage(sim, dest, install.digest(dest), True)
    assert not list((sim / "releases").iterdir())


def test_boot_config_is_idempotent():
    original = "rootdev=UUID=test\noverlays=old\nextraargs=quiet\n"
    options = ["i2c-example", "uart-example"]
    merged = install.overlay_plan(original, options)
    assert merged == original.replace("old", "old i2c-example uart-example")
    assert install.overlay_plan(merged, options) == merged
    for text in ("", "overlays=one\noverlays=two", "overlays=old # comment"):
        with pytest.raises(ValueError):
            install.overlay_plan(text, options)
    with pytest.raises(ValueError):
        install.overlay_plan(original, ["one\nrootdev=bad"])


@pytest.mark.parametrize(
    "host", ["", "-oProxyCommand=bad", "alias:22", "robot a", "a;uname", "a@a@a"]
)
def test_reject_ambiguous_ssh_destinations(host):
    with pytest.raises(ValueError):
        ssh_args(host)


def test_ssh_uses_only_fixed_command_and_supplies_no_devices_by_default(monkeypatch):
    cfg = cli.config("robot-01", False, None, None, None)
    assert cfg["scenario"] == "real" and cfg["bus"] is cfg["port"] is None
    command = BoardClient(host="robot@zero.local")

    def check(argv, **kwargs):
        assert "StrictHostKeyChecking=yes" in argv and "BatchMode=yes" in argv
        assert argv[-2] == "robot@zero.local" and "mb.board rpc" in argv[-1]
        assert json.loads(kwargs["input"]) == {"op": "status"}
        return subprocess.CompletedProcess(argv, 0, b'{"simulation":true,"motion_enabled":false}')

    monkeypatch.setattr(subprocess, "run", check)
    with pytest.raises(ValueError, match="来源"):
        command.call(dict(op="status"))
    with pytest.raises(ValueError, match="只读"):
        command.call(dict(op="shutdown"))
