"""Loopback-only UI and typed actions. No generic file, device, or command endpoint."""

import gzip
import json
import mimetypes
import re
import secrets
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from collections import deque
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from mb.demo import demo
from mb.diagnostics.calibration import SCOPES
from mb.joints import JOINTS, ROOT

from . import evidence, history
from .bench import Bench, doctor
from .files import local
from .geometry import geometry
from .live import Simulation
from .profiles import POSES, Profiles

WEB = ROOT / "web/dist"
READ = {
    "config",
    "list",
    "history",
    "summary",
    "replay",
    "evidence",
    "doctor",
    "state",
    "status",
    "journal",
    "download",
}


class Console:
    def __init__(self, root, *, bench=False, read_only=False):
        self.runs = local(root, "runs")
        self.profiles = Profiles(local(root, "local"))
        self.live = Simulation(self.runs)
        self.bench = Bench(self.runs, self.profiles, bench and not read_only)
        self.read_only = read_only
        self.task = threading.Lock()
        self.token = secrets.token_hex(32)
        self.journal = deque(maxlen=150)
        self.log_error = None

    def note(self, code, result, **data):
        record = dict(code=code, result=result, time=time.time(), **data)
        self.journal.append(record)
        if not self.read_only:
            try:
                path = local(self.runs, "console", "audit.jsonl")
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("a") as stream:
                    stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            except (OSError, ValueError) as exc:
                self.log_error = str(exc)

    def config(self):
        return dict(
            joints=[asdict(j) for j in JOINTS],
            scopes={
                s: [j.id for j in JOINTS if j.name.startswith(prefixes)]
                for s, prefixes in SCOPES.items()
            },
            poses=POSES,
            read_only=self.read_only,
            bench=self.bench.enabled,
            units=[] if self.read_only else self.profiles.units(),
            runs=history.runs(self.runs),
            running=self.live.running,
        )

    def call(self, op, **params):
        if self.read_only and op not in READ:
            raise PermissionError("只读会话不能修改档案、访问设备或操控仿真")
        if op == "config":
            return self.config()
        if op == "list":
            return history.runs(self.runs)
        if op == "history":
            page = history.page(self.runs, **params)
            if page["item"]["scenario"] == "shadow" and page["details"]:
                page["details"]["binding"] = evidence.shadow_binding(self.runs, page["details"])
            return page
        if op == "summary":
            return history.sanitized(history.page(self.runs, **params))
        if op == "replay":
            try:
                result = history.recalculate(self.runs, **params)
            except Exception:
                self.note("replay", "FAIL")
                raise
            self.note("replay", "PASS", run=result["run_id"])
            return result
        if op == "evidence":
            return evidence.overview(self.runs)
        if op == "doctor":
            result = doctor()
            self.note(op, "BLOCKED" if result["issues"] else "PASS")
            return result
        if op == "state":
            return self.live.state(**params)
        if op == "status":
            # Unlike a live viewer, a status check cannot prolong an idle simulation.
            return dict(running=self.live.running)
        if op == "command":
            return self.live.command(**params)
        if op == "profile":
            profile = self.profiles.view(**params)
            self.note("profile", "OK", revision=profile["revision"])
            return profile
        if op == "journal":
            return dict(rows=list(self.journal), error=self.log_error)
        if op not in ("start", "generate", "edit", "sign", "bench"):
            raise ValueError("未知操作")
        if not self.task.acquire(blocking=False):
            raise ValueError("已有任务执行中，请等待结果")
        try:
            if op == "start":
                self.live.start()
                result = self.live.state()
            elif op == "generate":
                folder = local(self.runs, "console", uuid.uuid4().hex)
                report = demo(folder, physics=params.get("physics") is True)
                result = dict(
                    id=history.key(self.runs, folder / "ticks.jsonl", report["run_id"]),
                    run_id=report["run_id"],
                )
            else:
                if self.live.running:
                    raise ValueError("请先结束实时仿真，再进行台架与标定操作")
                result = {
                    "bench": self.bench.run,
                    "edit": self.profiles.edit,
                    "sign": self.profiles.sign,
                }[op](**params)
            if op != "edit" or params.get("commit") is True:
                self.note(
                    op,
                    result.get("result", "OK"),
                    section=params.get("section") or params.get("task") or params.get("scope"),
                    revision=result.get("revision"),
                    run=result.get("run_id") or result.get("id"),
                )
            return result
        except Exception:
            self.note(op, "FAIL")
            raise
        finally:
            self.task.release()


