"""Standalone installer run by system Python over SSH, or locally in an isolated simulator."""

import argparse
import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

SERVICE = "microban-zero.service"
REMOTE = Path.home() / ".local/share/microban-zero"
UNIT = """[Unit]
Description=Microban Zero read-only diagnostics
ConditionPathExists=%h/.local/share/microban-zero/current/manifest.json

[Service]
WorkingDirectory=%h/.local/share/microban-zero/current
Environment=PYTHONNOUSERSITE=1 PYTHONPATH=%h/.local/share/microban-zero/current/src
ExecStart=%h/.local/share/microban-zero/current/python/bin/python3 -B -P -m mb.board serve --root %h/.local/share/microban-zero
Restart=on-failure
RestartSec=3
TimeoutStopSec=10
NoNewPrivileges=yes
UMask=0077

[Install]
WantedBy=default.target
"""


def write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            out.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def file_digest(reader):
    sha = hashlib.sha256()
    for part in iter(lambda: reader.read(1024 * 1024), b""):
        sha.update(part)
    return sha.hexdigest()


def digest(path):
    with path.open("rb") as reader:
        return file_digest(reader)


@contextmanager
def checked_archive(package, expected):
    # rsync publishes uploads by rename. Pin the exact descriptor that was checked.
    if package.is_symlink() or not package.is_file():
        raise ValueError("缺少安装包")
    with package.open("rb") as stream:
        if file_digest(stream) != expected:
            raise ValueError("传输未完成或安装包摘要错误")
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r:gz") as archive:
            yield archive


def verify(folder, simulation):
    manifest = folder / "manifest.json"
    if manifest.is_symlink() or manifest.stat().st_size > 8_000_000:
        raise ValueError("清单异常")
    meta = json.loads(manifest.read_bytes())
    files = meta["files"]
    if (
        meta["schema"] != "mb.board.v1"
        or meta["target"] != ("simulation" if simulation else "linux-aarch64")
        or not isinstance(files, dict)
        or not {"src/mb/board.py", "src/mb/selftest.py", "configs/joints.json"} <= files.keys()
        or (not simulation and "python/bin/python3" not in files)
    ):
        raise ValueError("诊断包目标、清单或必需文件不匹配")
    found = set()
    for path in folder.rglob("*"):
        if path.is_symlink():
            raise ValueError("拒绝符号链接")
        if path.is_dir() or path == manifest:
            continue
        name = path.relative_to(folder).as_posix()
        if not path.is_file() or name not in files or digest(path) != files[name]:
            raise ValueError(f"文件校验失败 {name}")
        found.add(name)
    if found != files.keys():
        raise ValueError("安装包文件不完整")
    return digest(manifest)


def stage(root, package, expected, simulation):
    """Extract only ordinary files. A partial/corrupt archive never becomes current."""
    releases = root / "releases"
    with tempfile.TemporaryDirectory(dir=releases) as temp:
        extracted = Path(temp) / "bundle"
        extracted.mkdir()
        size = 0
        with checked_archive(package, expected) as archive:
            for count, item in enumerate(archive, 1):
                rel = Path(item.name)
                size += item.size
                if (
                    count > 30000
                    or size > 1024**3
                    or rel.is_absolute()
                    or ".." in rel.parts
                    or item.size < 0
                ):
                    raise ValueError("归档路径或大小异常")
                if item.isdir():
                    continue
                if not item.isfile() or not rel.parts:
                    raise ValueError("仅接受普通文件")
                dest = extracted / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(item) as source, dest.open("xb") as out:
                    shutil.copyfileobj(source, out)
                dest.chmod(0o700 if item.mode & 0o111 else 0o600)
        key = verify(extracted, simulation)
        path = releases / key
        if path.is_symlink():
            raise ValueError("无效版本目录")
        if not path.exists():
            extracted.rename(path)
        elif verify(path, simulation) != key:
            raise ValueError("现有版本损坏")
        return path


def systemctl(*args):
    subprocess.run(["systemctl", "--user", *args], check=True, timeout=35, stdout=sys.stderr)


