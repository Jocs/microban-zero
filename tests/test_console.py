"""Offline end-to-end checks of the console boundary, record review and private exports."""

import gzip
import io
import json
import struct
import threading
import zipfile
from hashlib import sha256
from http.client import HTTPConnection

import pytest
from test_diagnostics import Serial

from mb.console import evidence, history
from mb.console.geometry import VERTEX, geometry
from mb.console.server import Console, server
from mb.demo import demo
from mb.diagnostics import feetech
from mb.joints import NAMES
from mb.records import metadata, save
from mb.trials import PLAN, SHORT, TRIALS, ZERO_SPEED, motion_checks
from training.export import export


@pytest.fixture(scope="module", params=(False, True), ids=("mock", "mujoco"))
def example(request, tmp_path_factory):
    root = tmp_path_factory.mktemp("console")
    app = Console(root)
    folder = app.runs / "test"
    demo(folder, physics=request.param)
    (item,) = app.config()["runs"]
    return app, folder, item


def test_console_empty_and_geometry(tmp_path):
    app = Console(tmp_path)
    info = app.config()
    assert not info["runs"] and not info["running"]
    assert info["bench"] and info["lab"] and not info["read_only"]
    assert "units" not in info
    assert info["scopes"]["left_ankle"] == [15, 16]
    assert [len(ids) for ids in info["scopes"].values()] == [2, 6, 12, 19]
    assert info["joints"][6]["id"] == 24 and info["joints"][-1]["index"] is None
    assert not list(tmp_path.iterdir())
    data = gzip.decompress(geometry())
    n = struct.unpack_from("<I", data)[0]
    links = json.loads(data[4 : 4 + n])
    assert [r["name"] for r in links] == ["torso", *NAMES]
    assert all(link["count"] > 0 and link["count"] % 3 == 0 for link in links)
    assert sum(link["count"] for link in links) * VERTEX.itemsize == len(data) - n - 4
    assert links[7]["parent"] == "right_hip_pitch"


def test_replaced_demo_requires_refresh(tmp_path):
    app = Console(tmp_path)
    folder = app.runs / "demo"
    demo(folder)
    (first,) = app.call("list")
    demo(folder, seed=1911)
    (second,) = app.call("list")
    assert first["id"] != second["id"]
    for operation in ("history", "summary", "replay"):
        with pytest.raises(ValueError, match="刷新"):
            app.call(operation, run=first["id"])
    assert app.call("replay", run=second["id"])["run_id"] == second["run_id"]


def test_console_freeze_and_private_replay(example):
    app, folder, item = example
    hashes = {p: sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}
    run = item["id"]
    page = app.call("history", run=run)
    assert page["recompute"] and not page["error"]
    rows = page["frames"]
    assert len(rows) == 600 and page["stats"]["hz"] == 50
    assert page["stats"]["missed"] == 5
    assert rows[400]["reason"] == "imu_stale" and rows[400]["target"] is None
    assert rows[401]["reason"] == "imu_timeout" and rows[401]["age"] == 40
    assert rows[405]["fresh"] and rows[405]["state"] == "FAULT"
    assert all(r["state"] == "FAULT" and r["target"] is None for r in rows[401:])
    if item["backend"] == "MuJoCo CPU":
        assert rows[400]["enabled"] and rows[401]["enabled"] is False
    else:
        assert rows[400]["enabled"] is None
    assert [e["frame"] for e in page["events"] if e["module"] == "imu"] == [400, 401, 405]
    assert app.call("replay", run=run) == dict(
        detected=175, frames=600, max_error=0, run_id=item["run_id"]
    )
    assert hashes == {p: sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}


@pytest.mark.parametrize(
    "damage", ["missing", "short", "hash", "version", "target", "corrupt", "extra", "wrong_run"]
)
def test_never_report_damaged_replay_as_passed(example, tmp_path, damage):
    _, folder, _ = example
    root = tmp_path / "runs/demo"
    root.mkdir(parents=True)
    report = json.loads((folder / "summary.json").read_text())
    rows = (folder / "ticks.jsonl").read_text().splitlines()
    match = None
    if damage == "hash":
        report["cad_sha256"] = "x"
    if damage == "version":
        report["version"] = "1.0.0"
    if damage == "short":
        rows.pop()
    if damage == "wrong_run":
        report["run_id"] = "0" * 32
    if damage == "target":
        value = json.loads(rows[175])
        value["target"][6] += 0.01
        rows[175] = json.dumps(value)
        match = "frame 175: target mismatch"
    if damage == "corrupt":
        rows[200] = '{"frame": '
    if damage == "extra":
        rows.append(rows[-1])
    if damage != "missing":
        save(root / "summary.json", report)
    (root / "ticks.jsonl").write_text("\n".join(rows))
    app = Console(tmp_path)
    run = app.config()["runs"][0]["id"]
    with pytest.raises(ValueError, match=match):
        app.call("replay", run=run)
    if damage in ("missing", "short", "corrupt", "extra", "wrong_run"):
        assert app.call("history", run=run)["error"]


