"""模型候选与自动切换的单元测试：验证额度耗尽时按顺序切换、鉴权失败不切换。"""

import asyncio

import pytest

from app.config import AppSettings
from app.services.model_fallback import parseModelCandidates, shouldTryNextModel
from app.services.summary_llm import SummaryClient, SummaryLlmError


def test_parse_candidates_dedupes_and_keeps_order():
    assert parseModelCandidates("qwen-plus", "qwen-flash,qwen-max") == [
        "qwen-plus",
        "qwen-flash",
        "qwen-max",
    ]
    # 主模型重复出现在备用里时只保留一次；空白项忽略
    assert parseModelCandidates("qwen-plus", " qwen-plus , ,qwen-max ") == [
        "qwen-plus",
        "qwen-max",
    ]
    assert parseModelCandidates("qwen-plus", "") == ["qwen-plus"]


def test_should_try_next_model_rules():
    # 额度不足 / 停服 / 限流 / 5xx / 404 换模型
    assert shouldTryNextModel(403, "Arrearage", None) is True
    assert shouldTryNextModel(429, "limit_requests", None) is True
    assert shouldTryNextModel(402, None, None) is True
    assert shouldTryNextModel(500, None, None) is True
    assert shouldTryNextModel(404, "model_not_found", None) is True
    assert shouldTryNextModel(None, "out_of_service", None) is True
    assert shouldTryNextModel(None, None, "insufficient balance") is True
    # 鉴权失败与参数错误不换模型
    assert shouldTryNextModel(401, "invalid_api_key", None) is False
    assert shouldTryNextModel(400, "InvalidParameter", "bad temperature") is False


class FakeMessage:
    def __init__(self, content: str) -> None:
        self.content = content


class FakeChoice:
    def __init__(self, content: str) -> None:
        self.message = FakeMessage(content)


class FakeCompletion:
    def __init__(self, content: str) -> None:
        self.choices = [FakeChoice(content)]


class FakeUpstreamError(Exception):
    """模拟 OpenAI SDK 的上游错误，带 status_code 与 body。"""

    def __init__(self, statusCode: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = statusCode
        self.body = {"error": {"code": code, "message": message}}


def buildSummaryClient(monkeypatch, handler):
    settings = AppSettings(
        deepseek_api_key="test-key",
        deepseek_model="deepseek-flash",
        deepseek_fallback_models="deepseek-v4-pro",
    )
    client = SummaryClient(settings)
    calls: list[str] = []

    async def fakeCreate(**kwargs):
        calls.append(kwargs["model"])
        return handler(kwargs["model"])

    monkeypatch.setattr(
        client._getClient().chat.completions, "create", fakeCreate, raising=False
    )
    return client, calls


def test_summary_switches_model_when_quota_exhausted(monkeypatch):
    def handler(model: str):
        if model == "deepseek-flash":
            raise FakeUpstreamError(403, "Arrearage", "account arrears")
        return FakeCompletion('{"tagline": "备用模型结果"}')

    client, calls = buildSummaryClient(monkeypatch, handler)
    result = asyncio.run(client.completeJson("sys", "user"))
    assert result == {"tagline": "备用模型结果"}
    assert calls == ["deepseek-flash", "deepseek-v4-pro"]


def test_summary_raises_when_all_models_fail(monkeypatch):
    def handler(model: str):
        raise FakeUpstreamError(403, "Arrearage", "account arrears")

    client, calls = buildSummaryClient(monkeypatch, handler)
    with pytest.raises(SummaryLlmError):
        asyncio.run(client.completeJson("sys", "user"))
    assert calls == ["deepseek-flash", "deepseek-v4-pro"]


def test_summary_does_not_switch_on_unauthorized(monkeypatch):
    def handler(model: str):
        raise FakeUpstreamError(401, "invalid_api_key", "Incorrect API key")

    client, calls = buildSummaryClient(monkeypatch, handler)
    with pytest.raises(SummaryLlmError):
        asyncio.run(client.completeJson("sys", "user"))
    assert calls == ["deepseek-flash"]
