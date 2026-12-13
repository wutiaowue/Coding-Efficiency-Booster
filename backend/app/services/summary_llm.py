"""硅基流动（OpenAI 兼容）摘要模型客户端：为仓库生成中文项目总结。"""

from __future__ import annotations

import json
import logging

from openai import AsyncOpenAI

from app.config import AppSettings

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
        return bool(self._settings.siliconflow_api_key.strip())

    @property
    def model(self) -> str:
        return self._settings.siliconflow_model

    def _getClient(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self._settings.siliconflow_api_key,
                base_url=self._settings.siliconflow_base_url,
                timeout=self._settings.siliconflow_timeout_sec,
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
            raise SummaryLlmError("未配置 SILICONFLOW_API_KEY")
        # Qwen3 默认开启思考模式（单次 40s+），生成总结只需结果，关闭后约 15s
        extraBody = {"enable_thinking": False} if self.model.startswith("Qwen/Qwen3") else None
        try:
            response = await self._getClient().chat.completions.create(
                model=self._settings.siliconflow_model,
                messages=[
                    {"role": "system", "content": systemPrompt},
                    {"role": "user", "content": userPrompt},
                ],
                response_format={"type": "json_object"},
                max_tokens=maxTokens,
                temperature=temperature,
                stream=False,
                extra_body=extraBody,
            )
        except Exception as exc:
            logger.warning("项目总结模型调用失败: %s", type(exc).__name__)
            raise SummaryLlmError("项目总结模型调用失败，请检查 SiliconFlow 配置与网络") from exc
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
