"""Byte-level offline checks. No serial paths or I²C devices opened."""

import argparse
import hashlib
import json
import struct

import numpy as np
import pytest
from PIL import Image

import mb.diagnostics as cli
from mb.diagnostics import calibration, fixtures, hat, imu, shadow
from mb.diagnostics import feetech as ft
from mb.joints import JOINTS, ROOT


def synthetic():
    """In-memory data only. Simulates operator fields to reach read-only transport checks."""
    record = calibration.template()
    record.update(
        calibration_version="synthetic-test",
        source="measured",
        bus="/dev/i2c-3",
        port="/dev/ttyS2",
        sync_read_verified=True,
    )
    record["imu"].update(
        driver="bmi088",
        rotation_body_from_imu=np.eye(3).tolist(),
        gyro_bias_rad_s=[0] * 3,
        accel_offset_g=[0] * 3,
        accel_scale=[1] * 3,
        verified_by="fixture",
    )
    for joint in JOINTS:
        record["joints"][joint.name].update(
            id=joint.id,
            model="HD-1910-C001",
            firmware="3.46",
            model_code="10.1",
            map_verified=True,
            mode=4,
            offset=-8,
            zero_tick=2048,
            sign=-1,
            lower_rad=-0.5,
            upper_rad=0.5,
            max_rate_rad_s=0.5,
            fixture_rad=0.1,
            fixture_tick=1983,
            verified_by="fixture",
        )
    return record


@pytest.fixture
def calibrated(tmp_path, monkeypatch):
    """Bind the simulated revision, photos and identity to a temporary profile."""
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "hat"
    root.mkdir()
    (root / "bom.csv").write_bytes(b"synthetic")
    monkeypatch.setattr(hat, "C1_BOM", hashlib.sha256(b"synthetic").hexdigest())
    Image.new("RGB", (10, 10)).save(root / "fixture.png")
    board = dict(
        hat.TEMPLATE,
        unit="fixture-C1",
        operator="fixture",
        silkscreen="ASE01187-C1",
        board_photo="fixture.png",
        u11_photo="fixture.png",
        u11_first_line="365",
        bom_file="bom.csv",
        bom_u11="BMI088",
        route="fixture",
        sda_pin=3,
        scl_pin=5,
        bus="/dev/i2c-3",
        logic_only=True,
        routing_verified=True,
        external_imus_disconnected=True,
    )
    path = root / "board.json"
    hat.save_new(path, board)
    evidence = root / "id.json"
    hat.save_new(evidence, hat.read(hat.bind(path, board), I2C()))
    cfg = synthetic()
    cfg.update(
        hat_unit=board["unit"],
        hat_board="hat/board.json",
        hat_evidence="hat/id.json",
        hat_evidence_sha256=hashlib.sha256(evidence.read_bytes()).hexdigest(),
    )
    return cfg


def test_template_and_scope(calibrated):
    template = cli.load(ROOT / "configs/calibration.template.json")
    assert template == calibration.template()
    assert calibration.audit(template)["issues"]
    assert template["hat_revision"] == hat.C1 and template["hat_unit"] is None
    cfg = calibrated
    assert calibration.audit(cfg)["whole_body_audit"]
    cfg["joints"]["head"]["id"] = None
    for scope, n in (("left_ankle", 2), ("left_leg", 6), ("legs", 12)):
        report = calibration.audit(cfg, scope)
        assert report["checked"] == n and report["issues"] == []
        assert not report["whole_body_audit"] and not report["motion_enabled"]
    assert not calibration.audit(cfg)["whole_body_audit"]
    cfg["motion_enabled"] = True
    with pytest.raises(ValueError):
        calibration.audit(cfg)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("firmware", "4.5"),
        ("map_verified", False),
        ("sign", 1),
        ("zero_tick", 4095),
        ("lower_rad", float("nan")),
        ("mode", 3),
        ("verified_by", ""),
        ("id", 41),
        ("fixture_tick", 2048),
        ("max_rate_rad_s", 0),
        ("model", "XL330"),
    ],
)
def test_unsafe_joint_rejected(key, value, calibrated):
    cfg = calibrated
    cfg["joints"]["left_knee"][key] = value
    assert calibration.audit(cfg)["issues"][0].startswith("left_knee")


