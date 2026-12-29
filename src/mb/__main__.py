import argparse
import sys
from pathlib import Path

from .demo import DEMO, demo, replay
from .diagnostics import add_commands


def main(argv=None):
    cli = argparse.ArgumentParser(prog="mb", description="microban-zero · 本地仿真与只读诊断")
    sub = cli.add_subparsers(required=True)
    add_commands(sub)
    p = sub.add_parser("demo", help="MOCK 600 帧故障注入")
    p.add_argument("--out", type=Path, default=DEMO)
    p.set_defaults(func=lambda a: demo(a.out) and 0)
    p = sub.add_parser("simulate", help="MuJoCo 自由基座 600 帧故障注入")
    p.add_argument("--out", type=Path, default=Path("runs/free"))
    p.set_defaults(func=lambda a: demo(a.out, physics=True) and 0)
    p = sub.add_parser("replay", help="重算并对比每帧控制输出")
    p.add_argument("log", nargs="?", type=Path, default=DEMO / "ticks.jsonl")
    p.set_defaults(func=lambda a: replay(a.log) and 0)

    def console_command(a):
        from .board_client import BoardClient
        from .console.server import serve

        options = dict(bench=a.bench, read_only=a.read_only, lab=a.lab)
        if a.board is not None or a.board_sim is not None:
            if a.lab:
                raise ValueError("训练模式不能连接板端")
            options["board"] = BoardClient(host=a.board, simulation=a.board_sim)
        serve(a.port, **options)

    p = sub.add_parser(
        "console",
        help="本地中控台与训练台，仅监听 127.0.0.1",
        description="默认开放仿真、训练与标定。设备诊断须在台架页逐次确认，实机运动禁用。",
    )
    p.add_argument("--port", type=int, help="本机端口，默认 7819，0 自动分配")
    board = p.add_mutually_exclusive_group()
    board.add_argument("--board", help="台架诊断目标，已核验 SSH 主机别名或 user@host")
    board.add_argument("--board-sim", type=Path, help="只连接指定的模拟板目录")
    access = p.add_mutually_exclusive_group()
    access.add_argument(
        "--bench", action="store_true", help="台架专用，禁用动作编辑和训练，设备诊断仍需逐次确认"
    )
    access.add_argument(
        "--read-only", action="store_true", help="仅查看记录和复算，禁用修改、仿真操控和台架访问"
    )
    access.add_argument(
        "--lab", action="store_true", help="仿真专用，禁用逐机档案和台架，直接进入训练页"
    )
    p.set_defaults(func=console_command)

    def smoke_command(a):
        from .sim import smoke

        smoke(a.out)

    p = sub.add_parser("sim-smoke", help="CPU MuJoCo 逐轴与落地检查")
    p.add_argument("--out", type=Path, default=Path("runs/sim"))
    p.set_defaults(func=smoke_command)

    def view_command(a):
        from .viewer import view

        view(a.mode, a.frames, a.capture, a.directory, a.at)

    for name, mode in (("view", "inspect"), ("run", "manual")):
        p = sub.add_parser(name, help="MuJoCo 三维查看与键盘模拟")
        p.add_argument("--mode", choices=("inspect", "manual", "free", "replay"), default=mode)
        p.add_argument("--frames", type=int, default=0, help="自动退出前的渲染帧数，0 表示交互查看")
        p.add_argument("--at", type=int, help="从头物理步进到指定帧并暂停，0–599")
        p.add_argument("--capture", type=Path)
        p.add_argument("--directory", type=Path, default=DEMO)
        p.set_defaults(func=view_command)
    args = cli.parse_args(argv)
    try:
        return args.func(args)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
        BufferError,
        ImportError,
    ) as exc:
        print(
            f"mb: {exc}\n检查环境与输入。首次运行请执行 make setup，回放前运行 make demo。",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
