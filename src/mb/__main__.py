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
