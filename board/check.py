"""Offline end-to-end check. Only temporary simulated installations are accepted."""

import argparse
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from mb.board_client import BoardClient
from mb.console.board import BoardDiagnostics
from mb.files import encode, replace_bytes
from mb.joints import JOINTS

from . import cli, install, package

EXPECT = {
    "no-hat": ("FAIL", "FAIL"),
    "healthy": ("MATCH", "CAPTURED"),
    "wrong-imu": ("FAIL", "CAPTURED"),
    "corrupt-bus": ("MATCH", "FAIL"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def scenario(root, out, name, bundle):
    cfg = cli.config("sim-01", True, name, None, None)
    cli.invoke("provision", dict(config=cfg), sim=root)
    try:
        launched = cli.invoke("deploy", bundle, sim=root)
        client = BoardClient(simulation=root)
        bench = BoardDiagnostics(out, client)
        status = bench.status()
        require(
            status["simulation"]
            and status["scenario"] == name
            and status["state"] == "DISARMED"
            and not status["devices_rw"]
            and status["release_id"] == launched["release_id"],
            "模拟板状态错误",
        )
        results = {}
        for task, expected in zip(("probe", "inspect"), EXPECT[name], strict=True):
            params = dict(task=task, expected=status["identity"])
            if task == "inspect":
                params.update(ids=[j.id for j in JOINTS], unique=True)
            auth = bench.prepare(**params)
            record = bench.run(**params, ticket=auth["ticket"], confirm=True)
            require(record["result"] == expected and record["raw"], f"{name} · {task} 回包不符")
            if task == "inspect":
                requests = [bytes.fromhex(event["tx"]) for event in record["raw"]]
                require(all(packet[4] in (2, 0x82) for packet in requests), "出现非只读指令")
                if expected == "CAPTURED":
                    rows = record["actual"]["servos"]
                    require(
                        len(requests) == 58 and [s["id"] for s in rows] == params["ids"],
                        "19 轴 ID 重组失败",
                    )
            results[task] = dict(
                expected=expected,
                actual=record["result"],
                record="board-diagnostics/" + record["file"],
            )
        logs = cli.invoke("logs", {}, sim=root)
        require(logs["service"]["pid"] == status["pid"], "诊断服务意外重启")
        return dict(version=status["version"], issues=status["issues"], checks=results)
    finally:
        cli.invoke("stop", {}, sim=root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=cli.OUT / "checks")
    args = parser.parse_args()
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    out = args.out / run_id
    out.mkdir(parents=True)
    report = dict(
        run_id=run_id,
        backend="simulation",
        motion_enabled=False,
        hardware="NOT_RUN",
        scenarios={},
        result="FAIL",
    )
    try:
        with tempfile.TemporaryDirectory() as tmp:
            archive = package.build(Path(tmp) / "sim.tar.gz", simulation=True)
            bundle = dict(package=str(archive), sha256=install.digest(archive))
            report["archive_sha256"] = bundle["sha256"]
            for name in EXPECT:
                result = scenario(Path(tmp) / "target", out, name, bundle)
                report["scenarios"][name] = result
                print(name, {k: v["actual"] for k, v in result["checks"].items()})
            report["result"] = "PASS"
    except (ValueError, OSError, KeyError, RuntimeError) as exc:
        report["error"] = str(exc)
        print(exc)
    finally:
        path = out / "summary.json"
        replace_bytes(path, encode(report))
        print(report["result"], path)
    return int(report["result"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