def test_matrix_reflection_and_duplicate_keys(tmp_path, calibrated):
    cfg = calibrated
    cfg["imu"]["rotation_body_from_imu"][0][0] = -1
    assert calibration.audit(cfg)["issues"]
    path = tmp_path / "duplicate.json"
    path.write_text('{"motion_enabled":true,"motion_enabled":false}')
    with pytest.raises(ValueError):
        cli.load(path)


def status(device, data, error=0):
    body = bytes([device, len(data) + 2, error]) + data
    return b"\xff\xff" + body + bytes([255 - sum(body) % 256])


def test_protocol_vectors_and_failures():
    assert ft.read_request([1], ft.FEEDBACK) == bytes.fromhex("ff ff 01 04 02 38 0f b1")
    assert ft.read_request([15, 16], ft.FEEDBACK) == bytes.fromhex("ff ff fe 06 82 38 0f 0f 10 13")
    frame = status(1, b"\x11")
    valid = frame + status(2, b"\x22")
    assert ft.replies(valid, [2, 1], 1) == {1: b"\x11", 2: b"\x22"}
    for bad in (
        frame * 2,
        valid + b"x",
        valid[:-1] + b"x",
        frame + status(3, b"x"),
        valid[:3] + b"x" + valid[4:],
        frame + status(2, b"x", 2),
        b"\x00" + valid[1:],
    ):
        with pytest.raises(ValueError):
            ft.replies(bad, [1, 2], 1)
    for raw in (frame, valid[:-1]):
        with pytest.raises(TimeoutError):
            ft.replies(raw, [1, 2], 1)
    for ids in ([], [1, 1], [254], [-1], [True], list(range(20))):
        with pytest.raises(ValueError):
            ft.read_request(ids, ft.FEEDBACK)
    with pytest.raises(ValueError):
        ft.read_request([15], (42, 2))


class Serial:
    """Raw 8N1 reply stream in reverse order. Assert wire-level READ-only behavior."""

    def __init__(self):
        self.tx = []
        self.rx = b""
        self.truncate = False
        self.fw = 46
        self.torque = 0
        self.status = 0
        self.tick = 2048
        self.volts = 74
        self.temp = 30
        self.current = 0x8001

    @property
    def in_waiting(self):
        return len(self.rx)

    def reset_input_buffer(self):
        self.rx = b""

    def read(self, n):
        data, self.rx = self.rx[:n], self.rx[n:]
        return data

    def write(self, packet):
        assert packet[:2] == b"\xff\xff" and sum(packet[2:]) % 256 == 255
        assert packet[3] == len(packet) - 4
        assert packet[4] in (2, 130)
        self.tx.append(packet)
        ids = [packet[2]] if packet[4] == 2 else packet[7:-1]
        start, n = packet[5:7]
        for device in reversed(ids):
            memory = bytearray(71)
            memory[:6] = bytes([3, self.fw, 0, 10, 1, device])
            memory[11:13] = b"\xff\x0f"
            memory[30:34] = bytes([1, 8, 128, 4])
            memory[13:16] = bytes([70, 84, 40])
            memory[28] = 100
            memory[40] = self.torque
            memory[56:] = struct.pack(
                "<HHHBBBBBHH",
                self.tick,
                0x8002,
                0x0403,
                self.volts,
                self.temp,
                0,
                self.status,
                0,
                2050,
                self.current,
            )
            self.rx += status(device, memory[start : start + n])
        if self.truncate:
            self.rx = self.rx[:-3]
        return len(packet)


def test_recovery_and_sync():
    serial = Serial()
    events = []
    bus = ft.ReadBus(serial, events.append)
    with pytest.raises(ValueError):
        ft.inspect(bus, [15, 16])
    assert serial.tx == []
    serial.truncate = True
    with pytest.raises(TimeoutError):
        bus.read([15, 16], ft.FEEDBACK)
    assert not events[-1]["valid"] and events[-1]["rx"]
    serial.truncate = False
    serial.rx = b"\xff\xff\x0f"  # stale data from previous transaction
    info = ft.inspect(bus, [15, 16], unique=True)
    assert [x["id"] for x in info] == [15, 16]
    assert info[0]["offset"] == -8 and info[0]["model_code"] == "10.1"
    fb = info[0]["candidate_feedback"]
    assert [fb[k] for k in ("tick", "speed_raw", "load_permille", "voltage_v", "current_ma")] == [
        2048,
        -2,
        -3,
        7.4,
        -6.5,
    ]
    assert serial.tx[-1][4] == 0x82


