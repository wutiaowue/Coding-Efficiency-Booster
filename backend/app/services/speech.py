"""语音转写：把浏览器录制的 WAV 音频代理到阿里云百炼转写。

浏览器端用 Web Audio 采集麦克风并编码为 16kHz 单声道 16bit WAV，避免依赖
Chrome 的 Web Speech API（其识别服务在国内网络不可用）。后端只做转发与错误归类，
不落盘音频、不写数据库。

百炼的 ASR 模型分两种协议，同一份音频两种都试：
- OpenAI 兼容 `chat/completions`：音频放 user 消息的 input_audio，文本在
  choices[0].message.content（qwen3-asr-flash 支持）；
- 原生 `multimodal-generation/generation`：文本在 output.output.sentence.text
  （qwen-audio-3.0-asr-flash、fun-asr-flash 支持）。

模型候选按「主模型 → 备用模型」顺序尝试；额度不足、停服、限流或模型不可用时
自动切换下一个模型，鉴权失败与参数错误直接向上抛出。
"""

from __future__ import annotations

import base64
import logging

import httpx

from app.config import AppSettings
from app.core.errors import ApiError
from app.services.model_fallback import parseModelCandidates, shouldTryNextModel

logger = logging.getLogger(__name__)

COMPAT_PATH = "/chat/completions"
NATIVE_PATH = "/api/v1/services/aigc/multimodal-generation/generation"
MIN_AUDIO_BYTES = 1024
MAX_TEXT_CHARS = 2000
WAV_MIME = "audio/wav"


