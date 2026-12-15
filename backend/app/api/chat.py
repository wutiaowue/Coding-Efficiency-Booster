"""工作台对话接口：对话消息列表与发送（路由任务 / 追问问答）。"""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.common import envelope, getRuntime
from app.models.api import ChatMessageListResponse, ChatSendResponse
from app.models.api_requests import ChatMessageRequest

router = APIRouter(prefix="/api/v1", tags=["Chat"])


@router.get("/sessions/{session_id}/messages", response_model=ChatMessageListResponse)
async def listSessionMessages(session_id: str, request: Request) -> dict:
    runtime = getRuntime(request)
    return envelope(runtime.workbenchChat.listMessages(session_id))


@router.post("/sessions/{session_id}/messages", response_model=ChatSendResponse)
async def sendSessionMessage(
    session_id: str, payload: ChatMessageRequest, request: Request
) -> dict:
    runtime = getRuntime(request)
    attachments = [item.model_dump(exclude_none=True) for item in payload.attachments]
    data = await runtime.workbenchChat.sendMessage(
        session_id, payload.content, attachments=attachments
    )
    return envelope(data)
