"""仓库接入：URL 校验、浅克隆与 Git 辅助命令。"""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Any

from app.core.errors import StageFailure, validationError
from app.core.utils import sanitizeForClient

GITHUB_REPO_PATTERN = re.compile(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def validateRepoUrl(url: str) -> str:
    value = (url or "").strip()
    if len(value) > 512 or not GITHUB_REPO_PATTERN.fullmatch(value):
        raise validationError(
            [
                {
                    "field": "repo_url",
                    "message": "仓库地址必须为公开 GitHub 仓库，格式如 https://github.com/owner/repo",
                }
            ]
        )
    return value


def _gitEnv() -> dict[str, str]:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ASKPASS"] = "echo"
    env["LC_ALL"] = "C.UTF-8"
    return env


async def _runGit(
    args: list[str],
    *,
    cwd: Path | None,
    timeoutSec: int,
    stage: str,
    task: Any = None,
) -> tuple[int, str, str]:
    process = await asyncio.create_subprocess_exec(
        "git",
        *args,
        cwd=str(cwd) if cwd else None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=_gitEnv(),
    )
    if task is not None:
        task.process = process
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeoutSec)
    except asyncio.TimeoutError as exc:
        process.kill()
        await process.wait()
        raise StageFailure(stage, f"Git 命令执行超时（{timeoutSec}s）") from exc
    except asyncio.CancelledError:
        process.kill()
        try:
            await asyncio.wait_for(process.wait(), timeout=5)
        except (asyncio.TimeoutError, ProcessLookupError):
            pass
        raise
    finally:
        if task is not None:
            task.process = None
    return (
        process.returncode or 0,
        stdout.decode("utf-8", errors="replace"),
        stderr.decode("utf-8", errors="replace"),
    )


async def cloneRepo(
    url: str, dest: Path, timeoutSec: int, task: Any = None
) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    code, _, stderr = await _runGit(
        ["clone", "--depth", "1", url, str(dest)],
        cwd=None,
        timeoutSec=timeoutSec,
        stage="cloning",
        task=task,
    )
    if code != 0:
        raise StageFailure(
            "cloning",
            "仓库克隆失败，请确认仓库为公开可访问的地址",
            sanitizeForClient(stderr, 2000),
        )


async def getDefaultBranch(repoDir: Path) -> str:
    code, stdout, _ = await _runGit(
        ["-C", str(repoDir), "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=None,
        timeoutSec=30,
        stage="cloning",
    )
    return stdout.strip() if code == 0 and stdout.strip() else "unknown"


async def getGitLog(repoDir: Path, limit: int = 3) -> str:
    code, stdout, _ = await _runGit(
        ["-C", str(repoDir), "log", f"-{limit}", "--oneline"],
        cwd=None,
        timeoutSec=30,
        stage="context",
    )
    return stdout.strip() if code == 0 else ""


async def resetWorkingTree(repoDir: Path, task: Any = None) -> None:
    """每轮编码前把任务副本恢复到克隆时的 HEAD，避免多轮补丁叠加。"""
    code, _, stderr = await _runGit(
        ["-C", str(repoDir), "reset", "--hard", "HEAD"],
        cwd=None,
        timeoutSec=60,
        stage="coding",
        task=task,
    )
    if code != 0:
        raise StageFailure("coding", "无法重置任务工作副本", sanitizeForClient(stderr, 1000))
    code, _, stderr = await _runGit(
        ["-C", str(repoDir), "clean", "-fd"],
        cwd=None,
        timeoutSec=60,
        stage="coding",
        task=task,
    )
    if code != 0:
        raise StageFailure("coding", "无法清理任务工作副本", sanitizeForClient(stderr, 1000))
