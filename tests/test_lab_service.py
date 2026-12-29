"""Adversarial local inputs and lifecycle tests for the existing console service."""

import errno
import gzip
import io
import json
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from http.client import HTTPConnection
from types import SimpleNamespace

import numpy as np
import pytest

from mb.console import lab
from mb.console.server import Console, server
from mb.joints import JOINTS, NAMES
from mb.policy import physics_identity
from training.lab import environment, state
from training.lab.checkpoints import approved, contract, load_actor
from training.lab.clips import checked, template, validate_import
from training.lab.spec import manifest, parameters
from training.lab.storage import atomic, encode, episode, read, write, write_episode


def uid():
    return uuid.uuid4().hex


@pytest.mark.parametrize(
    ("flags", "route"),
    [([], "/"), (["--lab"], "/#lab"), (["--bench"], "/#bench"), (["--read-only"], "/")],
)
def test_default_console_port_and_route(monkeypatch, tmp_path, capsys, flags, route):
    from mb.__main__ import main
    from mb.console import server as service

    calls = []

    def bind(port, **kwargs):
        calls.append(port)
        if port == 7819:
            raise OSError(errno.EADDRINUSE, "already in use")
        assert port == 0
        listener = server(0, tmp_path, **kwargs)
        listener.serve_forever = lambda: None
        return listener

    monkeypatch.setattr(service, "server", bind)
    monkeypatch.setattr(service.signal, "signal", lambda *_: None)
    main(["console", *flags])
    out = capsys.readouterr().out
    assert "7819 已在使用" in out and f"{route} · Ctrl+C" in out and calls == [7819, 0]
    calls.clear()
    assert main(["console", *flags, "--port", "7819"]) == 1
    assert calls == [7819]


@pytest.fixture()
def app(tmp_path):
    service = Console(tmp_path, lab=True)
    try:
        yield service
    finally:
        service.close()


def test_draft_conflict_and_immutable_recovery(app):
    sample = app.call("labclip", id="sample")
    clip = sample["clip"]
    first = app.call("labsave", clip=clip, parent=dict(id="sample", version=1))
    ident = first["id"]
    assert first["version"] == 1 and first["expected"] == first["revision"]
    fast = deepcopy(clip)
    fast["keys"][2]["frame"] = 26
    draft = app.call("labsave", id=ident, clip=fast, expected=first["expected"], draft=True)
    with pytest.raises(ValueError, match="冲突"):
        app.call("labsave", id=ident, clip=clip, expected=first["expected"])
    with pytest.raises(ValueError, match="第 26 帧.*ID.*过快"):
        app.call("labsave", id=ident, clip=fast, expected=draft["expected"])
    assert app.call("labclip", id=ident, draft=True)["clip"] == fast
    assert app.call("labclip", id=ident, version=1)["clip"] == clip
    changed = deepcopy(clip)
    changed["keys"][3]["frame"] = 95
    second = app.call("labsave", id=ident, clip=changed, expected=draft["expected"])
    old = app.call("labclip", id=ident, version=1)
    third = app.call(
        "labsave",
        id=ident,
        clip=old["clip"],
        expected=old["expected"],
        parent=dict(id=ident, version=1),
    )
    assert third["version"] == 3 and second["sha256"] != third["sha256"] == first["sha256"]
    assert app.call("labclip", id=ident, version=2)["clip"] == changed
    assert app.call("lablist", kind="clips", search="浅蹲")["total"] == 1
    with pytest.raises(ValueError, match="只读"):
        app.call("labsave", id="sample", expected="sample", clip=clip)
    assert app.call("labclip", id="sample") == sample


def test_training_menu_uses_the_published_clip_not_its_newer_draft(app):
    clip = template()["clip"]
    first = app.call("labsave", clip=clip)
    newer = deepcopy(clip)
    newer["name"] = "尚未发布的动作"
    newer["keys"][-1]["frame"] = newer["end_frame"] = 160
    app.call("labsave", clip=newer, id=first["id"], expected=first["expected"], draft=True)
    app.call("labsave", clip=newer, draft=True)
    assert app.call("lablist", kind="clips", search=newer["name"])["total"] == 2
    (item,) = app.call("lablist", kind="published")["items"]
    assert item["name"] == clip["name"] and item["end_frame"] == clip["end_frame"]
    assert item["sha256"] == first["sha256"] and item["version"] == 1
    assert not item["draft"] and "clip" not in item


