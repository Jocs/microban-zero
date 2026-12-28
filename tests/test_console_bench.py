"""Private, temporary synthetic fixtures only. Exercise the console through the real CLI parsers."""

import io
import json
import os
from contextlib import nullcontext, redirect_stderr, redirect_stdout

import numpy as np
import pytest
from test_diagnostics import I2C, Clock, FixturePolicy, Serial, synthetic
from test_diagnostics import calibrated as calibrated

from mb import diagnostics
from mb.__main__ import main
from mb.console import bench, profiles
from mb.console.server import Console
from mb.diagnostics import calibration, feetech, imu, shadow
from mb.records import metadata, save
from training.export import export


def test_console_scope_parity_and_atomic_revisions(tmp_path, monkeypatch):
    app = Console(tmp_path)
    blank = app.call("profile", unit="temporary")
    assert not blank["saved"] and blank["record"] == calibration.template()
    assert [len(r["issues"]) for r in blank["audits"].values()] == [5, 9, 15, 23]
    for scope, audit in blank["audits"].items():
        assert audit == calibration.audit(calibration.template(), scope)
    name = "left_ankle_pitch"
    values = synthetic()["joints"][name]
    args = dict(
        unit="temporary", expected=blank["revision"], section=name, fields=values, review=True
    )
    preview = app.call("edit", **args)
    path = app.profiles.base("temporary") / "draft.json"
    assert not path.exists() and preview["diff"]
    saved = app.call("edit", **args, commit=True)
    assert preview["revision"] == saved["revision"] and saved["verified"] == [15]
    assert not saved["record"]["motion_enabled"]
    assert saved["record"]["joints"]["head"]["zero_tick"] is None
    with pytest.raises(ValueError, match="其他窗口"):
        app.call("edit", **args, commit=True)
    args.update(expected=saved["revision"], fields={"fixture_tick": 2113}, review=False)
    original = path.read_bytes()
    replace = os.replace

    def fail_if_draft(src, dst):
        if dst == path:
            raise OSError("disk full")
        replace(src, dst)

    with monkeypatch.context() as m:
        m.setattr(os, "replace", fail_if_draft)
        with pytest.raises(OSError, match="disk full"):
            app.call("edit", **args, commit=True)
    assert path.read_bytes() == original
    wrong = app.call("edit", **args, commit=True)
    assert not wrong["verified"] and wrong["record"]["joints"][name]["verified_by"] is None
    assert any("方向" in issue for issue in wrong["audits"]["left_ankle"]["issues"])
    recovered = app.call(
        "edit",
        unit="temporary",
        expected=wrong["revision"],
        section="restore",
        fields=saved["revision"],
        commit=True,
    )
    assert recovered["audits"] == saved["audits"] and path.read_bytes() == original


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("sign", 1),
        ("zero_tick", 4096),
        ("lower_rad", 0.5),
        ("fixture_rad", 0),
        ("verified_by", None),
    ],
)
def test_unsigned_invalid_calibration_cannot_pass(tmp_path, field, bad):
    app = Console(tmp_path)
    axis = "left_ankle_pitch"
    entry = synthetic()["joints"][axis]
    entry[field] = bad
    saved = app.profiles.edit(
        "unit", profiles.revision(calibration.template()), axis, entry, review=True, commit=True
    )
    assert not saved["verified"]
    assert any(axis in v for v in saved["audits"]["left_ankle"]["issues"])
    with pytest.raises(ValueError, match="未通过"):
        app.profiles.sign("unit", saved["revision"], "left_ankle")


@pytest.mark.parametrize(
    "unit", ["../../x", "/tmp", "assets", "lab", "Lab", "TRAINING", "a/b", "..", ".ssh", ""]
)
def test_profile_path_guards(tmp_path, unit):
    with pytest.raises(ValueError):
        Console(tmp_path).call("profile", unit=unit)


