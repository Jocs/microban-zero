"""Optional diagnostics. Device nodes are never discovered or opened by default."""

import json
import os
import platform
import re
import stat
import time
from contextlib import contextmanager
from importlib import metadata
from pathlib import Path

from mb.records import JsonLog, save
from mb.records import metadata as record_metadata

from . import feetech, hat, imu, shadow, trace
from .calibration import SCOPES, audit
from .fixtures import verify


def report(data):
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))


def load(path):
    def unique(items):
        if len(dict(items)) != len(items):
            raise ValueError("配置出现重复字段")
        return dict(items)

    path = Path(path)
    if not path.is_file():
        raise ValueError(f"需要普通 JSON 文件 {path}")
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def node(path, kind):
    pattern = r"/dev/i2c-[0-9]+" if kind == "bus" else r"/dev/tty(?:S|AMA|USB|ACM)[0-9]+"
    if not isinstance(path, str) or not re.fullmatch(pattern, path):
        raise ValueError(f"显式指定 {kind} 字符设备绝对路径，禁止自动扫描")
    if platform.system() != "Linux" or not stat.S_ISCHR(os.stat(path).st_mode):
        raise ValueError(f"{path} 必须是 Linux 字符设备")
    return path


def i2c(path):
    device = node(path, "bus")
    from smbus2 import SMBus

    return SMBus(device)


def serial_port(path):
    device = node(path, "port")
    import serial

    return serial.Serial(
        device, baudrate=1_000_000, timeout=0.012, write_timeout=0.01, exclusive=True
    )


def doctor(args):
    cmdline = Path("/proc/cmdline")
    consoles = (
        [item for item in cmdline.read_text().split() if item.startswith(("console=", "earlycon"))]
        if cmdline.exists()
        else []
    )
    findings = []
    devices = {}
    for k in ("bus", "port"):
        value = getattr(args, k)
        if value:
            try:
                path = node(value, k)
                devices[path] = os.access(path, os.R_OK | os.W_OK)
                if not devices[path]:
                    findings.append(f"{path} 权限不足")
                if k == "port" and any(Path(path).name in c for c in consoles):
                    findings.append(f"{path} 与 UART console 冲突")
            except (OSError, ValueError) as exc:
                findings.append(str(exc))
    versions = {}
    for name in ("numpy", "onnxruntime", "smbus2", "pyserial"):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            findings.append(f"缺少 {name}，请 make setup")
    if args.profile:
        findings.extend(audit(load(args.profile))["issues"])
    if args.policy:
        from mb.policy import OnnxPolicy

        policy = OnnxPolicy(args.policy)
        if policy.kind == "MOCK":
            findings.append("MOCK 禁止用于实机")
    report(
        {
            "system": platform.platform(),
            "python": platform.python_version(),
            "packages": versions,
            "kernel_console": consoles,
            "devices_rw": devices,
            "issues": findings,
            "check_manually": [
                "UART 引导日志与 serial-getty 占用",
                "I²C3 M0/M1 复用与 FUSB302",
                "核对芯片和固件，策略模型必须匹配关节与资产哈希",
            ],
            "motion_enabled": False,
        }
    )
    return 2 if findings else 0


def probe(args):
    with i2c(args.bus) as device:
        result = imu.probe(device)
    report(result)
    return 0 if result["matches_bmi088"] else 2


def identify(args):
    if (args.output is not None) != (args.bus is not None):
        raise ValueError("只读采证须同时给出 --bus 与 --output 新文件")
    if args.template:
        hat.save_new(args.board, hat.TEMPLATE)
        report({"template": str(args.board), "result": "NOT_RUN"})
        return 0
    binding = hat.bind(args.board, load(args.board), args.bus)
    if args.evidence is not None:
        evidence = load(args.evidence)
        hat.verify(binding, evidence)
    elif args.bus is not None:
        path = destination(args, "hat")
        with i2c(args.bus) as device:
            evidence = hat.read(binding, device)
        hat.save_new(path, evidence)
    else:
        report({"binding": binding, "result": "NOT_RUN"})
        return 2
    report(evidence)
    return 0 if evidence["result"] == "MATCH" else 2