def test_opening_a_published_version_cannot_discard_an_unseen_draft(app):
    original = app.call("labsave", clip=template()["clip"])
    ident = original["id"]
    edited = dict(original["clip"], name="保留我的草稿")
    draft = app.call("labsave", id=ident, expected=original["expected"], clip=edited, draft=True)
    opened = app.call("labclip", id=ident, version=1)
    for auto in (True, False):
        with pytest.raises(ValueError, match="冲突"):
            app.call(
                "labsave", id=ident, expected=opened["expected"], clip=opened["clip"], draft=auto
            )
    assert opened["unseen_draft"]
    assert app.call("labclip", id=ident, draft=True)["clip"] == edited
    assert app.call("labsave", id=ident, expected=draft["expected"], clip=edited)["version"] == 2


@pytest.mark.parametrize(
    "malformed",
    [
        '{"schema":1,"schema":2}',
        '{"keys":[NaN]}',
        '{"keys":[Infinity]}',
        '{"keys":[1e500]}',
        "{",
        "[]",
        "{}",
        '{"path":"../"}',
    ],
)
def test_invalid_json(app, malformed):
    with pytest.raises(ValueError):
        app.call("labimport", raw=malformed)


@pytest.mark.parametrize(
    "field", ["model", "cad_sha256", "xml_sha256", "asset_sha256", "joint_sha256"]
)
def test_no_implicit_asset_upgrade(app, field):
    clip = template()["clip"]
    clip["physics"][field] = "XL330"
    with pytest.raises(ValueError):
        app.call("labsave", clip=clip, draft=True)
    with pytest.raises(ValueError):
        app.call("labimport", raw=json.dumps(clip))


def test_invalid_key_and_axis_contract(app):
    original = template()["clip"]
    assert validate_import(json.dumps(original), physics_identity()) == original
    mutations = [
        lambda c: c.update(schema="mb.lab.v3"),
        lambda c: c.update(extra="x"),
        lambda c: c.update(hz=60),
        lambda c: c.update(end_frame=150.0),
        lambda c: c.update(joint_order=list(reversed(NAMES))),
        lambda c: c["keys"][0].update(frame=False),
        lambda c: c["keys"][1].update(frame=65),
        lambda c: c["keys"][3].update(frame=64),
        lambda c: c["keys"][1].update(q_rad=[True] * 19),
        lambda c: c["keys"][1].update(q_rad=[0] * 18),
        lambda c: c["keys"][0].update(q_rad=[0.01] * 19),
        lambda c: c["keys"][-1].update(frame=149),
        lambda c: c.update(name=" " * 4),
    ]
    for mutate in mutations:
        c = deepcopy(original)
        mutate(c)
        with pytest.raises(ValueError):
            app.call("labsave", clip=c)
    c = deepcopy(original)
    c["keys"][1]["q_rad"][0] = JOINTS[0].upper + 1
    with pytest.raises(ValueError, match="帧.*ID"):
        app.call("labsave", clip=c)
    for k in c["keys"]:
        k["q_rad"] = [0] * 19
    for head in (0, 0.05):
        c["keys"][1]["q_rad"][-1] = head
        checked(c)
        with pytest.raises(ValueError, match="纯头部"):
            checked(c, tracking=True)


@pytest.mark.parametrize("flags", [dict(bench=True), dict(read_only=True)])
def test_access_modes(tmp_path, flags):
    other = Console(tmp_path, **flags)
    for op in lab.PRIVATE:
        with pytest.raises(PermissionError):
            other.call(op)
    with pytest.raises(PermissionError):
        other.call("lablist", kind="clips")
    with pytest.raises(PermissionError):
        other.call("lablist", kind="published")
    assert not other.call("labinfo")["enabled"]
    assert other.call("lablist")["total"] == 0
    with pytest.raises(ValueError, match="互斥"):
        Console(tmp_path, lab=True, **flags)
    other.close()


def test_missing_environment_and_no_hardware(app, monkeypatch):
    def forbid(*args, **kw):
        pytest.fail("Lab attempted a hardware or profile operation")

    monkeypatch.setattr(app.profiles, "units", forbid)
    monkeypatch.setattr(app.bench, "run", forbid)
    monkeypatch.setattr(environment, "ready", lambda: False)
    for op in ("units", "profile", "bench", "benchprepare", "sign", "edit"):
        with pytest.raises(PermissionError):
            app.call(op)
    assert not app.call("config")["bench"]
    assert not app.call("labinfo")["training"]
    with pytest.raises(ValueError, match="make lab-setup"):
        app.call("labstart", request_id=uid(), confirm=True, task="stand")
    assert app.call("labsave", clip=template()["clip"])["version"] == 1


