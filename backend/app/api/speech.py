"""语音转写接口：接收浏览器录制的 WAV 音频，返回识别文本。

音频以 base64 放在 JSON 请求体中，复用现有 Idempotency-Key 与统一错误响应，
不引入 multipart 依赖。
"""

from __future__ import annotations

import base64
import binascii

from fastapi import APIRouter, Request

from app.api.common import envelope, getRuntime
from app.core.errors import badRequest
from app.models.api import SpeechTranscriptResponse
from app.models.api_requests import SpeechTranscriptRequest

router = APIRouter(prefix="/api/v1", tags=["Speech"])

WAV_HEADER_PREFIX = b"RIFF"


@router.post("/speech/transcriptions", response_model=SpeechTranscriptResponse)
async def createSpeechTranscript(
    payload: SpeechTranscriptRequest, request: Request
) -> dict:
    runtime = getRuntime(request)
    try:
        audio = base64.b64decode(payload.audio_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise badRequest("音频数据不合法，请重新录音", {"field": "audio_base64"}) from exc
    if not audio.startswith(WAV_HEADER_PREFIX):
        raise badRequest("音频格式不支持，仅接受 WAV", {"field": "audio_base64"})
    text = await runtime.speech.transcribe(audio)
    return envelope({"text": text})
