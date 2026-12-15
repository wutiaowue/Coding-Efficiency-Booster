"""DeepSeek（OpenAI 兼容）摘要模型客户端：为仓库生成中文项目总结。

模型候选按「主模型 → 备用模型」顺序尝试：额度不足、限流或模型不可用时自动切换，
鉴权失败与参数错误直接向上抛出（换模型也不会好）。
"""

from __future__ import annotations

import json
import logging

from openai import AsyncOpenAI

from app.config import AppSettings
from app.services.model_fallback import parseModelCandidates, shouldTryNextModel

logger = logging.getLogger(__name__)


class SummaryLlmError(Exception):
    """摘要模型调用或输出解析失败。"""


class SummaryClient:
    """只读摘要模型调用；未配置 key 时由调用方降级处理。"""

    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings
        self._client: AsyncOpenAI | None = None

    @property
    def configured(self) -> bool:
        return bool(self._settings.deepseek_api_key.strip())

    @property
    def model(self) -> str:
        return self._settings.deepseek_model

    @property
    def candidates(self) -> list[str]:
        return parseModelCandidates(
            self._settings.deepseek_model, self._settings.deepseek_fallback_models
        )

    def _getClient(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self._settings.deepseek_api_key,
                base_url=self._settings.deepseek_base_url,
                timeout=self._settings.deepseek_timeout_sec,
                max_retries=0,
            )
        return self._client

    async def completeJson(
        self,
        systemPrompt: str,
        userPrompt: str,
        *,
        maxTokens: int = 900,
        temperature: float = 0.4,
    ) -> dict:
        if not self.configured:
            raise SummaryLlmError("未配置 DEEPSEEK_API_KEY")
        lastError: Exception | None = None
        for model in self.candidates:
            try:
                return await self._completeWithModel(
                    model, systemPrompt, userPrompt, maxTokens=maxTokens, temperature=temperature
                )
            except Exception as exc:  # noqa: BLE001 - 需要按上游错误分类决定是否换模型
                statusCode = getattr(exc, "status_code", None)
                code, message = _errorCode(exc)
                if shouldTryNextModel(statusCode, code, message):
                    logger.info("项目总结模型 %s 不可用，切换下一个: %s", model, message or type(exc).__name__)
                    lastError = exc
                    continue
                logger.warning("项目总结模型调用失败: %s", type(exc).__name__)
                raise SummaryLlmError("项目总结模型调用失败，请检查 DeepSeek 配置与网络") from exc
        raise SummaryLlmError("项目总结模型调用失败，请检查 DeepSeek 配置与网络") from lastError

    async def _completeWithModel(
        self,
        model: str,
        systemPrompt: str,
        userPrompt: str,
        *,
        maxTokens: int,
        temperature: float,
    ) -> dict:
        response = await self._getClient().chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": systemPrompt},
                {"role": "user", "content": userPrompt},
            ],
            response_format={"type": "json_object"},
            max_tokens=maxTokens,
            temperature=temperature,
            stream=False,
        )
        content = (response.choices[0].message.content or "").strip()
        if not content:
            raise SummaryLlmError("项目总结模型返回空内容")
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise SummaryLlmError("项目总结模型返回非 JSON") from exc
        if not isinstance(parsed, dict):
            raise SummaryLlmError("项目总结模型返回格式不合法")
        return parsed


def _errorCode(exc: Exception) -> tuple[str | None, str | None]:
    """从 OpenAI SDK 异常里取上游错误码与文案。"""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            return str(error.get("code") or "") or None, str(error.get("message") or "") or None
    return None, str(exc) or None
