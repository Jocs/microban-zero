import json
import re

import pytest

from mb.demo import compare, demo, read_ticks, replay
from mb.records import JsonLog


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    dest = tmp_path_factory.mktemp("mock")
    demo(dest)
    return dest


def test_evidence(example):
    rows = read_ticks(example / "ticks.jsonl")
    summary = json.loads((example / "summary.json").read_text())
    html = (example / "report.html").read_text()
    payload = json.loads(re.search(r'id="records">(.*?)</script>', html).group(1))
    assert payload["summary"] == summary
    assert len(rows) == len(payload["data"]) == 600
    assert summary["actual"] == dict(frames=600, detection=400, lock=401, recovery=405)
    for i, (r, plotted) in enumerate(zip(rows, payload["data"], strict=True)):
        assert r["frame"] == i and r["start_ms"] == 20 * i
        assert r["run_id"] == summary["run_id"]
        assert r["imu_fresh"] == (not 400 <= i <= 404)
        assert (r["state"] == "FAULT") == (i >= 401)
        assert (r["target"] is not None) == (1 <= i < 400)
        assert (r["ticks"] is not None) == (1 <= i < 400)
        assert r["work_ms"] >= 0 and r["bus_errors"] == 0
        for k in ("frame", "state", "target", "reason"):
            assert r[k] == plotted[k]
        by_id = {j["id"]: j["q"] for j in r["input"]["rows"]}
        assert (
            max(abs(by_id[j] - v) for j, v in zip(payload["ids"], plotted["q"], strict=True)) < 1e-6
        )
    assert rows[400]["imu_age_ms"] == 20 and rows[401]["imu_age_ms"] == 40
    assert rows[405]["imu_fresh"] and rows[405]["state"] == "FAULT"
    assert rows[175]["target"][6] > 0.37


@pytest.mark.parametrize(
    "index,field", [(0, "state"), (250, "target"), (400, "reason"), (401, "ticks"), (405, "state")]
)
def test_detect_tampering(example, index, field):
    rows = read_ticks(example / "ticks.jsonl")
    summary = json.loads((example / "summary.json").read_text())
    if field == "target":
        rows[index][field][0] += 0.0001
    else:
        rows[index][field] = "tampered"
    with pytest.raises(ValueError, match=f"frame {index}: {field}"):
        compare(rows, summary)


def test_replay_keeps_evidence(example):
    log = example / "ticks.jsonl"
    old = log.read_bytes()
    assert replay(log)["max_target_error_rad"] == 0
    assert old == log.read_bytes()


def test_bad_log(tmp_path):
    with pytest.raises(ValueError):
        with JsonLog(tmp_path / "nan") as log:
            log.write({"n": float("nan")})


def test_flush_error(tmp_path, monkeypatch):
    import io

    class FullDisk(io.StringIO):
        def close(self):
            super().close()
            raise OSError("disk full")

    monkeypatch.setattr(type(tmp_path), "open", lambda *args, **kw: FullDisk())
    with pytest.raises(OSError, match="disk full"), JsonLog(tmp_path / "ticks") as log:
        log.write({"frame": 1})


def test_negative_control_only_changes_a_private_knee_target(example, monkeypatch):
    from mb import demo as module
    from mb.joints import NAMES

    rows = read_ticks(example / "ticks.jsonl")
    original = rows[175]["target"].copy()
    expected = original.copy()
    expected[NAMES.index("right_knee")] += 0.01
    seen = []

    def blind_compare(recording, report):
        seen.append(recording[175]["target"].copy())
        return 0

    monkeypatch.setattr(module, "compare", blind_compare)
    with pytest.raises(ValueError, match="missed"):
        module.verify_replay(rows, {}, missed_tamper="missed")
    assert seen == [original, expected]
    assert rows[175]["target"] == original
