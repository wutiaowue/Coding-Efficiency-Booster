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


def test_project_summary_by_slug(tmp_path):
    store = makeStore(tmp_path)
    store.saveProjectSummary(makeOverview())
    payload = store.getProjectSummaryBySlug("octocat/hello-world")
    assert payload is not None
    assert payload["full_name"] == "octocat/Hello-World"
    assert store.getProjectSummaryBySlug("octocat/missing") is None


def test_ai_messages_append_order_and_trim(tmp_path):
    store = makeStore(tmp_path)
    conversation = store.createAiConversation(
        "octocat/hello-world", "octocat/Hello-World", "第一个问题", "本机用户"
    )
    store.appendAiMessage(conversation["id"], "user", "第一个问题")
    store.appendAiMessage(conversation["id"], "assistant", "第一个回答")
    store.appendAiMessage(
        conversation["id"],
        "user",
        "第二个问题",
        quotes=["引用片段"],
        attachments=[{"name": "a.py", "kind": "text", "size": 12, "text": "print(1)"}],
    )

    messages = store.listConversationMessages(conversation["id"], 10)
    assert [item["role"] for item in messages] == ["user", "assistant", "user"]
    assert messages[0]["content"] == "第一个问题"
    assert messages[2]["quotes"] == ["引用片段"]
    assert messages[2]["attachments"][0]["text"] == "print(1)"
    assert store.getAiConversation(conversation["id"])["message_count"] == 3

    # 只保留最近 2 条
    store.trimConversationMessages(conversation["id"], 2)
    trimmed = store.listConversationMessages(conversation["id"], 10)
    assert [item["content"] for item in trimmed] == ["第一个回答", "第二个问题"]

    # 不同对话互不影响
    other = store.createAiConversation(
        "pallets/flask", "pallets/flask", "另一个仓库", "本机用户"
    )
    store.appendAiMessage(other["id"], "user", "另一个仓库")
    assert len(store.listConversationMessages(conversation["id"], 10)) == 2
    assert len(store.listConversationMessages(other["id"], 10)) == 1


def _seedConversations(store):
    first = store.createAiConversation(
        "octocat/hello-world", "octocat/Hello-World", "问题一", "本机用户"
    )
    second = store.createAiConversation(
        "octocat/hello-world", "octocat/Hello-World", "问题二", "本机用户"
    )
    third = store.createAiConversation("pallets/flask", "pallets/flask", "Flask 问题", "本机用户")
    for item, updatedAt in (
        (first, "2026-12-13T10:00:00Z"),
        (second, "2026-12-13T12:00:00Z"),
        (third, "2026-12-13T11:00:00Z"),
    ):
        store._db.execute(
            "UPDATE ai_conversations SET updated_at = ? WHERE id = ?",
            (updatedAt, item["id"]),
        )
    store._db.commit()
    return first, second, third


def test_list_ai_conversations_latest_order_and_filters(tmp_path):
    store = makeStore(tmp_path)
    first, second, third = _seedConversations(store)

    latest = store.listAiConversations(
        mode="latest", query=None, repoSlug=None, page=1, pageSize=10
    )
    assert [item["id"] for item in latest["items"]] == [second["id"], third["id"], first["id"]]
    assert latest["pagination"] == {
        "page": 1,
        "page_size": 10,
        "total": 3,
        "total_pages": 1,
    }

    filtered = store.listAiConversations(
        mode="latest", query="Flask", repoSlug=None, page=1, pageSize=10
    )
    assert [item["id"] for item in filtered["items"]] == [third["id"]]

    byRepo = store.listAiConversations(
        mode="latest", query=None, repoSlug="octocat/hello-world", page=1, pageSize=10
    )
    assert [item["id"] for item in byRepo["items"]] == [second["id"], first["id"]]

    paged = store.listAiConversations(
        mode="latest", query=None, repoSlug=None, page=2, pageSize=2
    )
    assert [item["id"] for item in paged["items"]] == [first["id"]]
    assert paged["pagination"]["total_pages"] == 2


