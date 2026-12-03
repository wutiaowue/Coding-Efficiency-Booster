"""API 公共工具：运行时获取与响应封装。"""

from __future__ import annotations

from typing import Any

from fastapi import Request

from app.core.middleware import getTraceId
from app.core.runtime import Runtime


def getRuntime(request: Request) -> Runtime:
    return request.app.state.runtime


def envelope(data: Any) -> dict[str, Any]:
    return {"data": data, "trace_id": getTraceId()}


def listEnvelope(data: list[Any], pagination: dict[str, Any]) -> dict[str, Any]:
    return {"data": data, "pagination": pagination, "trace_id": getTraceId()}
