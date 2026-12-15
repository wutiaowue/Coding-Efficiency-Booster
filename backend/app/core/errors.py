"""统一业务异常。"""

from __future__ import annotations

from typing import Any


class ApiError(Exception):
    """可映射为统一错误响应的业务异常。"""

    def __init__(
        self,
        statusCode: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.statusCode = statusCode
        self.code = code
        self.message = message
        self.details = details


class StageFailure(Exception):
    """Agent 阶段失败，携带失败阶段与可用于诊断的最后一轮日志。"""

    def __init__(self, stage: str, reason: str, lastLog: str | None = None) -> None:
        super().__init__(reason)
        self.stage = stage
        self.reason = reason
        self.lastLog = lastLog


def badRequest(message: str, details: dict[str, Any] | None = None) -> ApiError:
    return ApiError(400, "BAD_REQUEST", message, details)


def validationError(fields: list[dict[str, str]], message: str = "请求字段校验失败") -> ApiError:
    return ApiError(422, "VALIDATION_ERROR", message, {"fields": fields})


def notFound(resource: str, resourceId: str) -> ApiError:
    label = (
        "会话"
        if resource == "session"
        else "任务"
        if resource == "task"
        else "附件"
        if resource == "attachment"
        else "资源"
    )
    return ApiError(
        404,
        "NOT_FOUND",
        f"{label}不存在",
        {"resource": resource, "id": resourceId},
    )


def conflict(code: str, message: str, details: dict[str, Any] | None = None) -> ApiError:
    return ApiError(409, code, message, details)


def environmentUnavailable(dockerStatus: str, deepseekStatus: str) -> ApiError:
    if dockerStatus != "available" and deepseekStatus != "configured":
        message = "Docker 不可用且 DeepSeek 未配置，无法启动任务"
    elif dockerStatus != "available":
        message = "Docker 不可用，无法启动任务"
    else:
        message = "DeepSeek 未配置，无法启动任务"
    return ApiError(
        503,
        "ENVIRONMENT_UNAVAILABLE",
        message,
        {"docker": dockerStatus, "deepseek": deepseekStatus},
    )