class I2C:
    def __init__(self):
        self.reg = {(imu.ACC, 0): 30, (imu.GYRO, 0): 15, (imu.ACC, 3): 128, (imu.GYRO, 14): 1}
        self.reg.update({(d, r): v for d, r, v, _ in imu.SETTINGS})
        self.writes = []
        self.reads = []

    def read_byte_data(self, device, reg):
        self.reads.append((device, reg))
        return self.reg[device, reg]

    def write_byte_data(self, d, r, v):
        self.writes.append((d, r, v))
        self.reg[d, r] = v

    def read_i2c_block_data(self, d, r, n):
        if (d, r) == (imu.ACC, 0x22):
            return b"\xff\xe0"
        if (d, r) == (imu.ACC, 0x12):
            return struct.pack("<hhh", 0, 0, 10923)
        assert (d, r) == (imu.GYRO, 0x3F)
        return struct.pack("<hhh", 0, -10, 0) * (n // 6)


def test_probe_fail_closed():
    i2c = I2C()
    assert imu.probe(i2c)["matches_bmi088"]
    assert i2c.reads == [(0x19, 0), (0x68, 0)] and not i2c.writes
    i2c.reg[imu.ACC, 0] = 42
    with pytest.raises(ValueError):
        imu.prepare(i2c, initialize=True)
    assert not i2c.writes


def test_fresh_pairs_and_gravity():
    i2c = I2C()
    i2c.reg[imu.ACC, 3] = 0
    assert imu.sample(i2c) is None
    i2c.reg[imu.ACC, 3] = 128
    i2c.reg[imu.GYRO, 14] = 0
    assert imu.sample(i2c) is None
    i2c.reg[imu.GYRO, 14] = 2
    row = imu.sample(i2c)
    assert row["skipped_gyro"] == 1 and row["temperature_c"] == 22.875
    filt = imu.Gravity(synthetic()["imu"])
    omega, g = filt.update(row)
    assert omega[1] < 0 and np.allclose(g, [0, 0, -1])
    with pytest.raises(ValueError):
        filt.update(row)
    i2c.reg[imu.GYRO, 14] = 0x80 | 99
    with pytest.raises(OSError):
        imu.sample(i2c)


class Clock:
    def __init__(self):
        self.t = 0.0

    def monotonic(self):
        return self.t

    def monotonic_ns(self):
        return round(self.t * 1e9)

    def sleep(self, t):
        self.t += t


class FixturePolicy:
    """Local callable test double, never packaged or used for physical inference."""

    kind = "PPO"
    scale = 0.25
    clip = 1.0
    reference = np.zeros(18)

    def __call__(self, obs):
        assert obs.shape == (63,) and obs[5] == -1
        return np.full(18, -0.5)


def test_shadow_wire_and_timing(monkeypatch, calibrated):
    clock = Clock()
    monkeypatch.setattr(shadow, "time", clock)
    monkeypatch.setattr(imu, "time", clock)
    i2c, serial = I2C(), Serial()
    packets, rows = [], []
    bus = ft.ReadBus(serial, packets.append)
    shadow.run(calibrated, FixturePolicy(), bus, i2c, 3, rows.append)
    assert len(rows) == 3 and not i2c.writes
    assert len(packets) == 19 * 3 + 3
    assert all(p[4] == 2 for p in serial.tx[:-3])
    assert all(p[4] == 0x82 and p[5:7] == bytes([56, 15]) for p in serial.tx[-3:])
    assert rows[0]["target_ticks"][0] > 2048 and rows[0]["target_ticks"][-1] == 2048
    assert all(not row["motion_enabled"] for row in rows)
    assert np.allclose(rows[0]["observation"][42:60], 0)
    assert np.allclose(rows[1]["observation"][42:60], -0.5)
    assert np.allclose([row["start_ms"] for row in rows], [20, 40, 60])
    assert rows[0]["dq"][0] == pytest.approx(0.732 * 2 * np.pi / 30)
    assert rows[0]["target_rad"][0] == pytest.approx(-0.01)
    i2c.reg[imu.ACC, 3] = 0
    with pytest.raises(TimeoutError):
        shadow.run(calibrated, FixturePolicy(), bus, i2c, 1, rows.append)
    assert len(rows) == 3


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("fw", 47),
        ("torque", 1),
        ("tick", 4096),
        ("status", 32),
        ("temp", 70),
        ("volts", 85),
        ("current", 0x8064),
    ],
)
def test_shadow_aborts(monkeypatch, field, value, calibrated):
    clock = Clock()
    monkeypatch.setattr(shadow, "time", clock)
    monkeypatch.setattr(imu, "time", clock)
    serial = Serial()
    setattr(serial, field, value)
    bus = ft.ReadBus(serial, lambda _: None)
    with pytest.raises(ValueError):
        shadow.run(calibrated, FixturePolicy(), bus, I2C(), 1, pytest.fail)
    policy = FixturePolicy()
    policy.kind = "MOCK"
    with pytest.raises(ValueError):
        shadow.check_profile(calibrated, policy)


