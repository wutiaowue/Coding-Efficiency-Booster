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
MAX_SNIPPET_CHARS = 8000
# 关键词命中窗口：前后留出足够上下文，避免窗口在方法/代码块中间截断导致模型凭空补全
CONTEXT_LEAD_LINES = 8
CONTEXT_TAIL_LINES = 20
# 关键词未命中时的兜底窗口：小文件给全文，大文件给首尾两段，避免模型误判文件边界
FALLBACK_FULL_FILE_LINES = 200
FALLBACK_EDGE_LINES = 80


def iterSourceFiles(repoDir: Path, suffixes: tuple[str, ...]) -> list[str]:
    """按语言后缀遍历源码文件（跳过依赖与构建产物目录）。"""
    results: list[str] = []
    for path in repoDir.rglob("*"):
        if not path.is_file() or path.suffix not in suffixes:
            continue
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


def buildFileTree(files: list[str], label: str = "源码", limit: int = 200) -> str:
    if not files:
        return f"（仓库中未找到可识别的{label}文件）"
    lines = [f"仓库{label}文件概览（最多展示 {limit} 个）："]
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


BLOCK_CLOSERS = ("}", "};", "});", "end", "end;")


def _lineIndent(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def _extendToBlockEnd(
    lines: list[str], start: int, end: int, limit: int = 80
) -> int:
    """窗口尾部停在代码块中间时向后扩展到闭合行，避免模型把半截方法当成文件结尾。"""
    if end >= len(lines):
        return len(lines)
    baseIndent = _lineIndent(lines[start]) if start < len(lines) else 0
    for index in range(end, min(len(lines), end + limit)):
        if lines[index].strip() in BLOCK_CLOSERS and _lineIndent(lines[index]) <= baseIndent:
            return index + 1
    return end


def _mergeRanges(lines: list[str], matched: list[int]) -> list[tuple[int, int]]:
    totalLines = len(lines)
    if not matched:
        if totalLines <= FALLBACK_FULL_FILE_LINES:
            return [(0, totalLines)] if totalLines else []
        return [(0, FALLBACK_EDGE_LINES), (totalLines - FALLBACK_EDGE_LINES, totalLines)]
    ranges: list[tuple[int, int]] = []
    for lineNo in matched:
        start = max(0, lineNo - CONTEXT_LEAD_LINES)
        end = _extendToBlockEnd(lines, start, min(totalLines, lineNo + CONTEXT_TAIL_LINES))
        if ranges and start <= ranges[-1][1] + 10:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], end))
        else:
            ranges.append((start, end))
    if len(ranges) > 3:
        ranges = ranges[:3]
    return ranges


def _joinSnippet(lines: list[str], limit: int) -> str:
    """按整行截断片段，避免把某一行从中间切断后模型看到残缺上下文。"""
    out: list[str] = []
    used = 0
    for line in lines:
        if used + len(line) + 1 > limit:
            out.append(f"      | ...（片段已超过 {limit} 字符，后续内容未展示）")
            break
        out.append(line)
        used += len(line) + 1
    return "\n".join(out)


def buildContextFiles(
    repoDir: Path, selected: list[str], tokens: set[str], profile: Any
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
        ranges = _mergeRanges(lines, _matchingLineNumbers(lines, tokens))
        snippetLines: list[str] = []
        rangeLabels: list[str] = []
        previousEnd = 0
        for start, end in ranges:
            if start > previousEnd:
                snippetLines.append(f"      | ...（省略 L{previousEnd + 1}-L{start} 未展示）")
            rangeLabels.append(f"L{start + 1}-L{end}")
            for index in range(start, end):
                snippetLines.append(f"{index + 1:>5} | {lines[index]}")
            previousEnd = end
        if previousEnd < len(lines):
            snippetLines.append(
                f"      | ...（文件共 {len(lines)} 行，L{previousEnd + 1}-L{len(lines)} 未展示，"
                "文件并未在此结束，禁止据此补全）"
            )
        snippet = _joinSnippet(snippetLines, MAX_SNIPPET_CHARS)
        usedChars += len(snippet)
        role = "test" if profile.isTestFile(relative) else "source"
        files.append(
            {
                "path": relative,
                "ranges": ", ".join(rangeLabels),
                "total_lines": len(lines),
                "role": role,
                "snippet": snippet,
            }
        )
        callGraphLines.append(_describeSymbols(relative, text, profile.id))
    return files, truncate("\n".join(callGraphLines), 4000)


GO_SYMBOL = re.compile(r"^func\s+(?:\([^)]*\)\s*)?(\w+)", re.MULTILINE)
JS_SYMBOL = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function|class)\s+(\w+)"
    r"|^(?:export\s+)?const\s+(\w+)\s*=",
    re.MULTILINE,
)
JAVA_SYMBOL = re.compile(r"^[ \t]*(?:public|protected|private)?\s*(?:final\s+)?(?:class|interface|enum|record)\s+(\w+)", re.MULTILINE)
IMPORT_LINE = re.compile(r"^\s*(?:import|from|require\(|const\s+\w+\s*=\s*require)", re.MULTILINE)


def _describeSymbols(relative: str, text: str, languageId: str) -> str:
    if languageId == "python":
        return _describePythonSymbols(relative, text)
    if languageId == "go":
        names = GO_SYMBOL.findall(text)
    elif languageId == "node":
        names = [item for group in JS_SYMBOL.findall(text) for item in group if item]
    elif languageId in {"java-maven", "java-gradle"}:
        names = JAVA_SYMBOL.findall(text)
    else:
        names = []
    imports = IMPORT_LINE.findall(text)
    importsText = ", ".join(imports[:8]) if imports else "无"
    functionsText = ", ".join(names[:8]) if names else "无"
    return f"- {relative}: 定义[{functionsText}]; 导入[{importsText}]"


def _describePythonSymbols(relative: str, text: str) -> str:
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
