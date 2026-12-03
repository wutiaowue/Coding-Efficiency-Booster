"""M6 语义审查 Agent。"""

from __future__ import annotations

from app.core.errors import StageFailure
from app.core.utils import utcNowIso
from app.prompts.templates import (
    REVIEWER_SYSTEM,
    buildReadOnlyReviewerPrompt,
    buildReviewerPrompt,
)
from app.services.llm import LlmClient, LlmError
from app.sessions.models import TaskRecord

ALLOWED_SEVERITIES = {"high", "medium", "low"}


class ReviewerAgent:
    def __init__(self, llm: LlmClient) -> None:
        self._llm = llm

    async def review(self, task: TaskRecord) -> dict:
        if not task.diffs:
            raise StageFailure("reviewing", "缺少可审查的补丁")
        lastDiff = task.diffs[-1]["raw"]
        lastVerification = task.verifications[-1] if task.verifications else None
        verificationText = (
            f"{lastVerification['status']}，exit={lastVerification['exit_code']}，"
            f"命令={lastVerification['cmd']}"
            if lastVerification
            else "无"
        )
        prompt = buildReviewerPrompt(
            task.requirement, lastDiff, task.context, verificationText
        )
        return await self._complete(prompt, defaultFile="(diff)")

    async def reviewReadOnly(self, task: TaskRecord) -> dict:
        files = (task.context or {}).get("files") or []
        if not files:
            raise StageFailure("reviewing", "未定位到可审查的文件，请补充更具体的审查范围")
        prompt = buildReadOnlyReviewerPrompt(task.requirement, task.context)
        return await self._complete(prompt, defaultFile="(context)")

    async def _complete(self, prompt: str, defaultFile: str) -> dict:
        try:
            payload = await self._llm.completeJson(REVIEWER_SYSTEM, prompt, maxTokens=2500)
        except LlmError as exc:
            raise StageFailure("reviewing", f"审查失败：{exc}") from exc

        summary = payload.get("summary")
        rawIssues = payload.get("issues")
        if not isinstance(summary, str) or not isinstance(rawIssues, list):
            raise StageFailure("reviewing", "审查报告格式不合法")

        issues: list[dict] = []
        for item in rawIssues:
            if not isinstance(item, dict):
                continue
            severity = str(item.get("severity", "low")).lower()
            if severity not in ALLOWED_SEVERITIES:
                severity = "low"
            try:
                lineNo = int(item.get("line", 0))
            except (TypeError, ValueError):
                lineNo = 0
            issues.append(
                {
                    "severity": severity,
                    "file": str(item.get("file") or defaultFile),
                    "line": max(lineNo, 0),
                    "message": str(item.get("message") or "未提供说明"),
                    "suggestion": str(item["suggestion"]) if item.get("suggestion") else None,
                }
            )
        return {
            "summary": summary.strip() or "未发现问题",
            "issues": issues,
            "created_at": utcNowIso(),
        }