def test_untrusted_log_privacy_and_invalid_snapshots(example):
    app, folder, item = example
    row = json.loads((folder / "ticks.jsonl").open().readline())
    axes = row["input"]["rows"]
    expected = history.snapshot(row)
    axes.reverse()
    assert history.snapshot(row) == expected
    old, other = axes[1]["id"], axes[2]["id"]
    axes[1]["id"] = other
    snap = history.snapshot(row)
    assert snap["q"] is None and set(snap["bad"]) == {old, other}
    axes[1]["id"] = old
    axes[0]["error"] = 8
    assert history.snapshot(row)["q"] is None
    axes.pop()
    assert history.snapshot(row)["reason"] == "bus_snapshot"
    data = app.call("history", run=item["id"])
    secret = "secret-name /Users/who/private 10.9.8.7"
    for k in data["item"]:
        data["item"][k] = secret
    data["events"].append(dict(code=secret, ids=[], frame=0))
    data["events"][0].update(ids=[secret], ms=secret)
    data["stats"].update(dropped=secret, extra=secret, age={"worst": secret})
    out = json.dumps(history.sanitized(data))
    for word in (
        "secret",
        "/Users",
        "10.9.8.7",
        "verified_by",
        "hat_board",
        "packet",
        "calibration",
    ):
        assert word not in out


def test_shadow_has_no_sent_target_or_sample_age_claim(tmp_path):
    app = Console(tmp_path)
    path = app.runs / "diagnostics/shadow.jsonl"
    summary = metadata("hardware-diagnostic", "shadow")
    save(path.with_suffix(".jsonl.summary.json"), dict(summary, actual={}, result="CAPTURED"))
    packets = []
    feetech.ReadBus(Serial(), packets.append).read(list(history.IDS), feetech.FEEDBACK)
    raw = {"raw": packets[0]}
    frame = dict(
        mode="SHADOW",
        motion_enabled=False,
        start_ms=0,
        frame=0,
        q=[0] * 19,
        dq=[0] * 19,
        target_rad=[0.1] * 19,
        target_ticks=[20] * 19,
        age_source="receive",
        imu=dict(seq=1),
        imu_age_ms=4,
        imu_fresh=True,
        infer_ms=0.75,
        observation=[0] * 5 + [-1] + [0] * 57,
    )
    path.write_text(json.dumps(raw) + "\n" + json.dumps(frame) + "\n")
    run = app.config()["runs"][0]["id"]
    result = app.call("history", run=run)
    assert "缺少策略摘要" in result["details"]["binding"]["error"]
    (f,) = result["frames"]
    assert result["raw_count"] == 1 and result["packets"][0]["valid"] is True
    assert f["target"] == frame["target_rad"] and f["ticks"] == frame["target_ticks"]
    assert f["state"] == "SHADOW" and f["source"] == "receive" and f["enabled"] is None
    assert f["imu"]["gravity"] == [0, 0, -1] and f["infer"] == 0.75
    assert not result["recompute"]
    with pytest.raises(ValueError):
        app.call("replay", run=run)
    assert [row["id"] for row in f["devices"]] == list(history.IDS)
    raw["raw"]["rx"] = raw["raw"]["rx"][:-2]
    path.write_text(json.dumps(raw) + "\n" + json.dumps(frame) + "\n")
    damaged = app.call("history", run=run)
    assert damaged["error"] and damaged["frames"][0]["reason"] == "bad_packet"
    assert not damaged["frames"][0]["q"] and not damaged["frames"][0]["target"]
    frame["motion_enabled"] = True
    assert history.snapshot(frame)["target"] is None
    path.write_text(json.dumps(frame) + "\n")
    page = app.call("history", run=run)
    assert page["error"] and page["frames"][0]["target"] is None