def test_list_ai_conversations_grouped_and_pagination(tmp_path):
    store = makeStore(tmp_path)
    first, second, third = _seedConversations(store)

    grouped = store.listAiConversations(
        mode="grouped", query=None, repoSlug=None, page=1, pageSize=1
    )
    assert grouped["pagination"]["total"] == 2
    assert len(grouped["groups"]) == 1
    group = grouped["groups"][0]
    assert group["repo_full_name"] == "octocat/Hello-World"
    assert group["total"] == 2
    assert [record["id"] for record in group["records"]] == [second["id"], first["id"]]

    # 越界页码自动收敛到最后一页
    last = store.listAiConversations(
        mode="grouped", query=None, repoSlug=None, page=99, pageSize=1
    )
    assert last["pagination"]["page"] == 2
    assert last["groups"][0]["repo_full_name"] == "pallets/flask"
    assert [record["id"] for record in last["groups"][0]["records"]] == [third["id"]]


def test_list_ai_conversations_empty_and_clamped_pages(tmp_path):
    store = makeStore(tmp_path)

    latest = store.listAiConversations(
        mode="latest", query=None, repoSlug=None, page=5, pageSize=10
    )
    assert latest["items"] == []
    assert latest["pagination"] == {
        "page": 1,
        "page_size": 10,
        "total": 0,
        "total_pages": 1,
    }

    grouped = store.listAiConversations(
        mode="grouped", query="不存在", repoSlug=None, page=3, pageSize=10
    )
    assert grouped["groups"] == []
    assert grouped["pagination"]["total"] == 0


def test_list_ai_conversations_1000_records_under_200ms(tmp_path):
    import time

    store = makeStore(tmp_path)
    rows = []
    for index in range(1200):
        repo = f"owner{index % 20}/repo{index % 40}"
        stamp = f"2026-12-13T{index // 3600 % 24:02d}:{index // 60 % 60:02d}:{index % 60:02d}Z"
        rows.append(
            (
                f"conv_{index}",
                repo.lower(),
                repo,
                f"问题 {index}",
                "本机用户",
                index % 5,
                stamp,
                stamp,
            )
        )
    store._db.executemany(
        "INSERT INTO ai_conversations (id, repo_slug, repo_full_name, title, operator,"
        " message_count, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    store._db.commit()

    started = time.perf_counter()
    latest = store.listAiConversations(
        mode="latest", query=None, repoSlug=None, page=2, pageSize=50
    )
    grouped = store.listAiConversations(
        mode="grouped", query=None, repoSlug=None, page=1, pageSize=10
    )
    elapsed = time.perf_counter() - started

    assert len(latest["items"]) == 50
    assert latest["pagination"]["total"] == 1200
    assert len(grouped["groups"]) == 10
    assert grouped["pagination"]["total"] == 40
    assert elapsed < 0.2


def test_ai_messages_concurrent_read_write(tmp_path):
    """单连接跨线程共享：并发读历史与写消息不能触发 sqlite 误用。"""
    import threading

    store = makeStore(tmp_path)
    conversation = store.createAiConversation(
        "octocat/hello-world", "octocat/Hello-World", "并发", "本机用户"
    )
    for index in range(5):
        store.appendAiMessage(conversation["id"], "user", f"初始 {index}")

    errors: list[Exception] = []

    def readLoop() -> None:
        try:
            for _ in range(60):
                store.listConversationMessages(conversation["id"], 20)
        except Exception as exc:  # noqa: BLE001 - 测试收集任意异常
            errors.append(exc)

    def writeLoop() -> None:
        try:
            for index in range(60):
                store.appendAiMessage(conversation["id"], "user", f"并发写入 {index}")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=readLoop) for _ in range(4)]
    threads.append(threading.Thread(target=writeLoop))
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(store.listConversationMessages(conversation["id"], 200)) == 65


def makeTaskAt(sessionId: str, requirement: str, createdAt: str) -> TaskRecord:
    """固定 created_at，保证会话置顶前后的排序断言稳定。"""
    task = makeTask(sessionId, requirement)
    task.created_at = createdAt
    return task


