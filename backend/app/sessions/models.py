"""内存会话与任务记录。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.utils import utcNowIso

STAGE_ORDER = ("cloning", "planning", "context", "coding", "verifying", "reviewing", "done")


def createDefaultStages() -> list[dict[str, Any]]:
    return [
        {
            "stage": stage,
            "status": "pending",
            "message": "",
            "round": None,
            "started_at": None,
            "ended_at": None,
        }
        for stage in STAGE_ORDER
    ]


@dataclass
class DraftRecord:
    repo_url: str = ""
    requirement: str = ""
    updated_at: str = field(default_factory=utcNowIso)

    def toDict(self) -> dict[str, str]:
        return {
            "repo_url": self.repo_url,
            "requirement": self.requirement,
            "updated_at": self.updated_at,
        }


@dataclass
class SessionRecord:
    id: str
    title: str
    created_at: str
    updated_at: str
    pinned: bool = False
    draft: DraftRecord = field(default_factory=DraftRecord)
    task_ids: list[str] = field(default_factory=list)

    def toSummary(self, tasks: dict[str, "TaskRecord"]) -> dict[str, Any]:
        sessionTasks = [tasks[tid] for tid in self.task_ids if tid in tasks]
        lastTask = sessionTasks[0] if sessionTasks else None
        running = next((task for task in sessionTasks if task.status == "running"), None)
        return {
            "id": self.id,
            "title": self.title,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "pinned": self.pinned,
            "task_count": len(sessionTasks),
            "last_task_status": lastTask.status if lastTask else None,
            "running_task_id": running.id if running else None,
        }

    def toDetail(self, tasks: dict[str, "TaskRecord"]) -> dict[str, Any]:
        detail = self.toSummary(tasks)
        sessionTasks = [tasks[tid] for tid in self.task_ids if tid in tasks]
        detail["draft"] = self.draft.toDict()
        detail["tasks"] = [task.toSummary() for task in sessionTasks]
        return detail


@dataclass
class TaskRecord:
    id: str
    session_id: str
    trace_id: str
    repo_url: str
    requirement: str
    config_snapshot: dict[str, int]
    language: str | None = None
    status: str = "running"
    current_stage: str = "cloning"
    created_at: str = field(default_factory=utcNowIso)
    started_at: str | None = None
    ended_at: str | None = None
    duration_ms: int | None = None
    last_message: str = ""
    last_event_id: int = 0
    stages: list[dict[str, Any]] = field(default_factory=createDefaultStages)
    task_card: dict[str, Any] | None = None
    context: dict[str, Any] | None = None
    diffs: list[dict[str, Any]] = field(default_factory=list)
    verifications: list[dict[str, Any]] = field(default_factory=list)
    review: dict[str, Any] | None = None
    linked_items: list[dict[str, Any]] = field(default_factory=list)
    failure: dict[str, Any] | None = None
    logs: list[dict[str, Any]] = field(default_factory=list)
    logs_truncated: bool = False

    # 仅进程内使用，不进入 API 响应
    stop_requested: bool = False
    workdir: Path | None = None
    branch: str | None = None
    containers: set[str] = field(default_factory=set)
    process: Any = None
    asyncio_task: Any = None
    image_tag: str | None = None
    started_monotonic: float = 0.0
    build_elapsed_seconds: float = 0.0
    build_in_progress_since: float | None = None
    test_kind: str = ""
    test_cmd: list[str] = field(default_factory=list)
    test_cmd_text: str = ""
    baseline_collected: bool = False
    baseline_status: str = ""
    baseline_degraded: bool = False
    baseline_comparable: bool = False
    baseline_failures: set[str] = field(default_factory=set)

    def toSummary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "session_id": self.session_id,
            "trace_id": self.trace_id,
            "repo_url": self.repo_url,
            "requirement": self.requirement,
            "status": self.status,
            "current_stage": self.current_stage,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_ms": self.duration_ms,
            "last_message": self.last_message,
            "last_event_id": self.last_event_id,
            "language": self.language,
            "linked_items": self.linked_items,
        }

    def toDetail(self) -> dict[str, Any]:
        detail = self.toSummary()
        detail.update(
            {
                "config_snapshot": self.config_snapshot,
                "stages": self.stages,
                "task_card": self.task_card,
                "context": self.context,
                "diffs": self.diffs,
                "verifications": self.verifications,
                "review": self.review,
                "failure": self.failure,
                "logs": self.logs,
                "logs_truncated": self.logs_truncated,
            }
        )
        return detail

    def setStage(self, stage: str, status: str, message: str = "", roundNo: int | None = None) -> None:
        for item in self.stages:
            if item["stage"] != stage:
                continue
            item["status"] = status
            if message:
                item["message"] = message
            if roundNo is not None:
                item["round"] = roundNo
            if status == "running":
                item["started_at"] = item["started_at"] or utcNowIso()
            if status in {"done", "failed", "stopped", "skipped"}:
                item["ended_at"] = utcNowIso()
            return