@pytest.mark.parametrize(
    ("section", "fields"),
    [
        ("head", {"verified_by": {"nested": True}}),
        ("head", {"map_verified": "false"}),
        ("imu", {"rotation_body_from_imu": [1, 2, 3]}),
        ("identity", {"sync_read_verified": 1}),
    ],
)
def test_malformed_fields_do_not_poison_a_draft(tmp_path, section, fields):
    app = Console(tmp_path)
    original = app.call("profile", unit="test")
    with pytest.raises(ValueError, match="字段"):
        app.call(
            "edit",
            unit="test",
            expected=original["revision"],
            section=section,
            fields=fields,
            review=True,
            commit=True,
        )
    assert app.call("profile", unit="test") == original


def test_forbidden_writes_and_symlinks(tmp_path):
    app = Console(tmp_path)
    path = tmp_path / "local/unit"
    path.mkdir(parents=True)
    rev = app.profiles.view("unit")["revision"]
    for fields in (
        {"motion_enabled": True},
        {"hat_board": "../other.json"},
        {"source": "mock"},
        {"port": "--help"},
    ):
        with pytest.raises(ValueError):
            app.profiles.edit("unit", rev, "identity", fields, commit=True)
    (path / "draft.json").symlink_to(tmp_path / "elsewhere.json")
    with pytest.raises(ValueError, match="符号链接"):
        app.profiles.edit("unit", rev, "head", dict(id=51), commit=True)
    assert not (tmp_path / "elsewhere.json").exists()


@pytest.fixture
def hardware(tmp_path, monkeypatch, calibrated):
    app = Console(tmp_path, bench=True)
    directory = app.profiles.base("fixture")
    directory.mkdir(parents=True)
    (tmp_path / "hat").rename(directory / "hat")
    save(directory / "calibration.json", calibrated)
    chip = I2C()
    serial = Serial()
    monkeypatch.setattr(bench, "doctor", lambda *args: {"issues": []})
    monkeypatch.setattr(diagnostics, "serial_port", lambda port: nullcontext(serial))
    monkeypatch.setattr(diagnostics, "i2c", lambda bus: nullcontext(chip))

    def invoke(*args, timeout=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(map(str, args)))
        if code == 1:
            raise ValueError(err.getvalue())
        return json.loads(out.getvalue())

    monkeypatch.setattr(bench, "invoke", invoke)
    return (
        app,
        chip,
        serial,
        dict(unit="fixture", expected=profiles.revision(calibrated)),
    )


def confirmed(app, **request):
    prompt = app.call("benchprepare", **request)
    return app.call("bench", ticket=prompt["ticket"], confirm=True, **request)


def test_unified_one_time_diagnostic(hardware, tmp_path, monkeypatch):
    restricted, chip, serial, args = hardware
    app = Console(tmp_path)
    request = dict(args, task="probe")
    try:
        for task in bench.DEVICE_TASKS:
            with pytest.raises(ValueError, match="未授权"):
                app.call("bench", **args, task=task, confirm=True)
        prompt = app.call("benchprepare", **request)
        ticket = prompt["ticket"]
        assert prompt["expires_in"] == 60 and not chip.reads and not serial.tx
        assert ticket not in str(app.call("config")) + str(app.call("journal"))
        with pytest.raises(ValueError, match="未授权"):
            restricted.call("bench", **request, ticket=ticket, confirm=True)
        with pytest.raises(ValueError, match="未授权"):
            app.call("bench", **request, ticket="incorrect", confirm=True)
        assert not chip.reads and not chip.writes
        assert app.call("bench", **request, ticket=ticket, confirm=True)["matches_bmi088"]
        assert chip.reads and not chip.writes
        count = len(chip.reads)
        with pytest.raises(ValueError, match="未授权"):
            app.call("bench", **request, ticket=ticket, confirm=True)
        assert len(chip.reads) == count
        monkeypatch.setattr(bench, "CONFIRM_SECONDS", 0)
        with pytest.raises(ValueError, match="已过期"):
            confirmed(app, **request)
        assert len(chip.reads) == count
    finally:
        app.close()