def test_unified_console_keeps_lab_jobs_separate_from_profiles(tmp_path, monkeypatch):
    app = Console(tmp_path)
    try:
        p = app.call("profile", unit="robot-01")
        edit = dict(
            unit=p["unit"], expected=p["revision"], section="identity", fields={}, commit=True
        )
        app.call("edit", **edit)
        assert app.call("units") == ["robot-01"]
        draft = tmp_path / "local/robot-01/draft.json"
        before = draft.read_bytes()

        def forbid(*args, **kwargs):
            pytest.fail("Training must not enumerate profiles or access a device")

        for target, name in (
            (app.profiles, "units"),
            (app.profiles, "current"),
            (app.bench, "run"),
        ):
            monkeypatch.setattr(target, name, forbid)
        assert app.call("config")["lab"] and app.call("labinfo")["enabled"]
        sample = app.call("labsave", clip=template()["clip"])
        job = app.call(
            "labstart",
            request_id=uid(),
            task="trial",
            confirm=True,
            clip=dict(id=sample["id"], version=1),
        )
        for op in ("start", "edit", "sign", "benchprepare", "bench"):
            with pytest.raises(ValueError, match="已有任务"):
                app.call(op, **(edit if op == "edit" else {}))
        app.lab.thread.join(12)
        assert app.call("labstatus", run_id=job["run_id"])["state"] == "completed"
        assert draft.read_bytes() == before
    finally:
        app.close()


def test_job_validation_and_budget(app):
    for options in [
        {"budget": "arbitrary"},
        {"envs": False},
        {"workers": 9},
        {"seed": -1},
        {"seed": True},
        {"lr": float("nan")},
        {"lr": 0.01},
        {"save_every": 1},
        {"domain": "script"},
        {"command": "anything"},
        {"workers": 4, "envs": 3},
    ]:
        with pytest.raises(ValueError):
            parameters("track", options)
    assert parameters("track", {})["samples"] == 98304
    assert parameters("stand", dict(budget="long"))["samples"] == 999936
    assert parameters("velocity", dict(budget="quick", envs=3))["samples"] == 144
    for task in ("export", "short", "full", "zero", "retest", "other", "trial"):
        with pytest.raises(ValueError):
            app.call("labstart", task=task, confirm=True, request_id=uid())
    with pytest.raises(ValueError):
        app.call("lablist", limit=101)
    with pytest.raises(ValueError):
        app.call("labreplay", run_id=uid(), eval_id="fake", limit=251)
    with pytest.raises(ValueError):
        app.call(
            "labstart",
            request_id=uid(),
            confirm=True,
            task="trial",
            clip=dict(id="sample", version=None),
        )


def test_symlinks_and_unknown_paths(app, tmp_path):
    target = tmp_path / "foreign"
    target.mkdir()
    path = app.lab.folder
    path.mkdir(parents=True)
    ident = uid()
    (path / ident).symlink_to(target)
    for value in (ident, "../a", "/tmp/xyz", "", "x" * 32, "0" * 31 + "\n"):
        with pytest.raises(ValueError):
            app.call("labstatus", run_id=value)
        with pytest.raises(ValueError):
            app.call("lablive", run_id=value)
    directory = tmp_path / "local/lab"
    directory.mkdir(parents=True)
    (directory / "clips").symlink_to(target)
    with pytest.raises(ValueError):
        app.call("labsave", clip=template()["clip"])
    with pytest.raises(ValueError):
        app.call("labimport", raw="{}", path="/tmp/z")
    assert not list(target.iterdir())


