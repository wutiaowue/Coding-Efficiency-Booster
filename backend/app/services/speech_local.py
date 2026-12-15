"""本地离线语音识别：sherpa-onnx 流式 Zipformer CTC（中文普通话）。

不依赖任何云端 API 与账户余额。模型首次使用时自动从 GitHub 下载（约 20MB）
并解压到 backend/data/models/，之后复用本地缓存。

识别器是 CPU 推理、纯同步接口，调用方需放到线程池执行以免阻塞事件循环。
"""

from __future__ import annotations

import logging
import tarfile
import threading
import urllib.request
from pathlib import Path

import sherpa_onnx

from app.config import AppSettings

logger = logging.getLogger(__name__)

MODEL_NAME = "sherpa-onnx-streaming-zipformer-small-ctc-zh-int8-2025-04-01"
MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    f"{MODEL_NAME}.tar.bz2"
)
# 每个 stream 的采样率固定为 16kHz，与浏览器侧编码保持一致
SAMPLE_RATE = 16000


class LocalSpeechError(Exception):
    """本地语音识别不可用（模型缺失、下载失败等）。"""


class LocalSpeechService:
    """惰性加载的本地流式识别器；首次使用才下载模型与初始化。"""

    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings
        self._recognizer: sherpa_onnx.OnlineRecognizer | None = None
        self._lock = threading.Lock()

    @property
    def modelDir(self) -> Path:
        base = self._settings.speech_local_model_dir.strip() or "./data/models"
        path = Path(base)
        if not path.is_absolute():
            from app.config import BACKEND_DIR

            path = BACKEND_DIR / path
        return (path / MODEL_NAME).resolve()

    @property
    def ready(self) -> bool:
        return (self.modelDir / "model.int8.onnx").exists()

    def ensureModel(self) -> Path:
        """确保模型文件存在；缺失时下载并解压。"""
        modelDir = self.modelDir
        if (modelDir / "model.int8.onnx").exists():
            return modelDir
        modelDir.parent.mkdir(parents=True, exist_ok=True)
        archive = modelDir.parent / f"{MODEL_NAME}.tar.bz2"
        logger.info("本地语音模型缺失，开始下载: %s", MODEL_URL)
        try:
            urllib.request.urlretrieve(MODEL_URL, archive)
            with tarfile.open(archive, "r:bz2") as tar:
                tar.extractall(modelDir.parent, filter="data")
        except Exception as exc:  # noqa: BLE001 - 需要转成可读错误
            logger.warning("本地语音模型下载失败: %s", type(exc).__name__)
            raise LocalSpeechError("本地语音模型下载失败，请检查网络后重试") from exc
        finally:
            archive.unlink(missing_ok=True)
        if not (modelDir / "model.int8.onnx").exists():
            raise LocalSpeechError("本地语音模型解压后文件缺失")
        logger.info("本地语音模型就绪: %s", modelDir)
        return modelDir

    def getRecognizer(self) -> sherpa_onnx.OnlineRecognizer:
        """线程安全地惰性构建识别器（构建开销较大，只做一次）。"""
        if self._recognizer is not None:
            return self._recognizer
        with self._lock:
            if self._recognizer is not None:
                return self._recognizer
            modelDir = self.ensureModel()
            try:
                self._recognizer = sherpa_onnx.OnlineRecognizer.from_zipformer2_ctc(
                    tokens=str(modelDir / "tokens.txt"),
                    model=str(modelDir / "model.int8.onnx"),
                    num_threads=self._settings.speech_local_threads,
                    sample_rate=SAMPLE_RATE,
                    feature_dim=80,
                    decoding_method="greedy_search",
                    provider="cpu",
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("本地语音识别器初始化失败: %s", type(exc).__name__)
                raise LocalSpeechError("本地语音识别初始化失败") from exc
            return self._recognizer

    def createStream(self):
        """创建一个流式识别会话（每次录音一个）。"""
        return self.getRecognizer().create_stream()

    def decode(self, stream, samples: list[float]) -> str:
        """喂入一段采样并返回当前累计文本。"""
        recognizer = self.getRecognizer()
        stream.accept_waveform(SAMPLE_RATE, samples)
        while recognizer.is_ready(stream):
            recognizer.decode_stream(stream)
        return recognizer.get_result(stream)

    def finish(self, stream) -> str:
        """结束输入并返回最终文本。"""
        recognizer = self.getRecognizer()
        # 补一小段静音，帮助模型吐出最后一个字
        stream.accept_waveform(SAMPLE_RATE, [0.0] * int(SAMPLE_RATE * 0.3))
        stream.input_finished()
        while recognizer.is_ready(stream):
            recognizer.decode_stream(stream)
        return recognizer.get_result(stream)