async def test_session_pin_ordering_and_persistence(tmp_path):
    store = makeStore(tmp_path)
    first = await store.createSession()
    await store.addTask(first.id, makeTaskAt(first.id, "会话一", "2026-12-14T00:00:01Z"))
    second = await store.createSession()
    await store.addTask(second.id, makeTaskAt(second.id, "会话二", "2026-12-14T00:00:02Z"))
    third = await store.createSession()
    await store.addTask(third.id, makeTaskAt(third.id, "会话三", "2026-12-14T00:00:03Z"))

    items, _ = store.listSessions(None, 10, None)
    assert [item["id"] for item in items] == [third.id, second.id, first.id]
    assert not any(item["pinned"] for item in items)

    store.setSessionPinned(second.id, True)
    items, _ = store.listSessions(None, 10, None)
    assert [item["id"] for item in items] == [second.id, third.id, first.id]
    assert items[0]["pinned"] is True
    assert store.getSessionDetail(second.id)["pinned"] is True

    # 重新打开数据库（模拟刷新/重启）：置顶状态保持
    reopened = makeStore(tmp_path)
    items, _ = reopened.listSessions(None, 10, None)
    assert [item["id"] for item in items] == [second.id, third.id, first.id]

    # 取消置顶后回到原有时间排序位置
    reopened.setSessionPinned(second.id, False)
    items, _ = reopened.listSessions(None, 10, None)
    assert [item["id"] for item in items] == [third.id, second.id, first.id]

    with pytest.raises(ApiError) as excInfo:
        reopened.setSessionPinned("sess_missing", True)
    assert excInfo.value.code == "NOT_FOUND"


async def test_session_title_rename_and_persistence(tmp_path):
    store = makeStore(tmp_path)
    first = await store.createSession()
    await store.addTask(first.id, makeTaskAt(first.id, "会话一", "2026-12-14T00:00:01Z"))
    second = await store.createSession()
    await store.addTask(second.id, makeTaskAt(second.id, "会话二", "2026-12-14T00:00:02Z"))
    before = {item["id"]: item["updated_at"] for item in store.listSessions(None, 10, None)[0]}

    store.setSessionTitle(first.id, "重命名后的标题")
    assert store.getSessionDetail(first.id)["title"] == "重命名后的标题"
    # 重命名不修改 updated_at，因此列表排序保持不变
    items, _ = store.listSessions(None, 10, None)
    assert [item["id"] for item in items] == [second.id, first.id]
    assert {item["id"]: item["updated_at"] for item in items} == before

    reopened = makeStore(tmp_path)
    assert reopened.getSessionDetail(first.id)["title"] == "重命名后的标题"
    with pytest.raises(ApiError) as excInfo:
        reopened.setSessionTitle("sess_missing", "标题")
    assert excInfo.value.code == "NOT_FOUND"


def test_favorites_persist_across_reopen(tmp_path):
    store = makeStore(tmp_path)
    first = store.addFavorite(
        "pallets/click",
        "https://github.com/pallets/click",
        tagline="命令行框架",
        language="Python",
        stars=15000,
        coverUrl="https://github.com/pallets.png?size=128",
    )
    second = store.addFavorite(
        "pallets/flask",
        "https://github.com/pallets/flask",
        tagline="轻量 Web 框架",
    )
    assert len(store.listFavorites()) == 2

    # 重复收藏同一仓库：复用 ID，不新增记录
    again = store.addFavorite(
        "Pallets/Click",
        "https://github.com/pallets/click",
        tagline="更新后的简介",
    )
    assert again["id"] == first["id"]
    assert len(store.listFavorites()) == 2

    # 重新打开数据库：收藏仍在，且按收藏时间倒序
    reopened = makeStore(tmp_path)
    items = reopened.listFavorites()
    assert [item["id"] for item in items] == [second["id"], first["id"]]
    assert items[1]["tagline"] == "更新后的简介"

    # 按仓库标识删除同样生效
    reopened.removeFavorite("pallets/click")
    assert [item["id"] for item in reopened.listFavorites()] == [second["id"]]
    with pytest.raises(ApiError) as excInfo:
        reopened.removeFavorite("pallets/click")
    assert excInfo.value.code == "NOT_FOUND"


