"""请求上下文与幂等中间件。"""

from __future__ import annotations

import hashlib
import json
import re
import time
from contextvars import ContextVar
from typing import Any

from starlette.datastructures import Headers

from app.core.utils import newId

currentTraceId: ContextVar[str] = ContextVar("current_trace_id", default="trc_unknown")

WRITE_METHODS = {"POST", "PATCH", "PUT", "DELETE"}
IDEMPOTENCY_PATTERN = re.compile(r"^[\x21-\x7E]{8,128}$")


def getTraceId() -> str:
    return currentTraceId.get()


async def _sendJson(send: Any, statusCode: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": statusCode,
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body, "more_body": False})


class TraceIdMiddleware:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        traceId = newId("trc")
        scope.setdefault("state", {})["trace_id"] = traceId
        token = currentTraceId.set(traceId)

        async def sendWrapper(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                if not any(key.lower() == b"x-trace-id" for key, _ in headers):
                    headers.append((b"x-trace-id", traceId.encode("ascii")))
            await send(message)

        try:
            await self.app(scope, receive, sendWrapper)
        finally:
            currentTraceId.reset(token)


class IdempotencyMiddleware:
    """所有 /api/v1 写接口强制 Idempotency-Key，并按 Key 重放首次响应。"""

    def __init__(self, app: Any, ttlSec: int) -> None:
        self.app = app
        self._ttl = ttlSec
        self._records: dict[str, dict[str, Any]] = {}

    def _purgeExpired(self) -> None:
        now = time.time()
        expired = [key for key, record in self._records.items() if now - record["at"] > self._ttl]
        for key in expired:
            self._records.pop(key, None)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        method = scope.get("method", "").upper()
        path = scope.get("path", "")
        if scope["type"] != "http" or method not in WRITE_METHODS or not path.startswith("/api/v1/"):
            await self.app(scope, receive, send)
            return

        self._purgeExpired()
        traceId = scope.get("state", {}).get("trace_id") or getTraceId()
        headers = Headers(scope=scope)
        key = headers.get("idempotency-key")

        if not key:
            await _sendJson(
                send,
                400,
                {
                    "code": "IDEMPOTENCY_KEY_REQUIRED",
                    "message": "写接口必须携带 Idempotency-Key",
                    "details": None,
                    "trace_id": traceId,
                },
            )
            return

        if not IDEMPOTENCY_PATTERN.fullmatch(key):
            await _sendJson(
                send,
                400,
                {
                    "code": "BAD_REQUEST",
                    "message": "Idempotency-Key 必须为 8–128 位可见 ASCII",
                    "details": None,
                    "trace_id": traceId,
                },
            )
            return

        body = await self._readBody(receive)
        contentType = headers.get("content-type", "")
        if body and "application/json" not in contentType.lower():
            await _sendJson(
                send,
                415,
                {
                    "code": "UNSUPPORTED_MEDIA_TYPE",
                    "message": "写接口请求体必须为 application/json",
                    "details": None,
                    "trace_id": traceId,
                },
            )
            return
        if body:
            try:
                json.loads(body)
            except json.JSONDecodeError:
                await _sendJson(
                    send,
                    400,
                    {
                        "code": "BAD_REQUEST",
                        "message": "请求 JSON 不合法",
                        "details": None,
                        "trace_id": traceId,
                    },
                )
                return
        bodyHash = hashlib.sha256(body).hexdigest()
        recordKey = f"{method} {path} {key}"

        cached = self._records.get(recordKey)
        if cached is not None:
            if cached["hash"] != bodyHash:
                await _sendJson(
                    send,
                    409,
                    {
                        "code": "IDEMPOTENCY_KEY_REUSED",
                        "message": "同一 Idempotency-Key 不得用于不同请求体",
                        "details": None,
                        "trace_id": traceId,
                    },
                )
                return
            replayHeaders = list(cached["headers"])
            replayHeaders.append((b"idempotent-replayed", b"true"))
            await send(
                {
                    "type": "http.response.start",
                    "status": cached["status"],
                    "headers": replayHeaders,
                }
            )
            await send(
                {"type": "http.response.body", "body": cached["body"], "more_body": False}
            )
            return

        bodyConsumed = False

        async def receiveWrapper() -> dict[str, Any]:
            # 流式响应会持续调用 receive 等待连接断开；请求体只能返回一次，
            # 否则会变成忙循环并阻塞 SSE 推送
            nonlocal bodyConsumed
            if not bodyConsumed:
                bodyConsumed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        responseState: dict[str, Any] = {"status": 0, "headers": [], "body": b""}

        async def sendWrapper(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                responseState["status"] = message["status"]
                responseState["headers"] = list(message.get("headers", []))
            elif message["type"] == "http.response.body":
                responseState["body"] += message.get("body", b"")
            await send(message)

        await self.app(scope, receiveWrapper, sendWrapper)

        status = int(responseState["status"])
        if 0 < status < 500:
            keepHeaders = [
                (keyBytes, value)
                for keyBytes, value in responseState["headers"]
                if keyBytes.lower() in {b"content-type", b"location"}
            ]
            self._records[recordKey] = {
                "hash": bodyHash,
                "status": status,
                "headers": keepHeaders,
                "body": responseState["body"],
                "at": time.time(),
            }

    async def _readBody(self, receive: Any) -> bytes:
        chunks: list[bytes] = []
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break
            chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                break
        return b"".join(chunks)
