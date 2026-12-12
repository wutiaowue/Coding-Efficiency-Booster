"""M4 补丁生成 Agent。"""

from __future__ import annotations

from pathlib import Path

from app.core.errors import StageFailure
from app.core.utils import sanitizeForClient
from app.prompts.templates import CODER_SYSTEM, buildCoderPrompt
from app.services.diff import checkAndApplyPatch, extractDiff, parseDiffFiles
from app.services.llm import LlmClient, LlmError
from app.services.languages import PythonProfile, getProfile
from app.services.search import iterSourceFiles
from app.sessions.models import TaskRecord


class CoderAgent:
    def __init__(self, llm: LlmClient) -> None:
        self._llm = llm

    async def generate(
        self,
        task: TaskRecord,
        repoDir: Path,
        roundNo: int,
        previousFailure: str | None,
    ) -> dict:
        lastError = ""
        lastRaw = ""
        profile = getProfile(task.language) or PythonProfile()
        existingFiles = iterSourceFiles(repoDir, profile.sourceSuffixes)
        for attempt in range(2):
            extra = lastError if attempt > 0 else None
            prompt = buildCoderPrompt(
                task.repo_url,
                task.requirement,
                task.task_card,
                task.context,
                previousFailure if extra is None else f"{previousFailure or ''}\n\n上次补丁应用失败：\n{extra}",
                existingFiles,
            )
            try:
                response = await self._llm.completeText(CODER_SYSTEM, prompt, maxTokens=6000)
            except LlmError as exc:
                if attempt == 0 and "空内容" in str(exc):
                    lastError = "模型返回空内容，已重试"
                    continue
                raise StageFailure("coding", f"补丁生成失败：{exc}") from exc

            raw = extractDiff(response)
            if not raw:
                lastError = "模型输出中没有可识别的 unified diff"
                continue

            lastRaw = raw
            applied, applyError = await checkAndApplyPatch(repoDir, raw)
            if applied:
                return {
                    "round": roundNo,
                    "raw": raw,
                    "files": parseDiffFiles(raw),
                }
            lastError = sanitizeForClient(applyError, 2000)

        detail = lastError or "模型未输出可应用的 unified diff"
        if lastRaw:
            detail = f"{detail}\n\n最后一次生成的 diff：\n{sanitizeForClient(lastRaw, 3000)}"
        raise StageFailure("coding", "生成的补丁无法应用", detail)
