"""AI 对话客户端：OpenAI 兼容流式调用。

默认复用 DeepSeek 配置（`DEEPSEEK_MODEL=deepseek-flash`）；通过
`AI_CHAT_PROVIDER`（deepseek | siliconflow）与 `AI_CHAT_MODEL` 可切换其他兼容模型。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI

from app.config import AppSettings

logger = logging.getLogger(__name__)

SUPPORTED_PROVIDERS = ("deepseek", "siliconflow")


class AiChatError(Exception):
    """对话模型未配置或调用失败，携带可返回前端的错误码。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class AiChatService:
    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings
        self._client: AsyncOpenAI | None = None
        self._clientKey = ""

    @property
    def provider(self) -> str:
        provider = (self._settings.ai_chat_provider or "deepseek").strip().lower()
        return provider if provider in SUPPORTED_PROVIDERS else "deepseek"

    @property
    def model(self) -> str:
        override = (self._settings.ai_chat_model or "").strip()
        if override:
            return override
        if self.provider == "siliconflow":
            return self._settings.siliconflow_model
        return self._settings.deepseek_model

    @property
    def configured(self) -> bool:
        return bool(self._credentials()[0].strip())

    def _credentials(self) -> tuple[str, str]:
        if self.provider == "siliconflow":
            return self._settings.siliconflow_api_key, self._settings.siliconflow_base_url
        return self._settings.deepseek_api_key, self._settings.deepseek_base_url

    def _getClient(self) -> AsyncOpenAI:
        apiKey, baseUrl = self._credentials()
        cacheKey = f"{self.provider}|{baseUrl}"
        if self._client is None or self._clientKey != cacheKey:
            self._client = AsyncOpenAI(
                api_key=apiKey,
                base_url=baseUrl,
                timeout=self._settings.ai_chat_timeout_sec,
                max_retries=0,
            )
            self._clientKey = cacheKey
        return self._client

    def _extraBody(self) -> dict[str, Any] | None:
        # DeepSeek 思考模式会显著增加延迟，对话场景关闭；硅基流动 Qwen3 同理
        if self.provider == "deepseek":
            return {"thinking": {"type": "disabled"}}
        if self.model.startswith("Qwen/Qwen3"):
            return {"enable_thinking": False}
        return None

    async def streamReply(
        self,
        messages: list[dict[str, Any]],
        *,
        temperature: float | None = None,
        maxTokens: int | None = None,
    ) -> AsyncIterator[str]:
        """流式返回模型输出片段；调用失败时抛出 AiChatError。"""
        if not self.configured:
            raise AiChatError(
                "AI_CHAT_NOT_CONFIGURED",
                "AI 对话模型未配置，请在 backend/.env 中配置 DEEPSEEK_API_KEY 或 SILICONFLOW_API_KEY",
            )
        try:
            stream = await self._getClient().chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=(
                    self._settings.ai_chat_temperature if temperature is None else temperature
                ),
                max_tokens=(
                    self._settings.ai_chat_max_tokens if maxTokens is None else maxTokens
                ),
                stream=True,
                extra_body=self._extraBody(),
            )
            async for chunk in stream:
                for choice in chunk.choices or []:
                    delta = getattr(choice, "delta", None)
                    text = getattr(delta, "content", None) if delta is not None else None
                    if text:
                        yield text
        except Exception as exc:  # noqa: BLE001 - 统一转为可展示的对话错误
            logger.warning("AI 对话模型调用失败: %s", type(exc).__name__)
            detail = str(exc).lower()
            if "image" in detail:
                raise AiChatError(
                    "AI_IMAGE_UNSUPPORTED",
                    "当前对话模型不支持图片输入，请移除图片后重试",
                ) from exc
            raise AiChatError(
                "AI_CHAT_FAILED",
                "AI 模型调用失败，请检查模型配置与网络后重试",
            ) from exc