def destination(args, command):
    path = (
        Path(args.output)
        if args.output
        else Path("runs/diagnostics") / f"{command}-{time.time_ns()}.jsonl"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() or path.is_symlink():
        raise ValueError(f"日志已存在，请另选路径 {path}")
    return path


@contextmanager
def capture(args, scenario, expected):
    path = destination(args, scenario)
    summary = path.with_suffix(path.suffix + ".summary.json")
    if summary.exists() or summary.is_symlink():
        raise ValueError(f"摘要文件已存在，请另选路径 {summary}")
    data = record_metadata("hardware-diagnostic", scenario, seed=None)
    data.update(
        expected=expected,
        actual={},
        timebase="monotonic",
        evidence=str(path),
        motion_enabled=False,
        summary=str(summary),
    )
    try:
        with JsonLog(path) as log:
            yield log, data
        data.setdefault("result", "CAPTURED")
    except (Exception, KeyboardInterrupt) as exc:
        data.update(result="FAIL", reason=str(exc) or type(exc).__name__)
        raise
    finally:
        save(summary, data)
        report(data)


def bench(args):
    if not 0 < args.seconds <= 3600:
        raise ValueError("采样时长应在 (0,3600] 秒内")
    expected = {"nominal_hz": 100, "seconds": args.seconds}
    if args.board is not None or args.evidence is not None:
        if args.board is None or args.evidence is None:
            raise ValueError("板卡核验须同时提供 --board 和 --evidence")
        binding = hat.bind(args.board, load(args.board), args.bus)
        expected["hat"] = load(args.evidence)
        hat.verify(binding, expected["hat"])
    with capture(args, "imu", expected) as (log, data):
        with i2c(args.bus) as device:
            stats = imu.bench(device, args.seconds, log.write)
        data["actual"] = stats
        if stats["samples"] < 2 or stats["read_errors"] or stats["overrun_flag_count"]:
            data["result"] = "FAIL"
            return 2
    return 0


def inspect(args):

    ids = [int(x) for x in args.ids.split(",")]
    feetech.read_request(ids, feetech.FEEDBACK)
    if len(ids) > 1 and not args.confirmed_unique:
        raise ValueError("先逐颗单独核验 ID 和同步读支持，再加 --confirmed-unique")
    with capture(args, "bus", {"ids": ids}) as (log, data), serial_port(args.port) as serial:
        data["actual"] = feetech.inspect(
            feetech.ReadBus(serial, log.write), ids, args.confirmed_unique
        )


def check_trace(args):
    with Path(args.file).open(encoding="utf-8") as stream:
        report(trace.analyse(stream))


def calibrate(args):
    result = audit(load(args.file), args.scope)
    report(result)
    return 2 if result["issues"] else 0


def verify_fixtures(args):
    result = verify(args.directory)
    report(result)
    return 0 if result["within_budget"] else 2


def verify_export(policy, evidence):
    """Bind shadow reads to a numerically checked export before opening devices."""
    errors = (evidence.get("max_error"), evidence.get("torch_max_error"))
    if (
        policy.kind != "PPO"
        or evidence.get("kind") != "PPO"
        or evidence.get("model_sha256") != policy.model_sha256
        or not re.fullmatch("[0-9a-f]{64}", str(evidence.get("checkpoint_sha256")))
        or type(evidence.get("count")) is not int
        or evidence["count"] <= 255
        or any(type(v) not in (int, float) or not 0 <= v < 1e-4 for v in errors)
    ):
        raise ValueError("策略缺少匹配的 PPO 训练器与 ONNX 一致性证据")


def observe(args):
    from mb.policy import OnnxPolicy

    if not 1 <= args.frames <= 180000:
        raise ValueError("影子采集帧数应为 1–180000")
    record = load(args.profile)
    policy = OnnxPolicy(args.policy)
    shadow.check_profile(record, policy)
    verify_export(policy, load(Path(args.policy) / "verification.json"))
    port = node(record.get("port"), "port")
    bus = node(record.get("bus"), "bus")
    with capture(args, "shadow", {"frames": args.frames}) as (log, data):
        data["actual"].update(
            frames=0,
            calibration=record["calibration_version"],
            model_sha256=policy.model_sha256,
        )

        def emit(tick):
            log.write(tick)
            data["actual"]["frames"] += 1

        with serial_port(port) as serial, i2c(bus) as device:
            transport = feetech.ReadBus(serial, lambda item: log.write({"raw": item}))
            shadow.run(record, policy, transport, device, args.frames, emit)


def dispatch(args):
    if any(getattr(args, key, None) in (None, "") for key in args._needs):
        args._parser.print_help()
        return 2
    try:
        return args._run(args)
    except (
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        ImportError,
        OSError,
        BufferError,
    ) as exc:
        raise ValueError(f"诊断中止，检查设备路径、资料版本与输入数据。{exc}") from exc


def add_commands(subparsers):
    def cmd(parent, name, callback, *needs, help):
        parser = parent.add_parser(name, help=help, description=help)
        parser.set_defaults(func=dispatch, _run=callback, _needs=needs, _parser=parser)
        return parser

    def group(name):
        parser = subparsers.add_parser(name)
        parser.set_defaults(func=lambda _: parser.print_help() or 2)
        return parser.add_subparsers()

    p = cmd(subparsers, "doctor", doctor, help="软件和配置自检，不打开设备")
    for key in ("port", "bus", "profile", "policy"):
        p.add_argument("--" + key)
    sensor = group("imu")
    p = cmd(sensor, "probe", probe, "bus", help="仅核对 BMI088 两个身份寄存器")
    p.add_argument("--bus")
    p = cmd(sensor, "identify", identify, "board", help="逐板采证或离线复核，见 docs/hat.md")
    p.add_argument("board", type=Path, nargs="?")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--template", action="store_true", help="新建空记录")
    mode.add_argument("--bus", help="仅双读身份寄存器，须指定 --output")
    mode.add_argument("--evidence", type=Path, help="离线复核已有读数和附件")
    p.add_argument("--output", type=Path, help="保存采证结果的新 JSON 文件")
    p = cmd(
        sensor, "bench", bench, "bus", "driver", help="仅限已核实的 BMI088，初始化易失寄存器并采样"
    )
    p.add_argument("--bus")
    p.add_argument("--driver", choices=["bmi088"])
    p.add_argument("--seconds", type=float, default=60.0)
    p.add_argument("--board", type=Path, help="逐板记录文件，配合 --evidence")
    p.add_argument("--evidence", type=Path, help="逐板双读结果，配合 --board")
    p.add_argument("--output")
    p = cmd(sensor, "verify", verify_fixtures, "directory", help="六面拟合，独立斜面及转动复查")
    p.add_argument("directory", nargs="?")
    bus = group("bus")
    p = cmd(bus, "trace", check_trace, "file", help="离线核对逻辑分析仪字节流")
    p.add_argument("file", nargs="?")
    p = cmd(bus, "inspect", inspect, "port", "ids", help="只读 FT-SCS，先逐颗核对")
    p.add_argument("--port")
    p.add_argument("--ids", metavar="15,16")
    p.add_argument("--confirmed-unique", action="store_true")
    p.add_argument("--output")
    p = cmd(group("calibrate"), "audit", calibrate, "file", help="离线检查实测记录，禁止运动")
    p.add_argument("file", nargs="?")
    p.add_argument("--scope", choices=tuple(SCOPES), default="all")
    p = cmd(subparsers, "shadow", observe, "profile", "policy", help="实机只读影子推理")
    p.add_argument("--profile")
    p.add_argument("--policy")
    p.add_argument("--frames", type=int, default=50)
    p.add_argument("--output")
