"""unified diff 提取、校验与应用。"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path, PurePosixPath
from typing import Any

from app.core.utils import sanitizeForClient, truncate

DIFF_FENCE_PATTERN = re.compile(r"```(?:diff|patch)?\s*\n(.*?)```", re.DOTALL)
DRIVE_PATTERN = re.compile(r"^[A-Za-z]:")
HUNK_HEADER_PATTERN = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")


def _isPatchSectionStart(lines: list[str], index: int) -> bool:
    line = lines[index]
    if line.startswith("@@") or line.startswith("diff --git "):
        return True
    # 文件头只有紧跟 +++ 行时才认定为新文件段，避免误伤内容以 "-- " 开头的删除行
    return line.startswith("--- ") and index + 1 < len(lines) and lines[index + 1].startswith("+++ ")


def normalizeHunks(raw: str) -> str:
    """按 hunk 实际内容重算行数，容忍模型写错的 @@ 头（行号保留，交给 git 定位）。"""
    lines = raw.splitlines()
    output: list[str] = []
    index = 0
    while index < len(lines):
        header = HUNK_HEADER_PATTERN.match(lines[index])
        if header is None:
            output.append(lines[index])
            index += 1
            continue
        oldStart, newStart, tail = header.group(1), header.group(3), header.group(5)
        index += 1
        body: list[str] = []
        while index < len(lines) and not _isPatchSectionStart(lines, index):
            body.append(lines[index])
            index += 1
        oldCount = sum(1 for item in body if item.startswith((" ", "-")))
        newCount = sum(1 for item in body if item.startswith((" ", "+")))
        output.append(f"@@ -{oldStart},{oldCount} +{newStart},{newCount} @@{tail}")
        output.extend(body)
    normalized = "\n".join(output)
    return normalized + "\n" if raw.endswith("\n") else normalized


def extractDiff(text: str) -> str:
    if not text:
        return ""
    match = DIFF_FENCE_PATTERN.search(text)
    if match:
        candidate = match.group(1).strip("\n")
    else:
        start = text.find("diff --git")
        if start < 0:
            start = text.find("--- a/")
        candidate = text[start:].strip("\n") if start >= 0 else ""
    if candidate.startswith("```"):
        candidate = candidate.strip("`").strip("\n")
    return candidate.replace("\r\n", "\n").strip("\n")


def validateDiffPaths(raw: str) -> list[str]:
    problems: list[str] = []
    seen: set[str] = set()
    for line in raw.splitlines():
        if not (line.startswith("--- ") or line.startswith("+++ ")):
            continue
        rawPath = line[4:].split("\t", 1)[0].strip()
        if rawPath == "/dev/null":
            continue
        if rawPath.startswith("a/") or rawPath.startswith("b/"):
            rawPath = rawPath[2:]
        path = rawPath.strip('"').strip()
        if not path:
            message = "空路径不允许"
        else:
            # Windows 反斜杠在 POSIX 下不是分隔符，先归一化再做越界判断
            normalized = path.replace("\\", "/")
            if "\x00" in normalized:
                message = f"非法路径字符：{path}"
            elif normalized.startswith("/") or DRIVE_PATTERN.match(normalized):
                message = f"绝对路径不允许：{path}"
            elif any(part == ".." for part in PurePosixPath(normalized).parts):
                message = f"路径越界不允许：{path}"
            else:
                continue
        if message not in seen:
            problems.append(message)
            seen.add(message)
    return problems


def parseDiffFiles(raw: str) -> list[dict[str, Any]]:
    files: dict[str, dict[str, Any]] = {}
    current: str | None = None
    previous: str | None = None
    for line in raw.splitlines():
        if line.startswith("diff --git "):
            current = None
        elif line.startswith("--- "):
            path = line[4:].split("\t", 1)[0].strip().strip('"')
            previous = path[2:] if path.startswith("a/") else None
        elif line.startswith("+++ "):
            path = line[4:].split("\t", 1)[0].strip().strip('"')
            if path == "/dev/null":
                current = previous
            else:
                current = path[2:] if path.startswith("b/") else path
            if current:
                files.setdefault(current, {"path": current, "additions": 0, "deletions": 0})
        elif current and line.startswith("+") and not line.startswith("+++"):
            files[current]["additions"] += 1
        elif current and line.startswith("-") and not line.startswith("---"):
            files[current]["deletions"] += 1
    return list(files.values())


async def _runGitApply(repoDir: Path, patchFile: Path, checkOnly: bool) -> tuple[int, str]:
    # 行数已由 normalizeHunks 重算；不能用 --recount，它会把多文件补丁的 ---/+++ 行误算进行数
    args = ["git", "-C", str(repoDir), "apply"]
    if checkOnly:
        args.append("--check")
        # -v 会输出「while searching for:」里期望的上下文，便于模型定位错位行
        args.append("-v")
    args.append(str(patchFile))
    process = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=60)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        return 124, "git apply 超时"
    message = "\n".join(
        part.strip()
        for part in (
            stderr.decode("utf-8", errors="replace"),
            stdout.decode("utf-8", errors="replace"),
        )
        if part.strip()
    )
    return process.returncode or 0, message


def findNewFileCollisions(repoDir: Path, raw: str) -> list[str]:
    """找出被当作新文件创建、但仓库中已存在的路径。"""
    collisions: list[str] = []
    previous: str | None = None
    for line in raw.splitlines():
        if line.startswith("--- "):
            previous = line[4:].split("\t", 1)[0].strip()
        elif line.startswith("+++ "):
            plus = line[4:].split("\t", 1)[0].strip().strip('"')
            if previous == "/dev/null" and plus.startswith("b/"):
                path = plus[2:].strip()
                if path and (repoDir / path).exists():
                    collisions.append(path)
    return collisions


async def checkAndApplyPatch(repoDir: Path, raw: str) -> tuple[bool, str]:
    problems = validateDiffPaths(raw)
    if problems:
        return False, "；".join(problems[:10])
    collisions = findNewFileCollisions(repoDir, raw)
    if collisions:
        names = "、".join(collisions[:5])
        return (
            False,
            f"以下文件已存在，不能作为新文件创建：{names}。"
            "请改为生成修改现有文件的 diff，或使用新的文件路径。",
        )
    patchFile = repoDir.parent / f".patch-{abs(hash(raw))}.diff"
    normalized = normalizeHunks(raw)
    with open(patchFile, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(normalized if normalized.endswith("\n") else normalized + "\n")
    try:
        checkCode, checkErr = await _runGitApply(repoDir, patchFile, checkOnly=True)
        if checkCode != 0:
            return False, sanitizeForClient(checkErr, 2000)
        applyCode, applyErr = await _runGitApply(repoDir, patchFile, checkOnly=False)
        if applyCode != 0:
            return False, sanitizeForClient(applyErr, 2000)
        return True, ""
    finally:
        patchFile.unlink(missing_ok=True)


def buildDiffPreview(raw: str) -> dict[str, Any]:
    return {"raw": truncate(raw, 20000), "files": parseDiffFiles(raw)}