def test_confirmed_device_operation_blocks_training_across_consoles(
    hardware, tmp_path, monkeypatch
):
    _, chip, serial, args = hardware
    app, other = Console(tmp_path), Console(tmp_path)

    def check_lock(*_):
        for console in (app, other):
            with pytest.raises(ValueError, match="已有任务"):
                console.call(
                    "labstart",
                    request_id="9" * 32,
                    task="trial",
                    clip=dict(id="sample", version=1),
                    confirm=True,
                )
            with pytest.raises(ValueError, match="已有任务"):
                console.call("start")
        return {"matches_bmi088": True}

    monkeypatch.setattr(bench, "invoke", check_lock)
    try:
        assert confirmed(app, task="probe", **args)["matches_bmi088"]
        assert not chip.reads and not serial.tx and not app.lab.folder.exists()
        assert other.call("benchprepare", task="probe", **args)["ticket"]
    finally:
        app.close()
        other.close()


@pytest.mark.parametrize(
    "change",
    [
        dict(confirm=1),
        dict(confirm=False),
        dict(task="probe"),
        dict(ids=[16]),
        dict(unit="different"),
        dict(expected="stale"),
    ],
)
def test_device_confirmation_binds_every_field(hardware, change):
    app, chip, serial, args = hardware
    request = dict(args, task="inspect", ids=[15])
    ticket = app.call("benchprepare", **request)["ticket"]
    with pytest.raises(ValueError, match="未授权"):
        app.call("bench", ticket=ticket, **(dict(request, confirm=True) | change))
    with pytest.raises(ValueError, match="未授权"):
        app.call("bench", ticket=ticket, **request, confirm=True)
    assert not serial.tx and not chip.reads and not chip.writes


def test_recheck_revision_after_device_confirmation(hardware):
    app, chip, serial, args = hardware
    ticket = app.call("benchprepare", task="probe", **args)["ticket"]
    app.profiles.edit("fixture", args["expected"], "identity", {"bus": None}, commit=True)
    with pytest.raises(ValueError, match="档案已变化"):
        app.call("bench", task="probe", **args, ticket=ticket, confirm=True)
    assert not chip.reads and not chip.writes and not serial.tx


def test_board_binding_and_dependency_invalidation(hardware):
    app, chip, _, args = hardware
    result = app.call("bench", task="board", **args)
    assert result["result"] == "MATCH" and not chip.reads
    result = confirmed(app, task="identify", **args)
    assert result["chip_ids"] == imu.CHIP_IDS and not chip.writes
    assert len(result["hat_evidence_sha256"]) == 64
    signed = app.profiles.sign("fixture", args["expected"], "all")
    assert signed["signed"] == ["all"] and not signed["record"]["motion_enabled"]
    changed = app.profiles.edit(
        "fixture", args["expected"], "identity", dict(hat_unit="other"), commit=True
    )
    assert not changed["signed"] and not changed["record"]["imu"]["verified_by"]
    assert not changed["audits"]["all"]["whole_body_audit"]


def test_restored_review_needs_fresh_confirmation(hardware):
    app, chip, serial, args = hardware
    original = args["expected"]
    app.profiles.sign("fixture", original, "all")
    signed = app.profiles.sign("fixture", original, "left_ankle")
    assert set(signed["signed"]) == {"all", "left_ankle"}
    changed = app.profiles.edit("fixture", original, "head", dict(id=None), commit=True)
    restored = app.profiles.edit("fixture", changed["revision"], "restore", original, commit=True)
    assert restored["revision"] == original and not restored["signed"]
    assert (app.profiles.base("fixture") / f"reviewed-all-{original}.json").is_file()
    with pytest.raises(ValueError, match="整机未复核"):
        confirmed(app, task="shadow", **args)
    assert not chip.writes and not serial.tx
    assert app.profiles.sign("fixture", original, "all")["signed"] == ["all"]


