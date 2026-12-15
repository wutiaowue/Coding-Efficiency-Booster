"""语音转写接口测试：用 httpx MockTransport 替换上游，不调用真实模型。"""

import base64
import io
import json
import struct
import wave

import httpx
import pytest

from app.services.speech import SpeechService


def buildWav(seconds: float = 0.5, rate: int = 16000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        frames = b"".join(struct.pack("<h", 200) for _ in range(int(rate * seconds)))
        wav.writeframes(frames)
    return buffer.getvalue()


def chatResponse(text: str) -> dict:
    return {"choices": [{"index": 0, "message": {"role": "assistant", "content": text}}]}


def patchTransport(monkeypatch, handler) -> None:
    """把 SpeechService 内部的 httpx.AsyncClient 换成 MockTransport。"""

    originalClient = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return originalClient(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)


@pytest.fixture()
def speechConfigured(monkeypatch):
    from app.config import AppSettings

    settings = AppSettings(dashscope_api_key="test-speech-key", speech_model="qwen3-asr-flash")
    return SpeechService(settings)


def test_transcribe_returns_text(speechConfigured, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        assert request.headers["authorization"] == "Bearer test-speech-key"
        body = json.loads(request.content)
        assert body["model"] == "qwen3-asr-flash"
        content = body["messages"][0]["content"]
        assert content[0]["type"] == "input_audio"
        assert content[0]["input_audio"]["data"].startswith("data:audio/wav;base64,")
        return httpx.Response(200, json=chatResponse("修复空输入缺陷"))

    patchTransport(monkeypatch, handler)
    import asyncio

    text = asyncio.run(speechConfigured.transcribe(buildWav()))
    assert text == "修复空输入缺陷"


def test_transcribe_maps_quota_error(speechConfigured, monkeypatch):
    from app.core.errors import ApiError

    patchTransport(
        monkeypatch,
        lambda request: httpx.Response(
            403,
            json={
                "error": {
                    "code": "Arrearage",
                    "message": "Access denied, please make sure your account is in good standing.",
                }
            },
        ),
    )
    import asyncio

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(speechConfigured.transcribe(buildWav()))
    assert excinfo.value.statusCode == 503
    assert excinfo.value.code == "SPEECH_QUOTA_EXCEEDED"


def test_transcribe_maps_unauthorized(speechConfigured, monkeypatch):
    from app.core.errors import ApiError

    patchTransport(
        monkeypatch,
        lambda request: httpx.Response(
            401, json={"error": {"code": "invalid_api_key", "message": "Incorrect API key"}}
        ),
    )
    import asyncio

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(speechConfigured.transcribe(buildWav()))
    assert excinfo.value.code == "SPEECH_UNAUTHORIZED"


def test_transcribe_empty_text_raises_no_result(speechConfigured, monkeypatch):
    from app.core.errors import ApiError

    patchTransport(monkeypatch, lambda request: httpx.Response(200, json=chatResponse("  ")))
    import asyncio

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(speechConfigured.transcribe(buildWav()))
    assert excinfo.value.code == "SPEECH_NO_RESULT"


def test_transcribe_rejects_short_audio(speechConfigured):
    from app.core.errors import ApiError

    import asyncio

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(speechConfigured.transcribe(b"RIFF" + b"\x00" * 10))
    assert excinfo.value.code == "SPEECH_TOO_SHORT"


def test_transcribe_switches_model_when_quota_exhausted(monkeypatch):
    """主模型额度用尽时自动切到备用模型，并把结果正常返回。"""
    from app.config import AppSettings

    settings = AppSettings(
        dashscope_api_key="test-speech-key",
        speech_model="qwen3-asr-flash",
        speech_fallback_models="qwen-audio-3.0-asr-flash",
    )
    service = SpeechService(settings)
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(f"{request.url.path}|{body['model']}")
        if body["model"] == "qwen3-asr-flash":
            return httpx.Response(
                403,
                json={
                    "error": {
                        "code": "Arrearage",
                        "message": "Access denied, please make sure your account is in good standing.",
                    }
                },
            )
        # 备用模型只支持原生协议：OpenAI 兼容模式返回不支持，原生协议返回识别结果
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(
                404,
                json={
                    "error": {
                        "code": "model_not_supported",
                        "message": "Unsupported model for OpenAI compatibility mode.",
                    }
                },
            )
        return httpx.Response(
            200,
            json={
                "output": {
                    "output": {"sentence": {"text": "修复登录页空指针", "sentence_end": True}}
                }
            },
        )

    patchTransport(monkeypatch, handler)
    import asyncio

    text = asyncio.run(service.transcribe(buildWav()))
    assert text == "修复登录页空指针"
    # 额度按模型计，主模型额度不足直接换模型；备用模型在兼容模式不被支持，改用原生协议成功
    assert calls[0] == "/compatible-mode/v1/chat/completions|qwen3-asr-flash"
    assert calls[1] == "/compatible-mode/v1/chat/completions|qwen-audio-3.0-asr-flash"
    assert calls[-1] == (
        "/api/v1/services/aigc/multimodal-generation/generation|qwen-audio-3.0-asr-flash"
    )


def test_transcribe_reports_quota_when_all_models_exhausted(monkeypatch):
    """所有候选模型都额度不足时，返回明确的额度提示。"""
    from app.config import AppSettings
    from app.core.errors import ApiError

    settings = AppSettings(
        dashscope_api_key="test-speech-key",
        speech_model="qwen3-asr-flash",
        speech_fallback_models="qwen-audio-3.0-asr-flash",
    )
    service = SpeechService(settings)
    patchTransport(
        monkeypatch,
        lambda request: httpx.Response(
            403, json={"error": {"code": "Arrearage", "message": "account arrears"}}
        ),
    )
    import asyncio

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(service.transcribe(buildWav()))
    assert excinfo.value.code == "SPEECH_QUOTA_EXCEEDED"


def test_transcribe_does_not_switch_on_unauthorized(monkeypatch):
    """鉴权失败换模型也没用，应直接报鉴权错误而不是继续尝试。"""
    from app.config import AppSettings
    from app.core.errors import ApiError

    settings = AppSettings(
        dashscope_api_key="bad-key",
        speech_model="qwen3-asr-flash",
        speech_fallback_models="qwen-audio-3.0-asr-flash",
    )
    service = SpeechService(settings)
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(
            401, json={"error": {"code": "invalid_api_key", "message": "Incorrect API key"}}
        )

    patchTransport(monkeypatch, handler)
    import asyncio

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(service.transcribe(buildWav()))
    assert excinfo.value.code == "SPEECH_UNAUTHORIZED"
    assert len(calls) == 1


def test_transcribe_switches_protocol_on_model_not_supported(monkeypatch):
    """OpenAI 兼容模式不支持该模型时，同一模型改用原生协议重试。"""
    from app.config import AppSettings

    settings = AppSettings(dashscope_api_key="test-speech-key", speech_model="qwen3-asr-flash")
    service = SpeechService(settings)
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(
                404,
                json={
                    "error": {
                        "code": "model_not_supported",
                        "message": "Unsupported model `qwen3-asr-flash` for OpenAI compatibility mode.",
                    }
                },
            )
        return httpx.Response(
            200, json={"output": {"output": {"sentence": {"text": "识别成功"}}}}
        )

    patchTransport(monkeypatch, handler)
    import asyncio

    text = asyncio.run(service.transcribe(buildWav()))
    assert text == "识别成功"
    assert calls == [
        "/compatible-mode/v1/chat/completions",
        "/api/v1/services/aigc/multimodal-generation/generation",
    ]


def test_speech_endpoint_success(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime

    async def fakeTranscribe(audio):
        assert audio.startswith(b"RIFF")
        return "修复空输入缺陷"

    monkeypatch.setattr(runtime.speech, "transcribe", fakeTranscribe)
    response = client.post(
        "/api/v1/speech/transcriptions",
        json={"audio_base64": base64.b64encode(buildWav()).decode("ascii")},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 200
    assert response.json()["data"]["text"] == "修复空输入缺陷"


def test_speech_endpoint_rejects_non_wav(client, keyFactory):
    response = client.post(
        "/api/v1/speech/transcriptions",
        json={"audio_base64": base64.b64encode(b"not a wav file" * 20).decode("ascii")},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "BAD_REQUEST"


def test_speech_endpoint_rejects_invalid_base64(client, keyFactory):
    response = client.post(
        "/api/v1/speech/transcriptions",
        json={"audio_base64": "!!!!not-base64!!!!" * 8},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 400


def test_speech_endpoint_requires_idempotency_key(client):
    response = client.post(
        "/api/v1/speech/transcriptions",
        json={"audio_base64": base64.b64encode(buildWav()).decode("ascii")},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "IDEMPOTENCY_KEY_REQUIRED"


def test_speech_endpoint_reports_not_configured(client, keyFactory):
    # conftest 默认清空 DASHSCOPE_API_KEY
    response = client.post(
        "/api/v1/speech/transcriptions",
        json={"audio_base64": base64.b64encode(buildWav()).decode("ascii")},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 503
    assert response.json()["code"] == "SPEECH_NOT_CONFIGURED"
