"""文档附件上传与解析状态接口。

上传与解析分离：`POST /api/v1/attachments` 立即返回 202 与附件记录（uploading），
解析在后台进行；前端轮询 `GET /api/v1/attachments/{id}` 获取 uploading / parsing /
done / failed 四态与解析正文。请求体沿用 JSON + base64，避免破坏既有幂等中间件约束。
"""

from __future__ import annotations

import base64
import binascii

from fastapi import APIRouter, Request

from app.api.common import envelope, getRuntime
from app.core.errors import badRequest
from app.models.api import AttachmentResponse
from app.models.api_requests import AttachmentUploadRequest

router = APIRouter(prefix="/api/v1", tags=["Attachments"])


@router.post("/attachments", status_code=202, response_model=AttachmentResponse)
async def uploadAttachment(payload: AttachmentUploadRequest, request: Request) -> dict:
    runtime = getRuntime(request)
    try:
        data = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise badRequest("文件内容不合法，请重新选择文件", {"field": "content_base64"}) from exc
    attachment = await runtime.attachments.create(
        payload.name, data, payload.session_id or None
    )
    return envelope(attachment)


@router.get("/attachments/{attachment_id}", response_model=AttachmentResponse)
async def getAttachment(attachment_id: str, request: Request) -> dict:
    runtime = getRuntime(request)
    return envelope(runtime.attachments.get(attachment_id))
