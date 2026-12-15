"""工作台回答里的项目链接兜底与纯问答会话标题测试。"""

from __future__ import annotations

import asyncio

from app.services.workbench_chat import linkifyRepoSlugs


def test_linkify_backticked_slug_with_owner():
    text = "- `obra/superpowers`：Agentic 技能框架"
    assert linkifyRepoSlugs(text) == (
        "- [obra/superpowers](https://github.com/obra/superpowers)：Agentic 技能框架"
    )


def test_linkify_backticked_bare_name_uses_source_index():
    sources = [
        {"url": "https://github.com/x1xhlol/system-prompts-and-models-of-ai-tools"}
    ]
    text = "- `system-prompts-and-models-of-ai-tools`：公开系统提示词"
    assert linkifyRepoSlugs(text, sources) == (
        "- [system-prompts-and-models-of-ai-tools]"
        "(https://github.com/x1xhlol/system-prompts-and-models-of-ai-tools)：公开系统提示词"
    )


def test_linkify_keeps_unknown_bare_name_unchanged():
    # 来源里没有该项目时不能编造链接
    assert linkifyRepoSlugs("`deer-flow` 与 `airi`") == "`deer-flow` 与 `airi`"


def test_linkify_does_not_touch_plain_slashes():
    text = "输入 input/output 与 TCP/IP，比例 1/2"
    assert linkifyRepoSlugs(text) == text


def test_linkify_keeps_existing_markdown_links():
    text = "见 [pallets/click](https://github.com/pallets/click) 与 `pallets/flask`"
    result = linkifyRepoSlugs(text)
    assert "[pallets/click](https://github.com/pallets/click)" in result
    assert "[pallets/flask](https://github.com/pallets/flask)" in result


def test_linkify_ignores_non_repo_code_span():
    assert linkifyRepoSlugs("`some text`") == "`some text`"


def test_linkify_empty_input():
    assert linkifyRepoSlugs("") == ""


def test_linkify_source_without_github_url_is_ignored():
    sources = [{"url": "https://example.com/foo/bar"}]
    assert linkifyRepoSlugs("`foo`", sources) == "`foo`"


def test_question_session_gets_title_from_first_message():
    """纯问答会话首条消息后应写入标题，而不是一直显示「新会话」。"""

    class FakeStore:
        def __init__(self) -> None:
            self.title = "新会话"
            self.saved: list[tuple[str, str]] = []

        def requireSession(self, sessionId: str):
            class S:
                title = self.title
                task_ids: list[str] = []
                draft = None

            return S()

        def setSessionTitle(self, sessionId: str, title: str) -> None:
            self.title = title
            self.saved.append((sessionId, title))

        def addChatMessage(self, *args, **kwargs):
            return {"id": "msg_1"}

        def listChatMessages(self, sessionId: str):
            return []

    class FakeLlm:
        async def completeText(self, system, prompt, *, maxTokens=0, temperature=0.0):
            return "GitHub 热门 AI 项目盘点"

    class FakeTaskManager:
        pass

    from app.services.workbench_chat import WorkbenchChatService

    store = FakeStore()
    service = WorkbenchChatService(store=store, taskManager=FakeTaskManager(), llm=FakeLlm())

    async def fakeAnswer(sessionId, history, text, *, search=None, attachments=None):
        return "回答正文"

    service._answer = fakeAnswer  # type: ignore[assignment]
    service._searchIfNeeded = lambda text: asyncio.sleep(0, result=None)  # type: ignore[assignment]

    asyncio.run(
        service._answerQuestion("sess_1", [], "搜索本周 GitHub 热门 AI 项目")
    )
    assert store.title == "GitHub 热门 AI 项目盘点"
