"""M3 上下文构建 Agent。"""

from __future__ import annotations

from pathlib import Path

from app.prompts.templates import FILE_SELECTOR_SYSTEM, buildFileSelectorPrompt
from app.services.llm import LlmClient, LlmError
from app.services.search import (
    buildContextFiles,
    buildFileTree,
    detectTestFiles,
    extractTokens,
    iterPythonFiles,
    scoreFiles,
)


class ContextBuilderAgent:
    def __init__(self, llm: LlmClient) -> None:
        self._llm = llm

    async def build(
        self, repoDir: Path, requirement: str, gitLog: str, maxFiles: int
    ) -> tuple[dict, str | None]:
        """返回 (上下文包, 降级说明)。"""
        allFiles = iterPythonFiles(repoDir)
        tokens = extractTokens(requirement)
        scored = scoreFiles(repoDir, allFiles, tokens)
        selected = [path for path, _ in scored[:maxFiles]]
        degradedNote: str | None = None

        if not selected and allFiles:
            selected, degradedNote = await self._selectWithLlm(repoDir, allFiles, requirement, maxFiles)

        # 补充相关测试文件，帮助 Coder 与 Verifier 对齐
        testFiles = detectTestFiles(allFiles)
        for testFile in testFiles:
            if len(selected) >= maxFiles:
                break
            if testFile not in selected:
                selected.append(testFile)

        selected = selected[:maxFiles]
        if not selected:
            treeText = buildFileTree(allFiles)
            pack = {
                "files": [],
                "call_graph": "未在多轮检索中匹配到具体文件，未编造文件。\n" + treeText,
                "test_files": testFiles[:20],
                "git_log": gitLog or None,
            }
            return pack, degradedNote or "TODO:DEGRADED: 关键词未命中且模型未选出文件，上下文为空"

        files, callGraph = buildContextFiles(repoDir, selected, tokens)
        pack = {
            "files": files,
            "call_graph": callGraph,
            "test_files": [item for item in testFiles if item in selected] or testFiles[:20],
            "git_log": gitLog or None,
        }
        return pack, degradedNote

    async def _selectWithLlm(
        self, repoDir: Path, allFiles: list[str], requirement: str, maxFiles: int
    ) -> tuple[list[str], str | None]:
        treeText = buildFileTree(allFiles)
        try:
            payload = await self._llm.completeJson(
                FILE_SELECTOR_SYSTEM,
                buildFileSelectorPrompt(requirement, treeText, maxFiles),
                maxTokens=800,
            )
        except LlmError:
            return [], "TODO:DEGRADED: 模型选文件失败，回退为空上下文"
        rawFiles = payload.get("files")
        if not isinstance(rawFiles, list):
            return [], "TODO:DEGRADED: 模型选文件结果格式不合法，回退为空上下文"
        allowed = set(allFiles)
        picked: list[str] = []
        for item in rawFiles:
            if isinstance(item, str) and item in allowed and item not in picked:
                picked.append(item)
        return picked[:maxFiles], None
