"""Single-user training service. HTTP clients select saved IDs, never paths or commands."""

import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from hashlib import sha256

from mb.assets import verify_cad
from mb.joints import ROOT
from mb.policy import digest, physics_identity
from training.lab import environment, state
from training.lab.clips import Library, checked, template, validate_import
from training.lab.spec import (
    ACTUATOR,
    ORIGINAL,
    STANDARD,
    TASKS,
    TRAIN,
    estimate_bytes,
    manifest,
    parameters,
    physical_id,
)
from training.lab.storage import (
    TERMINAL,
    acquire,
    atomic,
    decode,
    episode,
    episode_file,
    identifier,
    integer,
    locked,
    read,
    receipt,
    write,
)

from .files import listed, local
from .geometry import skeleton

PUBLIC = {"labactive", "labinfo", "lablist", "labstatus", "labreplay", "labreport", "labmetrics"}
PRIVATE = {"labplan", "labclip", "labimport", "labsave", "labstart", "lablive", *state.COMMAND}
THREADS = (
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "OMP_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)


def workspace_lock(root):
    return local(root, "runs", ".mb-work.lock")


def exclusive(root):
    try:
        return acquire(workspace_lock(root))
    except BlockingIOError as exc:
        raise ValueError("已有任务执行中，请先结束训练、实时仿真或台架操作") from exc


def compact(row):
    return {
        k: row.get(k)
        for k in (
            "run_id",
            "state",
            "revision",
            "updated",
            "phase",
            "iteration",
            "total_samples",
            "elapsed_s",
            "checkpoint",
            "best",
            "reason",
            "complete_evidence",
            "release_eligible",
        )
    }


def header(spec):
    return {
        k: spec.get(k)
        for k in (
            "run_id",
            "task",
            "recipe",
            "options",
            "clip",
            "created",
            "physics",
            "parent",
            "interface",
        )
    }


def summary_matches(folder, spec, row):
    """Check the mutable status projection against the final experiment result."""
    if (
        row["state"] != "completed"
        or not row.get("evidence_sha256")
        or digest(spec) != row.get("config_sha256")
    ):
        return False
    result = read(local(folder, "result.json"))
    if digest(result) != row.get("result_sha256"):
        return False
    if spec["task"] not in TRAIN | {"retest"}:
        return "evaluation" not in row
    final = result["scores"][-1]
    if row.get("evaluation") != final:
        return False
    if spec["task"] == "retest":
        return final["checkpoint_sha256"] == spec["parent"]["sha256"]
    return (
        row["best"] == result["best"] == final["best"]
        and row["iteration"] == row["checkpoint"] == final["iteration"]
        and row["total_samples"] == result["total_samples"] == final["total_samples"]
        and row["checkpoint_sha256"] == final["checkpoint_sha256"]
        and row["evaluated"] == [s["iteration"] for s in result["scores"]]
        and {str(i) for i in row["checkpoints"]} == result["checkpoints"].keys()
        and all(
            result["checkpoints"][str(s["iteration"])] == s["checkpoint_sha256"]
            for s in result["scores"]
        )
    )


class Lab:
    def __init__(self, root, enabled):
        self.root = root.absolute()
        self.enabled = enabled
        self.library = Library(self.root)
        self.guard = threading.RLock()
        self.child = self.thread = None
        self.owned = None
        self.closed = False
        self.last_failure = {}
        self.identity = None
        self.issue = None
        self.recent = {}
        if enabled:
            self.recover()

    @property
    def folder(self):
        return local(self.root, "runs", "lab")

    @property
    def physics(self):
        if self.identity is None:
            self.identity = physics_identity()
        return self.identity

    def compatible(self, spec):
        if spec["task"] in ORIGINAL:
            return spec["physics"] == physical_id(spec["task"])
        return (
            spec["physics"] == self.physics
            and spec.get("actuator") == ACTUATOR
            and spec.get("actuator_sha256") == digest(ACTUATOR)
        )

    def path(self, run_id):
        return local(self.folder, identifier(run_id))

    def active(self):
        try:
            return self._active()
        except (ValueError, OSError, KeyError, TypeError):
            # The file lock is authoritative even if the last status was damaged.
            self.issue = "活动任务索引损坏或缺失，请检查 runs/lab/。已保留原始记录。"
            return None

    def _active(self):
        path = local(self.folder, ".active.json")
        if path.is_file():
            run_id = read(path)["run_id"]
            folder = self.path(run_id)
            row = self.row(folder)
            if row["state"] not in TERMINAL:
                return dict(compact(row), **header(read(local(folder, "manifest.json"))))
        return None

    def recover(self):
        if not self.folder.exists():
            return
        try:
            with locked(workspace_lock(self.root)):
                active = self.active()
                if active:
                    state.update(
                        self.path(active["run_id"]),
                        "interrupted",
                        complete_evidence=False,
                        reason="服务意外退出，已保留完整文件，请从有效检查点新建实验",
                    )
        except BlockingIOError:
            pass  # Another console or an exiting worker still owns the real file lock.
        except (ValueError, OSError):
            self.issue = "未能更新中断记录，请检查 runs/lab/ 权限及磁盘空间。"

    def row(self, folder, spec=None):
        row = state.current(folder)
        if folder.name in self.last_failure:
            row.update(self.last_failure[folder.name])
        if spec is not None and row["complete_evidence"]:
            try:
                valid = (
                    local(folder, "environment.json").is_file()
                    and local(folder, "evidence.json").is_file()
                    and summary_matches(folder, spec, row)
                )
            except (OSError, ValueError, KeyError, TypeError, IndexError):
                valid = False
            if not valid:
                row.pop("evaluation", None)
                row.update(
                    complete_evidence=False, best=None, reason="结果文件缺失或摘要不符，证据不完整"
                )
        return row

    def identification(self):
        reports = []
        # Project only the model comparison and the synthetic flag. Never expose
        # input paths, per-unit metadata or the original measurements.
        for path in listed(local(self.root, "runs"), "training/**/identify-*/summary.json"):
            try:
                report = read(path)
                actual = report["actual"]
                if report.get("scenario") != "identify":
                    continue
                candidates = {}
                for name in ("ftservo-bam", "mozi_rl"):
                    item = actual.get(name, {})
                    if item:
                        candidates[name] = {
                            k: item.get(k)
                            for k in (
                                "parameters_sha256",
                                "position_mae_rad",
                                "lag_samples",
                                "pwm_saturation",
                            )
                            if type(item.get(k)) in (int, float, str)
                        }
                reports.append(
                    dict(
                        source="SYNTHETIC"
                        if actual.get("metadata", {}).get("source") == "SYNTHETIC"
                        else "UNVERIFIED",
                        samples=actual.get("samples"),
                        models=candidates,
                    )
                )
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue
            if len(reports) == 10:
                break
        return reports

    def info(self):
        sample = template()
        cad = verify_cad()
        return dict(
            enabled=self.enabled,
            training=environment.ready(),
            active=self.active(),
            issue=self.issue,
            identification=self.identification(),
            physics=self.physics,
            template=dict(
                sample,
                latest=1,
                expected="sample",
                compatible=sample["clip"]["physics"] == self.physics,
            ),
            actuator=ACTUATOR,
            skeleton=skeleton(cad),
            mass_kg=cad["assembly"]["mass_kg"],
            imu_m=cad["imu_m"],
            free_bytes=shutil.disk_usage(self.root).free,
            release_eligible=False,
            original=self.sources(),
        )

    def sources(self):
        from training.lab.original import available

        return available()

    def list(
        self,
        kind="runs",
        offset=0,
        limit=50,
        search="",
        task="",
        status="",
        seed=None,
        version=None,
        source="",
        since=None,
        parent=None,
    ):
        integer(offset, 0, 1_000_000, "起始位置")
        integer(limit, 1, 100, "页长")
        if not isinstance(search, str) or len(search) > 100:
            raise ValueError("筛选条件过长")
        if parent is not None:
            identifier(parent)
        if seed is not None:
            integer(seed, 0, 2**31 - 1, "种子")
        if version is not None:
            integer(version, 1, 10000, "动作版本")
        if since is not None:
            integer(since, 0, 10**11, "开始时间")
        if source not in ("", "neutral", "reference", "policy", "onnx"):
            raise ValueError("评估来源不匹配")
        if kind in ("clips", "published"):
            if not self.enabled:
                raise PermissionError("当前模式不能查看本机动作库，请使用 make console")
            records = self.library.catalogue(published=kind == "published")
            if kind == "clips":
                trials = self.list(task="trial", limit=100)["items"]
                for clip in records:
                    clip["trial"] = next(
                        (t["run_id"] for t in trials if t["clip"]["id"] == clip["id"]), None
                    )
        elif kind == "runs":
            records = []
            if self.folder.is_dir():
                for path in self.folder.iterdir():
                    if path.is_symlink() or not path.is_dir() or len(path.name) != 32:
                        continue
                    try:
                        folder = self.path(path.name)
                        spec = read(local(folder, "manifest.json"))
                        row = self.row(folder, spec)
                        if spec["run_id"] != path.name:
                            continue
                        if (task and spec["task"] != task) or (status and row["state"] != status):
                            continue
                        if seed is not None and seed != spec["options"]["seed"]:
                            continue
                        if parent and (spec.get("parent") or {}).get("run_id") != parent:
                            continue
                        if since is not None and spec["created"] < since:
                            continue
                        if (
                            version is not None
                            and (spec.get("clip") or {}).get("version") != version
                        ):
                            continue
                        if source and not any(
                            k.startswith(source + "-") for k in row["evaluations"]
                        ):
                            continue
                        compatible = self.compatible(spec)
                        assessment = None
                        if row["complete_evidence"] and compatible and row.get("evaluation"):
                            score = row["evaluation"]
                            group = score["groups"]["policy"]
                            assessment = dict(
                                complete=group["complete"],
                                count=group["count"],
                                conclusion=score["conclusion"],
                            )
                        records.append(
                            dict(
                                header(spec),
                                **compact(row),
                                compatible=compatible,
                                assessment=assessment,
                                episodes=len(row["evaluations"]),
                            )
                        )
                    except (OSError, ValueError, KeyError, TypeError):
                        continue
            records.sort(key=lambda r: -r["created"])
        else:
            raise ValueError("列表类型错误")
        if search:

            def matches(r):
                clip = r.get("clip") or r
                return (
                    search.lower()
                    in " ".join(
                        map(
                            str,
                            [
                                clip.get("name", ""),
                                clip.get("version", ""),
                                r.get("run_id", ""),
                                r.get("created", ""),
                                r.get("options", {}).get("seed", ""),
                                r.get("task", ""),
                                r.get("state", ""),
                                r.get("recipe", ""),
                                r.get("checkpoint", ""),
                            ],
                        )
                    ).lower()
                )

            records = [r for r in records if matches(r)]
        return dict(total=len(records), items=records[offset : offset + limit])

    def status(self, run_id):
        folder = self.path(run_id)
        spec = read(local(folder, "manifest.json"))
        if spec["run_id"] != run_id or spec["task"] not in TASKS:
            raise ValueError("任务清单与目录不符")
        row = self.row(folder, spec)
        row.pop("requests", None)
        if len(row["evaluations"]) > 1600 or len(row["checkpoints"]) > 258:
            raise ValueError("运行索引超过上限")
        return dict(row, manifest=spec, compatible=self.compatible(spec))

    def report(self, run_id, offset=0, limit=100):
        integer(offset, 0, 10000, "起始位置")
        integer(limit, 1, 100, "页长")
        folder = self.path(run_id)
        result = self.status(run_id)
        ids = result["evaluations"]
        index = receipt(folder, result)
        records = []
        for ident in ids[offset : offset + limit]:
            meta, _ = episode_file(folder, ident, index)
            records.append(meta)
        for key in ("environment", "result", "clip"):
            path = local(folder, key + ".json")
            if path.exists():
                result[key] = read(path)
        spec = result["manifest"]
        if result["complete_evidence"]:
            valid = bool(result.get("environment") and result.get("result"))
            if index:
                valid = valid and digest(result["environment"]) == index["environment_sha256"]
            if spec.get("clip"):
                valid = valid and digest(result.get("clip")) == spec["clip"]["sha256"]
            valid = valid and digest(result["result"]) == result["result_sha256"]
            if spec["task"] in STANDARD:
                from training.lab.standard import intact

                valid = valid and intact(folder, spec, result["result"])
            if not valid:
                result.update(complete_evidence=False, reason="清单、产物或摘要不符，证据不完整")
            elif spec["task"] in TRAIN and result["compatible"]:
                from training.lab.checkpoints import verify_saved

                try:
                    verify_saved(folder, spec, result["result"]["checkpoints"])
                except (OSError, ValueError, KeyError, TypeError):
                    result.update(
                        complete_evidence=False, reason="检查点缺失或摘要不符，证据不完整"
                    )
        return dict(result, episodes=records, total=len(ids))

    def replay(self, run_id, eval_id, offset=0, limit=250):
        integer(offset, 0, 2499, "起始帧")
        integer(limit, 1, 250, "页长")
        folder = self.path(run_id)
        identifier(eval_id, r"[a-z0-9-]{1,64}")
        row = self.row(folder)
        if eval_id not in row["evaluations"]:
            raise ValueError("找不到已完成的评估")
        meta, rows = episode(folder, eval_id, receipt(folder, row))
        return dict(meta=meta, frames=rows[offset : offset + limit], total=len(rows))

    def metrics(self, run_id, offset=0):
        integer(offset, 0, 256_000_000, "指标偏移")
        path = local(self.path(run_id), "metrics.jsonl")
        rows = []
        if path.is_file():
            if path.stat().st_size > 256_000_000:
                raise ValueError("指标文件超过上限")
            with path.open("rb") as stream:
                stream.seek(offset)
                for _ in range(500):
                    data = stream.readline(64_001)
                    if len(data) > 64_000:
                        raise ValueError("指标行过长")
                    if not data.endswith(b"\n"):
                        break
                    rows.append(decode(data))
                    offset = stream.tell()
        return dict(rows=rows, offset=offset)

    def live(self, run_id, env_id=0, after=-1, buffer=False):
        integer(env_id, 0, 15, "环境序号")
        integer(after, -1, 10**10, "快照序号")
        if type(buffer) is not bool:
            raise ValueError("缓冲参数无效")
        path = local(self.path(run_id), "live.json")
        if not path.is_file():
            return dict(frame=None)
        rows = read(path, 512_000)["frames"]
        if env_id >= len(rows):
            raise ValueError("当前任务没有该环境")
        row = rows[env_id]
        if row["run_id"] != run_id or row["env_id"] != env_id:
            raise ValueError("实时快照来源不匹配")
        stamp = row.pop("stamp")
        now = time.monotonic()
        row["age_ms"] = max(0, round((now - stamp) * 1000))
        with self.guard:
            key = (run_id, env_id)
            if len(self.recent) > 32:
                self.recent.clear()
            recent = self.recent.setdefault(key, deque(maxlen=30))
            if not recent or recent[-1][1]["seq"] < row["seq"]:
                recent.append((stamp, row))
                while recent and stamp - recent[0][0] > 2:
                    recent.popleft()
            return dict(
                frame=row if row["seq"] > after else None,
                gap=after >= 0 and row["seq"] > after + 1,
                buffer=[dict(f, age_ms=max(0, round((now - t) * 1000))) for t, f in recent]
                if buffer
                else None,
            )

    def inputs(self, task, clip, parent):
        origin = None
        motion = None
        actor = None
        if task in STANDARD | {"retest"} and parent is None:
            raise ValueError("请明确选择已保存的本地 PPO 检查点")
        if parent is not None:
            if (
                task not in TRAIN | STANDARD | {"retest"}
                or not isinstance(parent, dict)
                or parent.keys() != {"run_id", "checkpoint"}
            ):
                raise ValueError("检查点参数错误")
            from training.lab.checkpoints import approved

            folder = self.path(parent["run_id"])
            it = integer(parent["checkpoint"], 1, 50000, "检查点轮次")
            source = read(local(folder, "manifest.json"))
            origin = source["task"]
            if origin not in TRAIN or (task in STANDARD and origin == "track"):
                raise ValueError("动作跟踪仅供仿真，禁止标准导出和步态验收")
            if task in TRAIN and (task == "track") != (origin == "track"):
                raise ValueError("检查点与目标策略接口不匹配")
            actor, checksum = approved(folder, it, source)
            parent = dict(
                parent,
                sha256=checksum,
                total_samples=it * source["options"]["envs"] * source["options"]["rollout"],
            )
            if task == "retest" and source["clip"]:
                motion = read(local(folder, "clip.json"))
                if digest(motion) != source["clip"]["sha256"]:
                    raise ValueError("运行副本已损坏")
        if task in {"trial", "track"}:
            if not isinstance(clip, dict) or clip.keys() != {"id", "version"}:
                raise ValueError("请选择已保存的动作版本")
            integer(clip["version"], 1, 10000, "版本")
            row = self.library.get(**clip)
            motion = row["clip"]
            if parent and source["clip"]["sha256"] != row["sha256"]:
                raise ValueError("跟踪策略只能用于同一动作内容")
            clip = dict(
                clip, sha256=row["sha256"], name=motion["name"], end_frame=motion["end_frame"]
            )
        elif clip is not None:
            raise ValueError("此任务不接受动作输入")
        elif task == "retest":
            clip = source["clip"]
        if motion:
            checked(motion, self.physics, tracking=task == "track")
        return clip, motion, parent, actor, origin if task in STANDARD | {"retest"} else None

    def plan(self, task, options, end=150):
        if task not in TASKS:
            raise ValueError("任务不存在")
        args = parameters(task, options)
        return dict(
            options=args,
            estimated_bytes=estimate_bytes(task, args, integer(end, 25, 500, "结束帧")),
            free_bytes=shutil.disk_usage(self.root).free,
        )

    def start(
        self,
        request_id,
        task,
        options=None,
        clip=None,
        parent=None,
        confirm=False,
        confirm_full=False,
    ):
        identifier(request_id)
        if task == "full" and confirm_full is not True:
            raise ValueError("请单独确认完整 30 组矩阵")
        if task not in TASKS or confirm is not True:
            raise ValueError("请核对任务与预计资源后确认开始")
        if task in TRAIN | {"bench"} and not environment.ready():
            raise ValueError("还没有训练环境，请执行 make lab-setup 并重新检查")
        options = parameters(task, {} if options is None else options)
        signature = digest(dict(task=task, options=options, clip=clip, parent=parent))
        run_id = sha256(("mb.lab.v1:" + request_id).encode()).hexdigest()[:32]
        folder = self.path(run_id)
        with self.guard:
            if self.closed:
                raise ValueError("服务正在关闭")
            if folder.is_dir():
                if read(local(folder, "manifest.json"))["request_sha256"] != signature:
                    raise ValueError("重复请求编号与任务内容不符")
                return self.status(run_id)
            fd = exclusive(self.root)
            try:
                clip, motion, parent, actor, origin = self.inputs(task, clip, parent)
                spec = manifest(run_id, task, options, clip=clip, parent=parent, origin=origin)
                spec.update(
                    request_sha256=signature,
                    estimated_bytes=estimate_bytes(
                        task, options, (clip or {}).get("end_frame", 150)
                    ),
                )
                if not self.compatible(spec):
                    raise ValueError("模型已变更，请重启中控台后重试")
                if shutil.disk_usage(self.root).free < spec["estimated_bytes"] + 128_000_000:
                    raise ValueError("磁盘空间不足，请降低保存频率或释放空间，已有记录不会被删除")
                folder.mkdir(parents=True)
                write(local(folder, "manifest.json"), spec)
                write(local(folder, "status.json"), state.initial(run_id))
                if motion:
                    write(local(folder, "clip.json"), motion)
                if actor:
                    atomic(local(folder, "initial.npz"), actor)
                write(local(self.folder, ".active.json"), dict(run_id=run_id))
                python = environment.PYTHON if task in TRAIN | {"bench"} else sys.executable
                env = dict(
                    os.environ,
                    PYTHONPATH=str(ROOT / "src") + os.pathsep + str(ROOT),
                    PYTHONNOUSERSITE="1",
                )
                env.update(dict.fromkeys(THREADS, "1"))
                with local(folder, "worker.log").open("xb") as log:
                    proc = subprocess.Popen(
                        [str(python), "-u", "-m", "training.lab.runtime", str(folder)],
                        env=env,
                        cwd=ROOT,
                        stdin=subprocess.PIPE,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        pass_fds=(fd,),
                        start_new_session=True,
                    )
                self.issue = None
                self.child = proc
                self.owned = folder
                self.thread = threading.Thread(
                    target=self.watch, args=(proc, folder, fd), daemon=True
                )
                self.thread.start()
            except BaseException:
                try:
                    if local(folder, "status.json").is_file():
                        state.update(
                            folder, "failed", reason="任务启动失败，请检查空间、权限与训练环境"
                        )
                finally:
                    os.close(fd)
                raise
        return self.status(run_id)

    def watch(self, proc, folder, fd):
        try:
            code = proc.wait()
            if code:
                self.kill_group(proc, signal.SIGTERM)
            proc.stdin.close()
            try:
                row = state.current(folder)
            except (OSError, ValueError, TypeError, KeyError):
                self.issue = "任务状态受损，请保留运行目录并检查 worker.log 与剩余磁盘空间"
                return
            if row["state"] not in TERMINAL or (code and row["state"] == "completed"):
                reason = f"工作进程异常退出（{code}），请检查空间和 worker.log，使用最后完整检查点新建实验"
                self.last_failure[folder.name] = dict(
                    state="failed", reason=reason, complete_evidence=False
                )
                try:
                    state.update(folder, "failed", reason=reason, complete_evidence=False)
                except OSError:
                    pass
        finally:
            with self.guard:
                if self.child == proc:
                    self.child = None
                os.close(fd)

    @staticmethod
    def kill_group(proc, sig):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            pass

    def close(self):
        with self.guard:
            self.closed = True
            proc = self.child
            thread = self.thread
            if proc and proc.poll() is None:
                try:
                    if state.current(self.owned)["state"] != "stopping":
                        state.update(self.owned, "stopping")
                except (ValueError, OSError, KeyError):
                    proc.stdin.close()
        if proc:
            thread.join(12)
            for sig in (signal.SIGTERM, signal.SIGKILL):
                if not thread.is_alive():
                    break
                self.kill_group(proc, sig)
                thread.join(2)

    def call(self, op, params):
        if op not in PUBLIC and (not self.enabled or op not in PRIVATE):
            raise PermissionError("当前模式不允许此训练操作，请使用 make console")
        if op in state.COMMAND:
            if params.keys() != {"run_id", "request_id", "revision"}:
                raise ValueError("任务控制参数有误")
            return state.command(
                self.path(params["run_id"]), op, params["request_id"], params["revision"]
            )
        if op == "labimport":
            if params.keys() != {"raw"}:
                raise ValueError("仅接受动作 JSON")
            return validate_import(params["raw"], self.physics)
        return {
            "labinfo": self.info,
            "labactive": self.active,
            "labplan": self.plan,
            "lablist": self.list,
            "labclip": self.library.get,
            "labsave": self.library.save,
            "labstatus": self.status,
            "labmetrics": self.metrics,
            "labstart": self.start,
            "lablive": self.live,
            "labreplay": self.replay,
            "labreport": self.report,
        }[op](**params)
