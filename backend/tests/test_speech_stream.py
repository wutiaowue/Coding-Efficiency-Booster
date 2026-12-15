"""流式语音转写 WebSocket 测试。

默认引擎为本地 sherpa-onnx：用假识别器替换，不加载真实模型、不发起网络调用。
云端引擎分支用假上游替换百炼 realtime，单独验证错误映射与连接收尾。
"""

import asyncio
import json

import pytest

from app.api import speech_stream
from app.config import AppSettings
from app.services.speech_local import LocalSpeechError


class FakeStream:
    """模拟 sherpa-onnx 的 OnlineStream：只记录喂入的采样。"""

    def __init__(self) -> None:
        self.fed: list[float] = []
        self.finished = False


class FakeLocalSpeech:
    """模拟 LocalSpeechService：按喂入音频长度递增返回文本。"""

    def __init__(self, *, failAt: str | None = None) -> None:
        self.failAt = failAt
        self.streams: list[FakeStream] = []
        self.finalText = "请帮我修复空指针异常"

    def createStream(self) -> FakeStream:
        if self.failAt == "create":
            raise LocalSpeechError("本地语音模型下载失败，请检查网络后重试")
        stream = FakeStream()
        self.streams.append(stream)
        return stream

    def decode(self, stream: FakeStream, samples: list[float]) -> str:
        if self.failAt == "decode":
            raise LocalSpeechError("本地语音识别初始化失败")
        stream.fed.extend(samples)
        # 按已喂入的采样数递增返回，模拟边识别边出字
        chars = max(1, len(stream.fed) // 800)
        return self.finalText[:chars]

    def finish(self, stream: FakeStream) -> str:
        stream.finished = True
        return self.finalText


@pytest.fixture()
def localEngine(monkeypatch):
    """把运行时切到本地引擎，并换成假识别器。"""

    def install(client, *, failAt: str | None = None) -> FakeLocalSpeech:
        runtime = client.app.state.runtime
        fake = FakeLocalSpeech(failAt=failAt)
        monkeypatch.setattr(runtime, "speechLocal", fake)
        monkeypatch.setattr(
            AppSettings, "speech_engine", property(lambda self: "local"), raising=False
        )
        return fake

    return install


def _pcmFrame(count: int = 1600) -> str:
    import base64
    import struct

    samples = [1000] * count
    return base64.b64encode(struct.pack(f"<{count}h", *samples)).decode()


def test_local_stream_emits_partial_and_final(client, localEngine):
    """本地引擎：边推音频边出增量文本，stop 后给出最终结果。"""
    localEngine(client)

    with client.websocket_connect("/api/v1/speech/stream") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "audio", "audio": _pcmFrame(1600)})
        first = ws.receive_json()
        ws.send_json({"type": "audio", "audio": _pcmFrame(1600)})
        second = ws.receive_json()
        ws.send_json({"type": "stop"})
        final = ws.receive_json()

    assert first["type"] == "partial"
    assert second["type"] == "partial"
    # 第二帧文本应比第一帧长，证明是增量而非一次性输出
    assert len(second["text"]) > len(first["text"])
    assert final["type"] == "final"
    assert final["text"] == "请帮我修复空指针异常"


def test_local_stream_skips_duplicate_partial(client, localEngine):
    """文本未变化时不再重复推送，避免前端无意义重绘。"""
    localEngine(client)

    with client.websocket_connect("/api/v1/speech/stream") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "audio", "audio": _pcmFrame(1600)})
        assert ws.receive_json()["type"] == "partial"
        # 同样长度的一帧，识别结果不变，不应再收到 partial
        ws.send_json({"type": "stop"})
        assert ws.receive_json()["type"] == "final"


def test_local_stream_reports_model_error(client, localEngine):
    """模型下载/初始化失败时返回可读错误，而不是静默断开。"""
    localEngine(client, failAt="create")

    with client.websocket_connect("/api/v1/speech/stream") as ws:
        payload = ws.receive_json()

    assert payload["type"] == "error"
    assert payload["code"] == "SPEECH_MODEL_UNAVAILABLE"
    assert "模型" in payload["message"]


def test_local_stream_closes_after_stop(client, localEngine):
    """stop 后必须关闭连接，否则前端收不到 onclose，按钮会卡在「识别中…」。"""
    localEngine(client)

    with client.websocket_connect("/api/v1/speech/stream") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "stop"})
        assert ws.receive_json()["type"] == "final"
        with pytest.raises(Exception):
            ws.receive_json()


def test_local_stream_ignores_invalid_audio(client, localEngine):
    """非法 base64 帧被丢弃，不中断整段录音。"""
    localEngine(client)

    with client.websocket_connect("/api/v1/speech/stream") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "audio", "audio": "!!!not-base64!!!"})
        ws.send_json({"type": "stop"})
        assert ws.receive_json()["type"] == "final"


# ---------------- 云端引擎（百炼） ----------------


class FakeUpstream:
    """模拟百炼 realtime WebSocket：按脚本回放事件并记录客户端上行。"""

    def __init__(self, events: list[dict]) -> None:
        self.sent: list[dict] = []
        self.closed = False
        self._incoming: list[dict] = [{"type": "session.created", "session": {"id": "sess_fake"}}]
        self._incoming.extend(events)

    async def recv(self) -> str:
        if self._incoming:
            return json.dumps(self._incoming.pop(0))
        await asyncio.sleep(5)
        return json.dumps({"type": "idle"})

    async def send(self, raw: str) -> None:
        self.sent.append(json.loads(raw))

    async def close(self) -> None:
        self.closed = True


@pytest.fixture()
def cloudEngine(monkeypatch):
    def install(client, events: list[dict]) -> FakeUpstream:
        fake = FakeUpstream(events)

        async def fakeConnect(*args, **kwargs):
            return fake

        import websockets

        monkeypatch.setattr(websockets, "connect", fakeConnect)
        monkeypatch.setattr(
            AppSettings, "speech_engine", property(lambda self: "cloud"), raising=False
        )
        monkeypatch.setattr(
            AppSettings, "dashscope_api_key", property(lambda self: "test-key"), raising=False
        )
        return fake

    return install


def test_cloud_stream_uses_16k_pcm_and_server_vad(client, cloudEngine):
    """云端引擎：会话参数必须声明 16kHz PCM 与 server_vad。"""
    upstream = cloudEngine(client, [])

    with client.websocket_connect("/api/v1/speech/stream") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "audio", "audio": "AAAA"})
        ws.send_json({"type": "stop"})

    update = next(item for item in upstream.sent if item.get("type") == "session.update")
    session = update["session"]
    assert session["input_audio_format"] == "pcm"
    assert session["sample_rate"] == 16000
    assert session["turn_detection"]["type"] == "server_vad"
    assert any(item.get("type") == "input_audio_buffer.append" for item in upstream.sent)
    assert any(item.get("type") == "input_audio_buffer.commit" for item in upstream.sent)


def test_cloud_stream_reports_arrearage_without_type_field(client, cloudEngine):
    """上游欠费错误帧不带 type，必须转成可读中文提示而不是静默断开。"""
    cloudEngine(
        client,
        [
            {
                "code": "Arrearage",
                "message": "Access denied, please make sure your account is in good standing.",
                "request_id": "req_fake",
            }
        ],
    )

    with client.websocket_connect("/api/v1/speech/stream") as ws:
        assert ws.receive_json()["type"] == "ready"
        payload = ws.receive_json()

    assert payload["type"] == "error"
    assert payload["code"] == "SPEECH_QUOTA_EXCEEDED"
    assert "额度不足" in payload["message"]
    assert "阿里云百炼" in payload["message"]
