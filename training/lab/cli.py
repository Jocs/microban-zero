"""Explicit offline bench and end-to-end temporary-root smoke test."""

import argparse
import json
import tempfile
import uuid
from pathlib import Path

import numpy as np

from mb.console.server import Console
from mb.joints import ROOT
from training.task import Domain

from . import checkpoints
from .clips import checked, template
from .physics import rollout


def execute(app, task, **kwargs):
    started = app.call("labstart", request_id=uuid.uuid4().hex, task=task, confirm=True, **kwargs)
    run = started["run_id"]
    last = ""
    while app.lab.thread.is_alive():
        app.lab.thread.join(1)
        row = app.call("labstatus", run_id=run)
        if row["phase"] != last:
            last = row["phase"]
            print(task, last, flush=True)
    report = app.call("labreport", run_id=run)
    if report["state"] != "completed" or not report["complete_evidence"]:
        print((app.lab.path(run) / "worker.log").read_text()[-4000:])
        raise RuntimeError(report["reason"])
    return report


def check_replay(app, report):
    """Exercise the same bounded reads as the browser, including all continuation pages."""
    total = 0
    start = 0
    run = report["run_id"]
    while start < report["total"]:
        page = report if not start else app.call("labreport", run_id=run, offset=start)
        assert page["complete_evidence"] and page["episodes"]
        for meta in page["episodes"]:
            ident = meta["eval_id"]
            assert ident == report["evaluations"][start]
            assert meta["states"] == meta["metrics"]["frames"] + 1
            start += 1
            count = 0
            while count < meta["states"]:
                view = app.call("labreplay", run_id=run, eval_id=ident, offset=count)
                assert view["total"] == meta["states"] and view["meta"] == meta
                assert view["frames"]
                for frame in view["frames"]:
                    assert frame["run_id"] == run and frame["eval_id"] == ident
                    assert frame["frame"] == count and frame["sim_ms"] == count * 20
                    assert len(frame["q_rad"]) == 19
                    count += 1
            assert count == meta["states"]
            total += count
    assert start == len(report["evaluations"])
    return total


def smoke(app):
    ref = checked(template()["clip"], tracking=True)

    def zero(obs):
        return np.zeros(18, dtype=np.float32)

    for domain in (Domain(), Domain(delay=2, backlash=0.012)):
        a, rows_a = rollout("test", "track", "reference", domain, 101, ref=ref)
        b, rows_b = rollout("test", "track", "policy", domain, 101, ref=ref, actor=zero)
        assert a["metrics"] == b["metrics"] and len(rows_a) == len(rows_b)
        for left, right in zip(rows_a, rows_b, strict=True):
            for field in (
                "root_xyz_m",
                "root_quat_wxyz",
                "target_rad",
                "applied_rad",
                "q_rad",
                "reward_terms",
                "flags",
            ):
                assert left[field] == right[field], (left["frame"], field)
    print("zero correction matches reference on both domains")
    for task in ("stand", "velocity", "track"):
        clip = dict(id="sample", version=1) if task == "track" else None
        r = execute(app, task, options=dict(budget="quick"), clip=clip)
        spec = r["manifest"]
        assert (
            r["weights_updated"]
            and r["total_samples"] == 96
            and r["latest"]["coverage"]["stand"] == 96
        )
        assert r["checkpoints"] == r["evaluated"] == [1, 2]
        assert np.isfinite(r["latest"]["loss"]) and r["latest"]["weight_delta"] > 0
        weights = []
        for it in r["checkpoints"]:
            raw, checksum = checkpoints.approved(app.lab.path(r["run_id"]), it, spec)
            actor = checkpoints.load_actor(raw, checkpoints.contract(spec))
            assert actor(np.zeros(100 if task == "track" else 63)).shape == (18,)
            weights.append(actor.w1)
            assert r["result"]["checkpoints"][str(it)] == checksum
            try:
                actor(np.zeros(61))
            except ValueError:
                pass
            else:
                raise AssertionError("foreign actor dimension accepted")
        assert not np.array_equal(*weights)
        for meta in r["episodes"]:
            assert meta["conditions"]["clip_sha256"] == (spec["clip"] or {}).get("sha256")
        states = check_replay(app, r)
        if task == "track":
            try:
                app.call(
                    "labstart",
                    task="export",
                    request_id=uuid.uuid4().hex,
                    confirm=True,
                    parent=dict(run_id=r["run_id"], checkpoint=2),
                )
            except ValueError:
                pass
            else:
                raise AssertionError("track was allowed into the standard exporter")
        result = dict(
            task=task,
            samples=r["total_samples"],
            delta=r["weight_delta"],
            loss=r["latest"]["loss"],
            coverage=r["latest"]["coverage"],
            evaluated=r["evaluated"],
            trajectories=r["total"],
            replay_states=states,
            scores=r["evaluation"]["groups"],
            result=r["evaluation"]["conclusion"],
        )
        print(json.dumps(result, ensure_ascii=False, allow_nan=False), flush=True)
    assert app.lab.info()["original"]["sha256"] != checksum
    print(
        "PASS · 3 PPO tasks, 2 real updates each, numeric reload, 50 Hz replay, zero residual, source isolation"
    )


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=("lab-bench", "lab-smoke"))
    args = cli.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        app = Console(ROOT if args.action == "lab-bench" else Path(tmp), lab=True)
        try:
            if args.action == "lab-smoke":
                smoke(app)
            else:
                report = execute(app, "bench")
                print("runs/lab/" + report["run_id"] + "/result.json")
                print(json.dumps(report["result"], ensure_ascii=False, indent=2, allow_nan=False))
        finally:
            app.close()


if __name__ == "__main__":
    main()
