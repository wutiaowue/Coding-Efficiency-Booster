"""unified diff 提取、校验与应用。"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

from app.core.utils import sanitizeForClient, truncate

DIFF_FENCE_PATTERN = re.compile(r"```(?:diff|patch)?\s*\n(.*?)```", re.DOTALL)
DRIVE_PATTERN = re.compile(r"^[A-Za-z]:")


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
    for line in raw.splitlines():
        if line.startswith("+++ b/") or line.startswith("--- a/"):
            path = line[6:].strip()
            if path == "/dev/null":
                continue
            if path.startswith("/") or DRIVE_PATTERN.match(path):
                problems.append(f"绝对路径不允许：{path}")
            elif ".." in Path(path).parts:
                problems.append(f"路径越界不允许：{path}")
    return problems


def parseDiffFiles(raw: str) -> list[dict[str, Any]]:
    files: dict[str, dict[str, Any]] = {}
    current: str | None = None
    previous: str | None = None
    for line in raw.splitlines():
        if line.startswith("diff --git "):
            current = None
        elif line.startswith("--- "):
            path = line[4:].strip()
            previous = path[2:] if path.startswith("a/") else None
        elif line.startswith("+++ "):
            path = line[4:].strip()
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
    # --recount 容忍模型生成 hunk 行数不准，但仍要求上下文可匹配
    args = ["git", "-C", str(repoDir), "apply", "--recount"]
    if checkOnly:
        args.append("--check")
    args.append(str(patchFile))
    process = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=60)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        return 124, "git apply 超时"
    return process.returncode or 0, stderr.decode("utf-8", errors="replace")


def findNewFileCollisions(repoDir: Path, raw: str) -> list[str]:
    """找出被当作新文件创建、但仓库中已存在的路径。"""
    collisions: list[str] = []
    previous: str | None = None
    for line in raw.splitlines():
        if line.startswith("--- "):
            previous = line[4:].split("\t", 1)[0].strip()
        elif line.startswith("+++ "):
            plus = line[4:].split("\t", 1)[0].strip()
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
    patchFile.write_text(raw if raw.endswith("\n") else raw + "\n", encoding="utf-8")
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
