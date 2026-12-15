"""语音转写接口测试：用 httpx MockTransport 替换上游，不调用真实模型。"""

import base64
import io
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


def patchTransport(monkeypatch, handler) -> None:
    """把 SpeechService 内部的 httpx.AsyncClient 换成 MockTransport。"""

    originalClient = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return originalClient(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)


@pytest.fixture()
def speechConfigured(monkeypatch):
    runtimeSpeech = SpeechService.__new__(SpeechService)
    from app.config import AppSettings

    settings = AppSettings(siliconflow_api_key="test-speech-key")
    runtimeSpeech.__init__(settings)
    return runtimeSpeech


def test_transcribe_returns_text(speechConfigured, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/audio/transcriptions")
        assert request.headers["authorization"] == "Bearer test-speech-key"
        return httpx.Response(200, json={"text": "修复空输入缺陷"})

    patchTransport(monkeypatch, handler)
    import asyncio

    text = asyncio.run(speechConfigured.transcribe(buildWav()))
    assert text == "修复空输入缺陷"


def test_transcribe_maps_quota_error(speechConfigured, monkeypatch):
    from app.core.errors import ApiError

    patchTransport(monkeypatch, lambda request: httpx.Response(402, json={"code": 30001}))
    import asyncio

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(speechConfigured.transcribe(buildWav()))
    assert excinfo.value.statusCode == 503
    assert excinfo.value.code == "SPEECH_QUOTA_EXCEEDED"


def test_transcribe_empty_text_raises_no_result(speechConfigured, monkeypatch):
    from app.core.errors import ApiError

    patchTransport(monkeypatch, lambda request: httpx.Response(200, json={"text": "  "}))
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


def test_speech_endpoint_success(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime

    async def fakeTranscribe(audio, *, filename="speech.wav"):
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
    # conftest 默认清空 SILICONFLOW_API_KEY
    response = client.post(
        "/api/v1/speech/transcriptions",
        json={"audio_base64": base64.b64encode(buildWav()).decode("ascii")},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 503
    assert response.json()["code"] == "SPEECH_NOT_CONFIGURED"
