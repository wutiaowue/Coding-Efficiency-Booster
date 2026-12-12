from pathlib import Path

import pytest

from app.core.errors import ApiError
from app.sessions.models import TaskRecord
from app.sessions.store import SqliteStore


_taskCounter = 0


def makeStore(tmpPath: Path, maxTasks: int = 50) -> SqliteStore:
    return SqliteStore(
        tmpPath / "app.db",
        maxTasksPerSession=maxTasks,
        maxLogsPerTask=200,
        maxEventsPerTask=200,
    )


def makeTask(sessionId: str, requirement: str = "修复空输入缺陷并补充测试") -> TaskRecord:
    global _taskCounter
    _taskCounter += 1
    return TaskRecord(
        id=f"task_test_{_taskCounter}",
        session_id=sessionId,
        trace_id="trc_test",
        repo_url="https://github.com/pallets/click",
        requirement=requirement,
        config_snapshot={},
    )


async def test_add_task_generates_title_and_clears_draft(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    await store.updateDraft(session.id, "https://github.com/pallets/click", "草稿需求")
    task = makeTask(session.id, "修复空输入缺陷并补充回归测试用例")

    await store.addTask(session.id, task)

    saved = store.getSession(session.id)
    assert saved.title == task.requirement[:24]
    assert saved.draft.repo_url == ""
    assert saved.draft.requirement == ""
    assert saved.task_ids == [task.id]


async def test_session_task_limit(tmp_path):
    store = makeStore(tmp_path, maxTasks=1)
    session = await store.createSession()
    await store.addTask(session.id, makeTask(session.id, "需求一"))
    with pytest.raises(ApiError) as excInfo:
        await store.addTask(session.id, makeTask(session.id, "需求二"))
    assert excInfo.value.code == "SESSION_TASK_LIMIT_REACHED"


async def test_delete_session_removes_tasks(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    task = makeTask(session.id)
    await store.addTask(session.id, task)

    removed = await store.deleteSession(session.id)
    assert removed == [task.id]
    assert store.getSession(session.id) is None
    assert store.getTask(task.id) is None