def invoke(args):
    parser = argparse.ArgumentParser()
    cli.add_commands(parser.add_subparsers())
    opts = parser.parse_args(args)
    return opts.func(opts)


def test_incomplete_commands_do_not_open_devices(monkeypatch, capsys):
    monkeypatch.setattr(cli, "i2c", pytest.fail)
    monkeypatch.setattr(cli, "serial_port", pytest.fail)
    for arguments in (
        "imu",
        "imu probe",
        "imu bench --bus /dev/i2c-3",
        "imu bench --bus /dev/i2c-3 --driver bmi088",
        "bus inspect --ids 1",
        "calibrate audit",
        "shadow --policy fake",
    ):
        assert invoke(arguments.split()) == 2
        assert "usage" in capsys.readouterr().out
    assert invoke(["calibrate", "audit", str(ROOT / "configs/calibration.template.json")]) == 2
    assert not json.loads(capsys.readouterr().out)["whole_body_audit"]


def test_six_faces_validation(tmp_path):
    rotation = np.array([[0, 1, 0], [-1, 0, 0], [0, 0, 1]])
    bias = np.array([0.001, 0.002, 0.003])
    offset = np.array([0.01, -0.02, 0.03])
    scale = np.array([1.02, 0.98, 1.01])

    def write(name, pose, omega):
        with (tmp_path / f"{name}.jsonl").open("w") as out:
            for i in range(101):
                record = {
                    "received_ns": i * 10_000_000,
                    "valid": True,
                    "accel_g": (rotation.T @ pose / scale + offset).tolist(),
                    "gyro_rad_s": (rotation.T @ omega + bias).tolist(),
                }
                out.write(json.dumps(record) + "\n")

    for axis, vec in zip("xyz", np.eye(3), strict=True):
        write(f"pos{axis}", vec, np.zeros(3))
        write(f"neg{axis}", -vec, np.zeros(3))
        write(f"turn{axis}", vec, vec * np.pi / 2)
        if axis != "z":
            write(f"tilt{axis}", (vec + [0, 0, 1]) / np.sqrt(2), np.zeros(3))
    result = fixtures.verify(tmp_path)
    assert result["within_budget"] and np.allclose(
        result["candidate"]["rotation_body_from_imu"], rotation
    )
    assert np.allclose(result["candidate"]["accel_offset_g"], offset)
    assert np.allclose(result["candidate"]["accel_scale"], scale)
    write("turny", np.zeros(3), [0, -np.pi / 2, 0])
    assert not fixtures.verify(tmp_path)["within_budget"]