class SpeechService:
    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings

    @property
    def configured(self) -> bool:
        return bool(self._settings.dashscope_api_key.strip())

    @property
    def model(self) -> str:
        return self._settings.speech_model

    @property
    def candidates(self) -> list[str]:
        return parseModelCandidates(
            self._settings.speech_model, self._settings.speech_fallback_models
        )

    async def transcribe(self, audio: bytes) -> str:
        """提交 WAV 音频并返回识别文本；空文本视为未检测到语音。"""
        if not self.configured:
            raise ApiError(
                503,
                "SPEECH_NOT_CONFIGURED",
                "语音转写未配置，请在 backend/.env 中填写 DASHSCOPE_API_KEY",
                None,
            )
        if len(audio) < MIN_AUDIO_BYTES:
            raise ApiError(422, "SPEECH_TOO_SHORT", "录音过短，请按住说话后再试", None)
        if len(audio) > self._settings.speech_max_audio_bytes:
            raise ApiError(413, "SPEECH_TOO_LARGE", "录音过长，请缩短后重试", None)

        dataUri = f"data:{WAV_MIME};base64,{base64.b64encode(audio).decode('ascii')}"
        lastError: ApiError | None = None
        for model in self.candidates:
            for protocol in ("compat", "native"):
                try:
                    return await self._requestModel(model, protocol, dataUri)
                except _RetryableUpstream as exc:
                    logger.info("语音转写 %s(%s) 不可用，尝试下一个: %s", model, protocol, exc.reason)
                    lastError = exc.toApiError()
                    continue
                except _SwitchModel as exc:
                    logger.info("语音转写模型 %s 切换: %s", model, exc.reason)
                    lastError = exc.toApiError()
                    break
        if lastError is not None:
            raise lastError
        raise ApiError(503, "SPEECH_UNAVAILABLE", "语音识别服务暂不可用，请稍后重试", None)

    async def _requestModel(self, model: str, protocol: str, dataUri: str) -> str:
        if protocol == "compat":
            url = f"{self._settings.dashscope_base_url.rstrip('/')}{COMPAT_PATH}"
            body = {
                "model": model,
                "messages": [
                    {"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": dataUri}}]}
                ],
                "stream": False,
            }
        else:
            nativeBase = self._nativeBase()
            url = f"{nativeBase}{NATIVE_PATH}"
            body = {
                "model": model,
                "input": {"messages": [{"role": "user", "content": [{"audio": dataUri}]}]},
                "parameters": {"format": "wav"},
            }

        try:
            async with httpx.AsyncClient(timeout=self._settings.speech_timeout_sec) as client:
                response = await client.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {self._settings.dashscope_api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
        except httpx.TimeoutException as exc:
            raise ApiError(504, "SPEECH_TIMEOUT", "语音识别超时，请重试", None) from exc
        except httpx.HTTPError as exc:
            logger.warning("语音转写网络异常: %s", type(exc).__name__)
            raise ApiError(
                503, "SPEECH_UNAVAILABLE", "语音识别服务暂不可用，请稍后重试", None
            ) from exc

        payload = _safeJson(response)
        code, message = _errorCode(payload)

        if response.status_code == 401:
            raise ApiError(
                503, "SPEECH_UNAUTHORIZED", "语音识别服务鉴权失败，请检查 DASHSCOPE_API_KEY", None
            )
        if response.status_code >= 400:
            # 模型存在但当前协议不认（如 OpenAI 兼容模式不支持该 ASR 模型）：先换协议
            if _isProtocolMismatch(code, message):
                raise _RetryableUpstream(f"HTTP {response.status_code} {code or ''}".strip())
            if shouldTryNextModel(response.status_code, code, message):
                # 额度/限流/模型不存在：换下一个模型
                raise _SwitchModel(
                    f"HTTP {response.status_code} {code or ''} {message or ''}".strip(),
                    isQuota=_isQuota(response.status_code, code, message),
                )
            logger.warning("语音转写上游返回 %s", response.status_code)
            raise ApiError(503, "SPEECH_UNAVAILABLE", "语音识别服务暂不可用，请稍后重试", None)

        text = _extractText(payload, protocol)
        if not text:
            # 空文本通常是「无语音」而非模型不可用，不切换模型
            raise ApiError(422, "SPEECH_NO_RESULT", "未识别到语音内容，请靠近麦克风后重试", None)
        return text[:MAX_TEXT_CHARS]

    def _nativeBase(self) -> str:
        """原生接口挂在域名根，需要去掉 compatible-mode/v1 后缀。"""
        base = self._settings.dashscope_base_url.rstrip("/")
        for suffix in ("/compatible-mode/v1", "/compatible-mode"):
            if base.endswith(suffix):
                return base[: -len(suffix)]
        return base


class _SwitchModel(Exception):
    """额度/限流/模型不可用：换下一个模型。"""

    def __init__(self, reason: str, *, isQuota: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.isQuota = isQuota

    def toApiError(self) -> ApiError:
        if self.isQuota:
            return ApiError(
                503, "SPEECH_QUOTA_EXCEEDED", "语音识别服务额度不足，请检查阿里云百炼账户余额", None
            )
        return ApiError(503, "SPEECH_UNAVAILABLE", "语音识别服务暂不可用，请稍后重试", None)


class _RetryableUpstream(Exception):
    """当前协议不支持该模型：换同一模型的另一种协议。"""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason

    def toApiError(self) -> ApiError:
        return ApiError(503, "SPEECH_UNAVAILABLE", "语音识别服务暂不可用，请稍后重试", None)


def _safeJson(response: httpx.Response) -> object:
    try:
        return response.json()
    except ValueError:
        return None


def _errorCode(payload: object) -> tuple[str | None, str | None]:
    if not isinstance(payload, dict):
        return None, None
    error = payload.get("error")
    if isinstance(error, dict):
        return str(error.get("code") or "") or None, str(error.get("message") or "") or None
    return str(payload.get("code") or "") or None, str(payload.get("message") or "") or None


def _isProtocolMismatch(code: str | None, message: str | None) -> bool:
    """模型存在但当前协议不认（如 OpenAI 兼容模式不支持该 ASR 模型）。"""
    text = f"{code or ''} {message or ''}".lower()
    return any(
        hint in text
        for hint in (
            "format is empty",
            "unsupported_format",
            "unsupported model",
            "model_not_supported",
        )
    )


def _isQuota(statusCode: int, code: str | None, message: str | None) -> bool:
    """区分「额度不足」与「模型不存在」：前者提示充值，后者只提示不可用。"""
    if statusCode in (402, 403, 429):
        return True
    normalizedCode = str(code or "").strip().lower()
    if normalizedCode in {"arrearage", "out_of_service", "accountoverdue", "insufficient_quota"}:
        return True
    text = str(message or "").lower()
    return any(
        hint in text
        for hint in ("arrearage", "insufficient balance", "insufficient_quota", "free quota")
    )


def _extractText(payload: object, protocol: str) -> str:
    """按协议从响应中取识别文本。"""
    if not isinstance(payload, dict):
        return ""
    if protocol == "compat":
        choices = payload.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            message = choices[0].get("message")
            if isinstance(message, dict):
                return str(message.get("content") or "").strip()
        return ""
    # 原生：output.output.sentence.text，或 output.choices[0].message.content（可能为数组）
    output = payload.get("output")
    if not isinstance(output, dict):
        return ""
    inner = output.get("output")
    if isinstance(inner, dict):
        sentence = inner.get("sentence")
        if isinstance(sentence, dict):
            text = str(sentence.get("text") or "").strip()
            if text:
                return text
    choices = output.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        message = choices[0].get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str):
                return content.strip()
            if isinstance(content, list):
                parts = [
                    str(item.get("text") or "")
                    for item in content
                    if isinstance(item, dict)
                ]
                return "".join(parts).strip()
    return ""