def overlay_plan(boot, overlays):
    """Preserve unrelated Armbian settings. Only generate a reviewable candidate."""
    if not overlays or not all(re.fullmatch(r"[A-Za-z0-9_.+-]+", item) for item in overlays):
        raise ValueError("设备树覆盖项名称无效")
    if not boot.strip() or "\x00" in boot:
        raise ValueError("启动配置为空或异常")
    rows = boot.splitlines()
    indexes = [i for i, row in enumerate(rows) if re.match(r"^\s*overlays\s*=", row)]
    if len(indexes) > 1:
        raise ValueError("启动配置中有多行 overlays")
    if not indexes:
        indexes.append(len(rows))
        rows.append("overlays=")
    idx = indexes[0]
    old = rows[idx].partition("=")[2].split()
    if any(not re.fullmatch(r"[A-Za-z0-9_.+-]+", item) for item in old):
        raise ValueError("请人工检查已有的 overlays 行")
    rows[idx] = "overlays=" + " ".join(dict.fromkeys(old + overlays))
    return "\n".join(rows) + "\n"


def validate_config(cfg, simulation):
    if (
        not isinstance(cfg, dict)
        or cfg.keys() != {"schema", "unit", "bus", "port", "scenario"}
        or simulation != (cfg["scenario"] != "real")
        or cfg["schema"] != "mb.board.config.v1"
    ):
        raise ValueError("板端配置与目标不匹配")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", cfg["unit"]):
        raise ValueError("请指定机器编号（字母、数字、下划线或横线）")
    if cfg["scenario"] not in ("real", "healthy", "no-hat", "corrupt-bus", "wrong-imu"):
        raise ValueError("未知板端场景")
    for name, pattern in (("bus", r"/dev/i2c-[0-9]+"), ("port", r"/dev/tty(S|AMA|USB|ACM)[0-9]+")):
        if cfg[name] is not None and not re.fullmatch(pattern, cfg[name]):
            raise ValueError(f"{name} 必须是明确的设备节点")


def config_changed(root, cfg, simulation):
    validate_config(cfg, simulation)
    path = root / "config.json"
    if path.exists():
        old = json.loads(path.read_bytes())
        if not isinstance(old, dict) or old.keys() != cfg.keys() or old["schema"] != cfg["schema"]:
            raise ValueError("无法识别已有板端配置，保留原配置")
        if old != cfg:
            if not simulation or old["unit"] != cfg["unit"] or old["scenario"] == "real":
                raise ValueError("已有板端配置不同，保留原配置，请在目标板复核")
            return True
    return False


def provision(root, cfg, simulation, boot_setup, overlays):
    if config_changed(root, cfg, simulation):
        stop(root, True)
    details = dict(
        platform=platform.platform(), python=platform.python_version(), simulation=simulation
    )
    if not simulation:
        for name in ("etc/os-release", "proc/cmdline", "proc/device-tree/model"):
            source = Path("/") / name
            if source.is_file():
                details[name] = source.read_text().strip("\x00\n")
        if "ZERO 3W" not in details.get("proc/device-tree/model", "").upper():
            raise ValueError("当前设备树未识别为 Radxa ZERO 3W")
        if overlays:
            boot = Path("/boot/armbianEnv.txt").read_text()
            candidate = overlay_plan(boot, overlays)
            write(root / "armbianEnv.original", boot.encode())
            write(root / "armbianEnv.candidate", candidate.encode())
            details["overlay_plan"] = "候选配置已生成，尚未改写 /boot"
        if boot_setup:
            import pwd

            user = pwd.getpwuid(os.getuid()).pw_name
            groups = [g for k, g in (("bus", "i2c"), ("port", "dialout")) if cfg[k]]
            if groups:
                subprocess.run(["sudo", "-n", "usermod", "-aG", ",".join(groups), user], check=True)
            subprocess.run(["sudo", "-n", "loginctl", "enable-linger", user], check=True)
        unit = Path.home() / ".config/systemd/user" / SERVICE
        unit.parent.mkdir(parents=True, exist_ok=True)
        if unit.exists() and unit.read_text() != UNIT:
            raise ValueError("已有不同的 systemd 配置，拒绝覆盖")
        write(unit, UNIT.encode())
        systemctl("daemon-reload")
        systemctl("enable", SERVICE)
        details["linger"] = Path("/var/lib/systemd/linger", Path.home().name).exists()
    write(root / "platform.json", json.dumps(details, ensure_ascii=False).encode())
    write(root / "config.json", json.dumps(cfg, indent=2).encode())
    return dict(config=cfg, platform=details, motion_enabled=False)


