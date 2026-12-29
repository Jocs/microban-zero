"""A fresh service for each browser test. No user runs, device access or calibration files."""

import json
import signal
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from mb.board import Board
from mb.console.server import server
from mb.demo import demo
from mb.diagnostics import feetech
from mb.joints import JOINTS
from mb.records import metadata, save


def fixture(root, mode):
    if mode in ("board", "no-hat"):
        release = root / ("c" * 64)
        save(
            root / "config.json",
            dict(
                schema="mb.board.config.v1",
                unit="zero-01",
                scenario="healthy" if mode == "board" else "no-hat",
                bus="/dev/i2c-3",
                port="/dev/ttyS2",
            ),
        )
        save(
            release / "manifest.json", dict(schema="mb.board.v1", target="simulation", version="v1")
        )
        return SimpleNamespace(call=Board(root, release).request)
    if mode == "no_torch":
        from training.lab import environment

        environment.PYTHON = root / "not-installed"
    elif mode == "records":
        for physics in (True, False):
            demo(root / "runs" / ("free" if physics else "demo"), physics=physics)
    elif mode in ("truncated", "readonly"):
        folder = root / "runs/demo"
        demo(folder)
        if mode == "truncated":
            tick = folder / "ticks.jsonl"
            tick.write_text("".join(tick.read_text().splitlines(keepends=True)[:-1]))
    elif mode == "shadow":
        path = root / "runs/diagnostics/shadow.jsonl"
        save(
            path.with_suffix(".jsonl.summary.json"),
            dict(
                metadata("hardware-diagnostic", "shadow"), actual={"frames": 1}, result="CAPTURED"
            ),
        )
        ids = [j.id for j in JOINTS]
        tx = feetech.read_request(ids, feetech.FEEDBACK)
        rx = bytearray()
        for device in reversed(ids):
            body = bytes([device, feetech.FEEDBACK[1] + 2, 0]) + bytes(feetech.FEEDBACK[1])
            rx.extend(bytes([255, 255]) + body + bytes([~sum(body) & 255]))
        raw = {"raw": dict(start_ns=100, tx=tx.hex(), rx=rx.hex(), valid=True)}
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
            work_ms=2,
            imu=dict(seq=1, valid=True),
            imu_age_ms=4,
            imu_fresh=True,
            infer_ms=0.75,
            observation=[0] * 5 + [-1] + [0] * 57,
        )
        path.write_text(json.dumps(raw) + "\n" + json.dumps(frame) + "\n")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with TemporaryDirectory() as folder:
        directory = Path(folder)
        mode = sys.argv[1]
        board = fixture(directory, mode)
        # Even a confirmed request cannot reach a host bus from a browser test.
        with (
            patch("mb.console.bench.doctor", return_value={"issues": ["离线测试，未连接设备"]}),
            server(
                0,
                directory,
                board=board,
                read_only=mode == "readonly",
                lab=mode == "lab",
                bench=mode == "bench",
            ) as http,
        ):
            # Server.__exit__ closes both real-time control and the training
            # process group before the temporary run directory is removed.
            print(f"http://127.0.0.1:{http.server_port}", flush=True)
            try:
                http.serve_forever()
            except KeyboardInterrupt:
                pass
