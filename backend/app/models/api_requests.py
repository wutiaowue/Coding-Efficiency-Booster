"""请求模型（与 openapi.yaml 对齐）。"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# GitHub 仓库标识：owner/repo，仅允许字母数字与 . _ -
REPO_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_retry_rounds: int | None = Field(default=None, ge=1, le=3)
    max_context_files: int | None = Field(default=None, ge=5, le=50)
    clone_timeout_sec: int | None = Field(default=None, ge=30, le=600)
    container_timeout_sec: int | None = Field(default=None, ge=60, le=1800)
    task_timeout_sec: int | None = Field(default=None, ge=60, le=3600)


class DraftUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repo_url: str = Field(default="", max_length=512)
    requirement: str = Field(default="", max_length=2000)


class PinUpdate(BaseModel):
    """置顶开关：会话列表与项目总结历史共用。"""

    model_config = ConfigDict(extra="forbid")

    pinned: bool


class SessionTitleUpdate(BaseModel):
    """重命名会话：仅修改会话标题。"""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=100)

    @field_validator("title")
    @classmethod
    def validateTitle(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("会话标题不能为空")
        if len(stripped) > 100:
            raise ValueError("会话标题不能超过 100 字")
        return stripped


class ProjectSummaryTitleUpdate(BaseModel):
    """重命名历史总结：仅修改列表显示名称。"""

    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=1, max_length=100)

    @field_validator("display_name")
    @classmethod
    def validateDisplayName(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("历史总结名称不能为空")
        if len(stripped) > 100:
            raise ValueError("历史总结名称不能超过 100 字")
        return stripped


class FavoriteCreate(BaseModel):
    """收藏项目：仅保存项目实体的基础展示信息。"""

    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=3, max_length=200)
    repo_url: str = Field(default="", max_length=512)
    tagline: str | None = Field(default=None, max_length=500)
    language: str | None = Field(default=None, max_length=60)
    stars: int = Field(default=0, ge=0)
    cover_url: str | None = Field(default=None, max_length=512)

    @field_validator("full_name")
    @classmethod
    def validateFullName(cls, value: str) -> str:
        stripped = value.strip()
        if not REPO_NAME_PATTERN.match(stripped):
            raise ValueError("项目标识必须为 owner/repo 形式")
        return stripped


class CreateTaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repo_url: str = Field(max_length=512)
    requirement: str = Field(max_length=2000)

    @field_validator("repo_url")
    @classmethod
    def normalizeRepoUrl(cls, value: str) -> str:
        return value.strip()

    @field_validator("requirement")
    @classmethod
    def validateRequirement(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("需求不能为空")
        if len(stripped) > 2000:
            raise ValueError("需求不能超过 2000 字")
        return stripped


class AiAttachmentPayload(BaseModel):
    """对话附件：文本/文档直接携带解析后正文，图片携带 data URL。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    kind: Literal["text", "image", "document"]
    size: int = Field(default=0, ge=0, le=10 * 1024 * 1024)
    text: str | None = Field(default=None, max_length=60000)
    data_url: str | None = Field(default=None, max_length=8000000)
    file_base64: str | None = Field(default=None, max_length=8000000)

    @field_validator("name")
    @classmethod
    def normalizeName(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("附件名不能为空")
        return stripped

    @field_validator("text")
    @classmethod
    def validateText(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("data_url")
    @classmethod
    def validateDataUrl(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.startswith("data:image/"):
            raise ValueError("图片附件必须为 data:image/ 开头的 data URL")
        return value


class AiChatStreamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repo: str = Field(min_length=3, max_length=200)
    conversation_id: str | None = Field(default=None, max_length=64)
    content: str = Field(max_length=8000)
    quotes: list[str] = Field(default_factory=list, max_length=10)
    attachments: list[AiAttachmentPayload] = Field(default_factory=list, max_length=5)

    @field_validator("repo")
    @classmethod
    def normalizeRepo(cls, value: str) -> str:
        return value.strip()

    @field_validator("content")
    @classmethod
    def validateContent(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("问题内容不能为空")
        return stripped

    @field_validator("quotes")
    @classmethod
    def validateQuotes(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value if item and item.strip()]
        if len(cleaned) > 10:
            raise ValueError("引用片段最多 10 段")
        if any(len(item) > 4000 for item in cleaned):
            raise ValueError("单段引用不能超过 4000 字")
        if sum(len(item) for item in cleaned) > 8000:
            raise ValueError("引用总长度不能超过 8000 字")
        return cleaned

class ChatMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=2000)
    attachments: list[AiAttachmentPayload] = Field(default_factory=list, max_length=5)
    # 已通过 /api/v1/attachments 解析完成的文档附件 ID，正文由后端回填
    attachment_ids: list[str] = Field(default_factory=list, max_length=5)


class AttachmentUploadRequest(BaseModel):
    """文档附件上传：Word / PDF / Excel 以 base64 随 JSON 提交。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    content_base64: str = Field(default="", max_length=200 * 1024 * 1024)
    session_id: str | None = Field(default=None, max_length=64)

    @field_validator("name")
    @classmethod
    def normalizeName(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("文件名不能为空")
        return stripped


class SpeechTranscriptRequest(BaseModel):
    """语音转写请求：浏览器编码后的 16kHz 单声道 WAV（base64）。"""

    model_config = ConfigDict(extra="forbid")

    audio_base64: str = Field(min_length=64, max_length=4 * 1024 * 1024)