def test_invalid_axis_does_not_clear_first_fault(example):
    _, folder, _ = example
    row = json.loads((folder / "ticks.jsonl").open().readline())
    row["reason"] = "imu_timeout"
    right_knee = next(r for r in row["input"]["rows"] if r["id"] == 24)
    right_knee["q"] = 3.0
    frame = history.snapshot(row)
    assert frame["q"] is None and frame["reason"] == "imu_timeout" and frame["bad"] == [24]
    row["dropped"] = "not a number"
    with pytest.raises(ValueError, match="计数"):
        history.snapshot(row)


def test_large_capture_has_bounded_pages(tmp_path):
    app = Console(tmp_path)
    path = app.runs / "diagnostics/imu.jsonl"
    save(
        path.with_suffix(".jsonl.summary.json"),
        dict(metadata("hardware-diagnostic", "imu"), result="CAPTURED"),
    )
    path.write_text(
        "".join(
            json.dumps(dict(received_ns=i * 10000000, valid=i != 1199)) + "\n" for i in range(1210)
        )
    )
    run = app.config()["runs"][0]["id"]
    first = app.call("history", run=run)
    second = app.call("history", run=run, offset=first["next"])
    assert len(first["frames"]) == 1200
    assert second["next"] is None and len(second["frames"]) == 10
    assert second["frames"][0]["ms"] == 12000
    assert [(e["code"], e["frame"]) for e in second["events"]] == [("recovered", 1200)]
    with pytest.raises(ValueError):
        app.call("history", run=run, offset=-1)


@pytest.mark.parametrize("raw", ['{"seq":1,"seq":2}', '{"gyro":[0,NaN,0]}', '{"value":1e999}'])
def test_invalid_jsonl_record_is_localized(tmp_path, raw):
    app = Console(tmp_path)
    path = app.runs / "diagnostics/imu.jsonl"
    save(path.with_suffix(".jsonl.summary.json"), dict(scenario="imu", run_id=777))
    path.write_text('{"valid": true}\n' + raw)
    (item,) = app.call("list")
    assert item["run_id"] is None
    page = app.call("history", run=item["id"])
    assert "第 1 帧附近记录损坏" in page["error"] and len(page["frames"]) == 1


def test_console_policy_binding_and_short_matrix(tmp_path):
    root = tmp_path / "training"
    folder = root / "mock/policy"
    v = export(folder)
    sim = root / "sim-accept-short"
    model = v["model_sha256"]
    summary = dict(
        actual=dict(
            kind="MOCK", model_sha256=model, short=True, completed=1, passed=0, total=30, plan=SHORT
        ),
        model=v["identity"],
    )
    save(sim / "summary.json", summary)
    case = dict(
        seed=1,
        domain=dict(delay=0, backlash=0),
        frames=96,
        passed=False,
        fault=None,
        checks=dict(left=False),
    )
    (sim / "cases.jsonl").write_text(json.dumps(case))
    result = evidence.overview(tmp_path)
    assert not result["policies"][0]["shadow_candidate"]
    matrix = result["matrices"][0]
    assert matrix["short"] and matrix["completed"] == 1 and not matrix["eligible"]
    assert matrix["cases"][0]["failed"] == ["left"]
    # A stopped run is evidence of a failure, not a missing or conflicting report.
    summary["actual"]["completed"] = 0
    save(sim / "summary.json", summary)
    case.update(
        frames=24, fault="feedback_limit", limit_feedback=[dict(name="right_shoulder_roll")]
    )
    (sim / "cases.jsonl").write_text(json.dumps(case))
    matrix = evidence.overview(tmp_path)["matrices"][0]
    assert matrix["completed"] == 0 and matrix["attempted"] == 1
    assert matrix["cases"][0]["limits"] == ["right_shoulder_roll"]
    (sim / "cases.jsonl").write_text((json.dumps(case) + "\n") * 2)
    assert "重复" in evidence.overview(tmp_path)["matrices"][0]["error"]
    (sim / "cases.jsonl").write_text(json.dumps(case))
    path = folder / "manifest.json"
    original = path.read_text()
    spec = json.loads(original)
    spec["joint_order"].reverse()
    save(path, spec)
    result = evidence.overview(tmp_path)
    assert "error" in result["policies"][0] and "error" in result["matrices"][0]
    path.write_text(original)
    v["model_sha256"] = "bad"
    save(folder / "verification.json", v)
    assert "error" in evidence.overview(tmp_path)["policies"][0]


