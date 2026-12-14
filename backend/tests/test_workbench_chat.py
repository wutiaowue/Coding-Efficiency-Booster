"""工作台对话服务单元测试：仓库解析、首次建任务、追问意图分流、上下文绑定。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.errors import ApiError
from app.sessions.models import TaskRecord
from app.sessions.store import SqliteStore
from app.services.llm import LlmError
from app.services.workbench_chat import WorkbenchChatService, extractRepoFromText


def makeStore(tmpPath: Path) -> SqliteStore:
    return SqliteStore(
        tmpPath / "app.db",
        maxTasksPerSession=50,
        maxLogsPerTask=200,
        maxEventsPerTask=200,
    )


class FakeTaskManager:
    def __init__(self, store: SqliteStore) -> None:
        self.store = store
        self.created: list[dict] = []
        self.counter = 0

    async def createTask(self, sessionId: str, repoUrl: str, requirement: str):
        self.counter += 1
        task = TaskRecord(
            id=f"task_chat_{self.counter}",
            session_id=sessionId,
            trace_id="trc_chat",
            repo_url=repoUrl,
            requirement=requirement,
            config_snapshot={},
        )
        await self.store.addTask(sessionId, task)
        self.created.append({"session": sessionId, "repoUrl": repoUrl, "requirement": requirement})
        return task


class FakeLlm:
    def __init__(
        self,
        intent: str = "new_task",
        answer: str = "这是基于任务结果的回答。",
        full_name: str = "",
        repo_url: str = "",
    ) -> None:
        self.intent = intent
        self.answer = answer
        self.full_name = full_name
        self.repo_url = repo_url
        self.jsonCalls = 0
        self.textCalls = 0
        self.lastPrompt = ""
        self.lastSystemPrompt = ""
        self.textPrompts: list[str] = []

    async def completeJson(self, systemPrompt, userPrompt, **kwargs):
        self.jsonCalls += 1
        self.lastPrompt = userPrompt
        return {
            "intent": self.intent,
            "reason": "测试",
            "full_name": self.full_name,
            "repo_url": self.repo_url,
        }

    async def completeText(self, systemPrompt, userPrompt, **kwargs):
        self.textCalls += 1
        self.lastPrompt = userPrompt
        self.lastSystemPrompt = systemPrompt
        self.textPrompts.append(userPrompt)
        return self.answer


class FailingTitleLlm(FakeLlm):
    async def completeText(self, systemPrompt, userPrompt, **kwargs):
        raise LlmError("标题模型不可用")


def test_extract_repo_from_text_variants():
    url, rest = extractRepoFromText("请修复 https://github.com/pallets/click 的空输入缺陷")
    assert url == "https://github.com/pallets/click"
    assert "修复" in rest and "github.com" not in rest

    url, rest = extractRepoFromText("在 pallets/flask 里加一个 /health 接口")
    assert url == "https://github.com/pallets/flask"
    assert "/health" in rest

    url, rest = extractRepoFromText("没有仓库引用的普通需求")
    assert url is None
    assert rest == "没有仓库引用的普通需求"


async def test_first_message_creates_task_and_two_messages(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    manager = FakeTaskManager(store)
    llm = FakeLlm()
    service = WorkbenchChatService(store, manager, llm)

    result = await service.sendMessage(
        session.id, "修复 https://github.com/pallets/click 的空输入缺陷，并补充测试"
    )

    assert result["intent"] == "new_task"
    assert result["task_id"].startswith("task_chat_")
    assert manager.created[0]["repoUrl"] == "https://github.com/pallets/click"
    assert "空输入缺陷" in manager.created[0]["requirement"]
    assert "github.com" not in manager.created[0]["requirement"]

    messages = service.listMessages(session.id)
    assert [m["kind"] for m in messages] == ["user_task", "assistant_task"]
    assert messages[0]["role"] == "user" and messages[1]["role"] == "assistant"
    assert messages[0]["task_id"] == messages[1]["task_id"] == result["task_id"]
    assert messages[1]["status"] == "running"
    assert llm.textCalls == 0  # 正常任务沿用需求标题，不额外调用标题模型


async def test_first_message_without_repo_uses_session_repo_or_reports_error(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    service = WorkbenchChatService(store, FakeTaskManager(store), FakeLlm())

    with pytest.raises(ApiError) as excInfo:
        await service.sendMessage(session.id, "帮我修一下这个 bug")
    assert excInfo.value.statusCode == 422
    assert "仓库地址" in excInfo.value.details["fields"][0]["message"]


async def test_followup_question_answered_without_new_task(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    manager = FakeTaskManager(store)
    llm = FakeLlm(intent="question", answer="修改集中在 utils.py 的 validate 函数。")
    service = WorkbenchChatService(store, manager, FakeLlm())

    await service.sendMessage(session.id, "修复 https://github.com/pallets/click 的空输入缺陷")
    service._llm = llm
    result = await service.sendMessage(session.id, "具体改了哪些文件？")

    assert result["intent"] == "question"
    assert result["assistant_message"]["kind"] == "assistant_answer"
    assert result["assistant_message"]["content"] == "修改集中在 utils.py 的 validate 函数。"
    assert len(manager.created) == 1  # 没有新建任务
    assert llm.jsonCalls == 1 and llm.textCalls == 1
    # 意图分类与回答提示词里都带上了对话上下文
    assert "空输入缺陷" in llm.lastPrompt or "对话历史" in llm.lastPrompt

    messages = service.listMessages(session.id)
    assert [m["kind"] for m in messages] == [
        "user_task",
        "assistant_task",
        "user_followup",
        "assistant_answer",
    ]
    assert messages[2]["intent"] == "question"


async def test_followup_new_task_reuses_last_repo_and_links_previous_task(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    manager = FakeTaskManager(store)
    llm = FakeLlm(intent="new_task")
    service = WorkbenchChatService(store, manager, llm)

    first = await service.sendMessage(session.id, "修复 https://github.com/pallets/click 的空输入缺陷")
    result = await service.sendMessage(session.id, "再把返回值也改成布尔值")

    assert result["intent"] == "new_task"
    assert len(manager.created) == 2
    # 未带仓库地址时沿用本会话最近一次仓库
    assert manager.created[1]["repoUrl"] == "https://github.com/pallets/click"
    assert manager.created[1]["requirement"] == "再把返回值也改成布尔值"
    assert result["task_id"] != first["task_id"]

    messages = service.listMessages(session.id)
    kinds = [m["kind"] for m in messages]
    assert kinds == ["user_task", "assistant_task", "user_followup", "assistant_task"]
    assert messages[2]["intent"] == "new_task"
    assert messages[2]["task_id"] == result["task_id"] == messages[3]["task_id"]


async def test_list_messages_exposes_task_type_and_status(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    manager = FakeTaskManager(store)
    service = WorkbenchChatService(store, manager, FakeLlm())
    result = await service.sendMessage(session.id, "评审 https://github.com/pallets/click 的代码")

    task = store.getTask(result["task_id"])
    task.task_card = {"read_only": True}
    task.status = "done"
    store.saveTask(task)

    messages = service.listMessages(session.id)
    assistant = messages[1]
    assert assistant["task_type"] == "read_only"
    assert assistant["status"] == "done"


async def test_send_message_validates_content(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    service = WorkbenchChatService(store, FakeTaskManager(store), FakeLlm())

    with pytest.raises(ApiError) as excInfo:
        await service.sendMessage(session.id, "   ")
    assert excInfo.value.statusCode == 422

    with pytest.raises(ApiError):
        await service.sendMessage(session.id, "a" * 2001)


async def test_delete_session_removes_chat_messages(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    service = WorkbenchChatService(store, FakeTaskManager(store), FakeLlm())
    await service.sendMessage(session.id, "修复 https://github.com/pallets/click 的空输入缺陷")

    await store.deleteSession(session.id)
    assert store.listChatMessages(session.id) == []


async def test_favorite_add_does_not_create_task(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    manager = FakeTaskManager(store)
    llm = FakeLlm(intent="favorite_add", full_name="pallets/click")
    service = WorkbenchChatService(store, manager, llm)

    result = await service.sendMessage(session.id, "帮我收藏 pallets/click")

    assert result["intent"] == "favorite_add"
    assert result["task_id"] is None
    assert manager.created == []
    assert [item["full_name"] for item in store.listFavorites()] == ["pallets/click"]
    messages = service.listMessages(session.id)
    assert [item["kind"] for item in messages] == ["user_favorite", "assistant_favorite"]
    assert messages[0]["intent"] == messages[1]["intent"] == "favorite_add"
    assert "已收藏" in messages[1]["content"]


async def test_favorite_remove_clears_collection(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    store.addFavorite("pallets/click", "https://github.com/pallets/click")
    manager = FakeTaskManager(store)
    llm = FakeLlm(intent="favorite_remove", full_name="pallets/click")
    service = WorkbenchChatService(store, manager, llm)

    result = await service.sendMessage(session.id, "取消收藏 pallets/click")

    assert result["intent"] == "favorite_remove"
    assert result["task_id"] is None
    assert manager.created == []
    assert store.listFavorites() == []
    assert "已取消收藏" in result["assistant_message"]["content"]


async def test_favorite_without_repo_uses_latest_session_repo(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    manager = FakeTaskManager(store)
    await WorkbenchChatService(store, manager, FakeLlm()).sendMessage(
        session.id, "修复 https://github.com/pallets/click 的空输入缺陷"
    )
    llm = FakeLlm(intent="favorite_add")
    service = WorkbenchChatService(store, manager, llm)

    result = await service.sendMessage(session.id, "收藏这个项目")

    assert result["intent"] == "favorite_add"
    assert [item["full_name"] for item in store.listFavorites()] == ["pallets/click"]
    assert len(manager.created) == 1


async def test_favorite_without_any_repo_reports_validation_error(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    service = WorkbenchChatService(
        store, FakeTaskManager(store), FakeLlm(intent="favorite_add")
    )

    with pytest.raises(ApiError) as excInfo:
        await service.sendMessage(session.id, "收藏这个项目")

    assert excInfo.value.statusCode == 422
    assert "仓库" in excInfo.value.details["fields"][0]["message"]
    assert store.listFavorites() == []
    assert service.listMessages(session.id) == []


async def test_favorite_remove_missing_repo_is_noop(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    llm = FakeLlm(intent="favorite_remove", full_name="pallets/click")
    service = WorkbenchChatService(store, FakeTaskManager(store), llm)

    result = await service.sendMessage(session.id, "取消收藏 pallets/click")

    assert result["intent"] == "favorite_remove"
    assert store.listFavorites() == []
    assert "未收藏" in result["assistant_message"]["content"]


async def test_favorite_generates_session_title_and_chat_count(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    llm = FakeLlm(
        intent="favorite_add",
        full_name="pallets/click",
        answer="收藏 pallets/click",
    )
    service = WorkbenchChatService(store, FakeTaskManager(store), llm)

    await service.sendMessage(session.id, "帮我收藏项目 pallets/click")

    assert store.requireSession(session.id).title == "收藏 pallets/click"
    assert llm.textCalls == 1
    assert "标题" in llm.lastSystemPrompt
    listed = next(item for item in store.listSessions(None, 10, None)[0] if item["id"] == session.id)
    assert listed["task_count"] == 0
    assert listed["chat_message_count"] == 2


async def test_favorite_title_falls_back_to_first_message(tmp_path):
    store = makeStore(tmp_path)
    session = await store.createSession()
    llm = FailingTitleLlm(intent="favorite_add", full_name="pallets/click")
    service = WorkbenchChatService(store, FakeTaskManager(store), llm)
    text = "帮我收藏项目 pallets/click"

    result = await service.sendMessage(session.id, text)

    assert result["intent"] == "favorite_add"
    assert store.requireSession(session.id).title == text[:24]
