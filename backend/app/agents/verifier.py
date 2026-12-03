"""M5 容器验证 Agent。"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from app.config import AppSettings
from app.core.utils import sanitizeForClient, utcNowIso
from app.services.docker import DockerInfraError, DockerService, makeInfraVerification
from app.services.search import detectTestFiles, iterPythonFiles
from app.sessions.models import TaskRecord

LogCallback = Callable[[str, str], None]


class VerifierAgent:
    def __init__(self, dockerService: DockerService, settings: AppSettings) -> None:
        self._docker = dockerService
        self._settings = settings

    async def verify(
        self,
        task: TaskRecord,
        repoDir: Path,
        roundNo: int,
        log: LogCallback,
    ) -> dict:
        containerTimeout = int(task.config_snapshot["container_timeout_sec"])
        imageTag = task.image_tag
        if not imageTag:
            log("info", "构建任务依赖镜像（依赖安装阶段允许联网）")
            try:
                imageTag = await self._docker.buildDepsImage(task.id, repoDir, containerTimeout)
                task.image_tag = imageTag
                log("ok", "依赖镜像构建完成")
            except DockerInfraError as exc:
                log("err", f"验证环境异常：{exc.message}")
                return makeInfraVerification(roundNo, "pip install（构建依赖镜像）", "", exc.message, exc.log)
        else:
            log("info", "复用本轮任务的依赖镜像")

        allFiles = iterPythonFiles(repoDir)
        tests = detectTestFiles(allFiles)
        degraded = False
        if tests:
            if await self._docker.hasPytest(imageTag):
                command = ["python", "-m", "pytest", "-q"]
                cmdText = "python -m pytest -q"
            else:
                command = ["python", "-m", "unittest", "discover", "-v"]
                cmdText = "python -m unittest discover -v"
        else:
            command = ["python", "-m", "compileall", "-q", "."]
            cmdText = "python -m compileall -q ."
            degraded = True
            log("info", "TODO:DEGRADED: 未探测到测试命令，已降级为静态语法检查")

        log("info", f"容器执行：{cmdText}（network=none，超时 {containerTimeout}s）")
        try:
            result = await self._docker.runCommand(
                imageTag,
                command,
                repoDir,
                containerTimeout,
                onContainer=task.containers.add,
            )
        except DockerInfraError as exc:
            log("err", f"验证环境异常：{exc.message}")
            return makeInfraVerification(roundNo, cmdText, imageTag, exc.message, exc.log)

        status = "PASS" if result["exit_code"] == 0 else "FAIL"
        log(
            "ok" if status == "PASS" else "err",
            f"第 {roundNo} 轮验证结果：{status}（exit={result['exit_code']}，耗时 {result['duration_ms']}ms）",
        )
        return {
            "round": roundNo,
            "status": status,
            "degraded": degraded,
            "exit_code": result["exit_code"],
            "cmd": cmdText,
            "stdout": sanitizeForClient(result["stdout"], 8000),
            "stderr": sanitizeForClient(result["stderr"], 8000),
            "duration_ms": result["duration_ms"],
            "image": imageTag,
            "network": "none",
            "created_at": utcNowIso(),
        }
