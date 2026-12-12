"""Docker 依赖镜像与容器执行原语。"""

from __future__ import annotations

import asyncio
import shutil
import time
from pathlib import Path
from typing import Any

from app.config import AppSettings
from app.core.utils import utcNowIso

DEPENDENCY_IMAGE_PREFIX = "coding-assistant-deps"

IGNORE_PATTERNS = shutil.ignore_patterns(
    ".git",
    "__pycache__",
    "*.pyc",
    ".venv",
    "venv",
    "env",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    "node_modules",
    ".next",
    "coverage",
    "target",
    ".gradle",
)


class DockerInfraError(Exception):
    """Docker 不可用、构建失败或执行超时。"""

    def __init__(self, message: str, log: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.log = log


def _buildImageSync(buildContext: Path, tag: str, timeoutSec: int) -> tuple[str, str]:
    import docker

    client = docker.from_env(timeout=10)
    try:
        image, logs = client.images.build(
            path=str(buildContext),
            tag=tag,
            rm=True,
            forcerm=True,
            timeout=timeoutSec,
        )
        text = "\n".join(
            str(item.get("stream", "") or item.get("aux", {}).get("ID", "") or "")
            for item in logs
            if isinstance(item, dict)
        )
        return image.id, text.strip()
    except docker.errors.BuildError as exc:
        text = "\n".join(
            str(item.get("stream", "") or item.get("error", "") or "")
            for item in exc.build_log
            if isinstance(item, dict)
        )
        raise DockerInfraError("依赖镜像构建失败", text.strip()[-4000:]) from exc
    except Exception as exc:
        raise DockerInfraError("Docker 依赖镜像构建失败，请确认 Docker Desktop 可用") from exc
    finally:
        client.close()


def _hasModuleSync(imageTag: str, moduleName: str) -> bool:
    import docker

    client = docker.from_env(timeout=10)
    try:
        container = client.containers.run(
            imageTag,
            ["python", "-c", f"import {moduleName}"],
            detach=True,
            network_disabled=True,
        )
        result = container.wait(timeout=60)
        container.remove(force=True)
        return int(result.get("StatusCode", 1)) == 0
    except Exception:
        return False
    finally:
        client.close()


def _runContainerSync(
    imageTag: str,
    command: list[str],
    repoDir: Path,
    settings: AppSettings,
    timeoutSec: int,
    onContainer: Any,
) -> dict[str, Any]:
    import docker

    client = docker.from_env(timeout=10)
    container = None
    started = time.monotonic()
    try:
        container = client.containers.run(
            imageTag,
            command,
            detach=True,
            working_dir="/workspace",
            volumes={str(repoDir.resolve()): {"bind": "/workspace", "mode": "rw"}},
            network_disabled=True,
            mem_limit=settings.container_mem_limit,
            nano_cpus=int(settings.container_cpu_limit * 1_000_000_000),
            pids_limit=settings.container_pids_limit,
            labels={"ca.role": "verification"},
        )
        if onContainer is not None:
            onContainer(container.id)
        try:
            result = container.wait(timeout=timeoutSec)
        except Exception as exc:
            try:
                container.kill()
            except Exception:
                pass
            raise DockerInfraError(f"容器执行超时或中断（{timeoutSec}s）") from exc
        stdout = container.logs(stdout=True, stderr=False).decode("utf-8", errors="replace")
        stderr = container.logs(stdout=False, stderr=True).decode("utf-8", errors="replace")
        return {
            "exit_code": int(result.get("StatusCode", -1)),
            "stdout": stdout,
            "stderr": stderr,
            "duration_ms": int((time.monotonic() - started) * 1000),
        }
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except Exception:
                pass
        client.close()


def _killContainersSync(containerIds: list[str]) -> None:
    import docker

    client = docker.from_env(timeout=10)
    try:
        for containerId in containerIds:
            try:
                container = client.containers.get(containerId)
                container.remove(force=True)
            except Exception:
                continue
    finally:
        client.close()


def _imageExistsSync(tag: str) -> bool:
    import docker

    client = docker.from_env(timeout=10)
    try:
        client.images.get(tag)
        return True
    except Exception:
        return False
    finally:
        client.close()


def _pruneImagesSync(prefix: str, keep: int) -> list[str]:
    """按创建时间保留最近 keep 个依赖镜像，淘汰更早的，避免磁盘无限增长。"""
    import docker

    client = docker.from_env(timeout=10)
    removed: list[str] = []
    try:
        collected: list[tuple[str, str]] = []
        for image in client.images.list(name=prefix):
            created = str(image.attrs.get("Created", ""))
            for tag in image.tags or []:
                if tag.startswith(f"{prefix}:"):
                    collected.append((created, tag))
        collected.sort(reverse=True)
        for _, tag in collected[max(keep, 1):]:
            try:
                client.images.remove(tag, force=True)
                removed.append(tag)
            except Exception:
                continue
    finally:
        client.close()
    return removed


class DockerService:
    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings

    async def ensureDepsImage(
        self, tag: str, repoDir: Path, timeoutSec: int, dockerfile: str
    ) -> tuple[str, bool]:
        """依赖镜像按内容指纹复用：已存在则跳过构建，直接复用镜像内预置的依赖缓存。"""
        if await asyncio.to_thread(_imageExistsSync, tag):
            return tag, True
        buildContext = repoDir.parent / ".docker-context"
        if buildContext.exists():
            await asyncio.to_thread(shutil.rmtree, buildContext, True)
        await asyncio.to_thread(
            shutil.copytree, repoDir, buildContext / "repo", False, IGNORE_PATTERNS
        )
        (buildContext / "Dockerfile").write_text(dockerfile, encoding="utf-8")
        try:
            # 多语言镜像首次构建需要下载依赖（Maven/Gradle 可能耗时数分钟），放宽构建超时
            await asyncio.to_thread(
                _buildImageSync, buildContext, tag, max(timeoutSec, 1800)
            )
            return tag, False
        finally:
            await asyncio.to_thread(shutil.rmtree, buildContext, True)

    async def pruneDepsImages(self, keep: int = 4) -> list[str]:
        return await asyncio.to_thread(_pruneImagesSync, DEPENDENCY_IMAGE_PREFIX, keep)

    async def hasPytest(self, imageTag: str) -> bool:
        return await asyncio.to_thread(_hasModuleSync, imageTag, "pytest")

    async def runCommand(
        self,
        imageTag: str,
        command: list[str],
        repoDir: Path,
        timeoutSec: int,
        onContainer: Any = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            _runContainerSync,
            imageTag,
            command,
            repoDir,
            self._settings,
            timeoutSec,
            onContainer,
        )

    async def killTaskContainers(self, containerIds: list[str]) -> None:
        if containerIds:
            await asyncio.to_thread(_killContainersSync, containerIds)


def makeInfraVerification(
    roundNo: int, cmd: str, image: str, message: str, log: str | None
) -> dict[str, Any]:
    return {
        "round": roundNo,
        "status": "INFRA_ERROR",
        "degraded": False,
        "exit_code": -1,
        "cmd": cmd,
        "stdout": "",
        "stderr": message,
        "duration_ms": 0,
        "image": image,
        "network": "none",
        "created_at": utcNowIso(),
        "log": log,
    }
