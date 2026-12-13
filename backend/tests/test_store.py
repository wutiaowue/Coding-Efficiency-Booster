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


def makeOverview(fullName: str = "octocat/Hello-World", summary: str = "## 项目概况\n示例仓库") -> dict:
    return {
        "repo_url": f"https://github.com/{fullName}",
        "full_name": fullName,
        "name": fullName.split("/")[1],
        "owner": fullName.split("/")[0],
        "description": "一个用于演示的历史总结。",
        "summary": summary,
        "summary_source": "llm",
        "stars": 12,
        "forks": 3,
        "watchers": 1,
        "open_issues": 0,
        "branches": {"count": 1, "approximate": False, "default_branch": "main", "note": None},
        "language": "Python",
        "license": None,
        "topics": [],
        "updated_at": "2026-12-12T12:18:04Z",
        "pushed_at": None,
        "created_at": None,
        "archived": False,
        "html_url": f"https://github.com/{fullName}",
        "fetched_at": "2026-12-13T08:00:00Z",
        "cached": False,
        "readme": "README 摘录不写入历史",
    }


def test_project_summary_history_upsert(tmp_path):
    store = makeStore(tmp_path)
    first = store.saveProjectSummary(makeOverview())
    assert first["full_name"] == "octocat/Hello-World"

    items = store.listProjectSummaries(10)
    assert [item["id"] for item in items] == [first["id"]]
    assert items[0]["tagline"] == "一个用于演示的历史总结。"

    detail = store.getProjectSummary(first["id"])
    assert detail is not None
    assert detail["summary"] == "## 项目概况\n示例仓库"
    assert "readme" not in detail

    # 同一仓库再次生成只更新原记录
    updated = store.saveProjectSummary(makeOverview(summary="## 项目概况\n更新后的总结"))
    assert updated["id"] == first["id"]
    assert len(store.listProjectSummaries(10)) == 1
    assert store.getProjectSummary(first["id"])["summary"] == "## 项目概况\n更新后的总结"


def test_project_summary_history_rejects_missing_name(tmp_path):
    store = makeStore(tmp_path)
    with pytest.raises(ApiError):
        store.saveProjectSummary({"description": "缺少仓库标识"})
