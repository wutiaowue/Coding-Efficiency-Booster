"""M5 容器验证 Agent：基线测试 + 补丁验证（按语言适配）。"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Callable

from app.config import AppSettings
from app.core.utils import sanitizeForClient, utcNowIso
from app.services.docker import DockerInfraError, DockerService, makeInfraVerification
from app.services.languages import (
    LanguageProfile,
    dependencyImageTag,
    detectLanguage,
    getProfile,
)
from app.services.search import iterSourceFiles
from app.sessions.models import TaskRecord

LogCallback = Callable[[str, str], None]

FAILED_PATTERN = re.compile(r"^FAILED\s+(\S+)", re.MULTILINE)
ERROR_PATTERN = re.compile(r"^ERROR\s+(\S+)", re.MULTILINE)

UNSUPPORTED_MESSAGE = (
    "UNSUPPORTED_LANGUAGE: 未识别到支持的语言构建文件"
    "（支持 pom.xml / build.gradle / package.json / go.mod / pyproject.toml / requirements.txt）"
)


def parseFailures(output: str) -> set[str]:
    """从 pytest 输出中提取失败用例标识。"""
    return {match.group(1) for match in FAILED_PATTERN.finditer(output or "")}


def parseErrors(output: str) -> set[str]:
    """从 pytest 输出中提取收集/环境错误，这类错误不能作为基线噪声忽略。"""
    return {match.group(1) for match in ERROR_PATTERN.finditer(output or "")}


def _finishBuildCredit(task: TaskRecord) -> None:
    if task.build_in_progress_since is None:
        return
    task.build_elapsed_seconds += max(0.0, time.monotonic() - task.build_in_progress_since)
    task.build_in_progress_since = None


class VerifierAgent:
    def __init__(self, dockerService: DockerService, settings: AppSettings) -> None:
        self._docker = dockerService
        self._settings = settings

    def _profileFor(self, task: TaskRecord, repoDir: Path) -> LanguageProfile | None:
        profile = getProfile(task.language)
        if profile is not None:
            return profile
        detected = detectLanguage(repoDir)
        return detected.profile if detected is not None else None

    async def prepare(
        self, task: TaskRecord, repoDir: Path, log: LogCallback
    ) -> dict:
        """构建镜像、探测测试命令并运行一次基线测试。"""
        if task.baseline_collected:
            return {
                "status": task.baseline_status or "PASS",
                "degraded": task.baseline_degraded,
            }

        profile = self._profileFor(task, repoDir)
        if profile is None:
            log("err", UNSUPPORTED_MESSAGE)
            return {"status": "UNSUPPORTED_LANGUAGE", "message": UNSUPPORTED_MESSAGE}

        containerTimeout = int(task.config_snapshot["container_timeout_sec"])
        image = profile.image(self._settings)
        imageTag = task.image_tag
        if not imageTag:
            dockerfile = profile.dockerfile(image)
            tag = dependencyImageTag(profile, repoDir, dockerfile)
            log("info", f"准备验证镜像（语言：{profile.name}，基础镜像：{image}）")
            task.build_in_progress_since = time.monotonic()
            try:
                imageTag, reused = await self._docker.ensureDepsImage(
                    tag, repoDir, containerTimeout, dockerfile
                )
                task.image_tag = imageTag
                if reused:
                    log("ok", "复用已预置的依赖镜像（跳过构建，直接使用镜像内的依赖缓存）")
                else:
                    log("ok", "依赖镜像构建完成")
            except DockerInfraError as exc:
                log("err", f"验证环境异常：{exc.message}")
                task.baseline_collected = True
                task.baseline_status = "INFRA_ERROR"
                return {"status": "INFRA_ERROR", "message": exc.message, "log": exc.log}
            finally:
                _finishBuildCredit(task)
        else:
            log("info", "复用任务依赖镜像")

        plan = await self._selectPlan(task, repoDir, profile, imageTag)
        if plan is None:
            task.test_kind = profile.staticPlan().kind
            task.test_cmd = list(profile.staticPlan().command)
            task.test_cmd_text = profile.staticPlan().text
            task.baseline_collected = True
            task.baseline_status = "PASS"
            task.baseline_degraded = True
            task.baseline_comparable = False
            log("info", "TODO:DEGRADED: 未探测到测试命令，后续使用静态检查")
            return {"status": "PASS", "degraded": True}

        task.test_kind = plan.kind
        task.test_cmd = list(plan.command)
        task.test_cmd_text = plan.text
        task.baseline_comparable = plan.comparable

        log(
            "info",
            f"运行基线测试：{task.test_cmd_text}（network=none，超时 {containerTimeout}s）",
        )
        try:
            result = await self._docker.runCommand(
                imageTag,
                task.test_cmd,
                repoDir,
                containerTimeout,
                onContainer=task.containers.add,
            )
        except DockerInfraError as exc:
            log("err", f"验证环境异常：{exc.message}")
            task.baseline_collected = True
            task.baseline_status = "INFRA_ERROR"
            return {"status": "INFRA_ERROR", "message": exc.message, "log": exc.log}

        exitCode = int(result["exit_code"])
        failures = parseFailures(result["stdout"])
        errors = parseErrors(result["stdout"])
        if task.test_kind == "pytest" and exitCode == 5 and not failures and not errors:
            # pytest 未收集到测试用例，降级为静态检查
            static = profile.staticPlan()
            task.test_kind = static.kind
            task.test_cmd = list(static.command)
            task.test_cmd_text = static.text
            task.baseline_collected = True
            task.baseline_status = "PASS"
            task.baseline_degraded = True
            task.baseline_comparable = False
            log("info", "TODO:DEGRADED: pytest 未收集到测试用例，降级为静态语法检查")
            return {"status": "PASS", "degraded": True}

        task.baseline_collected = True
        task.baseline_failures = failures
        task.baseline_status = "PASS" if exitCode == 0 else "FAIL"
        task.baseline_comparable = (
            task.test_kind == "pytest"
            and exitCode not in (2, 3, 4)
            and (exitCode == 0 or (bool(failures) and not errors))
        )
        task.baseline_degraded = False

        if exitCode == 0:
            log("ok", "基线测试通过")
        elif errors or not task.baseline_comparable:
            log(
                "err",
                "基线测试存在收集/环境错误，无法安全对比失败集合；补丁验证将按严格模式判定",
            )
            # Maven/Gradle 等工具把错误放在输出末尾，摘要取尾段更有诊断价值
            combined = ((result["stdout"] or "") + "\n" + (result["stderr"] or "")).strip()
            snippet = sanitizeForClient(combined[-2000:], 2000).strip()
            if snippet:
                log("err", "基线测试错误摘要：\n" + snippet)
        else:
            names = ", ".join(sorted(failures)[:8]) or "无法解析用例名"
            log(
                "err",
                f"基线测试失败 {len(failures)} 项（将作为环境基线，只有新增失败才判定补丁失败）：{names}",
            )
        return {
            "status": task.baseline_status,
            "degraded": False,
            "exit_code": exitCode,
            "stdout": sanitizeForClient(result["stdout"], 4000),
            "stderr": sanitizeForClient(result["stderr"], 4000),
        }

    async def _selectPlan(
        self, task: TaskRecord, repoDir: Path, profile: LanguageProfile, imageTag: str
    ):
        """选择可执行的测试方案；无测试文件或命令不可用返回 None。"""
        files = iterSourceFiles(repoDir, profile.sourceSuffixes)
        hasTests = any(profile.isTestFile(path) for path in files)
        if not hasTests:
            return None
        for plan in profile.testCandidates(repoDir):
            if plan.requires == "pytest" and not await self._docker.hasPytest(imageTag):
                continue
            return plan
        return None

    async def verify(
        self,
        task: TaskRecord,
        repoDir: Path,
        roundNo: int,
        log: LogCallback,
    ) -> dict:
        if not task.test_kind:
            prepared = await self.prepare(task, repoDir, log)
            if prepared.get("status") == "INFRA_ERROR":
                return makeInfraVerification(
                    roundNo,
                    "准备验证环境",
                    task.image_tag or "",
                    str(prepared.get("message") or "验证环境异常"),
                    prepared.get("log"),
                )
            if prepared.get("status") == "UNSUPPORTED_LANGUAGE":
                return makeInfraVerification(
                    roundNo,
                    "准备验证环境",
                    task.image_tag or "",
                    str(prepared.get("message") or UNSUPPORTED_MESSAGE),
                    None,
                )

        profile = self._profileFor(task, repoDir)
        static = profile.staticPlan() if profile is not None else None
        containerTimeout = int(task.config_snapshot["container_timeout_sec"])
        imageTag = task.image_tag or ""
        command = task.test_cmd or (list(static.command) if static else [])
        cmdText = task.test_cmd_text or (static.text if static else "")
        degraded = task.test_kind == "static"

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

        exitCode = int(result["exit_code"])
        stdout = result["stdout"]
        stderr = result["stderr"]
        failures = parseFailures(stdout)
        errors = parseErrors(stdout)
        status = "PASS" if exitCode == 0 else "FAIL"
        note = ""

        if exitCode != 0 and task.test_kind == "pytest" and task.baseline_comparable:
            if task.baseline_status == "FAIL" and not errors:
                newFailures = failures - task.baseline_failures
                if not newFailures and failures:
                    status = "PASS"
                    degraded = True
                    note = (
                        f"TODO:DEGRADED: 基线已有 {len(task.baseline_failures)} 个环境相关失败，"
                        "补丁未引入新失败"
                    )
                elif newFailures:
                    note = "新增失败用例：" + ", ".join(sorted(newFailures)[:8])

        if note:
            log("info" if status == "PASS" else "err", note)

        log(
            "ok" if status == "PASS" else "err",
            f"第 {roundNo} 轮验证结果：{status}（exit={exitCode}，耗时 {result['duration_ms']}ms）",
        )
        return {
            "round": roundNo,
            "status": status,
            "degraded": degraded,
            "exit_code": exitCode,
            "cmd": cmdText,
            "stdout": sanitizeForClient(stdout, 8000),
            "stderr": sanitizeForClient(stderr, 8000),
            "duration_ms": result["duration_ms"],
            "image": imageTag,
            "network": "none",
            "created_at": utcNowIso(),
        }
