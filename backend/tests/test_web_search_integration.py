"""联网搜索集成测试：覆盖问 AI 面板 SSE 与工作台对话两个入口，以及降级场景。"""

from __future__ import annotations

import json
from typing import Any

import pytest

from app.services.web_search import SearchResult, SearchSource


def fakeResult(query: str = "FastAPI 最新版本") -> SearchResult:
    return SearchResult(
        query=query,
        answer="FastAPI 最新版本是 0.168.1。",
        sources=[
            SearchSource(
                title="FastAPI Release Notes",
                url="https://fastapi.tiangolo.com/release-notes/",
                snippet="0.168.1 发布说明",
                provider="tavily",
                published="2026-12-01",
                score=9.5,
            )
        ],
        provider="tavily",
        fetchedAt="2026-12-15T10:00:00Z",
    )


def degradedResult(query: str = "q") -> SearchResult:
    return SearchResult(query=query, degraded=True, reason="请求失败或超时")


def parseSse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        event = ""
        data = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                event = line[len("event: ") :]
            elif line.startswith("data: "):
                data = line[len("data: ") :]
        if event and data:
            events.append((event, json.loads(data)))
    return events


class FakeAiChat:
    """替代真实模型：流式返回固定文本，避免测试依赖外部 API。"""

    provider = "deepseek"
    model = "deepseek-flash"
    configured = True

    def __init__(self, reply: str = "根据联网结果，最新版本是 0.168.1 [1]。") -> None:
        self.reply = reply
        self.lastMessages: list[dict[str, Any]] = []

    async def streamReply(self, messages, **kwargs):
        self.lastMessages = messages
        for char in self.reply:
            yield char


class FakeWebSearch:
    """可配置返回值的搜索替身。"""

    def __init__(self, result: SearchResult | None = None, enabled: bool = True) -> None:
        self.result = result if result is not None else fakeResult()
        self.enabled = enabled
        self.queries: list[str] = []

    async def search(self, query: str) -> SearchResult:
        self.queries.append(query)
        return self.result


def patchSearchDecision(monkeypatch, need: bool, query: str = "FastAPI 最新版本"):
    """把 LLM 判定替换为固定结果，避免真实模型调用。"""

    async def fakeShouldSearch(llm, text, *, enabled=True):
        return need, query, "测试固定判定"

    monkeypatch.setattr("app.api.ai.shouldSearch", fakeShouldSearch)
    monkeypatch.setattr("app.services.workbench_chat.shouldSearch", fakeShouldSearch)


def useSearchService(monkeypatch, runtime, service) -> None:
    """同时替换 runtime 与 workbenchChat 持有的搜索服务，避免落到真实网络。"""
    monkeypatch.setattr(runtime, "webSearch", service)
    monkeypatch.setattr(runtime.workbenchChat, "_webSearch", service)


def postStream(client, keyFactory, body: dict):
    return client.post(
        "/api/v1/ai/chat/stream", json=body, headers={"Idempotency-Key": keyFactory()}
    )


