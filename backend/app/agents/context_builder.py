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
        testFiles = [path for path in allFiles if language.isTestFile(path)]
        testsByStem: dict[str, list[str]] = {}
        for testFile in testFiles:
            testsByStem.setdefault(_normalizedStem(testFile), []).append(testFile)

        # 源码优先：测试文件通常体量大且关键词命中多，先选会把待改源码挤掉。
        # 同名测试文件紧跟其源码入包：上下文按总字符预算从头截断，排在最后等于没进包。
        sourcePaths = [path for path, _ in scored if not language.isTestFile(path)]
        selected: list[str] = []
        for path in sourcePaths:
            if len(selected) >= maxFiles:
                break
            selected.append(path)
            for related in testsByStem.get(_normalizedStem(path), []):
                if len(selected) >= maxFiles:
                    break
                if related not in selected:
                    selected.append(related)

        degradedNote: str | None = None
        if not selected and allFiles:
            selected, degradedNote = await self._selectWithLlm(
                repoDir, allFiles, requirement, maxFiles, language
            )
            for path in list(selected):
                for related in testsByStem.get(_normalizedStem(path), []):
                    if len(selected) >= maxFiles:
                        break
                    if related not in selected:
                        selected.append(related)

        # 其余测试文件（无同名源码可对应）按现有顺序补齐
        for testFile in testFiles:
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
