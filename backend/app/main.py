"""FastAPI 应用入口：中间件、异常映射、路由与静态前端。"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import (
    ai,
    attachments,
    chat,
    favorites,
    recommendations,
    repos,
    sessions,
    settings,
    speech,
    speech_stream,
    sse,
    system,
    tasks,
)
from app.api.system import APP_VERSION
from app.config import PROJECT_ROOT, AppSettings
from app.core.errors import ApiError
from app.core.middleware import (
    IdempotencyMiddleware,
    TraceIdMiddleware,
    getTraceId,
)
from app.core.runtime import buildRuntime, validateStartup

logger = logging.getLogger(__name__)

STATUS_MESSAGES = {
    400: "请求格式错误",
    404: "请求的资源不存在",
    405: "请求方法不允许",
    415: "不支持的 Content-Type",
}
STATUS_CODES = {
    400: "BAD_REQUEST",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    415: "UNSUPPORTED_MEDIA_TYPE",
}


def _errorJson(statusCode: int, code: str, message: str, details) -> JSONResponse:
    traceId = getTraceId()
    return JSONResponse(
        status_code=statusCode,
        content={
            "code": code,
            "message": message,
            "details": details,
            "trace_id": traceId,
        },
        headers={"X-Trace-Id": traceId},
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = AppSettings()
    validateStartup(settings)
    runtime = buildRuntime(settings)
    interrupted = runtime.store.markInterruptedTasks()
    if interrupted:
        logger.warning(
            "上次进程遗留 %s 个运行中任务，已标记为失败：%s", len(interrupted), ", ".join(interrupted)
        )
    await asyncio.to_thread(runtime.workspace.cleanupAll)
    app.state.runtime = runtime
    logger.info("服务启动完成：host=%s port=%s", settings.app_host, settings.app_port)
    yield


app = FastAPI(
    title="编码提效助手 API",
    version=APP_VERSION,
    description="首版本地 API：写接口强制 Idempotency-Key，任务异步执行并通过 SSE 推送进度。",
    lifespan=lifespan,
)


@app.exception_handler(ApiError)
async def handleApiError(request: Request, exc: ApiError) -> JSONResponse:
    return _errorJson(exc.statusCode, exc.code, exc.message, exc.details)


@app.exception_handler(RequestValidationError)
async def handleValidationError(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    fields: list[dict[str, str]] = []
    for error in exc.errors():
        if error.get("type") == "json_invalid":
            return _errorJson(400, "BAD_REQUEST", "请求 JSON 不合法", None)
        loc = error.get("loc", ())
        if any(isinstance(part, int) for part in loc):
            fieldName = "body"
        else:
            location = [
                str(part)
                for part in loc
                if part not in ("body", "query", "path", "header")
            ]
            fieldName = ".".join(location) or "body"
        fields.append(
            {
                "field": fieldName,
                "message": str(error.get("msg", "参数不合法")),
            }
        )
    # 记录被拒字段，便于定位前端提交体与接口契约不一致的问题（不记录字段值）
    logger.warning("请求字段校验失败 path=%s fields=%s", request.url.path, fields)
    return _errorJson(422, "VALIDATION_ERROR", "请求字段校验失败", {"fields": fields})


@app.exception_handler(StarletteHTTPException)
async def handleHttpException(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    code = STATUS_CODES.get(exc.status_code, "BAD_REQUEST")
    message = STATUS_MESSAGES.get(exc.status_code, str(exc.detail))
    return _errorJson(exc.status_code, code, message, None)


@app.exception_handler(Exception)
async def handleUnexpectedError(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("未预期异常 trace=%s path=%s", getTraceId(), request.url.path)
    return _errorJson(500, "INTERNAL_ERROR", "服务内部错误，请稍后重试", None)


# 纯 ASGI 中间件：Trace 包在幂等外层，保证错误响应也带 trace_id
app.add_middleware(IdempotencyMiddleware, ttlSec=86400)
app.add_middleware(TraceIdMiddleware)

app.include_router(system.router)
app.include_router(settings.router)
app.include_router(repos.router)
app.include_router(favorites.router)
app.include_router(recommendations.router)
app.include_router(ai.router)
app.include_router(attachments.router)
app.include_router(sessions.router)
app.include_router(chat.router)
app.include_router(speech.router)
app.include_router(speech_stream.router)
app.include_router(tasks.router)
app.include_router(sse.router)

frontendDir: Path = PROJECT_ROOT / "frontend"
if frontendDir.exists():
    app.mount("/", StaticFiles(directory=str(frontendDir), html=True), name="frontend")