def rpc(root, op="status"):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(4)
        # Relative path for macOS's short AF_UNIX address limit. Installer is single-threaded.
        cwd = Path.cwd()
        try:
            os.chdir(root / "state")
            sock.connect("board.sock")
        finally:
            os.chdir(cwd)
        sock.sendall(json.dumps({"op": op}).encode() + b"\n")
        with sock.makefile("rb") as stream:
            data = json.loads(stream.readline(131072))
    if data.get("motion_enabled") is not False or data.get("state") != "DISARMED":
        raise ValueError("服务未确认运动禁用")
    return data


def command(release, simulation, *args):
    python = Path(sys.executable) if simulation else release / "python/bin/python3"
    return dict(
        args=[str(python), "-B", "-P", "-m", *args],
        cwd=release,
        env=dict(
            PATH="/usr/bin:/bin",
            HOME=str(Path.home()),
            PYTHONNOUSERSITE="1",
            PYTHONPATH=str(release / "src"),
            OPENBLAS_NUM_THREADS="1",
        ),
        stdin=subprocess.DEVNULL,
    )


def stop(root, simulation):
    if not simulation:
        systemctl("stop", SERVICE)
        return
    sock = root / "state/board.sock"
    if sock.is_socket():
        try:
            rpc(root, "shutdown")
        except (ConnectionRefusedError, FileNotFoundError):
            return
        for _ in range(100):
            if not sock.exists():
                return
            time.sleep(0.05)
        raise ValueError("模拟服务未按时退出")


def linked(root, name):
    link = root / name
    if not link.is_symlink():
        if link.exists():
            raise ValueError(f"{name} 应为版本链接")
        return None
    dest = os.readlink(link)
    if not re.fullmatch("releases/[0-9a-f]{64}", dest) or (root / dest).is_symlink():
        raise ValueError("无效的安装版本")
    return root / dest


def start(root, release, simulation):
    child = None
    if simulation:
        with (root / "state/service.log").open("ab") as log:
            child = subprocess.Popen(
                **command(release, True, "mb.board", "serve", "--root", str(root)),
                start_new_session=True,
                stdout=log,
                stderr=log,
            )
    else:
        systemctl("start", SERVICE)
    config = json.loads((root / "config.json").read_bytes())
    for _ in range(150):
        if child and child.poll() is not None:
            raise ValueError("模拟服务启动失败，检查 state/service.log")
        try:
            reply = rpc(root)
        except (ConnectionError, FileNotFoundError):
            time.sleep(0.1)
            continue
        if (
            reply["release_id"] != release.name
            or reply["simulation"] is not simulation
            or any(reply[k] != config[k] for k in ("unit", "scenario", "bus", "port"))
        ):
            raise ValueError("启动自检的版本或目标与候选不符")
        return reply
    if child:
        child.terminate()
        child.wait(timeout=5)
    raise ValueError("服务启动自检超时")


def activate(root, release, simulation, new_config=None):
    old = linked(root, "current")
    check = subprocess.run(
        **command(release, simulation, "mb.selftest"), capture_output=True, timeout=60
    )
    if check.returncode:
        raise ValueError("候选自检失败 " + check.stderr.decode(errors="replace")[-500:])
    report = json.loads(check.stdout)
    if (
        report.get("kind") != "SELFTEST"
        or report.get("result") != "PASS"
        or report.get("motion_enabled") is not False
        or report.get("count") != 63
        or not 0 <= report.get("max_error", 1) < 1e-4
    ):
        raise ValueError("候选包没有通过 63 组自检")
    # Allocate both directions before downtime. Rollback needs only same-filesystem
    # renames, even if the candidate fills the disk or its shutdown fails.
    with tempfile.TemporaryDirectory(dir=root) as temp, ExitStack() as recover:
        candidate, previous = Path(temp) / "current", Path(temp) / "previous"
        current, config = root / "current", root / "config.json"
        if old != release:
            candidate.symlink_to(release.relative_to(root))
            if old:
                previous.symlink_to(old.relative_to(root))
        if new_config:
            pending, original = Path(temp) / "config", Path(temp) / "original"
            write(pending, json.dumps(new_config, indent=2).encode())
            write(original, config.read_bytes())

        stop(root, simulation)
        if old:
            recover.callback(start, root, old, simulation)
        if old != release:
            candidate.replace(current)
            if old:
                recover.callback(previous.replace, current)
            else:
                recover.callback(current.unlink)
        if new_config:
            pending.replace(config)
            recover.callback(original.replace, config)
        recover.callback(stop, root, simulation)
        status = start(root, release, simulation)
        if old and old != release:
            previous.replace(root / "previous")
        recover.pop_all()
        return dict(status, selftest=report)