@pytest.mark.parametrize("lab_only", [True, False])
def test_http_token_origin_and_limits(tmp_path, lab_only):
    with server(0, tmp_path, lab=lab_only) as http:
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{http.server_port}"

        # Reuse the client as a browser would after a rejected operation.
        client = HTTPConnection("127.0.0.1", http.server_port, timeout=4)

        def send(op, body=b"{}", **headers):
            client.request(
                "POST",
                "/api/" + op,
                body,
                headers={
                    "Content-Type": "application/json",
                    "Origin": url,
                    "X-MB-Token": http.app.token,
                    **headers,
                },
            )
            response = client.getresponse()
            assert response.will_close == (response.status >= 400)
            return response.status, response.read()

        try:
            assert send("labinfo")[0] == 200
            assert send("labinfo", Origin="http://other.invalid")[0] == 403
            assert send("labinfo", Host="remote.invalid")[0] == 403
            assert send("lablist", **{"X-MB-Token": "invalid"})[0] == 403
            assert send("benchprepare", Origin="http://other.invalid")[0] == 403
            assert send("bench", **{"X-MB-Token": "invalid"})[0] == 403
            assert send("units")[0] == (403 if lab_only else 200)
            assert send("labinfo", **{"Content-Type": "text/plain"})[0] == 400
            assert send("labstart", b" " * 32769)[0] == 413
            assert send("lab/start")[0] == 400
            assert send("lablist", b'{"limit":1,"limit":2}')[0] == 400
            assert send("lablist", b'{"limit":true}')[0] == 400
            assert send("labstart", b'{"task":"trial","command":"shell"}')[0] == 400
            assert not http.app.lab.folder.exists()
        finally:
            client.close()
            http.shutdown()
            thread.join(3)


def test_two_tabs_and_other_ports_hold_one_job_and_release_after_crash(app, tmp_path):
    other = Console(tmp_path, lab=True)
    plain = Console(tmp_path)
    bench = Console(tmp_path, bench=True)
    args = dict(request_id=uid(), task="trial", confirm=True, clip=dict(id="sample", version=1))
    try:
        with ThreadPoolExecutor(2) as pool:
            rows = list(pool.map(lambda _: app.call("labstart", **args), range(2)))
        assert rows[0]["run_id"] == rows[1]["run_id"] == other.call("labactive")["run_id"]
        assert app.call("lablist")["total"] == 1
        with pytest.raises(ValueError, match="重复请求"):
            app.call("labstart", **dict(args, options=dict(seed=10)))
        with pytest.raises(ValueError, match="已有任务"):
            other.call("labstart", **dict(args, request_id=uid()))
        with pytest.raises(ValueError, match="已有任务"):
            plain.call("start")
        with pytest.raises(ValueError, match="已有任务"):
            bench.call("bench", task="probe")
        app.lab.child.kill()
        app.lab.thread.join(6)
        assert not app.lab.thread.is_alive()
        s = app.call("labstatus", run_id=rows[0]["run_id"])
        assert s["state"] == "failed" and not s["complete_evidence"]
        plain.call("start")
        with pytest.raises(ValueError, match="已有任务"):
            other.call("labstart", **dict(args, request_id=uid()))
        plain.live.close()
        assert not plain.live.running
    finally:
        plain.close()
        bench.close()
        other.close()


def test_closing_live_session_cannot_bypass_workspace_lock(tmp_path, monkeypatch):
    app = Console(tmp_path, bench=True)
    # A live worker may finish between the lock decision and dispatch.
    checks = iter([True, False])
    monkeypatch.setattr(type(app.live), "running", property(lambda _: next(checks)))
    monkeypatch.setattr(app.bench, "run", lambda **_: pytest.fail("unlocked bench operation"))
    try:
        with pytest.raises(ValueError, match="结束实时仿真"):
            app.call("bench", task="probe")
    finally:
        app.close()


def test_public_replay_and_private_draft_isolation(app, tmp_path):
    first = app.call("labsave", clip=template()["clip"])
    trial = app.call(
        "labstart",
        request_id=uid(),
        confirm=True,
        task="trial",
        clip=dict(id=first["id"], version=1),
    )
    app.call(
        "labsave",
        id=first["id"],
        expected=first["expected"],
        clip=dict(first["clip"], name="private draft"),
        draft=True,
    )
    app.lab.thread.join(12)
    public = Console(tmp_path, read_only=True)
    try:
        item = public.call("lablist", search="浅蹲", task="trial", source="reference", version=1)[
            "items"
        ][0]
        assert item["state"] == "completed" and item["complete_evidence"]
        run = trial["run_id"]
        assert item["run_id"] == run
        r = public.call("labreport", run_id=run)
        assert (
            r["complete_evidence"] and "private draft" not in str(r) and str(tmp_path) not in str(r)
        )
        ident = r["evaluations"][1]
        assert r["episodes"][1]["recorded_at"] >= r["manifest"]["created"]
        page = public.call("labreplay", run_id=run, eval_id=ident, offset=149, limit=5)
        assert len(page["frames"]) == 2 and page["frames"][-1]["frame"] == 150
        assert app.call("lablist", kind="clips")["items"][0]["trial"] == run
        path = app.lab.path(run) / "episodes" / (ident + ".json.gz")
        path.write_bytes(path.read_bytes()[:-10])
        with pytest.raises(ValueError):
            public.call("labreplay", run_id=run, eval_id=ident)
        with pytest.raises(ValueError, match="证据不完整"):
            public.call("labreport", run_id=run)
        (app.lab.path(run) / "result.json").unlink()
        assert not public.call("labstatus", run_id=run)["complete_evidence"]
        assert not public.call("lablist")["items"][0]["complete_evidence"]
    finally:
        public.close()


