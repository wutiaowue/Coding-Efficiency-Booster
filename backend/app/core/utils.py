"""通用工具：ID、时间、截断。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone


def utcNowIso() -> str:
    """RFC 3339 UTC，形如 2026-12-03T08:30:00Z。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def newId(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def truncate(text: str | None, limit: int) -> str:
    if not text:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit] + "\n...（已截断）"


def sanitizeForClient(text: str | None, limit: int = 4000) -> str:
    """错误摘要只保留有限长度，避免把内部路径或堆栈带给前端。"""
    if not text:
        return ""
    cleaned = text.strip()
    return truncate(cleaned, limit)