def test_cli_capture_and_summary(monkeypatch, tmp_path, capsys, calibrated):
    from contextlib import nullcontext

    clock = Clock()
    monkeypatch.setattr(imu, "time", clock)
    i2c, serial = I2C(), Serial()
    monkeypatch.setattr(cli, "i2c", lambda _: nullcontext(i2c))
    monkeypatch.setattr(cli, "serial_port", lambda _: nullcontext(serial))
    assert invoke(["imu", "probe", "--bus", "test"]) == 0
    assert json.loads(capsys.readouterr().out)["matches_bmi088"]
    assert not i2c.writes
    out = tmp_path / "imu.jsonl"
    assert (
        invoke(
            [
                "imu",
                "bench",
                "--bus",
                calibrated["bus"],
                "--driver",
                "bmi088",
                "--board",
                calibrated["hat_board"],
                "--evidence",
                calibrated["hat_evidence"],
                "--seconds",
                ".04",
                "--output",
                str(out),
            ]
        )
        == 0
    )
    stats = json.loads(capsys.readouterr().out)
    assert stats["expected"]["hat"]["binding"]["record"]["board"] == hat.C1
    assert stats["actual"]["samples"] == len(out.read_text().splitlines())
    assert stats["result"] == "CAPTURED"
    assert {(d, r) for d, r, _ in i2c.writes} == {(d, r) for d, r, _, _ in imu.SETTINGS}
    out = tmp_path / "read.jsonl"
    options = ["bus", "inspect", "--ids", "15", "--port", "test", "--output", str(out)]
    assert invoke(options) is None
    stats = json.loads(capsys.readouterr().out)
    assert stats["actual"][0]["id"] == 15
    assert stats["actual"][0]["interpretation"] == "UNVERIFIED"
    assert all(row["valid"] for row in map(json.loads, out.read_text().splitlines()))
    with pytest.raises(ValueError, match="日志已存在"):
        invoke(options)
    serial.truncate = True
    options[-1] = str(tmp_path / "fault.jsonl")
    with pytest.raises(ValueError, match="残包"):
        invoke(options)
    failure = json.loads(capsys.readouterr().out)
    assert failure["result"] == "FAIL"
    assert "reason" in failure
    assert not json.loads((tmp_path / "fault.jsonl").read_text())["valid"]


def test_passive_trace():
    def entry(direction, start, data):
        return json.dumps(
            {
                "direction": direction,
                "start_us": start,
                "end_us": start + len(data) * 10,
                "hex": data.hex(),
            }
        )

    tx = entry("tx", 0, ft.read_request([15, 16], ft.FEEDBACK))
    one = entry("rx", 145, status(16, bytes(15)))
    two = entry("rx", 360, status(15, bytes(15)))
    observed = entry("tx", 600, bytes.fromhex("ff ff fe 0a 83 2a 02 0f 00 08 10 00 08 19"))
    report = cli.trace.analyse([tx, one, two, observed])
    assert report["min_turn_us"] == 30 and report["max_turn_us"] == 45
    assert report["sync_writes_seen"] == 1 and not report["motion_enabled"]
    for stream in (
        [tx, one],
        [tx, one, observed],
        [tx, one, one],
        [tx, two, one],
        [tx, entry("rx", 90, status(16, bytes(15)))],
        [tx, one, two, entry("tx", 600, b"bad")],
    ):
        with pytest.raises(ValueError):
            cli.trace.analyse(stream)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("hat_revision", "Pollen RPI_Robot_HAT D1"),
        ("hat_revision", hat.JOY),
        ("hat_unit", "other"),
        ("hat_evidence_sha256", "0" * 64),
        ("hat_board", "../board.json"),
        ("hat_evidence", None),
        ("bus", None),
        ("bus", "/dev/i2c-4"),
    ],
)
def test_shadow_profile_rejects_hat_mismatch(calibrated, key, value):
    calibrated[key] = value
    result = calibration.audit(calibrated)
    assert not result["whole_body_audit"] and result["issues"][0].startswith("hat:")
    with pytest.raises(ValueError):
        shadow.check_profile(calibrated, FixturePolicy())


def test_shadow_checks_files_before_hardware(monkeypatch, tmp_path, calibrated):
    from mb import policy

    path = tmp_path / "robot.json"
    path.write_text(json.dumps(calibrated))
    nested = tmp_path / "subdir"
    nested.mkdir()
    monkeypatch.chdir(nested)
    assert invoke(["calibrate", "audit", str(path)]) == 0
    (tmp_path / "hat/id.json").write_bytes(b"{}")
    assert invoke(["calibrate", "audit", str(path)]) == 2
    monkeypatch.setattr(policy, "OnnxPolicy", lambda _: FixturePolicy())
    monkeypatch.setattr(cli, "node", lambda *_: pytest.fail("must reject before device checks"))
    with pytest.raises(ValueError, match="整机标定"):
        invoke(["shadow", "--profile", str(path), "--policy", "fixture"])


def test_shadow_live_imu_mismatch_sends_no_packets(calibrated):
    i2c, serial = I2C(), Serial()
    i2c.reg[imu.GYRO, 0] = 0
    with pytest.raises(ValueError, match="BMI088"):
        shadow.run(
            calibrated, FixturePolicy(), ft.ReadBus(serial, pytest.fail), i2c, 1, pytest.fail
        )
    assert not serial.tx and not i2c.writes
