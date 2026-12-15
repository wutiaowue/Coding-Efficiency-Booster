"""流式语音转写：浏览器持续推送 PCM，后端边识别边回传增量文本。

默认使用本地 sherpa-onnx 离线识别（`SPEECH_ENGINE=local`），不依赖任何云端
API 与账户余额；设为 `SPEECH_ENGINE=cloud` 时改走百炼实时 ASR。

协议（客户端 → 服务端，均为 JSON 文本帧）：
- `{"type": "audio", "audio": "<base64 PCM16 16kHz 单声道>"}`：追加音频；
- `{"type": "stop"}`：结束并等待最终结果。

协议（服务端 → 客户端）：
- `{"type": "ready"}`：识别器就绪，可以开始推流；
- `{"type": "partial", "text": "..."}`：增量识别文本（实时覆盖输入框）；
- `{"type": "final", "text": "..."}`：最终文本；
- `{"type": "error", "code": "...", "message": "..."}`：错误。
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.services.speech_local import LocalSpeechError

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Speech"])

TRANSCRIPT_EVENT = "conversation.item.input_audio_transcription.text"
COMPLETED_EVENT = "conversation.item.input_audio_transcription.completed"


@router.websocket("/api/v1/speech/stream")
async def speechStream(websocket: WebSocket) -> None:
    await websocket.accept()
    runtime = websocket.app.state.runtime
    settings = runtime.settings
    engine = (settings.speech_engine or "local").strip().lower()
    try:
        if engine == "cloud":
            await _runCloud(websocket, runtime)
        else:
            await _runLocal(websocket, runtime)
    except WebSocketDisconnect:
        logger.info("语音流式转写：客户端断开")
    except Exception as exc:  # noqa: BLE001 - 兜底，避免异常冒泡成 500
        logger.warning("语音流式转写异常: %s", type(exc).__name__)
        await _send(
            websocket,
            {"type": "error", "code": "SPEECH_UNAVAILABLE",
             "message": "语音识别服务暂不可用，请稍后重试"},
        )
    finally:
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001 - 客户端已断开时关闭会抛异常
            pass


async def _runLocal(websocket: WebSocket, runtime: Any) -> None:
    """本地 sherpa-onnx 识别：逐帧喂入，识别结果变化即回传 partial。"""
    speechLocal = runtime.speechLocal
    try:
        # 首次使用会下载模型（约 20MB），放到线程池避免阻塞事件循环
        stream = await asyncio.to_thread(speechLocal.createStream)
    except LocalSpeechError as exc:
        await _send(
            websocket,
            {"type": "error", "code": "SPEECH_MODEL_UNAVAILABLE", "message": str(exc)},
        )
        return
    await _send(websocket, {"type": "ready"})

    lastText = ""
    while True:
        try:
            raw = await websocket.receive_text()
        except WebSocketDisconnect:
            return
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            continue
        messageType = message.get("type")

        if messageType == "audio":
            pcm = _decodePcm(str(message.get("audio") or ""))
            if not pcm:
                continue
            try:
                text = await asyncio.to_thread(speechLocal.decode, stream, pcm)
            except LocalSpeechError as exc:
                await _send(
                    websocket,
                    {"type": "error", "code": "SPEECH_UNAVAILABLE", "message": str(exc)},
                )
                return
            if text and text != lastText:
                lastText = text
                await _send(websocket, {"type": "partial", "text": text})
        elif messageType == "stop":
            try:
                final = await asyncio.to_thread(speechLocal.finish, stream)
            except LocalSpeechError as exc:
                await _send(
                    websocket,
                    {"type": "error", "code": "SPEECH_UNAVAILABLE", "message": str(exc)},
                )
                return
            final = (final or lastText or "").strip()
            await _send(websocket, {"type": "final", "text": final})
            return


def _decodePcm(audioBase64: str) -> list[float]:
    """base64 的 16bit PCM 小端字节流转成 [-1, 1] 浮点采样。"""
    if not audioBase64:
        return []
    try:
        raw = base64.b64decode(audioBase64, validate=True)
    except Exception:  # noqa: BLE001 - 非法帧直接丢弃，不中断整段录音
        return []
    if len(raw) % 2:
        raw = raw[:-1]
    count = len(raw) // 2
    # 小端 int16 解码
    import struct

    samples = struct.unpack(f"<{count}h", raw)
    return [value / 32768.0 for value in samples]


async def _runCloud(websocket: WebSocket, runtime: Any) -> None:
    """百炼实时 ASR（需要账户余额）。"""
    import websockets

    speech = runtime.speech
    if not speech.configured:
        await _send(websocket, {"type": "error", "code": "SPEECH_NOT_CONFIGURED",
                               "message": "语音转写未配置，请在 backend/.env 中填写 DASHSCOPE_API_KEY"})
        return

    settings = runtime.settings
    url = f"{settings.speech_realtime_url}?model={settings.speech_realtime_model}"
    headers = {"Authorization": f"Bearer {settings.dashscope_api_key}"}
    upstream = None
    try:
        upstream = await websockets.connect(
            url, additional_headers=headers, open_timeout=15, close_timeout=5
        )
        await _drainSessionCreated(upstream)
        await _send(websocket, {"type": "ready"})
        await _pumpCloud(websocket, upstream)
    except websockets.exceptions.ConnectionClosed:
        logger.info("语音流式转写：上游连接已关闭")
    finally:
        if upstream is not None:
            try:
                await upstream.close()
            except Exception:  # noqa: BLE001
                pass


async def _drainSessionCreated(upstream: Any) -> None:
    """读取 session.created，并显式声明 16kHz PCM 与 server_vad。"""
    await asyncio.wait_for(upstream.recv(), timeout=20)
    await upstream.send(
        json.dumps(
            {
                "event_id": "evt_session",
                "type": "session.update",
                "session": {
                    "modalities": ["text"],
                    "input_audio_format": "pcm",
                    "sample_rate": 16000,
                    "turn_detection": {
                        "type": "server_vad",
                        "threshold": 0.2,
                        "silence_duration_ms": 800,
                    },
                },
            }
        )
    )


async def _pumpCloud(websocket: WebSocket, upstream: Any) -> None:
    """双向转发：客户端音频 → 上游；上游识别事件 → 客户端。"""
    stopped = asyncio.Event()

    async def clientToUpstream() -> None:
        while True:
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                continue
            messageType = message.get("type")
            if messageType == "audio":
                audio = str(message.get("audio") or "")
                if audio:
                    await upstream.send(
                        json.dumps(
                            {
                                "event_id": f"evt_{id(message)}",
                                "type": "input_audio_buffer.append",
                                "audio": audio,
                            }
                        )
                    )
            elif messageType == "stop":
                await upstream.send(
                    json.dumps({"event_id": "evt_commit", "type": "input_audio_buffer.commit"})
                )
                stopped.set()
                return

    async def upstreamToClient() -> None:
        while True:
            raw = await upstream.recv()
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                continue
            eventType = event.get("type")
            if eventType == TRANSCRIPT_EVENT:
                partial = f"{event.get('text') or ''}{event.get('stash') or ''}"
                await _send(websocket, {"type": "partial", "text": partial})
            elif eventType == COMPLETED_EVENT:
                await _send(websocket, {"type": "final", "text": event.get("transcript") or ""})
                if stopped.is_set():
                    return
            elif eventType == "error":
                error = event.get("error") or {}
                code = str(error.get("code") or "")
                message = str(error.get("message") or "语音识别失败")
                if "commit" in message.lower() or "committing" in message.lower():
                    logger.info("语音流式转写收尾 commit 被忽略: %s", message)
                    if stopped.is_set():
                        return
                    continue
                await _send(websocket, {"type": "error", "code": code, "message": message})
                return
            elif not eventType:
                code = str(event.get("code") or "")
                message = str(event.get("message") or "")
                if code or message:
                    logger.warning("语音流式转写上游错误帧: %s %s", code, message)
                    await _send(
                        websocket,
                        {
                            "type": "error",
                            "code": _mapUpstreamCode(code),
                            "message": _mapUpstreamMessage(code, message),
                        },
                    )
                    return

    tasks = [asyncio.create_task(clientToUpstream()), asyncio.create_task(upstreamToClient())]
    done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    if stopped.is_set() and pending:
        try:
            await asyncio.wait_for(asyncio.shield(pending[0]), timeout=3)
        except Exception:  # noqa: BLE001 - 收尾失败不影响状态复位
            pass
    for task in pending:
        task.cancel()
    for task in done:
        exc = task.exception()
        if exc and not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
            raise exc


async def _send(websocket: WebSocket, payload: dict[str, Any]) -> None:
    try:
        await websocket.send_text(json.dumps(payload, ensure_ascii=False))
    except Exception:  # noqa: BLE001 - 客户端已断开（RuntimeError / ClientDisconnected 等）
        pass


QUOTA_CODES = {"arrearage", "out_of_service", "accountoverdue", "insufficient_quota"}


def _mapUpstreamCode(code: str) -> str:
    """把上游错误码映射成前端可识别的业务码。"""
    if str(code or "").strip().lower() in QUOTA_CODES:
        return "SPEECH_QUOTA_EXCEEDED"
    return "SPEECH_UNAVAILABLE"


def _mapUpstreamMessage(code: str, message: str) -> str:
    """把上游英文错误文案换成可直接展示给用户的中文提示。"""
    if str(code or "").strip().lower() in QUOTA_CODES:
        return "语音识别服务额度不足，请检查阿里云百炼账户余额"
    return "语音识别服务暂不可用，请稍后重试"
