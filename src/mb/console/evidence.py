"""Catalogue policy reports and associate them with shadow runs for the console."""

from mb import policy
from mb.diagnostics.acceptance import (
    check_export,
    matrix,
    verified_report,
    verify_complete,
    zero_speed,
)

from .files import document, listed
from .history import key

__all__ = [
    "check_export",
    "exports",
    "matrix",
    "overview",
    "shadow_binding",
    "verified_report",
    "verify_complete",
    "zero_speed",
]

ERRORS = (ValueError, TypeError, KeyError, IndexError, OSError, AttributeError, OverflowError)


def exports(root):
    for path in listed(root, "training/**/policy/manifest.json"):
        yield key(root, path), path.parent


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