def test_edited_evaluation_index_metadata_and_actuator_do_not_pass(app):
    trial = app.call(
        "labstart", request_id=uid(), confirm=True, task="trial", clip=dict(id="sample", version=1)
    )
    app.lab.thread.join(12)
    run = trial["run_id"]
    folder = app.lab.path(run)
    report = app.call("labreport", run_id=run)
    assert report["complete_evidence"] and report["compatible"]
    ident = report["evaluations"][0]
    path = folder / "episodes" / (ident + ".json")
    meta = read(path)
    write(path, dict(meta, metrics=dict(meta["metrics"], active_mae_rad=0)))
    with pytest.raises(ValueError, match="证据不完整"):
        app.call("labreport", run_id=run)
    with pytest.raises(ValueError, match="证据不完整"):
        app.call("labreplay", run_id=run, eval_id=ident)
    write(path, meta)
    status = read(folder / "status.json")
    write(folder / "status.json", dict(status, evaluations=[ident]))
    with pytest.raises(ValueError, match="评估索引"):
        app.call("labreport", run_id=run)
    write(folder / "status.json", status)
    env = read(folder / "environment.json")
    write(folder / "environment.json", dict(env, mujoco="other"))
    assert not app.call("labreport", run_id=run)["complete_evidence"]
    write(folder / "environment.json", env)
    write(folder / "manifest.json", dict(report["manifest"], actuator=dict(version="XL330")))
    invalid = app.call("labreport", run_id=run)
    assert not invalid["compatible"] and not invalid["complete_evidence"]
    assert invalid["episodes"][0] == meta  # Numeric history is still inspectable.
    assert not app.call("lablist")["items"][0]["compatible"]


@pytest.mark.skipif(not environment.ready(), reason="需要 make lab-setup 的独立 PPO 环境")
def test_completed_scores_and_checkpoints_must_match_the_saved_result(app):
    run = app.call(
        "labstart",
        request_id=uid(),
        task="stand",
        options=dict(budget="quick", workers=0),
        confirm=True,
    )["run_id"]
    app.lab.thread.join(30)
    folder = app.lab.path(run)
    status = read(folder / "status.json")
    assert status["state"] == "completed" and app.call("labreport", run_id=run)["complete_evidence"]
    assert app.call("lablist")["items"][0]["assessment"]
    for change in (
        dict(evaluation=dict(status["evaluation"], conclusion="篡改的结论")),
        dict(best=999),
        dict(evidence_sha256=None),
        dict(result_sha256=None),
    ):
        write(folder / "status.json", dict(status, **change))
        assert not app.call("lablist")["items"][0]["assessment"]
        assert not app.call("labstatus", run_id=run)["complete_evidence"]
        assert not app.call("labreport", run_id=run)["complete_evidence"]
    write(folder / "status.json", status)
    first = folder / "checkpoints/000001"
    second = folder / "checkpoints/000002"
    # A valid actor with the same shape and physics can still be from a different round.
    replacement = (second / "actor.npz").read_bytes()
    (first / "actor.npz").write_bytes(replacement)
    meta = read(first / "index.json")
    write(first / "index.json", dict(meta, actor_sha256=sha256(replacement).hexdigest()))
    spec = read(folder / "manifest.json")
    with pytest.raises(ValueError, match="检查点"):
        approved(folder, 1, spec)
    assert approved(folder, 2, spec)[0] == replacement
    (first / "actor.npz").unlink()
    damaged = app.call("labreport", run_id=run)
    assert not damaged["complete_evidence"] and "检查点" in damaged["reason"]
    assert damaged["episodes"]  # intact numeric trajectories remain useful