def serialize(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Microban"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(15)
        self.app = self.server.app

    def log_message(self, *args):
        pass

    def allowed(self):
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        return (
            re.fullmatch(r"(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?", host)
            and (origin is None or origin == "http://" + host)
            and self.headers.get("Sec-Fetch-Site", "none") in ("none", "same-origin")
        )

    def headers_for(self, size, mime, status=200, compressed=False):
        self.send_response(status)
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        if compressed:
            self.send_header("Content-Encoding", "gzip")
        if mime == "application/zip":
            self.send_header("Content-Disposition", 'attachment; filename="microban-record.zip"')
        self.end_headers()

    def send(self, payload, mime="application/json; charset=utf-8", status=200, compressed=False):
        if (
            not compressed
            and len(payload) > 6000
            and "gzip" in self.headers.get("Accept-Encoding", "")
            and "woff" not in mime
        ):
            payload = gzip.compress(payload, compresslevel=2)
            compressed = True
        self.headers_for(len(payload), mime, status, compressed)
        self.wfile.write(payload)

    def fail(self, message, status=400):
        self.close_connection = True
        self.send(serialize({"error": str(message)}), status=status)

    def do_GET(self):
        if not self.allowed():
            return self.fail("仅限同源回环访问", 403)
        try:
            if self.path == "/":
                if not (WEB / "index.html").is_file():
                    return self.fail("请执行 make console-build，或通过 Vite 开发服务器打开", 503)
                return self.send((WEB / "index.html").read_bytes(), "text/html; charset=utf-8")
            if self.path == "/session":
                if self.headers.get("X-MB-Client") != "console":
                    return self.fail("会话须由本地中控发起", 403)
                return self.send(serialize({"token": self.app.token}))
            if self.path == "/mesh":
                return self.send(geometry(), "application/octet-stream", compressed=True)
            if re.fullmatch(r"/(?:assets/)?[\w-]+\.(?:css|js|svg|woff2|txt)", self.path):
                file = local(WEB, self.path[1:])
                if file.is_file():
                    mime = mimetypes.guess_type(file)[0] or "application/octet-stream"
                    return self.send(file.read_bytes(), mime)
            return self.fail("没有此资源", 404)
        except (ValueError, OSError) as exc:
            return self.fail(exc)

    def download(self, run, confirm=False):
        if confirm is not True:
            raise PermissionError("完整记录含原始数据，须单独确认")
        path, info, _ = history.resolve(self.app.runs, run)
        with tempfile.SpooledTemporaryFile(max_size=2_000_000) as output:
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=2) as archive:
                archive.write(path, path.name)
                if local(self.app.runs, info.relative_to(self.app.runs)).is_file():
                    archive.write(info, info.name)
            self.headers_for(output.tell(), "application/zip")
            output.seek(0)
            shutil.copyfileobj(output, self.wfile)

    def do_POST(self):
        if (
            not self.allowed()
            or self.headers.get("Origin") is None
            or not secrets.compare_digest(
                self.headers.get("X-MB-Token", "").encode(), self.app.token.encode()
            )
        ):
            return self.fail("会话已过期或来源不符，请重新打开中控台", 403)
        if (
            not re.fullmatch(r"/api/[a-z]+", self.path)
            or self.headers.get_content_type() != "application/json"
            or "Transfer-Encoding" in self.headers
            or len(self.headers.get_all("Content-Length", [])) != 1
        ):
            return self.fail("请求格式错误")
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 32768:
                return self.fail("请求体超出范围", 413)
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                return self.fail("请求须为对象")
            op = self.path[5:]
            if op == "download":
                return self.download(**data)
            self.send(serialize(self.app.call(op, **data)))
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except PermissionError as exc:
            self.fail(exc, 403)
        except (
            ValueError,
            TypeError,
            OSError,
            KeyError,
            IndexError,
            AttributeError,
            RuntimeError,
            OverflowError,
            ImportError,
        ) as exc:
            self.fail(exc)


def server(port, root=None, **kwargs):
    if not 0 <= port <= 65535:
        raise ValueError("端口范围 0–65535")
    app = Console(root or Path.cwd(), **kwargs)
    http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    http.app = app
    return http


def serve(port, **kwargs):
    with server(port, **kwargs) as http:
        print(f"Microban Zero · http://127.0.0.1:{http.server_port}/ · Ctrl+C 退出", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            http.app.live.close()
