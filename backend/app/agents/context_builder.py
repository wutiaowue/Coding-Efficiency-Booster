"""M3 上下文构建 Agent（按语言适配文件遍历与测试识别）。"""

from __future__ import annotations

from pathlib import Path

from app.prompts.templates import FILE_SELECTOR_SYSTEM, buildFileSelectorPrompt
from app.services.languages import LanguageProfile, PythonProfile
from app.services.llm import LlmClient, LlmError
from app.services.search import (
    buildContextFiles,
    buildFileTree,
    extractTokens,
    iterSourceFiles,
    scoreFiles,
)

TEST_STEM_AFFIXES = (
    "test_",
    "_test",
    "test-",
    "-test",
    ".test",
    ".spec",
    "_spec",
    "-spec",
    "spec_",
)


def _normalizedStem(relative: str) -> str:
    """剥离测试文件命名约定，得到与被测源码可比的词干。"""
    value = Path(relative).stem.lower()
    for affix in TEST_STEM_AFFIXES:
        value = value.replace(affix, "")
    for suffix in ("test", "tests", "spec"):
        if value.endswith(suffix):
            value = value[: -len(suffix)]
    return value


class ContextBuilderAgent:
    def __init__(self, llm: LlmClient) -> None:
        self._llm = llm

    async def build(
        self,
        repoDir: Path,
        requirement: str,
        gitLog: str,
        maxFiles: int,
        profile: LanguageProfile | None = None,
    ) -> tuple[dict, str | None]:
        """返回 (上下文包, 降级说明)。"""
        language = profile or PythonProfile()
        allFiles = iterSourceFiles(repoDir, language.sourceSuffixes)
        tokens = extractTokens(requirement)
        scored = scoreFiles(repoDir, allFiles, tokens)
        # 源码优先占位：测试文件通常体量大且关键词命中多，先选会挤掉真正要改的源码
        sourcePaths = [path for path, _ in scored if not language.isTestFile(path)]
        selected = sourcePaths[:maxFiles]
        degradedNote: str | None = None

        if not selected and allFiles:
            selected, degradedNote = await self._selectWithLlm(
                repoDir, allFiles, requirement, maxFiles, language
            )

        # 补充相关测试文件，帮助 Coder 与 Verifier 对齐；与已选源码同名的测试文件优先入包
        testFiles = [path for path in allFiles if language.isTestFile(path)]
        selectedStems = {_normalizedStem(path) for path in selected}
        relatedTests = [
            path for path in testFiles if _normalizedStem(path) in selectedStems
        ]
        # 源码可能已占满配额，为同名测试文件预留名额，避免模型凭空编造测试文件内容
        if relatedTests and len(selected) >= maxFiles:
            reserve = min(len(relatedTests), max(1, maxFiles // 3))
            selected = selected[: maxFiles - reserve]
        orderedTests = relatedTests + [path for path in testFiles if path not in relatedTests]
        for testFile in orderedTests:
            if len(selected) >= maxFiles:
                break
            if testFile not in selected:
                selected.append(testFile)

        selected = selected[:maxFiles]
        if not selected:
            treeText = buildFileTree(allFiles, language.name)
            pack = {
                "files": [],
                "call_graph": "未在多轮检索中匹配到具体文件，未编造文件。\n" + treeText,
                "test_files": testFiles[:20],
                "git_log": gitLog or None,
            }
            return pack, degradedNote or "TODO:DEGRADED: 关键词未命中且模型未选出文件，上下文为空"

        files, callGraph = buildContextFiles(repoDir, selected, tokens, language)
        pack = {
            "files": files,
            "call_graph": callGraph,
            "test_files": [item for item in testFiles if item in selected] or testFiles[:20],
            "git_log": gitLog or None,
        }
        return pack, degradedNote

    async def _selectWithLlm(
        self,
        repoDir: Path,
        allFiles: list[str],
        requirement: str,
        maxFiles: int,
        profile: LanguageProfile,
    ) -> tuple[list[str], str | None]:
        treeText = buildFileTree(allFiles, profile.name)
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
