"""Read stored evidence without loading untrusted ONNX graphs into the inference engine."""

import hashlib
import math
from types import SimpleNamespace

from mb import policy
from mb.diagnostics import verify_export
from mb.trials import PLAN, SHORT, TRIALS, ZERO_SPEED, motion_checks

from .files import document, lines, listed, local
from .history import key, number

ERRORS = (ValueError, TypeError, KeyError, IndexError, OSError, AttributeError, OverflowError)


def exports(root):
    for path in listed(root, "training/**/policy/manifest.json"):
        yield key(root, path), path.parent


def check_export(folder, identity):
    manifest = document(local(folder, "manifest.json"))
    model = manifest.pop("model_sha256")
    with local(folder, "policy.onnx").open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != model:
            raise ValueError("ONNX 文件摘要不符")
    signature = manifest.pop("parameters_sha256")
    if (
        any(manifest.get(k) != v for k, v in policy.CONTRACT.items())
        or policy.digest(manifest) != signature
    ):
        raise ValueError("关节顺序、参数或输入输出契约不符")
    if any(manifest.get(k) != v for k, v in identity.items()):
        raise ValueError("物理模型、关节表或 CAD 摘要不符")
    kind = manifest["kind"]
    verification = document(local(folder, "verification.json"))
    vector_file = local(folder, "vectors.npz")
    if not vector_file.is_file() or not vector_file.stat().st_size:
        raise ValueError("缺少导出一致性测试向量")
    if "vectors_sha256" in verification:
        with vector_file.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != verification["vectors_sha256"]:
                raise ValueError("导出测试向量摘要不符")
    if kind == "PPO":
        verify_export(SimpleNamespace(kind=kind, model_sha256=model), verification)
    elif kind != "MOCK":
        raise ValueError("未知策略类型")
    if (
        verification.get("kind") != kind
        or verification.get("model_sha256") != model
        or type(verification["count"]) is not int
        or verification["count"] < 1
        or type(verification["max_error"]) not in (int, float)
        or not 0 <= verification["max_error"] < 1e-4
    ):
        raise ValueError("ONNX 一致性记录不匹配")
    if (
        any(verification["identity"].get(k) != v for k, v in identity.items())
        or verification["identity"].get("action_order") != policy.CONTRACT["joint_order"]
    ):
        raise ValueError("一致性记录模型或关节顺序不符")
    return dict(
        kind=kind,
        hash=model,
        schema=manifest["schema"],
        count=verification["count"],
        max_error=verification["max_error"],
        torch_error=verification.get("torch_max_error"),
        shadow_candidate=kind == "PPO",
    )


def verified_report(path, identity, policies, scenario):
    report = document(path)
    if report.get("scenario", scenario) != scenario:
        raise ValueError("验收场景类型不符")
    actual = report["actual"]
    kind = actual["kind"]
    digest = actual["model_sha256"]
    if not any(p.get("kind") == kind and p.get("hash") == digest for p in policies):
        raise ValueError("找不到同版本的兼容策略与数值验证")
    if any(report["model"].get(k) != v for k, v in identity.items()):
        raise ValueError("验收场景摘要不符")
    if "evidence_sha256" in report:
        data = local(path.parent, "vectors.npz" if scenario == "zero-speed" else "cases.jsonl")
        with data.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != report["evidence_sha256"]:
                raise ValueError("验收数值证据摘要不符")
    return actual, report.get("status")


def verify_complete(row, plan):
    """Recheck positive claims against measured values, not just summary flags."""
    segments = row["segments"]
    if set(segments) != {phase for phase, *_ in plan} or any(
        type(segments[phase]["frames"]) is not int or segments[phase]["frames"] != count
        for phase, count, *_ in plan
    ):
        raise ValueError("动作分段或帧数不符")
    if any(
        number(segment[k]) is None
        for segment in segments.values()
        for k in ("dx_m", "dy_m", "yaw_deg", "last_motion_s")
    ):
        raise ValueError("动作分段测量无效")
    if any(type(row[k]) is not int or row[k] != 0 for k in ("fall", "collision", "limit")) or (
        row["fault"] is not None or row["limit_feedback"] != []
    ):
        raise ValueError("动作判定与故障记录不符")
    expected = motion_checks(row, plan)
    if plan == ZERO_SPEED:
        expected["zero_speed_inferences"] = True
    checks = row["checks"]
    if checks.keys() != expected.keys() or any(checks[k] is not v for k, v in expected.items()):
        raise ValueError("动作判定与分段测量不符")
    if row["passed"] is not all(expected.values()):
        raise ValueError("动作判定与验收结果不符")


def zero_speed(path, identity, policies):
    actual, status = verified_report(path, identity, policies, "zero-speed")
    if actual["passed"] is True:
        verify_complete(actual, ZERO_SPEED)
    section = actual["segments"].get("zero_speed")
    drift = math.hypot(section["dx_m"], section["dy_m"]) if section else None
    passed = (
        actual["kind"] == "PPO"
        and actual["passed"] is True
        and status in (None, "PASS")
        and type(actual["frames"]) is int
        and actual["frames"] == sum(step[1] for step in ZERO_SPEED)
        and type(actual["calls"]) is int
        and actual["calls"] == ZERO_SPEED[-1][1]
    )
    return dict(hash=actual["model_sha256"], passed=passed, calls=actual["calls"], drift_m=drift)


