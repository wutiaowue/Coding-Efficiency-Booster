"""工作台对话服务：用户发消息 → LLM 意图分类 → 任务 / 问答 / 轻量收藏操作。
收藏意图直接写本地 SQLite，不进入代码修改与只读审查任务流水线。"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.core.errors import ApiError, validationError
from app.services.llm import LlmClient, LlmError
from app.services.repo_overview import parseRepoInput
from app.services.web_search import (
    WebSearchService,
    formatSourcesAppendix,
    formatSourcesForPrompt,
)
from app.services.web_search_trigger import shouldSearch

logger = logging.getLogger(__name__)

MESSAGE_LIMIT = 2000
HISTORY_WINDOW = 12
TASK_CONTEXT_LIMIT = 6000

GITHUB_URL_PATTERN = re.compile(
    r"https?://(?:www\.)?github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?/?"
)
SLUG_CANDIDATE_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_.-])([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)(?![A-Za-z0-9_./-])"
)
FAVORITE_INTENTS = {"favorite_add", "favorite_remove"}

INTENT_SYSTEM_PROMPT = (
    "你是工作台对话助手的前置路由器。请判断用户最新消息的意图：\n"
    '- "question"：针对已有任务或对话提问、要求解释、确认细节；不创建新任务；\n'
    '- "new_task"：提出代码改动、审查、重新执行等需要任务流水线的要求；\n'
    '- "favorite_add"：要求收藏某个项目，例如“收藏 pallets/click”；\n'
    '- "favorite_remove"：要求取消收藏某个项目，例如“取消收藏 pallets/click”。\n'
    "收藏意图必须提取仓库；若消息未给出仓库，full_name 与 repo_url 输出空字符串。"
    '只输出 JSON：{"intent": "question/new_task/favorite_add/favorite_remove",'
    ' "reason": "一句话依据", "full_name": "owner/repo 或空字符串",'
    ' "repo_url": "GitHub 地址或空字符串"}。'
)

ANSWER_SYSTEM_PROMPT = (
    "你是工作台的对话助手。下面给你本次会话的任务上下文（任务需求、状态、任务卡、审查结论等）。"
    "请基于这些上下文回答用户的追问：使用简体中文，简洁准确，可引用具体文件与结论；"
    "上下文没有的信息要明确说明，不要编造。只输出回答正文，不要重复问题。"
)

# 带联网结果时的系统提示：强调优先使用检索事实、标注序号引用、区分时效性
SEARCH_ANSWER_SYSTEM_PROMPT = (
    "你是工作台的对话助手，可同时使用会话任务上下文与联网搜索结果。"
    "回答要求：使用简体中文，简洁准确；"
    "涉及实时或最新信息时，必须以「联网搜索结果」为准，并在对应结论后用 [序号] 标注引用来源；"
    "检索结果之间冲突时说明差异，不要武断采信单一来源；"
    "检索结果不足以回答时，明确说明「未检索到可靠信息」，再补充通用知识并标注为模型知识；"
    "提到 GitHub 项目时必须输出可点击的 Markdown 链接，格式为 [owner/repo](https://github.com/owner/repo)，"
    "不要用反引号包裹项目名；项目链接可从检索结果中获取，无法确定 owner/repo 时只写项目名、不要编造链接；"
    "不要编造链接、版本号或数据。只输出回答正文，不要重复问题。"
)

SESSION_TITLE_SYSTEM_PROMPT = (
    "你是工作台会话的标题生成器。根据用户的首条消息，生成一个不超过 24 字的简体中文标题。"
    "标题应概括用户的具体操作或需求，不要使用引号、标点开头、换行或解释。"
    "只输出标题正文。"
)


def extractRepoFromText(text: str) -> tuple[str | None, str]:
    """从自然语言消息中提取 GitHub 仓库引用，返回 (规范化仓库地址, 去掉引用后的文本)。"""
    raw = str(text or "")
    match = GITHUB_URL_PATTERN.search(raw)
    if match is not None:
        parsed = parseRepoInput(match.group(0))
        if parsed is not None:
            repoUrl = f"https://github.com/{parsed[0]}/{parsed[1]}"
            rest = (raw[: match.start()] + " " + raw[match.end() :]).strip()
            return repoUrl, rest or raw
    for candidate in SLUG_CANDIDATE_PATTERN.findall(raw):
        lowered = candidate.lower()
        if lowered.startswith(("github.com/", "www.", "http")):
            continue
        parsed = parseRepoInput(candidate)
        if parsed is None:
            continue
        repoUrl = f"https://github.com/{parsed[0]}/{parsed[1]}"
        rest = raw.replace(candidate, " ", 1).strip()
        return repoUrl, rest or raw
    return None, raw


# 回答正文里被反引号包裹的项目名或 owner/repo，统一转成可点击的 GitHub 链接
INLINE_REPO_PATTERN = re.compile(r"`([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)?)`")
MARKDOWN_LINK_PATTERN = re.compile(r"\[[^\]\n]*\]\([^)\s]+\)")
GITHUB_REPO_URL_PATTERN = re.compile(
    r"https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)"
)


def _sourceRepoIndex(sources: list[dict[str, Any]] | None) -> dict[str, str]:
    """从检索来源里建立「项目名 → GitHub 链接」索引，用于补齐缺失 owner 的项目链接。"""
    index: dict[str, str] = {}
    for source in sources or []:
        if not isinstance(source, dict):
            continue
        match = GITHUB_REPO_URL_PATTERN.search(str(source.get("url") or ""))
        if match is None:
            continue
        owner, repo = match.group(1), match.group(2)
        if repo.lower().endswith(".git"):
            repo = repo[:-4]
        url = f"https://github.com/{owner}/{repo}"
        index[f"{owner}/{repo}".lower()] = url
        # 模型常只写项目名，这里按 repo 名兜底（同名冲突时保留首个，来源已按相关性排序）
        index.setdefault(repo.lower(), url)
    return index


def linkifyRepoSlugs(
    answer: str, sources: list[dict[str, Any]] | None = None
) -> str:
    """把回答中被反引号包裹的项目标识转成 Markdown 链接，已有链接不重复处理。

    模型偶尔用反引号包裹项目名，渲染后是不可点击的代码片段；
    这里做一次确定性兜底，避免完全依赖模型是否遵守提示词。
    只处理反引号包裹的形式，避免误伤 input/output 这类普通文本。
    """
    text = str(answer or "")
    if not text or "`" not in text:
        return text
    repoIndex = _sourceRepoIndex(sources)

    # 先保护已有 Markdown 链接，避免把链接文字或 URL 内的斜杠再次替换
    placeholders: list[str] = []

    def stash(match: re.Match[str]) -> str:
        placeholders.append(match.group(0))
        return f"\u0000{len(placeholders) - 1}\u0000"

    def replace(match: re.Match[str]) -> str:
        token = match.group(1)
        parsed = parseRepoInput(token)
        if parsed is not None:
            owner, repo = parsed
            return f"[{owner}/{repo}](https://github.com/{owner}/{repo})"
        # 只有项目名：从检索来源里找对应 GitHub 链接，找不到则保持原样
        url = repoIndex.get(token.lower())
        if url:
            return f"[{token}]({url})"
        return match.group(0)

    protected = MARKDOWN_LINK_PATTERN.sub(stash, text)
    linked = INLINE_REPO_PATTERN.sub(replace, protected)
    return re.sub(r"\u0000(\d+)\u0000", lambda m: placeholders[int(m.group(1))], linked)


class WorkbenchChatService:
    """工作台对话：消息存储 + 任务路由 + LLM 意图分类与问答。"""

    def __init__(
        self,
        store: Any,
        taskManager: Any,
        llm: LlmClient,
        webSearch: WebSearchService | None = None,
    ) -> None:
        self._store = store
        self._taskManager = taskManager
        self._llm = llm
        self._webSearch = webSearch

    # ---------- 读 ----------

    def listMessages(self, sessionId: str) -> list[dict[str, Any]]:
        self._store.requireSession(sessionId)
        return self._store.listChatMessages(sessionId)

    # ---------- 写 ----------

    async def sendMessage(
        self,
        sessionId: str,
        content: str,
        *,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        text = str(content or "").strip()
        if not text:
            raise validationError([{"field": "content", "message": "消息不能为空"}])
        if len(text) > MESSAGE_LIMIT:
            raise validationError(
                [{"field": "content", "message": f"消息不能超过 {MESSAGE_LIMIT} 字"}]
            )
        self._store.requireSession(sessionId)
        history = self._store.listChatMessages(sessionId)

        try:
            classification = await self._classifyIntent(history, text)
        except ApiError as exc:
            # 首条消息保持原有「直接建任务」体验；已有对话仍按路由失败处理
            if history or exc.code != "CHAT_ROUTER_FAILED":
                raise
            classification = {"intent": "new_task", "reason": "意图识别失败，按新任务处理"}
        intent = classification["intent"]
        if intent == "new_task":
            return await self._startTask(
                sessionId, text, hasHistory=bool(history), attachments=attachments
            )
        if intent in FAVORITE_INTENTS:
            return await self._applyFavorite(
                sessionId, history, text, intent, classification, attachments=attachments
            )
        return await self._answerQuestion(sessionId, history, text, attachments=attachments)

    async def _startTask(
        self,
        sessionId: str,
        text: str,
        *,
        hasHistory: bool,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        repoUrl, requirement = self._resolveRepo(sessionId, text)
        task = await self._taskManager.createTask(sessionId, repoUrl, requirement)
        userMsg = self._store.addChatMessage(
            sessionId,
            "user",
            "user_followup" if hasHistory else "user_task",
            text,
            taskId=task.id,
            intent="new_task" if hasHistory else None,
            meta={"repo_url": repoUrl},
            attachments=attachments,
        )
        assistantMsg = self._store.addChatMessage(
            sessionId,
            "assistant",
            "assistant_task",
            f"已受理任务，正在执行：{requirement[:120]}",
            taskId=task.id,
            meta={"repo_url": repoUrl},
        )
        messages = {item["id"]: item for item in self._store.listChatMessages(sessionId)}
        return {
            "user_message": messages.get(userMsg["id"], userMsg),
            "assistant_message": messages.get(assistantMsg["id"], assistantMsg),
            "intent": "new_task",
            "task_id": task.id,
        }

    def _resolveFavoriteRepo(
        self, sessionId: str, text: str, classification: dict[str, Any]
    ) -> tuple[str, str]:
        candidates = [classification.get("full_name"), classification.get("repo_url")]
        textRepo, _ = extractRepoFromText(text)
        if textRepo:
            candidates.append(textRepo)
        candidates.append(self._store.lastSessionRepo(sessionId))
        session = self._store.requireSession(sessionId)
        candidates.append(session.draft.repo_url if session.draft is not None else "")
        for candidate in candidates:
            parsed = parseRepoInput(str(candidate or ""))
            if parsed is None:
                continue
            owner, repo = parsed
            return f"https://github.com/{owner}/{repo}", f"{owner}/{repo}"
        raise validationError(
            [
                {
                    "field": "content",
                    "message": "未识别到有效仓库：请补充 owner/repo 或 GitHub 链接，例如 pallets/click",
                }
            ]
        )

    async def _applyFavorite(
        self,
        sessionId: str,
        history: list[dict[str, Any]],
        text: str,
        intent: str,
        classification: dict[str, Any],
        *,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """轻量收藏操作：只写收藏表与对话消息，不创建任务。"""
        repoUrl, fullName = self._resolveFavoriteRepo(sessionId, text, classification)
        slug = fullName.lower()
        if intent == "favorite_add":
            self._store.addFavorite(fullName, repoUrl)
            content = f"已收藏 `{fullName}`。"
        else:
            existing = next(
                (
                    item
                    for item in self._store.listFavorites()
                    if str(item.get("full_name") or "").lower() == slug
                ),
                None,
            )
            if existing is None:
                content = f"`{fullName}` 未收藏，无需取消。"
            else:
                self._store.removeFavorite(existing["id"])
                content = f"已取消收藏 `{fullName}`。"

        meta = {"full_name": fullName, "repo_url": repoUrl}
        userMsg = self._store.addChatMessage(
            sessionId,
            "user",
            "user_favorite",
            text,
            intent=intent,
            meta=meta,
            attachments=attachments,
        )
        assistantMsg = self._store.addChatMessage(
            sessionId,
            "assistant",
            "assistant_favorite",
            content,
            intent=intent,
            meta=meta,
        )
        messages = {item["id"]: item for item in self._store.listChatMessages(sessionId)}
        await self._ensureChatSessionTitle(sessionId, history, text)
        return {
            "user_message": messages.get(userMsg["id"], userMsg),
            "assistant_message": messages.get(assistantMsg["id"], assistantMsg),
            "intent": intent,
            "task_id": None,
        }

    async def _ensureChatSessionTitle(
        self, sessionId: str, history: list[dict[str, Any]], firstText: str
    ) -> None:
        """首条消息后生成会话标题；失败时回退首条消息摘要，不影响本次问答或收藏结果。"""
        if history:
            return
        session = self._store.requireSession(sessionId)
        if session.title != "新会话":
            return
        title = ""
        try:
            title = str(
                await self._llm.completeText(
                    SESSION_TITLE_SYSTEM_PROMPT,
                    f"用户首条消息：{firstText}",
                    maxTokens=80,
                    temperature=0.1,
                )
                or ""
            )
        except LlmError:
            title = ""
        fallback = re.sub(r"\s+", " ", firstText).strip()[:24]
        title = re.sub(r"\s+", " ", title).strip()[:24] or fallback
        if title:
            self._store.setSessionTitle(sessionId, title)

    async def _answerQuestion(
        self,
        sessionId: str,
        history: list[dict[str, Any]],
        text: str,
        *,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        session = self._store.requireSession(sessionId)
        userMsg = self._store.addChatMessage(
            sessionId,
            "user",
            "user_followup",
            text,
            intent="question",
            attachments=attachments,
        )
        lastTaskId = session.task_ids[0] if session.task_ids else None
        # 联网搜索：判定 → 检索 → 融合。任何环节失败都静默降级，不影响正常回答
        search = await self._searchIfNeeded(text)
        try:
            answer = await self._answer(sessionId, history, text, search=search)
        except LlmError as exc:
            raise ApiError(
                503,
                "CHAT_ANSWER_FAILED",
                "助手回答生成失败，请稍后重试",
                {"detail": str(exc)[:200]},
            ) from exc
        meta: dict[str, Any] = {}
        sources: list[dict[str, Any]] = []
        if search is not None and search.hasContent:
            # 兜底把模型输出的 `owner/repo` 或 `项目名` 转成可点击链接
            answer = linkifyRepoSlugs(
                answer, [item.toDict() for item in search.sources]
            )
            answer = f"{answer.rstrip()}\n{formatSourcesAppendix(search)}"
            sources = [item.toDict() for item in search.sources]
            meta["search"] = {
                "provider": search.provider,
                "fetched_at": search.fetchedAt,
                "query": search.query,
            }
        else:
            answer = linkifyRepoSlugs(answer)
        assistantMsg = self._store.addChatMessage(
            sessionId,
            "assistant",
            "assistant_answer",
            answer,
            taskId=lastTaskId,
            intent="question",
            meta=meta or None,
            sources=sources or None,
        )
        # 纯问答会话同样需要标题：否则会话列表永远显示「新会话」
        await self._ensureChatSessionTitle(sessionId, history, text)
        messages = {item["id"]: item for item in self._store.listChatMessages(sessionId)}
        return {
            "user_message": messages.get(userMsg["id"], userMsg),
            "assistant_message": messages.get(assistantMsg["id"], assistantMsg),
            "intent": "question",
            "task_id": lastTaskId,
        }

    async def _searchIfNeeded(self, text: str) -> Any:
        """按需联网搜索；未配置或判定不搜索时返回 None。"""
        if self._webSearch is None or not self._webSearch.enabled:
            return None
        try:
            need, query, reason = await shouldSearch(
                self._llm, text, enabled=self._webSearch.enabled
            )
        except Exception:  # noqa: BLE001 - 判定异常不应阻断问答
            logger.warning("联网搜索判定异常，跳过联网")
            return None
        if not need:
            logger.info("本次不联网：%s", reason)
            return None
        try:
            result = await self._webSearch.search(query)
        except Exception:  # noqa: BLE001 - 搜索异常降级为不联网
            logger.warning("联网搜索失败，降级为纯模型回答")
            return None
        if result.degraded:
            logger.info("联网搜索降级：%s", result.reason)
            return None
        return result

    # ---------- 路由与上下文 ----------

    def _resolveRepo(self, sessionId: str, text: str) -> tuple[str, str]:
        repoUrl, requirement = extractRepoFromText(text)
        if not repoUrl:
            repoUrl = self._store.lastSessionRepo(sessionId)
        if not repoUrl:
            raise validationError(
                [
                    {
                        "field": "content",
                        "message": "未识别到仓库地址：请在消息中附上 GitHub 链接或 owner/repo，例如 https://github.com/pallets/click",
                    }
                ]
            )
        requirement = requirement.strip() or text
        return repoUrl, requirement

    async def _classifyIntent(
        self, history: list[dict[str, Any]], text: str
    ) -> dict[str, Any]:
        transcript = "\n".join(
            f'{item["role"]}: {str(item.get("content") or "")[:200]}'
            for item in history[-HISTORY_WINDOW:]
        )
        prompt = f"对话历史：\n{transcript}\n\n用户最新消息：{text}"
        try:
            payload = await self._llm.completeJson(
                INTENT_SYSTEM_PROMPT, prompt, maxTokens=300, temperature=0.1
            )
        except LlmError as exc:
            raise ApiError(
                503,
                "CHAT_ROUTER_FAILED",
                "对话意图识别失败，请稍后重试",
                {"detail": str(exc)[:200]},
            ) from exc
        data = payload if isinstance(payload, dict) else {}
        intent = str(data.get("intent") or "").strip()
        if intent not in {"question", "new_task"} | FAVORITE_INTENTS:
            raise ApiError(
                503,
                "CHAT_ROUTER_FAILED",
                "对话意图识别结果不合法，请稍后重试",
                {"intent": intent[:40]},
            )
        return {
            "intent": intent,
            "reason": str(data.get("reason") or "")[:200],
            "full_name": str(data.get("full_name") or "")[:200],
            "repo_url": str(data.get("repo_url") or "")[:512],
        }

    async def _answer(
        self,
        sessionId: str,
        history: list[dict[str, Any]],
        text: str,
        *,
        search: Any = None,
    ) -> str:
        transcript = "\n".join(
            f'{item["role"]}: {str(item.get("content") or "")[:300]}'
            for item in history[-HISTORY_WINDOW:]
        )
        context = self._taskContext(sessionId)
        if search is not None and search.hasContent:
            prompt = (
                f"任务上下文：\n{context}\n\n最近对话：\n{transcript}\n\n"
                f"{formatSourcesForPrompt(search)}\n\n用户追问：{text}"
            )
            return await self._llm.completeText(
                SEARCH_ANSWER_SYSTEM_PROMPT, prompt, maxTokens=1600, temperature=0.2
            )
        prompt = (
            f"任务上下文：\n{context}\n\n最近对话：\n{transcript}\n\n"
            f"用户追问：{text}"
        )
        return await self._llm.completeText(
            ANSWER_SYSTEM_PROMPT, prompt, maxTokens=1400, temperature=0.3
        )

    def _taskContext(self, sessionId: str) -> str:
        session = self._store.requireSession(sessionId)
        entries: list[dict[str, Any]] = []
        for taskId in session.task_ids[:3]:
            task = self._store.getTask(taskId)
            if task is None:
                continue
            detail = task.toDetail()
            detail.pop("logs", None)
            detail.pop("context", None)
            entries.append(detail)
        text = json.dumps(entries, ensure_ascii=False)
        if len(text) > TASK_CONTEXT_LIMIT:
            text = text[:TASK_CONTEXT_LIMIT] + "…"
        return text