def completed_case(plan):
    segments = {
        name: dict(frames=count, dx_m=0, dy_m=0, yaw_deg=0, last_motion_s=0)
        for name, count, *_ in plan
    }
    if plan == PLAN:
        segments["walk"]["dx_m"] = 1.0
        segments["left"]["yaw_deg"] = 45
        segments["right"]["yaw_deg"] = -45
    case = dict(
        frames=sum(step[1] for step in plan),
        segments=segments,
        fault=None,
        fall=0,
        collision=0,
        limit=0,
        limit_feedback=[],
    )
    checks = motion_checks(case, plan)
    return dict(**case, checks=checks, passed=all(checks.values()))


@pytest.mark.parametrize("plan", [SHORT, PLAN], ids=("short", "full"))
def test_console_rechecks_matrix_claims(tmp_path, plan):
    short = plan == SHORT
    actual = dict(
        kind="PPO",
        model_sha256="example",
        short=short,
        completed=len(TRIALS),
        passed=0 if short else len(TRIALS),
        total=len(TRIALS),
        cycle_checks=True,
        metrics_pass=not short,
        plan=plan,
    )
    path = tmp_path / "summary.json"
    save(path, dict(model={}, actual=actual, status="PASS"))
    rows = [
        dict(completed_case(plan), seed=seed, domain=dict(delay=delay, backlash=play))
        for delay, play, seed in TRIALS
    ]

    def matrix():
        (tmp_path / "cases.jsonl").write_text("\n".join(map(json.dumps, rows)))
        return evidence.matrix(path, {}, [dict(kind="PPO", hash="example")])

    assert matrix()["cycle_checks"]
    if short:
        del rows[-1]["checks"]["upright"]
    else:
        rows[-1]["segments"]["walk"]["dx_m"] = 0
    with pytest.raises(ValueError, match="动作判定"):
        matrix()


def test_zero_speed_rejects_missing_checks_or_collisions(tmp_path):
    path = tmp_path / "summary.json"
    actual = dict(completed_case(ZERO_SPEED), kind="PPO", model_sha256="example", calls=1500)
    actual["checks"]["zero_speed_inferences"] = True

    def zero():
        save(path, dict(model={}, actual=actual, status="PASS"))
        return evidence.zero_speed(path, {}, [dict(kind="PPO", hash="example")])

    assert zero()["passed"]
    actual["collision"] = 1
    with pytest.raises(ValueError, match="故障记录"):
        zero()
    actual["collision"] = 0
    del actual["checks"]["no_collision"]
    with pytest.raises(ValueError, match="动作判定"):
        zero()


def test_local_paths_and_readonly_boundary(tmp_path):
    app = Console(tmp_path, read_only=True)
    for op in (
        "command",
        "start",
        "units",
        "profile",
        "bench",
        "benchprepare",
        "edit",
        "sign",
        "generate",
    ):
        with pytest.raises(PermissionError):
            app.call(op)
    folder = tmp_path / "runs/demo"
    folder.mkdir(parents=True)
    (folder / "ticks.jsonl").symlink_to(__file__)
    assert not app.config()["runs"]
    with pytest.raises(ValueError):
        app.call("history", run="../../etc/passwd")


def test_http_origin_token_and_confirmed_zip(example):
    app, _, item = example
    with server(0, app.runs.parent, read_only=True) as http:
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            host, port = http.server_address

            def send(path="/api/config", body=None, method="POST", **extra):
                headers = {
                    "Host": f"{host}:{port}",
                    "Origin": f"http://{host}:{port}",
                    "X-MB-Token": http.app.token,
                    "Content-Type": "application/json",
                }
                headers.update(extra)
                conn = HTTPConnection(host, port, timeout=4)
                try:
                    conn.request(
                        method,
                        path,
                        body=json.dumps(body or {}) if method == "POST" else None,
                        headers=headers,
                    )
                    res = conn.getresponse()
                    return res.status, res.read()
                finally:
                    conn.close()

            assert send()[0] == 200
            assert send(Host="evil.test")[0] == 403
            assert send(Origin="https://evil.test")[0] == 403
            assert send(**{"X-MB-Token": ""})[0] == 403
            assert send(**{"Sec-Fetch-Site": "cross-site"})[0] == 403
            assert send("/api/start")[0] == 403
            assert send("/api/start", method="GET")[0] == 404
            assert send("/../configs/joints.json", method="GET")[0] == 404
            assert send(body=dict(x="x" * 33000))[0] == 413
            assert send("/api/download", dict(run=item["id"]))[0] == 403
            status, data = send("/api/download", dict(run=item["id"], confirm=True))
            assert status == 200
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                assert set(archive.namelist()) == {"summary.json", "ticks.jsonl"}
        finally:
            http.shutdown()
            thread.join()
