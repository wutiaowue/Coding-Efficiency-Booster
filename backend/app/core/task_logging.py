"""任务运行日志：写入数据库（有界裁剪），并同步为 SSE 事件。"""

from __future__ import annotations

from app.core.events import TaskEventBus
from app.core.utils import truncate, utcNowIso
from app.sessions.models import TaskRecord
from app.sessions.store import SqliteStore


class TaskLogSink:
    def __init__(self, eventBus: TaskEventBus, maxLogsPerTask: int, store: SqliteStore) -> None:
        self._bus = eventBus
        self._maxLogs = maxLogsPerTask
        self._store = store

    def add(self, task: TaskRecord, level: str, stage: str, message: str) -> None:
        entry = {
            "at": utcNowIso(),
            "stage": stage,
            "level": level,
            "message": message,
        }
        task.logs.append(entry)
        if len(task.logs) > self._maxLogs:
            # 保留最近日志（含最后一轮验证输出），并标记已裁剪
            del task.logs[: len(task.logs) - self._maxLogs]
            task.logs_truncated = True
        task.last_message = truncate(message, 160)
        self._store.appendLog(task, entry)
        eventId = self._bus.publish(
            task.id,
            "log",
            {
                "task_id": task.id,
                "trace_id": task.trace_id,
                "at": entry["at"],
                "stage": stage,
                "level": level,
                "message": message,
            },
        )
        task.last_event_id = eventId
