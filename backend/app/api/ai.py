"""项目展示页 AI 对话接口：历史读取与 SSE 流式回复。

对话历史按仓库（owner/repo）隔离并写入本地 SQLite；流式回复通过 text/event-stream
依次推送 start / delta / done / error 事件。
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import zipfile
from collections.abc import AsyncIterator
from typing import Any
from xml.etree import ElementTree

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from app.api.common import envelope, getRuntime
from app.core.errors import ApiError, badRequest, notFound
from app.models.api import (
    AiChatConversationListResponse,
    AiChatHistoryResponse,
)
from app.models.api_requests import AiChatStreamRequest, AiAttachmentPayload
from app.services.ai_chat import AiChatError
from app.services.repo_overview import parseRepoInput
from app.services.web_search import formatSourcesForPrompt
from app.services.web_search_trigger import shouldSearch
from app.services.workbench_chat import linkifyRepoSlugs

router = APIRouter(prefix="/api/v1", tags=["AI"])

logger = logging.getLogger(__name__)

# 单条消息携带的附件文本上限（跨附件累计），避免上下文过大
MAX_ATTACHMENT_TOTAL_CHARS = 60000


def _normalizeRepo(value: str) -> str:
    slug = parseRepoInput(value)
    if slug is None:
        raise badRequest("仓库标识不合法，请使用 owner/repo", {"repo": value[:200]})
    return f"{slug[0]}/{slug[1]}"


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _attachmentMeta(attachments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """历史接口只返回附件元信息，不回传正文与图片 data URL。"""
    result: list[dict[str, Any]] = []
    for item in attachments:
        if not isinstance(item, dict):
            continue
        result.append(
            {
                "name": str(item.get("name") or ""),
                "kind": str(item.get("kind") or ""),
                "size": int(item.get("size") or 0),
            }
        )
    return result


def _extractDocxText(data: bytes) -> str:
    """从 .docx（OOXML）中提取段落纯文本，仅用标准库，避免额外依赖。"""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("word/document.xml")
    root = ElementTree.fromstring(xml)
    namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    lines: list[str] = []
    for paragraph in root.iterfind(".//w:p", namespace):
        texts = [node.text or "" for node in paragraph.iterfind(".//w:t", namespace)]
        line = "".join(texts).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def _validateAttachments(items: list[AiAttachmentPayload]) -> list[dict[str, Any]]:
    """附件的必要内容必须存在；文本类按单文件上限截断，避免超长上下文。"""
    validated: list[dict[str, Any]] = []
    for item in items:
        if item.kind in ("text", "document"):
            text = item.text
            if not text and item.file_base64:
                if not item.name.lower().endswith(".docx"):
                    raise badRequest(f"附件「{item.name}」格式不支持，仅支持 .docx 文档")
                try:
                    text = _extractDocxText(base64.b64decode(item.file_base64))
                except (ValueError, zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
                    raise badRequest(f"附件「{item.name}」解析失败，请确认文件未损坏") from exc
            if not text:
                raise badRequest(f"附件「{item.name}」未解析出文本内容，请更换文件后重试")
            validated.append(
                {
                    "name": item.name,
                    "kind": item.kind,
                    "size": item.size,
                    "text": text[:20000],
                }
            )
        elif item.kind == "image":
            if not item.data_url:
                raise badRequest(f"图片附件「{item.name}」缺少图片数据")
            validated.append(
                {
                    "name": item.name,
                    "kind": item.kind,
                    "size": item.size,
                    "data_url": item.data_url,
                }
            )
    return validated


def _systemPrompt(
    repoFullName: str,
    overview: dict[str, Any] | None,
    searchContext: str = "",
) -> str:
    parts = [
        "你是「编码提效助手」的项目分析助手，使用简体中文回答。",
        f"当前项目：{repoFullName}。",
    ]
    tagline = str((overview or {}).get("description") or "").strip()
    summary = str((overview or {}).get("summary") or "").strip()
    if tagline:
        parts.append(f"项目定位：{tagline}")
    if summary:
        parts.append("项目总结（系统已生成，可作为事实依据）：\n" + summary[:4000])
    else:
        parts.append("该项目尚未加载项目总结，请基于用户提供的信息回答。")
    if searchContext:
        parts.append(
            "以下是通过联网搜索获得的最新信息，涉及实时或最新事实时以此为准，"
            "并在对应结论后用 [序号] 标注引用来源：\n" + searchContext
        )
        parts.append(
            "要求：优先使用联网搜索结果回答时效性问题；检索结果冲突时说明差异；"
            "检索结果不足时明确说明「未检索到可靠信息」再补充通用知识；"
            "提到 GitHub 项目时必须输出可点击的 Markdown 链接，格式为 "
            "[owner/repo](https://github.com/owner/repo)，不要用反引号包裹项目名；"
            "无法确定 owner/repo 时只写项目名，不要编造链接；"
            "不要编造链接、版本号或数据；回答简洁，可使用 Markdown。"
        )
    else:
        parts.append(
            "要求：只依据项目信息与用户输入回答，不编造仓库中不存在的文件或功能；"
            "不确定时明确说明；回答简洁，可使用 Markdown。"
        )
    return "\n\n".join(parts)


async def _searchIfNeeded(runtime: Any, text: str) -> Any:
    """按需联网搜索；未配置、判定不搜索、搜索失败或无结果时返回 None。"""
    service = getattr(runtime, "webSearch", None)
    if service is None or not service.enabled:
        return None
    try:
        need, query, reason = await shouldSearch(
            runtime.llm, text, enabled=service.enabled
        )
    except Exception:  # noqa: BLE001 - 判定异常不阻断对话
        logger.warning("联网搜索判定异常，跳过联网")
        return None
    if not need:
        logger.info("本次不联网：%s", reason)
        return None
    try:
        result = await service.search(query)
    except Exception:  # noqa: BLE001 - 搜索异常降级
        logger.warning("联网搜索失败，降级为纯模型回答")
        return None
    if result.degraded:
        logger.info("联网搜索降级：%s", result.reason)
        return None
    return result


def _contextMessages(
    history: list[dict[str, Any]],
    systemPrompt: str,
    maxAttachmentChars: int,
) -> list[dict[str, Any]]:
    """把历史消息重建为模型输入；仅最新一条用户消息携带图片，避免上下文过大。"""
    result: list[dict[str, Any]] = [{"role": "system", "content": systemPrompt}]
    lastUserIndex = -1
    for index, message in enumerate(history):
        if message.get("role") == "user":
            lastUserIndex = index
    for index, message in enumerate(history):
        role = message.get("role")
        if role not in ("user", "assistant"):
            continue
        if role == "assistant" and message.get("status") != "done":
            continue
        content = str(message.get("content") or "")
        quotes = [str(item) for item in message.get("quotes") or [] if str(item).strip()]
        if role == "user" and quotes:
            content += "\n\n引用内容：\n" + "\n".join(f"> {quote}" for quote in quotes)
        textBlocks: list[str] = []
        imageParts: list[dict[str, Any]] = []
        for attachment in message.get("attachments") or []:
            if not isinstance(attachment, dict):
                continue
            kind = attachment.get("kind")
            name = str(attachment.get("name") or "附件")
            if kind in ("text", "document") and attachment.get("text"):
                textBlocks.append(
                    f"附件《{name}》内容：\n{str(attachment['text'])[:maxAttachmentChars]}"
                )
            elif kind == "image":
                if index == lastUserIndex and attachment.get("data_url"):
                    imageParts.append(
                        {"type": "image_url", "image_url": {"url": attachment["data_url"]}}
                    )
                else:
                    textBlocks.append(f"[图片附件：{name}]")
        if textBlocks:
            content += "\n\n" + "\n\n".join(textBlocks)
        if imageParts:
            result.append(
                {
                    "role": role,
                    "content": [{"type": "text", "text": content}, *imageParts],
                }
            )
        else:
            result.append({"role": role, "content": content})
    return result


@router.get("/ai/conversations", response_model=AiChatConversationListResponse)
async def listAiConversations(
    request: Request,
    mode: str = Query("latest", pattern="^(latest|grouped)$", description="latest 按最后修改倒序；grouped 按仓库分组"),
    q: str | None = Query(None, max_length=100, description="关键词（匹配标题与仓库名）"),
    repo: str | None = Query(None, max_length=200, description="按仓库筛选"),
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
) -> dict:
    runtime = getRuntime(request)
    repoSlug = None
    if repo:
        repoSlug = _normalizeRepo(repo).lower()
    result = await asyncio.to_thread(
        runtime.store.listAiConversations,
        mode=mode,
        query=q,
        repoSlug=repoSlug,
        page=page,
        pageSize=page_size,
    )
    return envelope(result)


@router.get("/ai/chat/history", response_model=AiChatHistoryResponse)
async def getAiChatHistory(
    request: Request,
    repo: str = Query(..., min_length=3, max_length=200, description="owner/repo 或仓库地址"),
    conversation_id: str | None = Query(default=None, max_length=64, description="指定对话；缺省取该仓库最近一条"),
) -> dict:
    runtime = getRuntime(request)
    fullName = _normalizeRepo(repo)
    slug = fullName.lower()
    if conversation_id:
        conversation = await asyncio.to_thread(
            runtime.store.getAiConversation, conversation_id
        )
        if conversation is None or conversation["repo_slug"] != slug:
            raise notFound("ai_conversation", conversation_id)
    else:
        conversation = await asyncio.to_thread(runtime.store.getLatestAiConversation, slug)
    messages: list[dict[str, Any]] = []
    if conversation is not None:
        messages = await asyncio.to_thread(
            runtime.store.listConversationMessages,
            conversation["id"],
            runtime.settings.ai_chat_history_limit,
        )
    data = {
        "repo": fullName,
        "conversation_id": conversation["id"] if conversation else None,
        "title": conversation["title"] if conversation else None,
        "model": runtime.aiChat.model,
        "provider": runtime.aiChat.provider,
        "configured": runtime.aiChat.configured,
        "messages": [
            {**message, "attachments": _attachmentMeta(message.get("attachments") or [])}
            for message in messages
        ],
    }
    return envelope(data)


@router.post("/ai/chat/stream")
async def streamAiChat(payload: AiChatStreamRequest, request: Request) -> StreamingResponse:
    runtime = getRuntime(request)
    settings = runtime.settings
    if not runtime.aiChat.configured:
        raise ApiError(
            503,
            "AI_CHAT_NOT_CONFIGURED",
            "AI 对话模型未配置，请在 backend/.env 中配置 DEEPSEEK_API_KEY",
            {"provider": runtime.aiChat.provider},
        )
    fullName = _normalizeRepo(payload.repo)
    slug = fullName.lower()
    attachments = _validateAttachments(payload.attachments)
    if sum(len(str(item.get("text") or "")) for item in attachments) > MAX_ATTACHMENT_TOTAL_CHARS:
        raise badRequest("附件文本总长度超出上限，请减少文件或缩短内容")

    if payload.conversation_id:
        conversation = await asyncio.to_thread(
            runtime.store.getAiConversation, payload.conversation_id
        )
        if conversation is None or conversation["repo_slug"] != slug:
            raise notFound("ai_conversation", payload.conversation_id)
    else:
        # 新对话：以首个问题前 24 字作为标题，操作人取配置
        conversation = await asyncio.to_thread(
            runtime.store.createAiConversation,
            slug,
            fullName,
            payload.content,
            settings.ai_chat_operator,
        )
    conversationId = conversation["id"]

    userMessage = await asyncio.to_thread(
        runtime.store.appendAiMessage,
        conversationId,
        "user",
        payload.content,
        quotes=payload.quotes,
        attachments=attachments,
    )
    overview = await asyncio.to_thread(runtime.store.getProjectSummaryBySlug, slug)
    # 联网搜索：先判定再检索；未配置、失败或无结果时静默降级为纯模型回答
    search = await _searchIfNeeded(runtime, payload.content)
    searchContext = formatSourcesForPrompt(search) if search is not None else ""
    history = await asyncio.to_thread(
        runtime.store.listConversationMessages,
        conversationId,
        settings.ai_chat_context_messages,
    )
    context = _contextMessages(
        history,
        _systemPrompt(fullName, overview, searchContext),
        settings.ai_chat_max_attachment_chars,
    )

    async def eventStream() -> AsyncIterator[str]:
        chunks: list[str] = []
        yield _sse(
            "start",
            {
                "message_id": userMessage["id"],
                "conversation_id": conversationId,
                "title": conversation["title"],
                "model": runtime.aiChat.model,
                "at": userMessage["created_at"],
                "searching": search is not None,
            },
        )
        # 先推送引用来源，前端可在正文流式输出时提前渲染来源卡片
        if search is not None and search.hasContent:
            yield _sse(
                "sources",
                {
                    "provider": search.provider,
                    "fetched_at": search.fetchedAt,
                    "query": search.query,
                    "sources": [item.toDict() for item in search.sources],
                },
            )
        try:
            async for delta in runtime.aiChat.streamReply(context):
                chunks.append(delta)
                yield _sse("delta", {"text": delta})
        except AiChatError as exc:
            await asyncio.to_thread(
                runtime.store.appendAiMessage,
                conversationId,
                "assistant",
                "".join(chunks).strip(),
                status="error",
                error=exc.message,
            )
            await asyncio.to_thread(
                runtime.store.trimConversationMessages,
                conversationId,
                settings.ai_chat_history_limit,
            )
            yield _sse("error", {"code": exc.code, "message": exc.message})
            return
        content = "".join(chunks).strip()
        if not content:
            message = "模型未返回内容，请重试"
            await asyncio.to_thread(
                runtime.store.appendAiMessage,
                conversationId,
                "assistant",
                "",
                status="error",
                error=message,
            )
            await asyncio.to_thread(
                runtime.store.trimConversationMessages,
                conversationId,
                settings.ai_chat_history_limit,
            )
            yield _sse("error", {"code": "AI_CHAT_EMPTY", "message": message})
            return
        # 兜底把模型输出的 `owner/repo` 或 `项目名` 转成可点击链接
        # （流式已推完，此处只影响落库内容与 done 事件）
        content = linkifyRepoSlugs(
            content,
            [item.toDict() for item in search.sources]
            if search is not None and search.hasContent
            else None,
        )
        sourcesMeta = (
            # 每条来源附带获取时间：历史消息只存 sources，靠它还原来源卡片头部
            [{**item.toDict(), "fetched_at": search.fetchedAt} for item in search.sources]
            if search is not None and search.hasContent
            else []
        )
        saved = await asyncio.to_thread(
            runtime.store.appendAiMessage,
            conversationId,
            "assistant",
            content,
            status="done",
            sources=sourcesMeta,
        )
        await asyncio.to_thread(
            runtime.store.trimConversationMessages,
            conversationId,
            settings.ai_chat_history_limit,
        )
        yield _sse(
            "done",
            {
                "message_id": saved["id"],
                "conversation_id": conversationId,
                "content": content,
                "created_at": saved["created_at"],
                "sources": sourcesMeta,
            },
        )

    return StreamingResponse(
        eventStream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