def shadow_binding(root, details):
    """Require the recorded model digest to match an independently verified PPO export."""
    actual = details.get("actual")
    digest = actual.get("model_sha256") if isinstance(actual, dict) else None
    if not digest:
        return dict(error="影子记录缺少策略摘要，仅供回看")
    evidence = overview(root)
    match = next(
        (p for p in evidence["policies"] if p.get("hash") == digest and p.get("shadow_candidate")),
        None,
    )
    if not match:
        return dict(error="未找到与影子记录对应的兼容 PPO 导出")
    return dict(
        hash=digest,
        model=match["name"],
        matrices=[
            dict(name=m["name"], short=m["short"], passed=m["passed"], total=m["total"])
            for m in evidence["matrices"]
            if m.get("hash") == digest
        ],
    )


def matrix(path, identity, policies):
    actual, status = verified_report(path, identity, policies, "sim-accept")
    kind, digest = actual["kind"], actual["model_sha256"]
    short = actual["short"]
    plan = SHORT if short else PLAN
    if (
        type(short) is not bool
        or any(type(actual[k]) is not int for k in ("total", "completed", "passed"))
        or actual["total"] != len(TRIALS)
        or actual.get("plan") != [list(s) for s in plan]
    ):
        raise ValueError("验收计划或规模不匹配")
    length = sum(s[1] for s in plan)
    cases = []
    trials = set()
    for row in lines(local(path.parent, "cases.jsonl")):
        trial = row["domain"]["delay"], row["domain"]["backlash"], row["seed"]
        if (
            type(trial[0]) is not int
            or number(trial[1]) is None
            or type(trial[2]) is not int
            or trial not in TRIALS
            or trial in trials
        ):
            raise ValueError("测试组合无效或重复")
        trials.add(trial)
        if (
            type(row["frames"]) is not int
            or not 0 < row["frames"] <= length
            or type(row["passed"]) is not bool
        ):
            raise ValueError("控制帧计数或判定不符")
        complete = row["frames"] == length
        if row["passed"] and (not complete or short):
            raise ValueError("缺少完整动作验收")
        if row["passed"] or (complete and actual.get("cycle_checks") is True):
            verify_complete(row, plan)
        segments = row.get("segments", {})
        walk = segments["start"]["dx_m"] + segments["walk"]["dx_m"] if "walk" in segments else None
        cases.append(
            dict(
                seed=row["seed"],
                frames=row["frames"],
                complete=complete,
                delay=row["domain"]["delay"],
                backlash=row["domain"]["backlash"],
                passed=row["passed"],
                fault=row["fault"],
                failed=[k for k, v in row["checks"].items() if v is not True],
                walk_m=walk,
                limits=[s["name"] for s in row.get("limit_feedback", [])],
                limit_feedback=row.get("limit_feedback", []),
            )
        )
    passed = sum(item["passed"] is True for item in cases)
    if (
        sum(c["complete"] for c in cases) != actual["completed"]
        or passed != actual["passed"]
        or len(cases) > actual["total"]
        or any(c["passed"] and (c["failed"] or c["fault"]) for c in cases)
    ):
        raise ValueError("用例和汇总不一致")
    cycles = actual.get("cycle_checks") is True and actual["completed"] == len(TRIALS)
    success = cycles if short else passed == len(TRIALS)
    if (status is not None and status != ("PASS" if success else "FAIL")) or (
        not short and success and (not cycles or actual.get("metrics_pass") is not True)
    ):
        raise ValueError("验收状态与用例结果不符")
    return dict(
        kind=kind,
        hash=digest,
        short=short,
        total=actual["total"],
        completed=actual["completed"],
        attempted=len(cases),
        cycle_checks=cycles,
        passed=passed,
        cases=cases,
        eligible=kind == "PPO"
        and actual["short"] is False
        and actual["total"] == passed == len(TRIALS)
        and actual.get("release_eligible") is True
        and actual.get("metrics_pass") is True
        and actual.get("cycle_checks") is True,
    )


def overview(root):
    try:
        identity = policy.physics_identity()
    except ERRORS as exc:
        return dict(policies=[], matrices=[], zero=[], bench=[], error=f"无法核验物理模型 · {exc}")
    policies = []
    for ident, folder in exports(root):
        info = dict(id=ident, name=str(folder.relative_to(root)))
        try:
            info.update(check_export(folder, identity))
        except ERRORS as exc:
            info.update(error=str(exc))
        policies.append(info)

    def reports(scenario, check):
        files = listed(root, f"training/**/{scenario}-*/summary.json")
        for path in sorted(files, key=lambda p: p.parent.name, reverse=True):
            result = dict(name=str(path.parent.relative_to(root)))
            try:
                result.update(check(path, identity, policies))
            except ERRORS as exc:
                result.update(error=str(exc))
            yield result

    bench = []
    for path in listed(root, "bench/*.json"):
        try:
            report = document(path)
            if report.get("scenario") == "bench-review":
                bench.append(dict(name=path.name, source=report["source"], checks=report["checks"]))
        except ERRORS as exc:
            bench.append(dict(name=path.name, error=str(exc)))
    return dict(
        policies=policies,
        matrices=list(reports("sim-accept", matrix)),
        zero=list(reports("zero-speed", zero_speed)),
        bench=bench,
        identity=identity,
    )
