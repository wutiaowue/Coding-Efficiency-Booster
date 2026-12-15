"""联网搜索触发判定测试：关键词前置、本地上下文排除、LLM 判定与降级。"""

from __future__ import annotations

import asyncio

import pytest

from app.services.llm import LlmError
from app.services.web_search_trigger import (
    buildSearchQuery,
    quickTrigger,
    shouldSearch,
)


class FakeLlm:
    """可配置返回值的 LLM 替身，记录调用次数。"""

    def __init__(self, payload: dict | None = None, raiseError: bool = False) -> None:
        self.payload = payload or {}
        self.raiseError = raiseError
        self.calls = 0

    async def completeJson(self, systemPrompt, userPrompt, *, maxTokens=200, temperature=0.0):
        self.calls += 1
        if self.raiseError:
            raise LlmError("模型失败")
        return self.payload


@pytest.mark.parametrize(
    "text",
    [
        "FastAPI 最新版本是多少",
        "今天天气怎么样",
        "现在的股价如何",
        "2026 年发布了哪些新特性",
        "最近有什么新闻",
        "What is the latest version of FastAPI",
        "latest release of node",
    ],
)
def test_quick_trigger_hits_fresh_keywords(text):
    hit, reason = quickTrigger(text)
    assert hit is True
    assert reason


@pytest.mark.parametrize(
    "text",
    [
        "这个任务的审查结论是什么",
        "当前仓库的补丁改了哪些文件",
        "验证结果为什么失败",
        "解释一下这个 diff",
        "请说明阶段划分",
    ],
)
def test_quick_trigger_skips_local_context(text):
    hit, _ = quickTrigger(text)
    assert hit is False


def test_quick_trigger_ignores_stable_concepts():
    hit, _ = quickTrigger("什么是闭包")
    assert hit is False


def test_quick_trigger_empty_message():
    hit, reason = quickTrigger("   ")
    assert hit is False
    assert reason == ""


def test_build_search_query_removes_noise():
    assert buildSearchQuery("请问 FastAPI 最新版本是多少？") == "FastAPI 最新版本是多少"
    assert buildSearchQuery("帮我 查一下 node 版本") == "查一下 node 版本"
    assert len(buildSearchQuery("x" * 500)) == 120


def test_should_search_keyword_hit_skips_llm():
    llm = FakeLlm({"need_search": False})
    need, query, reason = asyncio.run(shouldSearch(llm, "今天天气怎么样"))
    assert need is True
    assert query
    assert "关键词" in reason
    assert llm.calls == 0


def test_should_search_uses_llm_when_no_keyword():
    llm = FakeLlm({"need_search": True, "query": "Python 3.14 新特性", "reason": "需要最新信息"})
    need, query, reason = asyncio.run(shouldSearch(llm, "Python 3.14 有什么变化"))
    assert need is True
    assert query == "Python 3.14 新特性"
    assert llm.calls == 1


def test_should_search_llm_says_no():
    llm = FakeLlm({"need_search": False, "query": "", "reason": "稳定概念"})
    need, query, _ = asyncio.run(shouldSearch(llm, "什么是递归"))
    assert need is False
    assert query == ""


def test_should_search_falls_back_when_llm_fails():
    llm = FakeLlm(raiseError=True)
    need, query, reason = asyncio.run(shouldSearch(llm, "什么是递归"))
    assert need is False
    assert "失败" in reason


def test_should_search_respects_disabled():
    llm = FakeLlm({"need_search": True})
    need, _, reason = asyncio.run(shouldSearch(llm, "今天天气", enabled=False))
    assert need is False
    assert "未启用" in reason
    assert llm.calls == 0


def test_should_search_without_llm_only_keywords():
    need, _, reason = asyncio.run(shouldSearch(None, "什么是递归"))
    assert need is False
    assert reason