@contextmanager
def exclusive(root):
    with (root / "install.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("另一项部署正在执行") from exc
        yield


def apply(root, simulation, action, options):
    root = root.resolve()
    if action == "sim" and not simulation:
        raise ValueError("模拟场景仅适用于模拟板")
    if not simulation and (
        root != REMOTE.resolve()
        or platform.system() != "Linux"
        or platform.machine() != "aarch64"
        or os.getuid() == 0
    ):
        raise ValueError("需要普通用户的 Linux aarch64 目标板")
    config = root / "config.json"
    initialize = action in ("provision", "sim")
    if initialize:
        # A failed first provision (e.g. no permission for a systemd unit)
        # may leave our empty scaffolding. Never adopt unrelated directories.
        marker = root / ".mb-board-v1"
        if root.exists() and any(root.iterdir()):
            if config.is_symlink() or marker.is_symlink():
                raise ValueError("无效的板端目录")
            if config.is_file():
                existing = json.loads(config.read_bytes())
                if not isinstance(existing, dict) or existing.get("schema") != "mb.board.config.v1":
                    raise ValueError("请使用新的独立板端目录，已有配置无法识别")
            elif not marker.is_file() or marker.read_bytes() != b"mb.board.v1\n":
                raise ValueError("请使用新的独立板端目录")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not config.exists():
            write(marker, b"mb.board.v1\n")
        for name in ("releases", "state"):
            (root / name).mkdir(mode=0o700, exist_ok=True)
    for name in ("config.json", "state", "releases", "install.lock"):
        if (root / name).is_symlink():
            raise ValueError("无效的板端目录")
    if not config.is_file() and not initialize:
        raise ValueError("请先执行 provision")
    with exclusive(root):
        if action == "provision":
            return provision(
                root,
                options["config"],
                simulation,
                options.get("boot_setup"),
                options.get("overlays", []),
            )
        new_config = None
        if action == "sim":
            requested = options["config"]
            if not config.exists():
                provision(root, requested, True, False, [])
            elif config_changed(root, requested, True):
                new_config = requested
        cfg = json.loads(config.read_bytes())
        if cfg["schema"] != "mb.board.config.v1" or (cfg["scenario"] != "real") != simulation:
            raise ValueError("目标类型不符")
        if action == "stop":
            stop(root, simulation)
            return dict(stopped=True, motion_enabled=False)
        if action == "logs":
            result = {"unit": cfg["unit"], "scenario": cfg["scenario"]}
            try:
                result["service"] = rpc(root)
            except (OSError, ValueError) as exc:
                result["service"] = {"error": str(exc)}
            if simulation:
                log = root / "state/service.log"
                result["logs"] = (
                    log.read_text(errors="replace").splitlines()[-20:] if log.exists() else []
                )
            else:
                # Armbian Minimal keeps user service entries in the system journal.
                result["logs"] = subprocess.check_output(
                    ["journalctl", "--user-unit", SERVICE, "--no-pager", "-n", "20"], text=True
                ).splitlines()
            return result
        validate_config(cfg, simulation)
        if action in ("deploy", "sim"):
            archive = Path(options["package"]) if simulation else root / "candidate.tar.gz"
            release = stage(root, archive, options["sha256"], simulation)
        elif action == "rollback":
            release = linked(root, "previous")
            if not release or verify(release, simulation) != release.name:
                raise ValueError("没有经过校验的上一版")
        else:
            raise ValueError("未知操作")
        return activate(root, release, simulation, new_config)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("provision", "deploy", "logs", "rollback", "stop", "sim")
    )
    parser.add_argument("--sim", type=Path)
    parser.add_argument("--options", default="{}")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        reply = apply(
            args.sim or REMOTE, args.sim is not None, args.action, json.loads(args.options)
        )
        print(json.dumps(reply, ensure_ascii=False))
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
        tarfile.TarError,
        EOFError,
    ) as exc:
        print(f"安装器中止 · {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
