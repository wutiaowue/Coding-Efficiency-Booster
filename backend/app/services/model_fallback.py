"""模型候选与自动切换：主模型额度不足/不可用时依次尝试备用模型。

百炼的免费额度按模型独立计算，单个模型额度耗尽时切换同厂商其他模型通常仍可用，
因此候选列表按「主模型 → 备用模型」顺序尝试。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# 额度耗尽 / 停服 / 限流：换模型通常能绕开（免费额度按模型独立）
QUOTA_CODES = {
    "arrearage",
    "out_of_service",
    "accountoverdue",
    "insufficient_quota",
    "limit_requests",
    "quota_exceeded",
    "throttling",
}
# 模型不存在 / 当前模式不支持：换下一个模型
MODEL_MISSING_CODES = {"model_not_found", "model_not_supported"}

QUOTA_HINTS = (
    "arrearage",
    "insufficient balance",
    "insufficient_quota",
    "free quota",
    "quota",
    "exceeded your current request limit",
    "rate limit",
)
MODEL_MISSING_HINTS = (
    "model not exist",
    "does not exist or you do not have access",
    "unsupported model",
    "model_not_found",
)


def parseModelCandidates(primary: str, fallbacks: str = "") -> list[str]:
    """把主模型与逗号分隔的备用模型合并成去重列表，保持顺序。"""
    candidates: list[str] = []
    for raw in [primary, *str(fallbacks or "").split(",")]:
        name = str(raw or "").strip()
        if name and name not in candidates:
            candidates.append(name)
    return candidates


def shouldTryNextModel(statusCode: int | None, code: str | None, message: str | None) -> bool:
    """判断该错误是否值得换下一个模型重试。

    鉴权失败（401）与请求参数错误（400）换模型也不会好，直接向上抛出。
    """
    if statusCode is not None:
        if statusCode == 401:
            return False
        if statusCode in (402, 403, 429) or statusCode >= 500:
            return True
        if statusCode == 404:
            return True
    normalizedCode = str(code or "").strip().lower()
    if normalizedCode in QUOTA_CODES or normalizedCode in MODEL_MISSING_CODES:
        return True
    text = str(message or "").lower()
    if any(hint in text for hint in QUOTA_HINTS):
        return True
    return any(hint in text for hint in MODEL_MISSING_HINTS)
