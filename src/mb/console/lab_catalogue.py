"""Public fields and filtering rules for run summaries and clip listings."""

from dataclasses import dataclass

from training.lab.storage import identifier, integer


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


@dataclass(frozen=True, kw_only=True)
class RunFilter:
    task: str = ""
    status: str = ""
    seed: int | None = None
    parent: str | None = None
    since: int | None = None
    version: int | None = None
    source: str = ""

    def __post_init__(self):
        if self.parent is not None:
            identifier(self.parent)
        if self.seed is not None:
            integer(self.seed, 0, 2**31 - 1, "种子")
        if self.version is not None:
            integer(self.version, 1, 10000, "动作版本")
        if self.since is not None:
            integer(self.since, 0, 10**11, "开始时间")
        if self.source not in ("", "neutral", "reference", "policy", "onnx"):
            raise ValueError("评估来源不匹配")

    def matches(self, spec, row):
        if self.task and spec["task"] != self.task:
            return False
        if self.status and row["state"] != self.status:
            return False
        if self.seed is not None and spec["options"]["seed"] != self.seed:
            return False
        if self.parent and (spec.get("parent") or {}).get("run_id") != self.parent:
            return False
        # Every run needs a numeric sort key, even when the caller omits "since".
        created = spec.get("created")
        if type(created) not in (int, float):
            return False
        if self.since is not None and created < self.since:
            return False
        if self.version is not None and (spec.get("clip") or {}).get("version") != self.version:
            return False
        return not self.source or any(
            key.startswith(self.source + "-") for key in row["evaluations"]
        )


def run_summary(spec, row, compatible):
    assessment = None
    if row["complete_evidence"] and compatible and row.get("evaluation"):
        score = row["evaluation"]
        group = score["groups"]["policy"]
        assessment = dict(
            complete=group["complete"], count=group["count"], conclusion=score["conclusion"]
        )
    return dict(
        header(spec),
        **compact(row),
        compatible=compatible,
        assessment=assessment,
        episodes=len(row["evaluations"]),
    )


def search_text(record):
    clip = record.get("clip") or record
    fields = (
        clip.get("name", ""),
        clip.get("version", ""),
        record.get("run_id", ""),
        record.get("created", ""),
        record.get("options", {}).get("seed", ""),
        record.get("task", ""),
        record.get("state", ""),
        record.get("recipe", ""),
        record.get("checkpoint", ""),
    )
    return " ".join(map(str, fields)).lower()
