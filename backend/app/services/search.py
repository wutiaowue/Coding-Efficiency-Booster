"""仓库代码检索：文件树、关键词打分、片段与调用关系。"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

from app.core.utils import truncate

EXCLUDED_DIRS = {
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    "build",
    "dist",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    "node_modules",
    ".idea",
}

TOKEN_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]{1,}")
CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]{2,}")
MAX_READ_BYTES = 256 * 1024
MAX_CONTEXT_CHARS = 60000


def iterPythonFiles(repoDir: Path) -> list[str]:
    results: list[str] = []
    for path in repoDir.rglob("*.py"):
        relative = path.relative_to(repoDir)
        if any(part in EXCLUDED_DIRS for part in relative.parts):
            continue
        results.append(relative.as_posix())
    return sorted(results)


def extractTokens(requirement: str) -> set[str]:
    tokens = {token.lower() for token in TOKEN_PATTERN.findall(requirement)}
    # 中文需求无法直接命中代码标识符，保留中文片段用于注释/文档匹配
    tokens.update(CJK_PATTERN.findall(requirement))
    return {token for token in tokens if len(token) >= 2}


def _readText(path: Path) -> str:
    try:
        data = path.read_bytes()[:MAX_READ_BYTES]
        return data.decode("utf-8", errors="ignore")
    except OSError:
        return ""


def scoreFiles(repoDir: Path, files: list[str], tokens: set[str]) -> list[tuple[str, int]]:
    scored: list[tuple[str, int]] = []
    for relative in files:
        pathText = relative.lower()
        content = _readText(repoDir / relative).lower()
        score = sum(pathText.count(token) * 4 for token in tokens)
        score += sum(min(content.count(token), 8) for token in tokens)
        if score > 0:
            scored.append((relative, score))
    scored.sort(key=lambda item: (-item[1], item[0]))
    return scored


def detectTestFiles(files: list[str]) -> list[str]:
    tests = [
        path
        for path in files
        if Path(path).name.startswith("test_")
        or Path(path).name.endswith("_test.py")
        or "tests/" in path
        or path.startswith("tests/")
    ]
    return tests


def buildFileTree(files: list[str], limit: int = 200) -> str:
    if not files:
        return "（仓库中未找到 Python 文件）"
    lines = ["仓库 Python 文件概览（最多展示 %d 个）：" % limit]
    lines.extend(f"- {path}" for path in files[:limit])
    if len(files) > limit:
        lines.append(f"- …… 其余 {len(files) - limit} 个文件省略")
    return "\n".join(lines)


def _matchingLineNumbers(lines: list[str], tokens: set[str]) -> list[int]:
    matched: list[int] = []
    for index, line in enumerate(lines):
        lowered = line.lower()
        if any(token in lowered for token in tokens):
            matched.append(index)
    return matched


def _mergeRanges(matched: list[int], totalLines: int) -> list[tuple[int, int]]:
    if not matched:
        return [(0, min(totalLines, 60))]
    ranges: list[tuple[int, int]] = []
    for lineNo in matched:
        start = max(0, lineNo - 8)
        end = min(totalLines, lineNo + 12)
        if ranges and start <= ranges[-1][1] + 10:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], end))
        else:
            ranges.append((start, end))
    if len(ranges) > 3:
        ranges = ranges[:3]
    return ranges


def buildContextFiles(
    repoDir: Path, selected: list[str], tokens: set[str]
) -> tuple[list[dict[str, Any]], str]:
    files: list[dict[str, Any]] = []
    callGraphLines: list[str] = []
    usedChars = 0
    for relative in selected:
        if usedChars >= MAX_CONTEXT_CHARS:
            break
        path = repoDir / relative
        text = _readText(path)
        lines = text.splitlines()
        ranges = _mergeRanges(_matchingLineNumbers(lines, tokens), len(lines))
        snippetLines: list[str] = []
        rangeLabels: list[str] = []
        for start, end in ranges:
            rangeLabels.append(f"L{start + 1}-L{end}")
            for index in range(start, end):
                snippetLines.append(f"{index + 1:>5} | {lines[index]}")
            snippetLines.append("      | ...")
        snippet = truncate("\n".join(snippetLines), 8000)
        usedChars += len(snippet)
        role = "test" if relative in detectTestFiles(selected) else "source"
        files.append(
            {
                "path": relative,
                "ranges": ", ".join(rangeLabels),
                "role": role,
                "snippet": snippet,
            }
        )
        callGraphLines.append(_describeSymbols(relative, text))
    return files, truncate("\n".join(callGraphLines), 4000)


def _describeSymbols(relative: str, text: str) -> str:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return f"- {relative}: 解析失败（语法错误）"
    imports: list[str] = []
    functions: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.append(node.module or "")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(node.name)
        elif isinstance(node, ast.ClassDef):
            functions.append(node.name)
    importsText = ", ".join(sorted({item for item in imports if item})[:8])
    functionsText = ", ".join(functions[:8])
    return f"- {relative}: 定义[{functionsText or '无'}]; 导入[{importsText or '无'}]"
