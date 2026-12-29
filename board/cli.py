"""Manage one diagnostic installation. Hardware targets are explicit and use SSH."""

import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path

from mb.board import SCENARIOS
from mb.board_client import REMOTE_ROOT, ssh_args
from mb.files import decode, encode

from . import install, package

OUT = Path("runs/board")
SCRIPT = Path(__file__).with_name("install.py")


def invoke(action, options, *, host=None, sim=None):
    if (sim is None) == (host is None):
        raise ValueError("请明确指定 --sim 目录或 --host SSH主机")
    argv = [action, "--options", encode(options).decode()]
    if sim is not None:
        command = [sys.executable, "-I", "-B", str(SCRIPT), *argv, "--sim", str(sim)]
        payload = b""
    else:
        command = [*ssh_args(host), shlex.join(["python3", "-I", "-B", "-", *argv])]
        payload = SCRIPT.read_bytes()
    proc = subprocess.run(command, input=payload, stdout=subprocess.PIPE, timeout=300)
    if proc.returncode:
        raise ValueError(f"{action} 失败，检查安装器输出和 make logs")
    return decode(proc.stdout)


def upload(host, archive):
    ssh = ssh_args(host)
    # Retain the previous compressed file as rsync's delta base. The installer
    # verifies the full transmitted digest before extracting to a staging folder.
    subprocess.run(
        [
            "rsync",
            "--checksum",
            "-e",
            shlex.join(ssh[:-1]),
            str(archive.resolve()),
            f"{host}:{REMOTE_ROOT}/candidate.tar.gz",
        ],
        check=True,
        timeout=600,
    )


def config(unit, simulation, scenario, bus, port):
    if not simulation and (not unit or scenario):
        raise ValueError("实机须指定 --unit 机器编号，禁止使用模拟场景")
    return dict(
        schema="mb.board.config.v1",
        unit=unit or "zero-sim",
        scenario=(scenario or "no-hat") if simulation else "real",
        bus=bus or ("/dev/i2c-3" if simulation else None),
        port=port or ("/dev/ttyS2" if simulation else None),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["provision", "deploy", "logs", "rollback", "stop", "sim"]
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--sim", type=Path, help="独立模拟板目录")
    group.add_argument("--host", help="已验证的 SSH 主机别名或 user@host")
    parser.add_argument("--scenario", choices=SCENARIOS)
    parser.add_argument("--package", type=Path, help="显式指定已构建的离线包")
    parser.add_argument("--unit")
    parser.add_argument("--bus")
    parser.add_argument("--port")
    parser.add_argument("--setup-system", action="store_true", help="启用用户开机服务及所选设备组")
    parser.add_argument(
        "--overlay", action="append", default=[], help="仅生成 Armbian 覆盖配置候选"
    )
    args = parser.parse_args()
    if args.action == "sim":
        if args.host:
            parser.error("board-sim 不能指定物理主机")
        args.sim = args.sim or OUT / "sim"
    if args.sim is None and args.host is None:
        parser.error("请指定 --sim 目录或 --host SSH主机")
    simulation = args.sim is not None
    if simulation and (args.setup_system or args.overlay):
        parser.error("模拟板不会更改操作系统")
    if args.action not in ("provision", "sim") and any(
        (args.scenario, args.unit, args.bus, args.port, args.setup_system, args.overlay)
    ):
        parser.error("板型和节点只在初始化时指定")
    if args.package and args.action not in ("deploy", "sim"):
        parser.error("--package 仅用于安装")
    target = dict(host=args.host, sim=args.sim)
    try:
        if args.host is not None:
            ssh_args(args.host)
        if args.action == "provision":
            cfg = config(args.unit, simulation, args.scenario, args.bus, args.port)
            result = invoke(
                "provision",
                dict(config=cfg, boot_setup=args.setup_system, overlays=args.overlay),
                **target,
            )
        elif args.action in ("deploy", "sim"):
            name = "simulation" if simulation else "linux-aarch64"
            archive = args.package or package.build(
                OUT / f"mb-board-{name}.tar.gz", simulation=simulation
            )
            options = dict(sha256=install.digest(archive))
            if simulation:
                options["package"] = str(archive.resolve())
                if args.action == "sim":
                    options["config"] = config(args.unit, True, args.scenario, args.bus, args.port)
            else:
                upload(args.host, archive)
            result = invoke(args.action, options, **target)
        else:
            result = invoke(args.action, {}, **target)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if args.action == "sim":
            print(f"打开台架 · ./mb console --bench --board-sim {shlex.quote(str(args.sim))}")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"板端操作未完成 · {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
