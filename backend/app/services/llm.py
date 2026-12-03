"""DeepSeek（OpenAI 兼容）客户端。"""

from __future__ import annotations

import json
import logging

from openai import AsyncOpenAI

from app.config import AppSettings

logger = logging.getLogger(__name__)

# DeepSeek 默认思考模式会占用大量 completion token，偶发导致 content 为空；
# 本项目任务均为结构化输出，关闭思考以稳定结果并降低成本。
DEEPSEEK_EXTRA_BODY = {"thinking": {"type": "disabled"}}


class LlmError(Exception):
    """模型调用或输出解析失败。"""


class LlmClient:
    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings
        self._client: AsyncOpenAI | None = None

    def _getClient(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self._settings.deepseek_api_key,
                base_url=self._settings.deepseek_base_url,
                timeout=self._settings.deepseek_timeout_sec,
                max_retries=1,
            )
        return self._client

    async def completeText(
        self,
        systemPrompt: str,
        userPrompt: str,
        *,
        maxTokens: int = 4000,
        temperature: float = 0.2,
    ) -> str:
        lastContent = ""
        for attempt in range(2):
            prompt = userPrompt
            if attempt > 0:
                prompt = (
                    f"{userPrompt}\n\n上一次响应为空。请直接输出内容，"
                    "不要返回空消息；如果任务是生成补丁，只输出一个 ```diff 代码块。"
                )
            try:
                response = await self._getClient().chat.completions.create(
                    model=self._settings.deepseek_model,
                    messages=[
                        {"role": "system", "content": systemPrompt},
                        {"role": "user", "content": prompt},
                    ],
                    max_tokens=maxTokens,
                    temperature=temperature,
                    stream=False,
                    extra_body=DEEPSEEK_EXTRA_BODY,
                )
            except Exception as exc:
                logger.warning("LLM 调用失败: %s", type(exc).__name__)
                raise LlmError("模型接口调用失败，请检查 DeepSeek 配置与网络") from exc
            lastContent = (response.choices[0].message.content or "").strip()
            if lastContent:
                return lastContent
        raise LlmError("模型返回空内容")

    async def completeJson(
        self,
        systemPrompt: str,
        userPrompt: str,
        *,
        maxTokens: int = 2000,
        temperature: float = 0.2,
    ) -> dict:
        lastContent = ""
        for attempt in range(2):
            prompt = userPrompt
            if attempt > 0:
                prompt = (
                    f"{userPrompt}\n\n上一次输出无法解析为 JSON：\n{lastContent[:1000]}\n"
                    "请只输出一个合法的 JSON 对象，不要包含解释文字或 Markdown 代码块。"
                )
            try:
                response = await self._getClient().chat.completions.create(
                    model=self._settings.deepseek_model,
                    messages=[
                        {"role": "system", "content": systemPrompt},
                        {"role": "user", "content": prompt},
                    ],
                    response_format={"type": "json_object"},
                    max_tokens=maxTokens,
                    temperature=temperature,
                    stream=False,
                    extra_body=DEEPSEEK_EXTRA_BODY,
                )
            except Exception as exc:
                logger.warning("LLM JSON 调用失败: %s", type(exc).__name__)
                raise LlmError("模型接口调用失败，请检查 DeepSeek 配置与网络") from exc
            lastContent = (response.choices[0].message.content or "").strip()
            if not lastContent:
                continue
            try:
                parsed = json.loads(lastContent)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed
        raise LlmError("模型未返回合法 JSON，请稍后重试")
