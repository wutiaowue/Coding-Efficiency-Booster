"""请求模型（与 openapi.yaml 对齐）。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator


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
