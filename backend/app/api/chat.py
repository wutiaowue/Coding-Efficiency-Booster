"""工作台对话接口：对话消息列表与发送（路由任务 / 追问问答）。"""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.common import envelope, getRuntime
from app.core.errors import badRequest
from app.models.api import ChatMessageListResponse, ChatSendResponse
from app.models.api_requests import ChatMessageRequest

router = APIRouter(prefix="/api/v1", tags=["Chat"])


def _resolveAttachmentIds(runtime, attachmentIds: list[str]) -> list[dict]:
    """把已解析完成的文档附件转换为消息附件；未完成或失败时给出明确原因。"""
    if not attachmentIds:
        return []
    records = runtime.store.listAttachments(attachmentIds)
    found = {item["id"] for item in records}
    missing = [item for item in attachmentIds if item not in found]
    if missing:
        raise badRequest("附件不存在或已过期，请重新上传", {"attachment_ids": missing})
    attachments: list[dict] = []
    for record in records:
        if record["status"] != "done":
            reason = record["error"] or "文档仍在解析中，请稍后再发送"
            raise badRequest(
                f"附件「{record['name']}」尚不可用：{reason}",
                {"attachment_ids": [record["id"]], "status": record["status"]},
            )
        attachments.append(
            {
                "id": record["id"],
                "name": record["name"],
                "kind": "document",
                "size": record["size"],
                "text": record["text"],
            }
        )
    return attachments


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
    attachments.extend(_resolveAttachmentIds(runtime, payload.attachment_ids))
    data = await runtime.workbenchChat.sendMessage(
        session_id, payload.content, attachments=attachments
    )
    return envelope(data)