def test_ai_chat_stream_includes_sources(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime
    fakeChat = FakeAiChat()
    fakeSearch = FakeWebSearch()
    monkeypatch.setattr(runtime, "aiChat", fakeChat)
    useSearchService(monkeypatch, runtime, fakeSearch)
    patchSearchDecision(monkeypatch, True)

    response = postStream(
        client, keyFactory, {"repo": "pallets/click", "content": "FastAPI 最新版本是多少"}
    )
    assert response.status_code == 200, response.text
    events = parseSse(response.text)
    names = [name for name, _ in events]
    assert "start" in names
    assert "sources" in names
    assert "done" in names

    startPayload = next(payload for name, payload in events if name == "start")
    assert startPayload["searching"] is True

    sourcesPayload = next(payload for name, payload in events if name == "sources")
    assert sourcesPayload["provider"] == "tavily"
    assert sourcesPayload["sources"][0]["url"] == "https://fastapi.tiangolo.com/release-notes/"
    assert sourcesPayload["fetched_at"] == "2026-12-15T10:00:00Z"

    donePayload = next(payload for name, payload in events if name == "done")
    assert donePayload["sources"][0]["title"] == "FastAPI Release Notes"
    # 搜索结果必须进入系统提示，供模型引用
    systemPrompt = fakeChat.lastMessages[0]["content"]
    assert "联网搜索" in systemPrompt
    assert "0.168.1" in systemPrompt
    assert fakeSearch.queries


def test_ai_chat_degrades_when_search_fails(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime
    fakeChat = FakeAiChat("未检索到可靠信息，以下为通用说明。")
    monkeypatch.setattr(runtime, "aiChat", fakeChat)
    useSearchService(monkeypatch, runtime, FakeWebSearch(degradedResult()))
    patchSearchDecision(monkeypatch, True)

    response = postStream(
        client, keyFactory, {"repo": "pallets/click", "content": "FastAPI 最新版本是多少"}
    )
    assert response.status_code == 200
    events = parseSse(response.text)
    names = [name for name, _ in events]
    # 搜索降级：不推 sources，但回答流程照常完成
    assert "sources" not in names
    assert "done" in names
    startPayload = next(payload for name, payload in events if name == "start")
    assert startPayload["searching"] is False
    assert "联网搜索" not in fakeChat.lastMessages[0]["content"]


def test_ai_chat_skips_search_when_not_needed(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime
    fakeChat = FakeAiChat("这是基于项目上下文的回答。")
    fakeSearch = FakeWebSearch()
    monkeypatch.setattr(runtime, "aiChat", fakeChat)
    useSearchService(monkeypatch, runtime, fakeSearch)
    patchSearchDecision(monkeypatch, False)

    response = postStream(
        client, keyFactory, {"repo": "pallets/click", "content": "这个项目的结构是怎样的"}
    )
    events = parseSse(response.text)
    assert "sources" not in [name for name, _ in events]
    assert fakeSearch.queries == []


def test_ai_chat_without_search_service(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime
    fakeChat = FakeAiChat()
    monkeypatch.setattr(runtime, "aiChat", fakeChat)
    useSearchService(monkeypatch, runtime, FakeWebSearch(enabled=False))

    response = postStream(
        client, keyFactory, {"repo": "pallets/click", "content": "最新版本是多少"}
    )
    assert response.status_code == 200
    events = parseSse(response.text)
    assert "sources" not in [name for name, _ in events]
    assert "done" in [name for name, _ in events]


def test_workbench_question_appends_sources(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime
    sessionId = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    ).json()["data"]["id"]
    useSearchService(monkeypatch, runtime, FakeWebSearch())
    patchSearchDecision(monkeypatch, True)

    async def fakeClassify(history, text):
        return {"intent": "question", "reason": "提问", "full_name": "", "repo_url": ""}

    async def fakeAnswer(sessionIdArg, history, text, *, search=None):
        assert search is not None and search.hasContent
        return "最新版本是 0.168.1 [1]。"

    monkeypatch.setattr(runtime.workbenchChat, "_classifyIntent", fakeClassify)
    monkeypatch.setattr(runtime.workbenchChat, "_answer", fakeAnswer)

    response = client.post(
        f"/api/v1/sessions/{sessionId}/messages",
        json={"content": "FastAPI 最新版本是多少"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 200, response.text
    assistant = response.json()["data"]["assistant_message"]
    assert "参考来源" in assistant["content"]
    assert "https://fastapi.tiangolo.com/release-notes/" in assistant["content"]
    assert assistant["sources"][0]["title"] == "FastAPI Release Notes"
    assert assistant["search"]["provider"] == "tavily"
    assert assistant["search"]["fetched_at"] == "2026-12-15T10:00:00Z"
    # 刷新后从历史接口仍能拿到来源
    history = client.get(f"/api/v1/sessions/{sessionId}/messages").json()["data"]
    answered = [item for item in history if item["kind"] == "assistant_answer"]
    assert answered[-1]["sources"][0]["url"] == "https://fastapi.tiangolo.com/release-notes/"
    assert answered[-1]["search"]["provider"] == "tavily"


def test_workbench_question_degrades_silently(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime
    sessionId = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    ).json()["data"]["id"]
    useSearchService(monkeypatch, runtime, FakeWebSearch(degradedResult()))
    patchSearchDecision(monkeypatch, True)

    async def fakeClassify(history, text):
        return {"intent": "question", "reason": "提问", "full_name": "", "repo_url": ""}

    async def fakeAnswer(sessionIdArg, history, text, *, search=None):
        assert search is None
        return "未检索到可靠信息。"

    monkeypatch.setattr(runtime.workbenchChat, "_classifyIntent", fakeClassify)
    monkeypatch.setattr(runtime.workbenchChat, "_answer", fakeAnswer)

    response = client.post(
        f"/api/v1/sessions/{sessionId}/messages",
        json={"content": "FastAPI 最新版本是多少"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 200
    assistant = response.json()["data"]["assistant_message"]
    assert "参考来源" not in assistant["content"]
    assert assistant["sources"] == []
    assert assistant["search"] is None


def test_workbench_search_exception_does_not_break_answer(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime
    sessionId = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    ).json()["data"]["id"]

    class BoomSearch:
        enabled = True

        async def search(self, query: str):
            raise RuntimeError("boom")

    useSearchService(monkeypatch, runtime, BoomSearch())
    patchSearchDecision(monkeypatch, True)

    async def fakeClassify(history, text):
        return {"intent": "question", "reason": "提问", "full_name": "", "repo_url": ""}

    async def fakeAnswer(sessionIdArg, history, text, *, search=None):
        assert search is None
        return "正常回答"

    monkeypatch.setattr(runtime.workbenchChat, "_classifyIntent", fakeClassify)
    monkeypatch.setattr(runtime.workbenchChat, "_answer", fakeAnswer)

    response = client.post(
        f"/api/v1/sessions/{sessionId}/messages",
        json={"content": "今天天气怎么样"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 200
    assert response.json()["data"]["assistant_message"]["content"] == "正常回答"


@pytest.mark.parametrize("message", ["这个任务的审查结论是什么", "当前仓库的补丁改了哪些文件"])
def test_local_context_questions_do_not_search(client, keyFactory, monkeypatch, message):
    runtime = client.app.state.runtime
    sessionId = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    ).json()["data"]["id"]
    fakeSearch = FakeWebSearch()
    useSearchService(monkeypatch, runtime, fakeSearch)

    async def fakeClassify(history, text):
        return {"intent": "question", "reason": "提问", "full_name": "", "repo_url": ""}

    async def fakeAnswer(sessionIdArg, history, text, *, search=None):
        assert search is None
        return "基于任务上下文的回答"

    monkeypatch.setattr(runtime.workbenchChat, "_classifyIntent", fakeClassify)
    monkeypatch.setattr(runtime.workbenchChat, "_answer", fakeAnswer)

    response = client.post(
        f"/api/v1/sessions/{sessionId}/messages",
        json={"content": message},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 200
    assert fakeSearch.queries == []