def test_pose_captures_are_bound_to_board(hardware, monkeypatch):
    app, _, _, args = hardware
    monkeypatch.setattr(imu, "time", Clock())
    confirmed(app, task="pose", pose="posz", **args)
    original = app.profiles.view("fixture")
    assert original["poses"] == ["posz"]
    changed = app.profiles.edit("fixture", args["expected"], "head", dict(id=None), commit=True)
    assert changed["poses"] == ["posz"]
    fields = {"hat_unit": "another-board"}
    assert app.profiles.edit("fixture", changed["revision"], "identity", fields)["reset_imu"]
    other = app.profiles.edit("fixture", changed["revision"], "identity", fields, commit=True)
    assert not other["poses"]
    restored = app.profiles.edit(
        "fixture", other["revision"], "restore", original["revision"], commit=True
    )
    assert restored["poses"] == ["posz"]


def test_subassembly_review_never_unlocks_rest(hardware):
    app, _, _, args = hardware
    partial = app.profiles.edit("fixture", args["expected"], "head", dict(id=None), commit=True)
    signed = app.profiles.sign("fixture", partial["revision"], "left_ankle")
    assert not signed["audits"]["left_ankle"]["issues"]
    assert (
        not signed["audits"]["all"]["whole_body_audit"] and not signed["record"]["motion_enabled"]
    )
    with pytest.raises(ValueError, match="整机未复核"):
        confirmed(app, task="shadow", **(args | {"expected": partial["revision"]}))


def test_board_and_live_chip_mismatch_before_initialization(hardware):
    app, chip, serial, args = hardware
    chip.reg[imu.ACC, 0] = 99
    assert not confirmed(app, task="probe", **args)["matches_bmi088"]
    with pytest.raises(ValueError, match="身份不符"):
        confirmed(app, task="static", **args)
    board = app.profiles.base("fixture") / "hat/board.json"
    record = json.loads(board.read_text())
    record["silkscreen"] = "ASE01187-D1"
    save(board, record)
    with pytest.raises(ValueError, match="D1"):
        confirmed(app, task="static", **args)
    assert not chip.writes and not serial.tx


def test_console_read_only_transport_and_unknown_firmware(hardware):
    app, _, serial, args = hardware
    for ids, unique in [([], False), ([15, 15], True), ([15, 16], False), ([0, 88], True)]:
        with pytest.raises(ValueError):
            confirmed(app, task="inspect", ids=ids, unique=unique, **args)
    assert not serial.tx
    out = confirmed(app, task="inspect", ids=[15, 16], unique=True, **args)
    assert out["result"] == "CAPTURED" and [d["id"] for d in out["actual"]] == [15, 16]
    assert all(p[4] in (2, 130) for p in serial.tx)
    run = app.config()["runs"][0]
    page = app.call("history", run=run["id"])
    assert not page["error"]
    assert page["details"]["ids"] == [15, 16] and "q" not in page["frames"][-1]
    assert page["events"][-1]["ids"] == [15, 16]
    serial.fw = 99
    out = confirmed(app, task="inspect", ids=[15], **args)
    assert out["actual"][0]["interpretation"] == "UNVERIFIED"
    serial.truncate = True
    with pytest.raises(ValueError, match="残包"):
        confirmed(app, task="inspect", ids=[15], **args)
    assert any(r["result"] == "FAIL" for r in app.config()["runs"])


def test_shadow_rejects_mock_and_no_default_access(hardware, tmp_path):
    app, chip, serial, args = hardware
    with pytest.raises(ValueError, match="未授权"):
        Console(tmp_path).call("bench", task="probe", confirm=True, **args)
    with pytest.raises(ValueError, match="未授权"):
        app.call("bench", task="probe", confirm=False, **args)
    with pytest.raises(ValueError, match="不支持"):
        app.call("bench", task="write", **args)
    app.profiles.sign("fixture", args["expected"], "all")
    export(app.runs / "training/export/policy")
    policy = app.call("evidence")["policies"][0]
    with pytest.raises(ValueError, match="PPO"):
        confirmed(app, task="shadow", policy=policy["id"], **args)
    assert not chip.reads and not serial.tx