def test_project_summary_pin_and_delete(tmp_path, monkeypatch):
    store = makeStore(tmp_path)
    stamps = iter(
        ["2026-12-14T00:00:01Z", "2026-12-14T00:00:02Z", "2026-12-14T00:00:03Z"]
    )
    monkeypatch.setattr("app.sessions.store.utcNowIso", lambda: next(stamps))
    first = store.saveProjectSummary(makeOverview("owner/a"))
    second = store.saveProjectSummary(makeOverview("owner/b"))
    third = store.saveProjectSummary(makeOverview("owner/c"))

    items = store.listProjectSummaries(10)
    assert [item["id"] for item in items] == [third["id"], second["id"], first["id"]]
    assert not any(item["pinned"] for item in items)

    store.setProjectSummaryPinned(first["id"], True)
    items = store.listProjectSummaries(10)
    assert [item["id"] for item in items] == [first["id"], third["id"], second["id"]]
    assert items[0]["pinned"] is True

    # 重新打开数据库：置顶状态保持
    reopened = makeStore(tmp_path)
    items = reopened.listProjectSummaries(10)
    assert [item["id"] for item in items] == [first["id"], third["id"], second["id"]]

    # 取消置顶后回到原时间位置
    reopened.setProjectSummaryPinned(first["id"], False)
    items = reopened.listProjectSummaries(10)
    assert [item["id"] for item in items] == [third["id"], second["id"], first["id"]]

    # 重命名只改 display_name，不影响排序
    reopened.setProjectSummaryDisplayName(first["id"], "自定义历史总结")
    items = reopened.listProjectSummaries(10)
    assert [item["id"] for item in items] == [third["id"], second["id"], first["id"]]
    assert next(item for item in items if item["id"] == first["id"])["display_name"] == "自定义历史总结"
    with pytest.raises(ApiError) as excInfo:
        reopened.setProjectSummaryDisplayName("psum_missing", "名称")
    assert excInfo.value.code == "NOT_FOUND"

    # 删除记录：列表与详情同时消失，重复删除报 404
    reopened.deleteProjectSummary(second["id"])
    assert [item["id"] for item in reopened.listProjectSummaries(10)] == [
        third["id"],
        first["id"],
    ]
    assert reopened.getProjectSummary(second["id"]) is None
    with pytest.raises(ApiError) as excInfo:
        reopened.deleteProjectSummary(second["id"])
    assert excInfo.value.code == "NOT_FOUND"
    with pytest.raises(ApiError):
        reopened.setProjectSummaryPinned("psum_missing", True)


def test_legacy_ai_messages_migrated_to_default_conversation(tmp_path):
    store = makeStore(tmp_path)
    for messageId, role, content, stamp in (
        ("aim_legacy_1", "user", "旧问题", "2026-12-12T10:00:00Z"),
        ("aim_legacy_2", "assistant", "旧回答", "2026-12-12T10:00:01Z"),
    ):
        store._db.execute(
            "INSERT INTO ai_messages (id, repo_slug, repo_full_name, role, content,"
            " quotes_json, attachments_json, status, error, created_at)"
            " VALUES (?, ?, ?, ?, ?, '[]', '[]', 'done', NULL, ?)",
            (messageId, "octocat/hello-world", "octocat/Hello-World", role, content, stamp),
        )
    store._db.commit()

    # 重新打开数据库触发迁移
    migrated = makeStore(tmp_path)
    conversation = migrated.getLatestAiConversation("octocat/hello-world")
    assert conversation is not None
    assert conversation["title"] == "旧问题"
    assert conversation["message_count"] == 2
    messages = migrated.listConversationMessages(conversation["id"], 10)
    assert [item["content"] for item in messages] == ["旧问题", "旧回答"]

async def test_list_history_signals(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    await store.addTask(session.id, makeTask(session.id, "新增推荐接口并补充测试"))
    store.saveProjectSummary(makeOverview())

    signals = store.listHistorySignals()
    assert signals["tasks"][0]["repo_url"].endswith("pallets/click")
    assert "新增推荐接口" in signals["tasks"][0]["requirement"]
    assert signals["summaries"][0]["full_name"] == "octocat/Hello-World"
    assert signals["summaries"][0]["topics"] == []
