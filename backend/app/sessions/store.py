"""进程内会话与任务存储（服务重启即清空）。"""

from __future__ import annotations

import asyncio
import base64
import binascii
from typing import Any

from app.core.errors import badRequest, conflict, notFound
from app.core.utils import newId, utcNowIso
from app.sessions.models import DraftRecord, SessionRecord, TaskRecord


def encodeCursor(offset: int) -> str:
    raw = f"o:{offset}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decodeCursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        prefix, _, value = raw.partition(":")
        if prefix != "o":
            raise ValueError("bad cursor")
        offset = int(value)
        if offset < 0:
            raise ValueError("bad cursor")
        return offset
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise badRequest("cursor 不合法") from exc


class MemoryStore:
    def __init__(self, maxTasksPerSession: int) -> None:
        self._sessions: dict[str, SessionRecord] = {}
        self._tasks: dict[str, TaskRecord] = {}
        self._maxTasksPerSession = maxTasksPerSession
        self._lock = asyncio.Lock()

    # ---------- 读取 ----------

    def getSession(self, sessionId: str) -> SessionRecord | None:
        return self._sessions.get(sessionId)

    def getTask(self, taskId: str) -> TaskRecord | None:
        return self._tasks.get(taskId)

    def requireSession(self, sessionId: str) -> SessionRecord:
        session = self._sessions.get(sessionId)
        if session is None:
            raise notFound("session", sessionId)
        return session

    def requireTask(self, taskId: str) -> TaskRecord:
        task = self._tasks.get(taskId)
        if task is None:
            raise notFound("task", taskId)
        return task

    def getSessionDetail(self, sessionId: str) -> dict[str, Any]:
        session = self.requireSession(sessionId)
        return session.toDetail(self._tasks)

    def findRunningTask(self) -> TaskRecord | None:
        for task in self._tasks.values():
            if task.status == "running":
                return task
        return None

    def listSessions(
        self, query: str | None, limit: int, cursor: str | None
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        sessions = sorted(self._sessions.values(), key=lambda item: item.updated_at, reverse=True)
        if query:
            needle = query.lower()
            filtered: list[SessionRecord] = []
            for session in sessions:
                lastTask = self._tasks.get(session.task_ids[0]) if session.task_ids else None
                haystacks = [session.title.lower()]
                if lastTask is not None:
                    haystacks.append(lastTask.repo_url.lower())
                if any(needle in item for item in haystacks):
                    filtered.append(session)
            sessions = filtered

        offset = decodeCursor(cursor)
        page = sessions[offset : offset + limit]
        hasMore = offset + limit < len(sessions)
        nextCursor = encodeCursor(offset + limit) if hasMore else None
        return (
            [session.toSummary(self._tasks) for session in page],
            {"next_cursor": nextCursor, "has_more": hasMore},
        )

    # ---------- 写入 ----------

    async def createSession(self) -> SessionRecord:
        async with self._lock:
            now = utcNowIso()
            session = SessionRecord(
                id=newId("sess"),
                title="新会话",
                created_at=now,
                updated_at=now,
                draft=DraftRecord(repo_url="", requirement="", updated_at=now),
            )
            self._sessions[session.id] = session
            return session

    async def updateDraft(self, sessionId: str, repoUrl: str, requirement: str) -> DraftRecord:
        async with self._lock:
            session = self._sessions.get(sessionId)
            if session is None:
                raise notFound("session", sessionId)
            now = utcNowIso()
            session.draft = DraftRecord(repo_url=repoUrl, requirement=requirement, updated_at=now)
            session.updated_at = now
            return session.draft

    async def addTask(self, sessionId: str, task: TaskRecord) -> None:
        async with self._lock:
            session = self._sessions.get(sessionId)
            if session is None:
                raise notFound("session", sessionId)
            if len(session.task_ids) >= self._maxTasksPerSession:
                raise conflict(
                    "SESSION_TASK_LIMIT_REACHED",
                    f"会话任务数已达上限（{self._maxTasksPerSession}）",
                    {"session_id": sessionId, "limit": self._maxTasksPerSession},
                )
            session.task_ids.insert(0, task.id)
            session.updated_at = task.created_at
            if session.title == "新会话" and task.requirement.strip():
                session.title = task.requirement.strip()[:24]
            session.draft = DraftRecord(repo_url="", requirement="", updated_at=utcNowIso())
            self._tasks[task.id] = task

    async def touchSession(self, sessionId: str) -> None:
        async with self._lock:
            session = self._sessions.get(sessionId)
            if session is not None:
                session.updated_at = utcNowIso()

    async def deleteSession(self, sessionId: str) -> list[str]:
        async with self._lock:
            session = self._sessions.get(sessionId)
            if session is None:
                raise notFound("session", sessionId)
            taskIds = list(session.task_ids)
            del self._sessions[sessionId]
            for taskId in taskIds:
                self._tasks.pop(taskId, None)
            return taskIds
