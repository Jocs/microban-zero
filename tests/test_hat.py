"""Synthetic attachments and an in-memory bus. Never access any device node."""

import hashlib
import json
from contextlib import nullcontext

import pytest
from PIL import Image

from mb import diagnostics
from mb.__main__ import main
from mb.diagnostics import hat

BUS = "/dev/i2c-3"
CHECK = ["imu", "identify", "board.json"]
READ = [*CHECK, "--bus", BUS, "--output", "ids.json"]
BENCH = [
    "imu",
    "bench",
    "--bus",
    BUS,
    "--driver",
    "bmi088",
    "--board",
    "board.json",
    "--output",
    "bench.jsonl",
]
PROOF = ["--evidence", "ids.json"]


class FakeBus:
    def __init__(self):
        self.calls = []
        self.ids = {0x19: 30, 0x68: 15}

    def read_byte_data(self, addr, reg):
        self.calls.append((addr, reg))
        if addr not in self.ids:
            raise OSError("NACK")
        return self.ids[addr]


@pytest.fixture
def board(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(diagnostics, "i2c", pytest.fail)
    assert main([*CHECK, "--template"]) == 0
    path = tmp_path / "board.json"
    record = diagnostics.load(path)
    assert not record["routing_verified"]
    assert record["board"] == hat.C1 and not record["silkscreen"]
    assert main(READ) != 0
    record.update(
        unit="synthetic",
        operator="test",
        silkscreen="ASE01187-C1",
        sda_pin=3,
        scl_pin=5,
        board_photo="board.png",
        u11_photo="chip.png",
        u11_first_line="365",
        bom_file="example.txt",
        bom_u11="BMI088",
        route="fake",
        bus=BUS,
        logic_only=True,
        routing_verified=True,
        external_imus_disconnected=True,
    )
    for path_key in ("board_photo", "u11_photo"):
        Image.new("RGB", (10, 10)).save(record[path_key])
    (tmp_path / "example.txt").write_text("synthetic")
    monkeypatch.setattr(hat, "C1_BOM", hashlib.sha256(b"synthetic").hexdigest())
    path.write_text(json.dumps(record))
    return path


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("board", "JoyandAI Zero_Robot_HAT v1.4"),
        ("u11_first_line", "088E"),
        ("bom_u11", "LSM6DSV16X"),
        ("route", ""),
        ("routing_verified", 1),
        ("external_imus_disconnected", False),
        ("logic_only", False),
        ("bus", "/dev/i2c-4"),
        ("board_photo", "missing"),
        ("u11_photo", "example.txt"),
        ("board", hat.JOY),
        ("board", "Pollen RPI_Robot_HAT D1"),
        ("silkscreen", "ASE01187-D1"),
        ("sda_pin", 27),
        ("scl_pin", 28),
        ("scl_pin", True),
    ],
)
def test_inconsistent_record_blocks_open(board, key, value):
    record = diagnostics.load(board)
    record[key] = value
    board.write_text(json.dumps(record))
    assert main(READ) != 0


def test_c1_requires_matching_bom_and_no_implicit_open(board, monkeypatch):
    assert main([*CHECK, "--template"]) != 0
    assert main([*CHECK, "--bus", BUS]) != 0
    assert main([*CHECK, "--output", "ids.json"]) != 0
    assert main(BENCH) != 0
    assert main(CHECK) == 2
    monkeypatch.setattr(hat, "C1_BOM", "0" * 64)
    assert main(READ) != 0
    record = diagnostics.load(board)
    record.update(board=hat.JOY, silkscreen="Zero_Robot_HAT v1.6")
    board.write_text(json.dumps(record))
    assert main(CHECK) == 2
    monkeypatch.setattr(hat, "D1_BOM", hashlib.sha256(b"synthetic").hexdigest())
    assert main(READ) != 0


@pytest.mark.parametrize("error", ["wrong", "missing", "none"])
def test_read_recheck_and_bench_gate(board, monkeypatch, error):
    device = FakeBus()
    if error == "wrong":
        device.ids[0x19] = 0
    if error == "missing":
        del device.ids[0x68]
    monkeypatch.setattr(diagnostics, "i2c", lambda _: nullcontext(device))
    assert main(READ) == (0 if error == "none" else 2)
    assert device.calls == [(0x19, 0), (0x68, 0)]
    monkeypatch.setattr(diagnostics, "i2c", pytest.fail)
    proof = board.parent / "ids.json"
    report = diagnostics.load(proof)
    assert not report["motion_enabled"]
    assert main(READ) != 0
    if error != "none":
        assert report["result"] == "BLOCKED"
        assert report["chip_ids"].get("0x19") == "0x0" or "NACK" in report["chip_ids"]["0x68"]
        report["result"] = "MATCH"
        proof.write_text(json.dumps(report))
        assert main([*CHECK, *PROOF]) != 0
        assert main([*BENCH, *PROOF]) != 0
        return
    assert main([*CHECK, *PROOF]) == 0
    # Never trust old IDs to authorize a write to a different device.
    device.ids[0x68] = 0
    monkeypatch.setattr(diagnostics, "i2c", lambda _: nullcontext(device))
    assert main([*BENCH, *PROOF]) != 0
    assert device.calls == [(0x19, 0), (0x68, 0)] * 2
    monkeypatch.setattr(diagnostics, "i2c", pytest.fail)
    record = diagnostics.load(board)
    board.write_text(json.dumps(dict(record, unit="other")))
    assert main([*CHECK, *PROOF]) != 0
    board.write_text(json.dumps(record))
    Image.new("RGB", (10, 10), "red").save(record["u11_photo"])
    assert main([*CHECK, *PROOF]) != 0
    assert main([*BENCH, *PROOF, "--output", "again.jsonl"]) != 0
