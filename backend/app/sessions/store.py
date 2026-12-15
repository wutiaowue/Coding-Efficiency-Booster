"""SQLite 持久化的会话、任务、日志与事件存储（服务重启不丢数据）。"""

from __future__ import annotations

import base64
import binascii
import json
import math
import sqlite3
import threading
from pathlib import Path
from typing import Any

from app.core.errors import badRequest, conflict, notFound
from app.core.utils import newId, utcNowIso
from app.sessions.db import connectDb
from app.sessions.models import DraftRecord, SessionRecord, TaskRecord

LIMITS_META_KEY = "editable_limits"
INTERRUPTED_REASON = "服务重启导致任务中断，请重新运行"


def _conversationTitle(content: str) -> str:
    """用首个问题生成对话标题：跳过引用块，合并空行，截取前 24 字。"""
    lines = [line.strip() for line in str(content or "").splitlines()]
    meaningful = [line for line in lines if line and not line.startswith(">")]
    text = " ".join(meaningful).strip() or str(content or "").strip()
    return text[:24]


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


def _dump(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def _load(raw: str | None, default: Any = None) -> Any:
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def _chatAttachmentMeta(item: Any) -> dict[str, Any]:
    """响应只保留展示所需字段；图片附件保留 data_url 供气泡缩略图。"""
    if not isinstance(item, dict):
        return {"name": "附件", "kind": "text", "size": 0}
    meta = {
        "name": str(item.get("name") or "附件"),
        "kind": str(item.get("kind") or "text"),
        "size": int(item.get("size") or 0),
    }
    if meta["kind"] == "image" and item.get("data_url"):
        meta["data_url"] = item["data_url"]
    return meta


class SqliteStore:
    def __init__(
        self,
        dbPath: Path,
        *,
        maxTasksPerSession: int,
        maxLogsPerTask: int,
        maxEventsPerTask: int,
    ) -> None:
        self._db: sqlite3.Connection = connectDb(dbPath)
        self._maxTasksPerSession = maxTasksPerSession
        self._maxLogsPerTask = maxLogsPerTask
        self._maxEventsPerTask = maxEventsPerTask
        self._lock = threading.RLock()
        self._migrateAiConversations()

    # ---------- 内部工具 ----------

    def _rows(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        # 单连接跨线程共享（asyncio.to_thread），读写都必须串行化
        with self._lock:
            return list(self._db.execute(sql, params).fetchall())

    def _row(self, sql: str, params: tuple = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._db.execute(sql, params).fetchone()

    def _taskIds(self, sessionId: str) -> list[str]:
        rows = self._rows(
            "SELECT task_id FROM session_tasks WHERE session_id = ? ORDER BY position DESC",
            (sessionId,),
        )
        return [row["task_id"] for row in rows]

    def _toSession(self, row: sqlite3.Row) -> SessionRecord:
        draft = _load(row["draft_json"], {}) or {}
        return SessionRecord(
            id=row["id"],
            title=row["title"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            pinned=bool(row["pinned"]),
            draft=DraftRecord(
                repo_url=draft.get("repo_url", ""),
                requirement=draft.get("requirement", ""),
                updated_at=draft.get("updated_at") or row["updated_at"],
            ),
            task_ids=self._taskIds(row["id"]),
        )

    def _toTask(self, row: sqlite3.Row, *, withLogs: bool) -> TaskRecord:
        task = TaskRecord(
            id=row["id"],
            session_id=row["session_id"],
            trace_id=row["trace_id"],
            repo_url=row["repo_url"],
            requirement=row["requirement"],
            config_snapshot=_load(row["config_json"], {}) or {},
            language=row["language"],
            status=row["status"],
            current_stage=row["current_stage"],
            created_at=row["created_at"],
            started_at=row["started_at"],
            ended_at=row["ended_at"],
            duration_ms=row["duration_ms"],
            last_message=row["last_message"],
            last_event_id=row["last_event_id"],
            stages=_load(row["stages_json"], []) or [],
            task_card=_load(row["task_card_json"], None),
            context=_load(row["context_json"], None),
            diffs=_load(row["diffs_json"], []) or [],
            verifications=_load(row["verifications_json"], []) or [],
            review=_load(row["review_json"], None),
            linked_items=_load(row["linked_items_json"], []) or [],
            failure=_load(row["failure_json"], None),
            logs_truncated=bool(row["logs_truncated"]),
        )
        if withLogs:
            logRows = self._rows(
                "SELECT at, stage, level, message FROM task_logs WHERE task_id = ? ORDER BY seq",
                (task.id,),
            )
            task.logs = [
                {
                    "at": log["at"],
                    "stage": log["stage"],
                    "level": log["level"],
                    "message": log["message"],
                }
                for log in logRows
            ]
        return task

    def _taskParams(self, task: TaskRecord) -> dict[str, Any]:
        return {
            "id": task.id,
            "session_id": task.session_id,
            "trace_id": task.trace_id,
            "repo_url": task.repo_url,
            "requirement": task.requirement,
            "config_json": _dump(task.config_snapshot) or "{}",
            "language": task.language,
            "status": task.status,
            "current_stage": task.current_stage,
            "created_at": task.created_at,
            "started_at": task.started_at,
            "ended_at": task.ended_at,
            "duration_ms": task.duration_ms,
            "last_message": task.last_message,
            "last_event_id": task.last_event_id,
            "stages_json": _dump(task.stages) or "[]",
            "task_card_json": _dump(task.task_card),
            "context_json": _dump(task.context),
            "diffs_json": _dump(task.diffs) or "[]",
            "verifications_json": _dump(task.verifications) or "[]",
            "review_json": _dump(task.review),
            "linked_items_json": _dump(task.linked_items) or "[]",
            "failure_json": _dump(task.failure),
            "logs_truncated": 1 if task.logs_truncated else 0,
        }

    # ---------- 读取 ----------

    def getSession(self, sessionId: str) -> SessionRecord | None:
        row = self._row("SELECT * FROM sessions WHERE id = ?", (sessionId,))
        return self._toSession(row) if row is not None else None

    def getTask(self, taskId: str) -> TaskRecord | None:
        row = self._row("SELECT * FROM tasks WHERE id = ?", (taskId,))
        return self._toTask(row, withLogs=True) if row is not None else None

    def requireSession(self, sessionId: str) -> SessionRecord:
        session = self.getSession(sessionId)
        if session is None:
            raise notFound("session", sessionId)
        return session

    def requireTask(self, taskId: str) -> TaskRecord:
        task = self.getTask(taskId)
        if task is None:
            raise notFound("task", taskId)
        return task

    def getSessionDetail(self, sessionId: str) -> dict[str, Any]:
        session = self.requireSession(sessionId)
        taskRows = self._rows(
            """
            SELECT t.id, t.session_id, t.trace_id, t.repo_url, t.requirement, t.language,
                   t.linked_items_json,
                   t.status, t.current_stage, t.created_at, t.started_at, t.ended_at, t.duration_ms,
                   t.last_message, t.last_event_id
              FROM session_tasks st
              JOIN tasks t ON t.id = st.task_id
             WHERE st.session_id = ?
             ORDER BY st.position DESC
            """,
            (sessionId,),
        )
        tasks = [
            {
                "id": row["id"],
                "session_id": row["session_id"],
                "trace_id": row["trace_id"],
                "repo_url": row["repo_url"],
                "requirement": row["requirement"],
                "language": row["language"],
                "linked_items": _load(row["linked_items_json"], []) or [],
                "status": row["status"],
                "current_stage": row["current_stage"],
                "created_at": row["created_at"],
                "started_at": row["started_at"],
                "ended_at": row["ended_at"],
                "duration_ms": row["duration_ms"],
                "last_message": row["last_message"],
                "last_event_id": row["last_event_id"],
            }
            for row in taskRows
        ]
        running = next((task["id"] for task in tasks if task["status"] == "running"), None)
        detail = {
            "id": session.id,
            "title": session.title,
            "created_at": session.created_at,
            "updated_at": session.updated_at,
            "pinned": session.pinned,
            "task_count": len(tasks),
            "last_task_status": tasks[0]["status"] if tasks else None,
            "running_task_id": running,
        }
        detail["draft"] = session.draft.toDict()
        detail["tasks"] = tasks
        return detail

    def findRunningTask(self) -> TaskRecord | None:
        row = self._row("SELECT * FROM tasks WHERE status = 'running' LIMIT 1")
        return self._toTask(row, withLogs=False) if row is not None else None

    def listSessions(
        self, query: str | None, limit: int, cursor: str | None
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        where = ""
        params: list[Any] = []
        if query:
            # SQLite 的 LIKE 对 ASCII 不区分大小写，中文按原样匹配
            needle = f"%{query}%"
            where = (
                " WHERE s.title LIKE ? OR EXISTS ("
                "  SELECT 1 FROM session_tasks st JOIN tasks t ON t.id = st.task_id"
                "  WHERE st.session_id = s.id AND t.repo_url LIKE ?)"
            )
            params = [needle, needle]

        offset = decodeCursor(cursor)
        rows = self._rows(
            f"""
            SELECT s.id, s.title, s.created_at, s.updated_at, s.pinned,
                   (SELECT COUNT(*) FROM session_tasks st WHERE st.session_id = s.id) AS task_count,
                   (SELECT COUNT(*) FROM chat_messages cm WHERE cm.session_id = s.id) AS chat_message_count,
                   (SELECT t.status FROM session_tasks st JOIN tasks t ON t.id = st.task_id
                     WHERE st.session_id = s.id ORDER BY st.position DESC LIMIT 1) AS last_task_status,
                   (SELECT t.id FROM session_tasks st JOIN tasks t ON t.id = st.task_id
                     WHERE st.session_id = s.id AND t.status = 'running' LIMIT 1) AS running_task_id
              FROM sessions s
            {where}
             ORDER BY s.pinned DESC, s.updated_at DESC, s.created_at DESC
             LIMIT ? OFFSET ?
            """,
            (*params, limit + 1, offset),
        )
        hasMore = len(rows) > limit
        page = rows[:limit]
        items = [
            {
                "id": row["id"],
                "title": row["title"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "pinned": bool(row["pinned"]),
                "task_count": row["task_count"],
                "chat_message_count": row["chat_message_count"],
                "last_task_status": row["last_task_status"],
                "running_task_id": row["running_task_id"],
            }
            for row in page
        ]
        nextCursor = encodeCursor(offset + limit) if hasMore else None
        return items, {"next_cursor": nextCursor, "has_more": hasMore}

    # ---------- 写入 ----------

    def _commit(self) -> None:
        self._db.commit()

    async def createSession(self) -> SessionRecord:
        with self._lock:
            now = utcNowIso()
            draft = DraftRecord(repo_url="", requirement="", updated_at=now)
            session = SessionRecord(
                id=newId("sess"),
                title="新会话",
                created_at=now,
                updated_at=now,
                draft=draft,
            )
            self._db.execute(
                "INSERT INTO sessions (id, title, created_at, updated_at, draft_json)"
                " VALUES (?, ?, ?, ?, ?)",
                (session.id, session.title, now, now, _dump(draft.toDict())),
            )
            self._commit()
            return session

    async def updateDraft(self, sessionId: str, repoUrl: str, requirement: str) -> DraftRecord:
        with self._lock:
            if self._row("SELECT 1 FROM sessions WHERE id = ?", (sessionId,)) is None:
                raise notFound("session", sessionId)
            now = utcNowIso()
            draft = DraftRecord(repo_url=repoUrl, requirement=requirement, updated_at=now)
            self._db.execute(
                "UPDATE sessions SET draft_json = ?, updated_at = ? WHERE id = ?",
                (_dump(draft.toDict()), now, sessionId),
            )
            self._commit()
            return draft

    def setSessionPinned(self, sessionId: str, pinned: bool) -> None:
        """置顶/取消置顶会话；只改 pinned 字段，不触碰 updated_at，取消后回到原有时间排序位置。"""
        with self._lock:
            cursor = self._db.execute(
                "UPDATE sessions SET pinned = ? WHERE id = ?",
                (1 if pinned else 0, sessionId),
            )
            self._commit()
            if cursor.rowcount == 0:
                raise notFound("session", sessionId)

    def setSessionTitle(self, sessionId: str, title: str) -> None:
        """重命名会话；只改 title 字段，不触碰 updated_at，不改变列表排序。"""
        with self._lock:
            cursor = self._db.execute(
                "UPDATE sessions SET title = ? WHERE id = ?",
                (title, sessionId),
            )
            self._commit()
            if cursor.rowcount == 0:
                raise notFound("session", sessionId)

    async def addTask(self, sessionId: str, task: TaskRecord) -> None:
        with self._lock:
            sessionRow = self._row("SELECT * FROM sessions WHERE id = ?", (sessionId,))
            if sessionRow is None:
                raise notFound("session", sessionId)
            countRow = self._row(
                "SELECT COUNT(*) AS total, COALESCE(MAX(position), -1) AS maxPos"
                " FROM session_tasks WHERE session_id = ?",
                (sessionId,),
            )
            total = int(countRow["total"]) if countRow is not None else 0
            if total >= self._maxTasksPerSession:
                raise conflict(
                    "SESSION_TASK_LIMIT_REACHED",
                    f"会话任务数已达上限（{self._maxTasksPerSession}）",
                    {"session_id": sessionId, "limit": self._maxTasksPerSession},
                )
            nextPos = (int(countRow["maxPos"]) if countRow is not None else -1) + 1

            params = self._taskParams(task)
            columns = ", ".join(params.keys())
            placeholders = ", ".join(f":{key}" for key in params)
            self._db.execute(
                f"INSERT INTO tasks ({columns}) VALUES ({placeholders})", params
            )
            self._db.execute(
                "INSERT INTO session_tasks (session_id, task_id, position) VALUES (?, ?, ?)",
                (sessionId, task.id, nextPos),
            )

            title = sessionRow["title"]
            if title == "新会话" and task.requirement.strip():
                title = task.requirement.strip()[:24]
            draft = DraftRecord(repo_url="", requirement="", updated_at=utcNowIso())
            self._db.execute(
                "UPDATE sessions SET title = ?, updated_at = ?, draft_json = ? WHERE id = ?",
                (title, task.created_at, _dump(draft.toDict()), sessionId),
            )
            self._commit()

    def saveTask(self, task: TaskRecord) -> None:
        """把任务最新快照写回数据库（阶段、补丁、验证、审查、终态）。"""
        params = self._taskParams(task)
        assignments = ", ".join(f"{key} = :{key}" for key in params if key != "id")
        with self._lock:
            self._db.execute(
                f"UPDATE tasks SET {assignments} WHERE id = :id", params
            )
            self._commit()

    async def touchSession(self, sessionId: str) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?",
                (utcNowIso(), sessionId),
            )
            self._commit()

    async def deleteSession(self, sessionId: str) -> list[str]:
        with self._lock:
            if self._row("SELECT 1 FROM sessions WHERE id = ?", (sessionId,)) is None:
                raise notFound("session", sessionId)
            taskIds = self._taskIds(sessionId)
            for taskId in taskIds:
                self._db.execute("DELETE FROM task_logs WHERE task_id = ?", (taskId,))
                self._db.execute("DELETE FROM task_events WHERE task_id = ?", (taskId,))
            self._db.execute(
                "DELETE FROM tasks WHERE id IN (SELECT task_id FROM session_tasks WHERE session_id = ?)",
                (sessionId,),
            )
            self._db.execute("DELETE FROM session_tasks WHERE session_id = ?", (sessionId,))
            self._db.execute("DELETE FROM chat_messages WHERE session_id = ?", (sessionId,))
            self._db.execute("DELETE FROM attachments WHERE session_id = ?", (sessionId,))
            self._db.execute("DELETE FROM sessions WHERE id = ?", (sessionId,))
            self._commit()
            return taskIds

    # ---------- 日志与事件 ----------

    def appendLog(self, task: TaskRecord, entry: dict[str, Any]) -> None:
        with self._lock:
            row = self._row(
                "SELECT COALESCE(MAX(seq), 0) AS maxSeq FROM task_logs WHERE task_id = ?",
                (task.id,),
            )
            seq = (int(row["maxSeq"]) if row is not None else 0) + 1
            self._db.execute(
                "INSERT INTO task_logs (task_id, seq, at, stage, level, message)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    task.id,
                    seq,
                    entry["at"],
                    entry["stage"],
                    entry["level"],
                    entry["message"],
                ),
            )
            if seq > self._maxLogsPerTask:
                self._db.execute(
                    "DELETE FROM task_logs WHERE task_id = ? AND seq <= ?",
                    (task.id, seq - self._maxLogsPerTask),
                )
            self._db.execute(
                "UPDATE tasks SET last_message = ? WHERE id = ?", (task.last_message, task.id)
            )
            self._commit()

    def appendEvent(
        self, taskId: str, eventId: int, eventType: str, payload: dict[str, Any]
    ) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO task_events (task_id, event_id, type, payload_json)"
                " VALUES (?, ?, ?, ?)",
                (taskId, eventId, eventType, _dump(payload) or "{}"),
            )
            if eventId > self._maxEventsPerTask:
                self._db.execute(
                    "DELETE FROM task_events WHERE task_id = ? AND event_id <= ?",
                    (taskId, eventId - self._maxEventsPerTask),
                )
            self._db.execute(
                "UPDATE tasks SET last_event_id = ? WHERE id = ?", (eventId, taskId)
            )
            self._commit()

    def maxEventId(self, taskId: str) -> int:
        row = self._row(
            "SELECT COALESCE(MAX(event_id), 0) AS maxId FROM task_events WHERE task_id = ?",
            (taskId,),
        )
        return int(row["maxId"]) if row is not None else 0

    def replayEvents(self, taskId: str, afterId: int) -> list[tuple[int, str, dict[str, Any]]]:
        rows = self._rows(
            "SELECT event_id, type, payload_json FROM task_events"
            " WHERE task_id = ? AND event_id > ? ORDER BY event_id",
            (taskId, afterId),
        )
        return [
            (int(row["event_id"]), row["type"], _load(row["payload_json"], {}) or {})
            for row in rows
        ]

    def dropTask(self, taskId: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM task_logs WHERE task_id = ?", (taskId,))
            self._db.execute("DELETE FROM task_events WHERE task_id = ?", (taskId,))
            self._commit()

    # ---------- 启动恢复与配置 ----------

    def markInterruptedTasks(self) -> list[str]:
        """把上次进程异常退出时仍处于 running 的任务标记为失败。"""
        with self._lock:
            rows = self._rows("SELECT id, current_stage, stages_json FROM tasks WHERE status = 'running'")
            if not rows:
                return []
            now = utcNowIso()
            for row in rows:
                stages = _load(row["stages_json"], []) or []
                for item in stages:
                    if item.get("stage") == row["current_stage"]:
                        item["status"] = "failed"
                        item["message"] = INTERRUPTED_REASON
                        item["ended_at"] = now
                failure = {
                    "stage": row["current_stage"],
                    "reason": INTERRUPTED_REASON,
                    "last_log": None,
                    "at": now,
                }
                self._db.execute(
                    "UPDATE tasks SET status = 'failed', last_message = ?, failure_json = ?,"
                    " stages_json = ?, ended_at = ? WHERE id = ?",
                    (INTERRUPTED_REASON, _dump(failure), _dump(stages), now, row["id"]),
                )
                logRow = self._row(
                    "SELECT COALESCE(MAX(seq), 0) AS maxSeq FROM task_logs WHERE task_id = ?",
                    (row["id"],),
                )
                seq = (int(logRow["maxSeq"]) if logRow is not None else 0) + 1
                self._db.execute(
                    "INSERT INTO task_logs (task_id, seq, at, stage, level, message)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (row["id"], seq, now, row["current_stage"], "err", INTERRUPTED_REASON),
                )
            self._commit()
            return [row["id"] for row in rows]

    def getLimits(self) -> dict[str, Any] | None:
        row = self._row("SELECT value FROM app_meta WHERE key = ?", (LIMITS_META_KEY,))
        return _load(row["value"], None) if row is not None else None

    def saveLimits(self, limits: dict[str, Any]) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO app_meta (key, value) VALUES (?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (LIMITS_META_KEY, _dump(limits) or "{}"),
            )
            self._commit()

    # ---------- 项目总结历史 ----------

    def saveProjectSummary(self, overview: dict[str, Any]) -> dict[str, Any]:
        """按仓库 upsert 一条总结历史（同一仓库只保留最新一条），返回历史列表项。"""
        fullName = str(overview.get("full_name") or "").strip()
        if not fullName:
            raise badRequest("项目总结缺少仓库标识，无法写入历史记录")
        slug = fullName.lower()
        # README 摘录只用于生成总结，不进入历史 payload，避免重复占用空间
        payload = {key: value for key, value in overview.items() if key != "readme"}
        payload["cached"] = False
        now = utcNowIso()
        repoUrl = str(overview.get("repo_url") or "")
        language = overview.get("language") or None
        stars = int(overview.get("stars") or 0)
        summarySource = overview.get("summary_source") or None
        with self._lock:
            row = self._row(
                "SELECT id, created_at FROM project_summaries WHERE slug = ?", (slug,)
            )
            if row is None:
                summaryId = newId("psum")
                createdAt = now
                self._db.execute(
                    "INSERT INTO project_summaries (id, slug, full_name, repo_url, language,"
                    " stars, summary_source, payload_json, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        summaryId,
                        slug,
                        fullName,
                        repoUrl,
                        language,
                        stars,
                        summarySource,
                        _dump(payload) or "{}",
                        createdAt,
                        now,
                    ),
                )
            else:
                summaryId = row["id"]
                createdAt = row["created_at"]
                self._db.execute(
                    "UPDATE project_summaries SET full_name = ?, repo_url = ?, language = ?,"
                    " stars = ?, summary_source = ?, payload_json = ?, updated_at = ?"
                    " WHERE id = ?",
                    (
                        fullName,
                        repoUrl,
                        language,
                        stars,
                        summarySource,
                        _dump(payload) or "{}",
                        now,
                        summaryId,
                    ),
                )
            self._commit()
        return {
            "id": summaryId,
            "full_name": fullName,
            "repo_url": repoUrl,
            "language": language,
            "stars": stars,
            "summary_source": summarySource,
            "tagline": overview.get("description") or None,
            "created_at": createdAt,
            "updated_at": now,
        }

    def listProjectSummaries(self, limit: int) -> list[dict[str, Any]]:
        """置顶优先、其余按最近更新时间倒序返回历史总结列表（不含完整总结正文）。"""
        rows = self._rows(
            "SELECT * FROM project_summaries ORDER BY pinned DESC, updated_at DESC LIMIT ?",
            (limit,),
        )
        return [self._toProjectSummaryItem(row) for row in rows]

    def setProjectSummaryPinned(self, summaryId: str, pinned: bool) -> None:
        """置顶/取消置顶历史总结；不修改 updated_at，取消后回到原时间位置。"""
        with self._lock:
            cursor = self._db.execute(
                "UPDATE project_summaries SET pinned = ? WHERE id = ?",
                (1 if pinned else 0, summaryId),
            )
            self._commit()
            if cursor.rowcount == 0:
                raise notFound("project_summary", summaryId)

    def setProjectSummaryDisplayName(self, summaryId: str, displayName: str) -> None:
        """重命名历史总结的显示名称；只改 display_name，不修改 updated_at。"""
        with self._lock:
            cursor = self._db.execute(
                "UPDATE project_summaries SET display_name = ? WHERE id = ?",
                (displayName, summaryId),
            )
            self._commit()
            if cursor.rowcount == 0:
                raise notFound("project_summary", summaryId)

    def deleteProjectSummary(self, summaryId: str) -> None:
        """删除一条历史总结记录。"""
        with self._lock:
            cursor = self._db.execute(
                "DELETE FROM project_summaries WHERE id = ?", (summaryId,)
            )
            self._commit()
            if cursor.rowcount == 0:
                raise notFound("project_summary", summaryId)

    def getProjectSummary(self, summaryId: str) -> dict[str, Any] | None:
        """读取一条历史总结的完整 payload（与仓库概况接口结构一致）。"""
        row = self._row("SELECT payload_json FROM project_summaries WHERE id = ?", (summaryId,))
        if row is None:
            return None
        payload = _load(row["payload_json"], None)
        return payload if isinstance(payload, dict) else None

    @staticmethod
    def _toProjectSummaryItem(row: sqlite3.Row) -> dict[str, Any]:
        payload = _load(row["payload_json"], {}) or {}
        return {
            "id": row["id"],
            "full_name": row["full_name"],
            "display_name": row["display_name"],
            "repo_url": row["repo_url"],
            "language": row["language"],
            "stars": int(row["stars"]),
            "summary_source": row["summary_source"],
            "tagline": payload.get("description") or None,
            "pinned": bool(row["pinned"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def getProjectSummaryBySlug(self, slug: str) -> dict[str, Any] | None:
        """按仓库标识（小写）读取历史总结完整 payload，供 AI 对话注入项目上下文。"""
        row = self._row(
            "SELECT payload_json FROM project_summaries WHERE slug = ?", (slug.lower(),)
        )
        if row is None:
            return None
        payload = _load(row["payload_json"], None)
        return payload if isinstance(payload, dict) else None

    def listHistorySignals(
        self, taskLimit: int = 200, summaryLimit: int = 50
    ) -> dict[str, Any]:
        """项目推荐用：最近任务与历史总结的语言、主题与仓库标识（不返回正文）。"""
        taskRows = self._rows(
            "SELECT repo_url, language, requirement FROM tasks"
            " ORDER BY created_at DESC LIMIT ?",
            (taskLimit,),
        )
        summaryRows = self._rows(
            "SELECT full_name, language, payload_json FROM project_summaries"
            " ORDER BY updated_at DESC LIMIT ?",
            (summaryLimit,),
        )
        summaries = []
        for row in summaryRows:
            payload = _load(row["payload_json"], {}) or {}
            summaries.append(
                {
                    "full_name": row["full_name"],
                    "language": row["language"],
                    "topics": payload.get("topics") or [],
                }
            )
        return {
            "tasks": [
                {
                    "repo_url": row["repo_url"],
                    "language": row["language"],
                    "requirement": row["requirement"],
                }
                for row in taskRows
            ],
            "summaries": summaries,
        }

    # ---------- 我的收藏（项目实体） ----------

    @staticmethod
    def _toFavorite(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "full_name": row["full_name"],
            "repo_url": row["repo_url"],
            "tagline": row["tagline"],
            "language": row["language"],
            "stars": int(row["stars"]),
            "cover_url": row["cover_url"],
            "created_at": row["created_at"],
        }

    def listFavorites(self) -> list[dict[str, Any]]:
        """按收藏时间倒序返回全部收藏项目。"""
        rows = self._rows(
            "SELECT * FROM project_favorites ORDER BY created_at DESC, rowid DESC"
        )
        return [self._toFavorite(row) for row in rows]

    def addFavorite(
        self,
        fullName: str,
        repoUrl: str,
        *,
        tagline: str | None = None,
        language: str | None = None,
        stars: int = 0,
        coverUrl: str | None = None,
    ) -> dict[str, Any]:
        """收藏一个项目；同一仓库重复收藏时刷新描述信息但不改变收藏时间。"""
        slug = fullName.strip().lower()
        now = utcNowIso()
        with self._lock:
            row = self._row(
                "SELECT id, created_at FROM project_favorites WHERE slug = ?", (slug,)
            )
            if row is None:
                favoriteId = newId("fav")
                createdAt = now
                self._db.execute(
                    "INSERT INTO project_favorites (id, slug, full_name, repo_url,"
                    " tagline, language, stars, cover_url, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        favoriteId,
                        slug,
                        fullName.strip(),
                        repoUrl,
                        tagline,
                        language,
                        int(stars or 0),
                        coverUrl,
                        createdAt,
                    ),
                )
            else:
                favoriteId = row["id"]
                createdAt = row["created_at"]
                self._db.execute(
                    "UPDATE project_favorites SET full_name = ?, repo_url = ?, tagline = ?,"
                    " language = ?, stars = ?, cover_url = ? WHERE id = ?",
                    (
                        fullName.strip(),
                        repoUrl,
                        tagline,
                        language,
                        int(stars or 0),
                        coverUrl,
                        favoriteId,
                    ),
                )
            self._commit()
        return {
            "id": favoriteId,
            "full_name": fullName.strip(),
            "repo_url": repoUrl,
            "tagline": tagline,
            "language": language,
            "stars": int(stars or 0),
            "cover_url": coverUrl,
            "created_at": createdAt,
        }

    def removeFavorite(self, favoriteId: str) -> None:
        """取消收藏；支持按收藏 ID 或仓库标识（owner/repo）删除。"""
        with self._lock:
            cursor = self._db.execute(
                "DELETE FROM project_favorites WHERE id = ? OR slug = ?",
                (favoriteId, favoriteId.strip().lower()),
            )
            self._commit()
            if cursor.rowcount == 0:
                raise notFound("project_favorite", favoriteId)

    # ---------- 工作台对话消息 ----------

    @staticmethod
    def _toChatMessage(row: sqlite3.Row) -> dict[str, Any]:
        taskCard = _load(row["task_card_json"], None)
        taskType = None
        if isinstance(taskCard, dict):
            taskType = "read_only" if taskCard.get("read_only") else "code_change"
        meta = _load(row["meta_json"], {}) or {}
        sources = _load(row["sources_json"], []) or []
        # 联网搜索元信息（来源渠道 / 获取时间 / 查询词），仅问答消息可能非空
        search = meta.get("search") if isinstance(meta, dict) else None
        return {
            "id": row["id"],
            "session_id": row["session_id"],
            "role": row["role"],
            "kind": row["kind"],
            "content": row["content"],
            "task_id": row["task_id"],
            "intent": row["intent"],
            "status": row["task_status"],
            "task_type": taskType,
            "attachments": [
                _chatAttachmentMeta(item)
                for item in (_load(row["attachments_json"], []) or [])
            ],
            "sources": sources if isinstance(sources, list) else [],
            "search": search if isinstance(search, dict) else None,
            "created_at": row["created_at"],
        }

    def listChatMessages(self, sessionId: str) -> list[dict[str, Any]]:
        """按时间正序返回会话的对话消息；任务类消息带上任务状态与任务类型。"""
        rows = self._rows(
            """
            SELECT m.id, m.session_id, m.role, m.kind, m.content, m.task_id, m.intent,
                   m.meta_json, m.attachments_json, m.sources_json, m.created_at,
                   t.status AS task_status,
                   t.task_card_json AS task_card_json
              FROM chat_messages m
              LEFT JOIN tasks t ON t.id = m.task_id
             WHERE m.session_id = ?
             ORDER BY m.created_at ASC, m.rowid ASC
            """,
            (sessionId,),
        )
        return [self._toChatMessage(row) for row in rows]

    def addChatMessage(
        self,
        sessionId: str,
        role: str,
        kind: str,
        content: str,
        *,
        taskId: str | None = None,
        intent: str | None = None,
        meta: dict[str, Any] | None = None,
        attachments: list[dict[str, Any]] | None = None,
        sources: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        messageId = newId("msg")
        now = utcNowIso()
        with self._lock:
            self._db.execute(
                "INSERT INTO chat_messages"
                " (id, session_id, role, kind, content, task_id, intent, meta_json,"
                "  attachments_json, sources_json, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    messageId,
                    sessionId,
                    role,
                    kind,
                    content,
                    taskId,
                    intent,
                    _dump(meta or {}) or "{}",
                    _dump(attachments or []) or "[]",
                    _dump(sources or []) or "[]",
                    now,
                ),
            )
            self._commit()
        return {
            "id": messageId,
            "session_id": sessionId,
            "role": role,
            "kind": kind,
            "content": content,
            "task_id": taskId,
            "intent": intent,
            "status": None,
            "task_type": None,
            "attachments": [_chatAttachmentMeta(item) for item in (attachments or [])],
            "sources": list(sources or []),
            "search": (meta or {}).get("search"),
            "created_at": now,
        }

    def lastSessionRepo(self, sessionId: str) -> str | None:
        """会话最近一次任务使用的仓库：对话消息未带仓库地址时沿用。"""
        row = self._row(
            "SELECT repo_url FROM tasks WHERE session_id = ?"
            " ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (sessionId,),
        )
        return row["repo_url"] if row is not None else None

    # ---------- 附件与解析状态 ----------

    @staticmethod
    def _toAttachment(row: sqlite3.Row) -> dict[str, Any]:
        blocks = _load(row["blocks_json"], []) or []
        return {
            "id": row["id"],
            "session_id": row["session_id"],
            "name": row["name"],
            "kind": row["kind"],
            "size": int(row["size"]),
            "status": row["status"],
            "progress": int(row["progress"]),
            "text": row["text"],
            "blocks": blocks if isinstance(blocks, list) else [],
            "error": row["error"] or None,
            "provider": row["provider"],
            "remote_task_id": row["remote_task_id"],
            "remote_batch_id": row["remote_batch_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def createAttachment(
        self,
        *,
        attachmentId: str,
        sessionId: str | None,
        name: str,
        kind: str,
        size: int,
        status: str,
        provider: str = "",
    ) -> dict[str, Any]:
        now = utcNowIso()
        with self._lock:
            self._db.execute(
                "INSERT INTO attachments"
                " (id, session_id, name, kind, size, status, progress, text, blocks_json,"
                "  error, provider, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 0, '', '[]', NULL, ?, ?, ?)",
                (attachmentId, sessionId, name, kind, size, status, provider, now, now),
            )
            self._commit()
            row = self._db.execute(
                "SELECT * FROM attachments WHERE id = ?", (attachmentId,)
            ).fetchone()
        return self._toAttachment(row)

    def getAttachment(self, attachmentId: str) -> dict[str, Any] | None:
        row = self._row("SELECT * FROM attachments WHERE id = ?", (attachmentId,))
        return self._toAttachment(row) if row is not None else None

    def listAttachments(self, attachmentIds: list[str]) -> list[dict[str, Any]]:
        if not attachmentIds:
            return []
        placeholders = ",".join("?" for _ in attachmentIds)
        rows = self._rows(
            f"SELECT * FROM attachments WHERE id IN ({placeholders})", tuple(attachmentIds)
        )
        byId = {row["id"]: self._toAttachment(row) for row in rows}
        return [byId[item] for item in attachmentIds if item in byId]

    def updateAttachment(
        self,
        attachmentId: str,
        *,
        status: str | None = None,
        progress: int | None = None,
        text: str | None = None,
        blocks: list[dict[str, Any]] | None = None,
        error: str | None = None,
        provider: str | None = None,
        remoteTaskId: str | None = None,
        remoteBatchId: str | None = None,
    ) -> dict[str, Any]:
        fields: list[str] = []
        params: list[Any] = []
        if status is not None:
            fields.append("status = ?")
            params.append(status)
        if progress is not None:
            fields.append("progress = ?")
            params.append(max(0, min(100, int(progress))))
        if text is not None:
            fields.append("text = ?")
            params.append(text)
        if blocks is not None:
            fields.append("blocks_json = ?")
            params.append(_dump(blocks) or "[]")
        if error is not None:
            fields.append("error = ?")
            params.append(error)
        if provider is not None:
            fields.append("provider = ?")
            params.append(provider)
        if remoteTaskId is not None:
            fields.append("remote_task_id = ?")
            params.append(remoteTaskId)
        if remoteBatchId is not None:
            fields.append("remote_batch_id = ?")
            params.append(remoteBatchId)
        fields.append("updated_at = ?")
        params.append(utcNowIso())
        params.append(attachmentId)
        with self._lock:
            self._db.execute(
                f"UPDATE attachments SET {', '.join(fields)} WHERE id = ?", tuple(params)
            )
            self._commit()
            row = self._db.execute(
                "SELECT * FROM attachments WHERE id = ?", (attachmentId,)
            ).fetchone()
        if row is None:
            raise notFound("attachment", attachmentId)
        return self._toAttachment(row)

    def deleteAttachments(self, attachmentIds: list[str]) -> None:
        if not attachmentIds:
            return
        placeholders = ",".join("?" for _ in attachmentIds)
        with self._lock:
            self._db.execute(
                f"DELETE FROM attachments WHERE id IN ({placeholders})", tuple(attachmentIds)
            )
            self._commit()

    # ---------- AI 对话历史 ----------

    # ---------- AI 对话线程 ----------

    def createAiConversation(
        self, repoSlug: str, repoFullName: str, title: str, operator: str
    ) -> dict[str, Any]:
        conversationId = newId("conv")
        now = utcNowIso()
        safeTitle = _conversationTitle(title) or "新对话"
        with self._lock:
            self._db.execute(
                "INSERT INTO ai_conversations (id, repo_slug, repo_full_name, title, operator,"
                " message_count, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 0, ?, ?)",
                (
                    conversationId,
                    repoSlug.lower(),
                    repoFullName,
                    safeTitle,
                    operator,
                    now,
                    now,
                ),
            )
            self._commit()
        return {
            "id": conversationId,
            "repo_slug": repoSlug.lower(),
            "repo_full_name": repoFullName,
            "title": safeTitle,
            "operator": operator,
            "message_count": 0,
            "created_at": now,
            "updated_at": now,
        }

    def getAiConversation(self, conversationId: str) -> dict[str, Any] | None:
        row = self._row("SELECT * FROM ai_conversations WHERE id = ?", (conversationId,))
        return self._toAiConversation(row) if row is not None else None

    def getLatestAiConversation(self, repoSlug: str) -> dict[str, Any] | None:
        row = self._row(
            "SELECT * FROM ai_conversations WHERE repo_slug = ?"
            " ORDER BY updated_at DESC, rowid DESC LIMIT 1",
            (repoSlug.lower(),),
        )
        return self._toAiConversation(row) if row is not None else None

    def appendAiMessage(
        self,
        conversationId: str,
        role: str,
        content: str,
        *,
        quotes: list[str] | None = None,
        attachments: list[dict[str, Any]] | None = None,
        sources: list[dict[str, Any]] | None = None,
        status: str = "done",
        error: str | None = None,
    ) -> dict[str, Any]:
        """向指定对话写入一条消息，并同步刷新对话的最后修改时间与消息数。"""
        conversation = self.getAiConversation(conversationId)
        if conversation is None:
            raise notFound("ai_conversation", conversationId)
        messageId = newId("aim")
        now = utcNowIso()
        with self._lock:
            self._db.execute(
                "INSERT INTO ai_messages (id, conversation_id, repo_slug, repo_full_name, role,"
                " content, quotes_json, attachments_json, sources_json, status, error, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    messageId,
                    conversationId,
                    conversation["repo_slug"],
                    conversation["repo_full_name"],
                    role,
                    content,
                    _dump(quotes or []) or "[]",
                    _dump(attachments or []) or "[]",
                    _dump(sources or []) or "[]",
                    status,
                    error,
                    now,
                ),
            )
            self._db.execute(
                "UPDATE ai_conversations SET message_count = message_count + 1, updated_at = ?"
                " WHERE id = ?",
                (now, conversationId),
            )
            self._commit()
        return {
            "id": messageId,
            "role": role,
            "content": content,
            "quotes": list(quotes or []),
            "attachments": list(attachments or []),
            "sources": list(sources or []),
            "status": status,
            "error": error,
            "created_at": now,
        }

    def listConversationMessages(self, conversationId: str, limit: int) -> list[dict[str, Any]]:
        """按时间正序返回某对话最近的消息（含完整附件信息，供上下文重建）。"""
        rows = self._rows(
            "SELECT * FROM (SELECT rowid AS _rowid, * FROM ai_messages"
            " WHERE conversation_id = ? ORDER BY created_at DESC, _rowid DESC LIMIT ?)"
            " ORDER BY created_at ASC, _rowid ASC",
            (conversationId, limit),
        )
        return [self._toAiMessage(row) for row in rows]

    def trimConversationMessages(self, conversationId: str, keep: int) -> None:
        """只保留某对话最近 keep 条消息，避免单条历史无限增长。"""
        with self._lock:
            self._db.execute(
                "DELETE FROM ai_messages WHERE conversation_id = ? AND id NOT IN ("
                " SELECT id FROM ai_messages WHERE conversation_id = ?"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?)",
                (conversationId, conversationId, keep),
            )
            self._commit()

    def listAiConversations(
        self,
        *,
        mode: str,
        query: str | None,
        repoSlug: str | None,
        page: int,
        pageSize: int,
    ) -> dict[str, Any]:
        """两种展示模式：latest 按最后修改时间倒序；grouped 按仓库分组、组内倒序。"""
        conditions: list[str] = []
        params: list[Any] = []
        if query:
            needle = f"%{query.strip()}%"
            conditions.append("(title LIKE ? OR repo_full_name LIKE ?)")
            params.extend([needle, needle])
        if repoSlug:
            conditions.append("repo_slug = ?")
            params.append(repoSlug.lower())
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        pageSize = max(1, min(pageSize, 100))
        page = max(1, page)

        if mode == "grouped":
            totalRow = self._row(
                f"SELECT COUNT(DISTINCT repo_slug) AS total FROM ai_conversations{where}",
                tuple(params),
            )
            total = int(totalRow["total"]) if totalRow is not None else 0
            totalPages = max(1, math.ceil(total / pageSize)) if total else 1
            page = min(page, totalPages)
            groupRows = self._rows(
                f"SELECT repo_slug, repo_full_name, COUNT(*) AS total,"
                f" MAX(updated_at) AS last_modified FROM ai_conversations{where}"
                f" GROUP BY repo_slug ORDER BY last_modified DESC, repo_slug ASC"
                f" LIMIT ? OFFSET ?",
                (*params, pageSize, (page - 1) * pageSize),
            )
            recordWhere = f"{where} AND repo_slug = ?" if where else " WHERE repo_slug = ?"
            groups: list[dict[str, Any]] = []
            for row in groupRows:
                recordRows = self._rows(
                    f"SELECT * FROM ai_conversations{recordWhere}"
                    f" ORDER BY updated_at DESC, rowid DESC",
                    (*params, row["repo_slug"]),
                )
                groups.append(
                    {
                        "repo_slug": row["repo_slug"],
                        "repo_full_name": row["repo_full_name"],
                        "total": int(row["total"]),
                        "last_modified": row["last_modified"],
                        "records": [self._toAiConversation(item) for item in recordRows],
                    }
                )
            return {
                "mode": "grouped",
                "items": [],
                "groups": groups,
                "pagination": {
                    "page": page,
                    "page_size": pageSize,
                    "total": total,
                    "total_pages": totalPages,
                },
            }

        totalRow = self._row(
            f"SELECT COUNT(*) AS total FROM ai_conversations{where}", tuple(params)
        )
        total = int(totalRow["total"]) if totalRow is not None else 0
        totalPages = max(1, math.ceil(total / pageSize)) if total else 1
        page = min(page, totalPages)
        rows = self._rows(
            f"SELECT * FROM ai_conversations{where}"
            f" ORDER BY updated_at DESC, rowid DESC LIMIT ? OFFSET ?",
            (*params, pageSize, (page - 1) * pageSize),
        )
        return {
            "mode": "latest",
            "items": [self._toAiConversation(row) for row in rows],
            "groups": [],
            "pagination": {
                "page": page,
                "page_size": pageSize,
                "total": total,
                "total_pages": totalPages,
            },
        }

    def _migrateAiConversations(self) -> None:
        """把旧版按仓库平铺的 AI 消息归入每个仓库的默认对话。"""
        with self._lock:
            rows = self._rows(
                "SELECT DISTINCT repo_slug, repo_full_name FROM ai_messages"
                " WHERE conversation_id IS NULL"
            )
            for row in rows:
                stats = self._row(
                    "SELECT COUNT(*) AS total, MIN(created_at) AS firstAt,"
                    " MAX(created_at) AS lastAt FROM ai_messages"
                    " WHERE repo_slug = ? AND conversation_id IS NULL",
                    (row["repo_slug"],),
                )
                first = self._row(
                    "SELECT content FROM ai_messages WHERE repo_slug = ?"
                    " AND conversation_id IS NULL ORDER BY created_at ASC, rowid ASC LIMIT 1",
                    (row["repo_slug"],),
                )
                firstContent = (first["content"] or "").strip() if first is not None else ""
                title = _conversationTitle(firstContent) or "默认对话"
                conversationId = newId("conv")
                createdAt = stats["firstAt"] if stats and stats["firstAt"] else utcNowIso()
                updatedAt = stats["lastAt"] if stats and stats["lastAt"] else createdAt
                self._db.execute(
                    "INSERT INTO ai_conversations (id, repo_slug, repo_full_name, title, operator,"
                    " message_count, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        conversationId,
                        row["repo_slug"],
                        row["repo_full_name"],
                        title,
                        "本机用户",
                        int(stats["total"]) if stats else 0,
                        createdAt,
                        updatedAt,
                    ),
                )
                self._db.execute(
                    "UPDATE ai_messages SET conversation_id = ?"
                    " WHERE repo_slug = ? AND conversation_id IS NULL",
                    (conversationId, row["repo_slug"]),
                )
            if rows:
                self._commit()
            # 旧版本可能把引用块写进了标题（以 ">" 开头），按首条用户消息重新生成
            staleTitles = self._rows(
                "SELECT id FROM ai_conversations WHERE title LIKE '>%'"
            )
            for item in staleTitles:
                firstMessage = self._row(
                    "SELECT content FROM ai_messages WHERE conversation_id = ?"
                    " AND role = 'user' ORDER BY created_at ASC, rowid ASC LIMIT 1",
                    (item["id"],),
                )
                if firstMessage is None:
                    continue
                cleaned = _conversationTitle(firstMessage["content"])
                if cleaned:
                    self._db.execute(
                        "UPDATE ai_conversations SET title = ? WHERE id = ?",
                        (cleaned, item["id"]),
                    )
            if staleTitles:
                self._commit()

    @staticmethod
    def _toAiConversation(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "repo_slug": row["repo_slug"],
            "repo_full_name": row["repo_full_name"],
            "title": row["title"],
            "operator": row["operator"],
            "message_count": int(row["message_count"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _toAiMessage(row: sqlite3.Row) -> dict[str, Any]:
        quotes = _load(row["quotes_json"], []) or []
        attachments = _load(row["attachments_json"], []) or []
        sources = _load(row["sources_json"], []) or []
        return {
            "id": row["id"],
            "role": row["role"],
            "content": row["content"],
            "quotes": quotes if isinstance(quotes, list) else [],
            "attachments": attachments if isinstance(attachments, list) else [],
            "sources": sources if isinstance(sources, list) else [],
            "status": row["status"],
            "error": row["error"],
            "created_at": row["created_at"],
        }