def test_state_machine_and_recover_after_service_exit(app, tmp_path):
    ident = uid()
    folder = app.lab.path(ident)
    s = manifest(ident, "velocity", parameters("velocity", {}))
    write(folder / "manifest.json", s)
    write(folder / "status.json", state.initial(ident))
    write(app.lab.folder / ".active.json", dict(run_id=ident))
    with pytest.raises(ValueError):
        state.update(folder, "completed")
    state.update(folder, "starting")
    row = state.update(folder, "running")

    def pause():
        return app.call("labpause", run_id=ident, request_id=req, revision=row["revision"])

    req = uid()
    assert pause()["state"] == pause()["state"] == "pausing"
    with pytest.raises(ValueError):
        app.call("labstop", run_id=ident, request_id=req, revision=row["revision"])
    paused = state.update(folder, "paused")
    with pytest.raises(ValueError):
        app.call("labresume", run_id=ident, request_id=uid(), revision=row["revision"])
    assert (
        app.call("labresume", run_id=ident, request_id=uid(), revision=paused["revision"])["state"]
        == "running"
    )
    new = Console(tmp_path, lab=True)
    try:
        recovered = new.call("labstatus", run_id=ident)
        assert recovered["state"] == "interrupted" and "检查点" in recovered["reason"]
        assert not new.call("labactive")
    finally:
        new.close()


def test_disk_pressure_before_start_and_atomic_failed_write(app, monkeypatch, tmp_path):
    monkeypatch.setattr(lab.shutil, "disk_usage", lambda _: SimpleNamespace(free=1))
    with pytest.raises(ValueError, match="磁盘空间不足"):
        app.call(
            "labstart",
            request_id=uid(),
            task="trial",
            confirm=True,
            clip=dict(id="sample", version=1),
        )
    path = tmp_path / "prior.json"
    write(path, dict(version=1))

    def disk_full(*_):
        raise OSError(28, "disk full")

    monkeypatch.setattr(os, "replace", disk_full)
    with pytest.raises(OSError):
        atomic(path, b"overwrite")
    assert read(path)["version"] == 1
    with pytest.raises(ValueError, match="空间"):
        app.call("labsave", clip=template()["clip"])
    assert app.lab.child is None


def test_numeric_policy_archive_rejects_foreign_graph_and_nonfinite():
    spec = manifest(uid(), "velocity", parameters("velocity", {}))
    expected = contract(spec)
    arrays = dict(
        w1=np.zeros((63, 64), np.float32),
        w2=np.zeros((64, 18), np.float32),
        b1=np.zeros(64, np.float32),
        b2=np.zeros(18, np.float32),
        observations=np.zeros((1, 63), np.float32),
        actions=np.zeros((1, 18), np.float32),
    )

    def buffer(identity=expected, **updates):
        out = io.BytesIO()
        np.savez(out, identity=json.dumps(identity), **(arrays | updates))
        return out.getvalue()

    assert load_actor(buffer(), expected)(np.zeros(63)).shape == (18,)
    track = manifest(uid(), "track", parameters("track", {}), clip=dict(sha256="x"))
    for raw in (
        b"not a checkpoint",
        buffer(dict(expected, model="XL330")),
        buffer(dict(expected, action_order=list(reversed(expected["action_order"])))),
        buffer(w1=np.zeros((100, 64), np.float32)),
        buffer(w2=np.zeros((64, 18), np.float64)),
        buffer(actions=np.ones((1, 18), np.float32)),
        buffer(b1=np.full(64, np.nan, np.float32)),
        buffer(b1=np.array([None], object)),
        buffer(contract(track)),
    ):
        with pytest.raises(ValueError):
            load_actor(raw, expected)


def test_trajectory_rejects_rehashed_missing_frame(tmp_path):
    run = tmp_path / uid()
    meta = dict(run_id=run.name, eval_id="case")
    rows = [dict(meta, frame=i, sim_ms=i * 20, q_rad=[0] * 19) for i in range(3)]
    index = write_episode(run, meta, rows)
    assert episode(run, "case")[1] == rows
    with pytest.raises(ValueError):
        write_episode(run, meta, rows)
    raw = encode([rows[0], rows[2]])
    compressed = gzip.compress(raw)
    (run / "episodes/case.json.gz").write_bytes(compressed)
    write(
        run / "episodes/case.json",
        dict(
            index,
            states=2,
            compressed_bytes=len(compressed),
            compressed_sha256=sha256(compressed).hexdigest(),
            trajectory_sha256=sha256(raw).hexdigest(),
        ),
    )
    with pytest.raises(ValueError):
        episode(run, "case")


