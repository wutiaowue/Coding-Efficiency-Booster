"""应用配置与可编辑运行限额。"""

from __future__ import annotations

import asyncio
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.errors import validationError

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent

EDITABLE_FIELDS = (
    "max_retry_rounds",
    "max_context_files",
    "clone_timeout_sec",
    "container_timeout_sec",
    "task_timeout_sec",
)

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(BACKEND_DIR / ".env"), str(PROJECT_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"
    deepseek_fallback_models: str = "deepseek-v4-pro"
    deepseek_timeout_sec: int = 120

    app_host: str = "127.0.0.1"
    app_port: int = 8010

    max_retry_rounds: int = Field(default=3, ge=1, le=3)
    max_context_files: int = Field(default=20, ge=5, le=50)
    clone_timeout_sec: int = Field(default=120, ge=30, le=600)
    container_timeout_sec: int = Field(default=300, ge=60, le=1800)
    task_timeout_sec: int = Field(default=900, ge=60, le=3600)

    workspace_root: str = "./workspaces"
    db_path: str = "./data/app.db"

    # 多语言验证镜像（可用环境变量覆盖，默认与 PRD 8.1 一致）
    image_python: str = "python:3.12-slim"
    image_node: str = "node:20-slim"
    image_go: str = "golang:1.22"
    image_java_maven: str = "maven:3.9-eclipse-temurin-17"
    image_java_gradle: str = "gradle:8.10-jdk17"

    container_cpu_limit: float = Field(default=1.0, gt=0, le=8)
    container_mem_limit: str = "1g"
    container_pids_limit: int = Field(default=256, ge=32, le=4096)

    max_tasks_per_session: int = 50
    max_logs_per_task: int = 200
    max_events_per_task: int = 200
    idempotency_ttl_sec: int = 86400

    # Issue/PR 关联读取：token 可选（未配置则匿名，60 次/小时）
    github_token: str = ""
    github_api_timeout_sec: int = Field(default=15, ge=5, le=60)
    # 仓库概况服务端缓存（秒）；0 表示不缓存
    repo_overview_cache_ttl_sec: int = Field(default=60, ge=0, le=3600)
    # 项目总结（模型生成）缓存（秒），默认 24 小时：避免每次刷新都调用模型
    repo_overview_description_ttl_sec: int = Field(default=86400, ge=0, le=604800)

    # 项目推荐：GitHub 检索结果缓存与每轮检索式数量
    recommend_cache_ttl_sec: int = Field(default=600, ge=0, le=86400)
    recommend_query_limit: int = Field(default=3, ge=1, le=5)

    # 硅基流动（OpenAI 兼容）：仅 AI 对话的可选 provider 使用
    siliconflow_api_key: str = ""
    siliconflow_base_url: str = "https://api.siliconflow.cn/v1"
    siliconflow_model: str = "Qwen/Qwen3-8B"
    siliconflow_timeout_sec: int = Field(default=45, ge=5, le=120)

    # 阿里云百炼（DashScope，OpenAI 兼容）：仅用于语音转写；
    # 未配置时语音转写返回未配置提示。项目总结已改用 DeepSeek。
    dashscope_api_key: str = ""
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    dashscope_timeout_sec: int = Field(default=60, ge=5, le=180)

    # 语音转写：复用 DASHSCOPE_API_KEY / DASHSCOPE_BASE_URL，
    # 浏览器录音编码为 16kHz 单声道 WAV 后提交，由后端代理调用 chat/completions 的 input_audio
    # 模型候选：按顺序尝试，额度不足/不可用时自动切到下一个（逗号分隔）
    speech_model: str = "qwen3-asr-flash"
    speech_fallback_models: str = ""
    speech_timeout_sec: int = Field(default=60, ge=10, le=180)
    speech_max_audio_bytes: int = Field(default=3 * 1024 * 1024, ge=64 * 1024, le=8 * 1024 * 1024)

    # 流式语音转写：浏览器持续推送 16kHz 单声道 PCM，后端边识别边回传
    # 默认用本地 sherpa-onnx 离线识别（不依赖 API 余额）；设为 cloud 则走百炼实时 ASR
    speech_engine: str = "local"
    speech_local_model_dir: str = "./data/models"
    speech_local_threads: int = Field(default=2, ge=1, le=8)
    speech_realtime_model: str = "qwen3-asr-flash-realtime"
    speech_realtime_url: str = "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"
    speech_realtime_timeout_sec: int = Field(default=120, ge=10, le=600)

    # AI 对话（「项目展示」右侧面板）：默认复用 DeepSeek（deepseek-flash），
    # 通过 AI_CHAT_PROVIDER / AI_CHAT_MODEL 可切换其他 OpenAI 兼容模型
    ai_chat_provider: str = "deepseek"
    ai_chat_model: str = ""
    ai_chat_temperature: float = Field(default=0.6, ge=0, le=2)
    ai_chat_max_tokens: int = Field(default=1800, ge=256, le=8192)
    ai_chat_timeout_sec: int = Field(default=120, ge=10, le=300)
    ai_chat_history_limit: int = Field(default=100, ge=10, le=200)
    ai_chat_context_messages: int = Field(default=12, ge=2, le=40)
    ai_chat_max_message_chars: int = Field(default=8000, ge=100, le=20000)
    ai_chat_max_attachments: int = Field(default=5, ge=1, le=5)
    ai_chat_max_attachment_chars: int = Field(default=20000, ge=1000, le=60000)
    # 对话历史记录的「操作人」；本地单用户场景默认本机用户
    ai_chat_operator: str = "本机用户"

    # 文档附件解析（Word / PDF / Excel）：统一走云端 MinerU 精准解析 v4。
    # Excel 先由 pandas 清洗（去空行空列、保留多 sheet、大表截断）并写回规范化 xlsx 再提交。
    mineru_token: str = ""
    mineru_base_url: str = "https://mineru.net"
    mineru_model_version: str = "vlm"
    mineru_timeout_sec: int = Field(default=60, ge=5, le=300)
    mineru_poll_interval_sec: float = Field(default=3.0, gt=0, le=30)
    mineru_task_timeout_sec: int = Field(default=300, ge=5, le=1800)
    mineru_max_retries: int = Field(default=2, ge=0, le=5)
    # 结果回调：本地部署无法被公网访问时留空，改用轮询；配置后按 uid + seed + content 校验签名
    mineru_callback_url: str = ""
    mineru_uid: str = ""
    # 附件上限：单个文件大小与解析后正文长度
    attachment_max_doc_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=200 * 1024 * 1024)
    attachment_max_sheet_bytes: int = Field(default=5 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    attachment_max_text_chars: int = Field(default=60000, ge=1000, le=200000)

    # 联网搜索：Tavily 主源（自带 answer 摘要与正文），SerpApi 备用源（Google 结果）
    # 未配置任何 key 时自动跳过联网搜索，回答行为与之前一致
    tavily_api_key: str = ""
    tavily_base_url: str = "https://api.tavily.com"
    serpapi_api_key: str = ""
    serpapi_base_url: str = "https://serpapi.com"
    web_search_enabled: bool = True
    web_search_timeout_sec: int = Field(default=20, ge=5, le=60)
    web_search_max_results: int = Field(default=5, ge=1, le=10)
    web_search_cache_ttl_sec: int = Field(default=600, ge=0, le=3600)
    # 单条结果正文截断，避免上下文过大
    web_search_snippet_chars: int = Field(default=1200, ge=200, le=4000)

    @model_validator(mode="after")
    def checkTimeoutConsistency(self) -> "AppSettings":
        if self.task_timeout_sec < self.container_timeout_sec:
            raise ValueError("task_timeout_sec 必须大于等于 container_timeout_sec")
        return self

    @property
    def workspacePath(self) -> Path:
        path = Path(self.workspace_root)
        if not path.is_absolute():
            path = BACKEND_DIR / path
        return path.resolve()

    @property
    def dbPath(self) -> Path:
        path = Path(self.db_path)
        if not path.is_absolute():
            path = BACKEND_DIR / path
        return path.resolve()


class EditableLimits(BaseModel):
    """页面可编辑的非敏感限额。"""

    model_config = ConfigDict(extra="forbid")

    max_retry_rounds: int = Field(ge=1, le=3)
    max_context_files: int = Field(ge=5, le=50)
    clone_timeout_sec: int = Field(ge=30, le=600)
    container_timeout_sec: int = Field(ge=60, le=1800)
    task_timeout_sec: int = Field(ge=60, le=3600)

    @model_validator(mode="after")
    def checkTimeoutConsistency(self) -> "EditableLimits":
        if self.task_timeout_sec < self.container_timeout_sec:
            raise ValueError("task_timeout_sec 必须大于等于 container_timeout_sec")
        return self


class SettingsService:
    """可编辑运行限额：写入 SQLite，服务重启后保留。"""

    def __init__(self, settings: AppSettings, store: "SqliteStore") -> None:
        self._appSettings = settings
        self._store = store
        defaults = EditableLimits(
            max_retry_rounds=settings.max_retry_rounds,
            max_context_files=settings.max_context_files,
            clone_timeout_sec=settings.clone_timeout_sec,
            container_timeout_sec=settings.container_timeout_sec,
            task_timeout_sec=settings.task_timeout_sec,
        )
        persisted = store.getLimits()
        if persisted:
            try:
                defaults = EditableLimits(**persisted)
            except ValidationError:
                # 历史数据不合法时回退到 .env 默认值
                pass
        self._limits = defaults
        self._lock = asyncio.Lock()

    @property
    def appSettings(self) -> AppSettings:
        return self._appSettings

    def getLimits(self) -> dict[str, int]:
        return self._limits.model_dump()

    def getSnapshot(self) -> dict[str, int]:
        """任务创建时冻结的配置快照。"""
        return self._limits.model_dump()

    async def updateLimits(self, partial: dict[str, int]) -> dict[str, int]:
        async with self._lock:
            merged = {**self._limits.model_dump(), **partial}
            try:
                limits = EditableLimits(**merged)
            except ValidationError as exc:
                fields: list[dict[str, str]] = []
                for err in exc.errors():
                    loc = err.get("loc") or ()
                    field = str(loc[0]) if loc else "settings"
                    fields.append({"field": field, "message": str(err.get("msg", "参数不合法"))})
                raise validationError(fields) from exc
            self._limits = limits
            self._store.saveLimits(limits.model_dump())
            return limits.model_dump()
