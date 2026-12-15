"""语音转写：把浏览器录制的 WAV 音频代理到硅基流动转写接口。

浏览器端用 Web Audio 采集麦克风并编码为 16kHz 单声道 16bit WAV，避免依赖
Chrome 的 Web Speech API（其识别服务在国内网络不可用）。后端只做转发与错误归类，
不落盘音频、不写数据库。
"""

from __future__ import annotations

import logging

import httpx

from app.config import AppSettings
from app.core.errors import ApiError

logger = logging.getLogger(__name__)

TRANSCRIPTIONS_PATH = "/audio/transcriptions"
MIN_AUDIO_BYTES = 1024
MAX_TEXT_CHARS = 2000


class SpeechError(Exception):
    """语音转写失败（内部异常，由调用方映射为统一错误响应）。"""


class SpeechService:
    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings

    @property
    def configured(self) -> bool:
        return bool(self._settings.siliconflow_api_key.strip())

    @property
    def model(self) -> str:
        return self._settings.speech_model

    async def transcribe(self, audio: bytes, *, filename: str = "speech.wav") -> str:
        """提交 WAV 音频并返回识别文本；空文本视为未检测到语音。"""
        if not self.configured:
            raise ApiError(
                503,
                "SPEECH_NOT_CONFIGURED",
                "语音转写未配置，请在 backend/.env 中填写 SILICONFLOW_API_KEY",
                None,
            )
        if len(audio) < MIN_AUDIO_BYTES:
            raise ApiError(422, "SPEECH_TOO_SHORT", "录音过短，请按住说话后再试", None)
        if len(audio) > self._settings.speech_max_audio_bytes:
            raise ApiError(413, "SPEECH_TOO_LARGE", "录音过长，请缩短后重试", None)

        url = f"{self._settings.siliconflow_base_url.rstrip('/')}{TRANSCRIPTIONS_PATH}"
        try:
            async with httpx.AsyncClient(timeout=self._settings.speech_timeout_sec) as client:
                response = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {self._settings.siliconflow_api_key}"},
                    files={"file": (filename, audio, "audio/wav")},
                    data={"model": self.model},
                )
        except httpx.TimeoutException as exc:
            logger.warning("语音转写超时")
            raise ApiError(504, "SPEECH_TIMEOUT", "语音识别超时，请重试", None) from exc
        except httpx.HTTPError as exc:
            logger.warning("语音转写网络异常: %s", type(exc).__name__)
            raise ApiError(503, "SPEECH_UNAVAILABLE", "语音识别服务暂不可用，请稍后重试", None) from exc

        if response.status_code == 402:
            # 上游账户欠费：明确提示，避免被当成网络问题反复重试
            raise ApiError(
                503,
                "SPEECH_QUOTA_EXCEEDED",
                "语音识别服务额度不足，请检查 SiliconFlow 账户余额",
                None,
            )
        if response.status_code == 401:
            raise ApiError(
                503,
                "SPEECH_UNAUTHORIZED",
                "语音识别服务鉴权失败，请检查 SILICONFLOW_API_KEY",
                None,
            )
        if response.status_code >= 400:
            logger.warning("语音转写上游返回 %s", response.status_code)
            raise ApiError(503, "SPEECH_UNAVAILABLE", "语音识别服务暂不可用，请稍后重试", None)

        try:
            payload = response.json()
        except ValueError as exc:
            raise ApiError(503, "SPEECH_BAD_RESPONSE", "语音识别返回格式异常，请重试", None) from exc
        text = str(payload.get("text") or "").strip()
        if not text:
            raise ApiError(422, "SPEECH_NO_RESULT", "未识别到语音内容，请靠近麦克风后重试", None)
        return text[:MAX_TEXT_CHARS]