@pytest.mark.parametrize(
    "bad",
    [
        {"q_rad": [False] * 19},
        {"target_rad": [1] * 18},
        {"root_quat_wxyz": [1, 0, 1, 0]},
        {"root_xyz_m": [0, 1]},
        {"feet": [True, 0]},
        {"raw_action": [0] * 19},
    ],
)
def test_replay_rejects_malformed_frame_even_with_matching_checksum(tmp_path, bad):
    folder = tmp_path / uid()
    meta = dict(run_id=folder.name, eval_id="case")
    rows = [dict(meta, frame=0, sim_ms=0, q_rad=[0] * 19)]
    rows[0].update(bad)
    write_episode(folder, meta, rows)
    with pytest.raises(ValueError, match="向量"):
        episode(folder, "case")


def test_live_buffer_never_spans_a_long_disconnect(app):
    folder = app.lab.path(uid())
    start = time.monotonic() - 6
    for seq in range(45):
        f = dict(run_id=folder.name, env_id=0, seq=seq, stamp=start + seq / 14)
        write(folder / "live.json", dict(frames=[f]))
        s = app.call("lablive", run_id=folder.name, buffer=True)
    assert 28 <= len(s["buffer"]) <= 29
    write(folder / "live.json", dict(frames=[dict(f, seq=80, stamp=time.monotonic())]))
    s = app.call("lablive", run_id=folder.name, after=44, buffer=True)
    assert s["gap"] and [r["seq"] for r in s["buffer"]] == [80]
    assert app.call("lablive", run_id=folder.name, after=80)["frame"] is None


@pytest.mark.skipif(not environment.ready(), reason="需要 make lab-setup 的独立 PPO 环境")
@pytest.mark.parametrize("action", ["close", "pause_stop", "crash"])
def test_running_trainer_reclaims_its_spawn_workers_and_lock(app, tmp_path, action):
    run = app.call(
        "labstart", task="stand", options=dict(envs=3, workers=2), request_id=uid(), confirm=True
    )["run_id"]
    start = time.monotonic()
    while True:
        row = app.call("labstatus", run_id=run)
        if row["iteration"] >= 2:
            break
        assert time.monotonic() - start < 25 and row["state"] != "failed", row.get("reason")
        time.sleep(0.04)
    pids = [row["pid"], row["evaluator_pid"], *row["worker_pids"]]
    assert len(set(pids)) == 4
    crash = action == "crash"
    if action == "pause_stop":
        app.call("labpause", run_id=run, request_id=uid(), revision=row["revision"])
        start = time.monotonic()
        while True:
            paused = app.call("labstatus", run_id=run)
            if paused["state"] == "paused":
                break
            assert time.monotonic() - start < 3
            time.sleep(0.05)
        time.sleep(0.2)
        assert app.call("labstatus", run_id=run)["iteration"] == paused["iteration"]
        app.call("labstop", run_id=run, request_id=uid(), revision=paused["revision"])
        app.lab.thread.join(10)
    elif crash:
        app.lab.child.kill()
        app.lab.thread.join(6)
    else:
        app.close()
    assert not app.lab.thread.is_alive()
    row = app.call("labstatus", run_id=run)
    assert row["state"] == ("failed" if crash else "stopped")
    assert row["checkpoint"] and not row["complete_evidence"]
    if not crash:
        assert row["checkpoint"] == row["iteration"]
        weights, checksum = approved(app.lab.path(run), row["checkpoint"], row["manifest"])
        assert weights and checksum == row["checkpoint_sha256"]
    start = time.monotonic()
    while pids and time.monotonic() - start < 5:
        for pid in pids.copy():
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                pids.remove(pid)
        time.sleep(0.04)
    assert not pids
    other = Console(tmp_path, lab=True)
    try:
        assert other.call("labactive") is None
        assert other.call("labstatus", run_id=run)["state"] == row["state"]
        fd = lab.exclusive(tmp_path)
        os.close(fd)
    finally:
        other.close()