def test_shadow_rejects_changed_policy_before_device_access(hardware, monkeypatch):
    app, chip, serial, args = hardware
    app.profiles.sign("fixture", args["expected"], "all")
    monkeypatch.setattr(bench, "exports", lambda root: [("selected", root)])
    monkeypatch.setattr(
        bench, "check_export", lambda *args: dict(shadow_candidate=True, hash="new")
    )
    with pytest.raises(ValueError, match="策略摘要已变化"):
        confirmed(app, task="shadow", policy="selected", model_sha256="old", **args)
    assert not chip.reads and not serial.tx


def test_multiframe_shadow_feedback_is_reassociated_by_id(tmp_path, calibrated, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(shadow, "time", clock)
    monkeypatch.setattr(imu, "time", clock)
    app = Console(tmp_path)
    rows = []
    transport = feetech.ReadBus(Serial(), lambda packet: rows.append({"raw": packet}))
    shadow.run(calibrated, FixturePolicy(), transport, I2C(), 3, rows.append)
    path = app.runs / "diagnostics/shadow.jsonl"
    save(
        path.with_suffix(".jsonl.summary.json"),
        dict(metadata("hardware-diagnostic", "shadow"), actual=dict(frames=3), result="CAPTURED"),
    )
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    run = app.config()["runs"][0]["id"]
    result = app.call("history", run=run)
    assert not result["error"]
    assert result["raw_count"] == 60 and len(result["frames"]) == 3
    for frame in result["frames"]:
        assert frame["devices"][6]["id"] == 24
        assert frame["devices"][6]["candidate_feedback"]["temperature_c"] == 30
        assert frame["devices"][-1]["id"] == 51
    assert result["packets"][-1]["before"] == 2
    rows.pop(-2)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    damaged = app.call("history", run=run)
    assert damaged["error"] and damaged["frames"][1]["q"] is not None
    assert damaged["frames"][2]["q"] is None


def test_pose_bench_and_reflected_axes(hardware, monkeypatch):
    app, chip, _, args = hardware
    monkeypatch.setattr(imu, "time", Clock())
    out = confirmed(app, task="pose", pose="posz", **args)
    assert out["actual"]["samples"] >= 100 and chip.writes
    root = profiles.pose_folder(app.profiles.base("fixture"), app.profiles.current("fixture"))
    assert (root / "posz.jsonl").is_file()
    with pytest.raises(FileNotFoundError, match="posx"):
        app.call("bench", task="verify", **args)
    for axis, vec in zip("xyz", np.eye(3), strict=True):
        for s, sign in [("pos", 1), ("neg", -1)]:
            accel = vec * sign * (-1 if axis == "y" else 1)
            (root / f"{s}{axis}.jsonl").write_text(
                "".join(
                    json.dumps(
                        dict(
                            received_ns=i * 10000000,
                            valid=True,
                            accel_g=accel.tolist(),
                            gyro_rad_s=[0, 0, 0],
                        )
                    )
                    + "\n"
                    for i in range(101)
                )
            )
    with pytest.raises(ValueError, match="反射"):
        app.call("bench", task="verify", **args)


def test_edit_preview_failure_and_commit_audit_separately(tmp_path):
    app = Console(tmp_path)
    try:
        args = dict(unit="test", section="identity", fields={})
        revision = app.profiles.view("test")["revision"]
        app.call("edit", expected=revision, **args)
        assert not app.call("journal")["rows"]
        with pytest.raises(ValueError):
            app.call("edit", expected="0" * 64, commit=True, **args)
        app.call("edit", expected=revision, commit=True, **args)
        failed, saved = app.call("journal")["rows"]
        assert (failed["code"], failed["result"]) == ("edit", "FAIL")
        assert saved["section"] == "identity" and saved["result"] == "OK"
        assert saved["revision"] == app.profiles.view("test")["revision"]
    finally:
        app.close()