def test_catalogue_filters_before_paging_and_ignores_corrupt_neighbors(app):
    parent = uid()
    clip = dict(id="sample", version=2, name="Knee")
    options = parameters("trial", dict(seed=0))
    runs = [uid() for _ in range(4)]
    for created, run in enumerate(runs):
        folder = app.lab.path(run)
        spec = manifest(run, "trial", options, clip=clip, parent=dict(run_id=parent))
        write(folder / "manifest.json", dict(spec, created=created))
        write(folder / "status.json", dict(state.initial(run), evaluations=["reference-1"]))
    # Even a valid JSON document must not advertise a different run's summary.
    write(app.lab.path(uid()) / "manifest.json", spec)
    write(app.lab.path(runs[-1]) / "manifest.json", dict(spec, run_id=runs[0]))
    (app.lab.folder / uid()).symlink_to(app.lab.path(runs[1]), target_is_directory=True)
    filters = dict(
        task="trial",
        status="queued",
        seed=0,
        parent=parent,
        version=2,
        source="reference",
        since=1,
        search="kNEE",
    )
    matched = app.call("lablist", **filters, limit=1, offset=1)
    assert matched["total"] == 2
    (item,) = matched["items"]
    assert item["run_id"] == runs[1] and item["episodes"] == 1
    assert item["assessment"] is None and "requests" not in item
    for key, value in dict(
        task="stand",
        status="running",
        seed=1,
        parent=uid(),
        version=1,
        source="neutral",
        since=3,
        search="absent",
    ).items():
        assert app.call("lablist", **{**filters, key: value}) == {"items": [], "total": 0}


def test_clip_links_to_newest_trial_without_inheriting_run_filters(app):
    clip = app.call("labsave", clip=template()["clip"])
    for created in (2, 1):
        run = uid()
        if created == 2:
            newest = run
        spec = manifest(run, "trial", parameters("trial", {}), clip=dict(id=clip["id"], version=1))
        write(app.lab.path(run) / "manifest.json", dict(spec, created=created))
        write(app.lab.path(run) / "status.json", state.initial(run))
    (item,) = app.call("lablist", kind="clips", task="stand", status="stopped")["items"]
    assert item["trial"] == newest
    assert "trial" not in app.call("lablist", kind="published")["items"][0]


def test_failed_launch_keeps_failed_run_and_releases_workspace(app, tmp_path, monkeypatch):
    import subprocess

    request = dict(request_id=uid(), task="trial", confirm=True, clip=dict(id="sample", version=1))
    launches = []

    def unavailable(command, **kwargs):
        launches.append(command)
        with pytest.raises(ValueError, match="已有任务"):
            lab.exclusive(tmp_path)
        assert kwargs["pass_fds"] and kwargs["start_new_session"]
        raise OSError("cannot launch worker")

    monkeypatch.setattr(subprocess, "Popen", unavailable)
    with pytest.raises(ValueError, match="本地读写失败"):
        app.call("labstart", **request)
    assert app.call("labactive") is None
    row = app.call("labstart", **request)
    assert row["state"] == "failed" and not row["complete_evidence"]
    assert len(launches) == 1 and app.lab.child is None
    os.close(lab.exclusive(tmp_path))


def test_failed_watcher_start_reaps_worker_before_releasing_workspace(tmp_path, monkeypatch):
    import subprocess
    import sys

    app = Console(tmp_path, lab=True)
    request = dict(request_id=uid(), task="trial", confirm=True, clip=dict(id="sample", version=1))
    popen = subprocess.Popen
    workers = []

    def idle_worker(command, **kwargs):
        # Retain the real session, pipe and inherited workspace lock without running training.
        proc = popen([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
        workers.append(proc)
        return proc

    def refuse_start(thread):
        raise RuntimeError("cannot start watcher")

    try:
        with monkeypatch.context() as patch:
            patch.setattr(subprocess, "Popen", idle_worker)
            patch.setattr(threading.Thread, "start", refuse_start)
            with pytest.raises(RuntimeError, match="cannot start watcher"):
                app.call("labstart", **request)

        (worker,) = workers
        assert worker.returncode is not None and worker.stdin.closed
        assert app.lab.child is app.lab.owned is app.lab.thread is None
        assert app.call("labactive") is None
        assert app.call("labstart", **request)["state"] == "failed"
        os.close(lab.exclusive(tmp_path))
        app.close()
    finally:
        for proc in workers:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            proc.stdin.close()
