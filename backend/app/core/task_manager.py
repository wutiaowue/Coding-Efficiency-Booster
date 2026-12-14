"""M2 任务编排：唯一任务状态所有者、重试、停止与终态。"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import suppress

from app.agents.coder import CoderAgent
from app.agents.context_builder import ContextBuilderAgent
from app.agents.reviewer import ReviewerAgent
from app.agents.verifier import UNSUPPORTED_MESSAGE, VerifierAgent
from app.config import SettingsService
from app.core.errors import StageFailure, conflict, environmentUnavailable
from app.core.events import TaskEventBus
from app.core.task_logging import TaskLogSink
from app.core.utils import newId, sanitizeForClient, utcNowIso
from app.services.docker import DockerService
from app.services.github import extractLinks, fetchLinkedItems, formatBackground
from app.services.llm import LlmClient, LlmError
from app.services.languages import detectLanguage, getProfile
from app.services.preflight import PreflightService
from app.services.repo import (
    cloneRepo,
    getDefaultBranch,
    getGitLog,
    resetWorkingTree,
    validateRepoUrl,
)
from app.services.workspace import WorkspaceService
from app.sessions.models import SessionRecord, TaskRecord
from app.sessions.store import SqliteStore

logger = logging.getLogger(__name__)


def parseReadOnly(value: object) -> bool:
    """只接受布尔值或明确的字符串真值，避免 bool('false') 误判。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return False


class TaskManager:
    def __init__(
        self,
        *,
        store: SqliteStore,
        settingsService: SettingsService,
        eventBus: TaskEventBus,
        logSink: TaskLogSink,
        preflight: PreflightService,
        workspace: WorkspaceService,
        contextBuilder: ContextBuilderAgent,
        coder: CoderAgent,
        verifier: VerifierAgent,
        reviewer: ReviewerAgent,
        dockerService: DockerService,
        llm: LlmClient,
    ) -> None:
        self._store = store
        self._settingsService = settingsService
        self._events = eventBus
        self._logs = logSink
        self._preflight = preflight
        self._workspace = workspace
        self._contextBuilder = contextBuilder
        self._coder = coder
        self._verifier = verifier
        self._reviewer = reviewer
        self._docker = dockerService
        self._llm = llm
        self._lock = asyncio.Lock()
        # 运行中任务的活对象引用：store 每次查询都会重建 TaskRecord（asyncio_task/process 等
        # 仅进程内字段不在库里），取消必须作用在 createTask 时创建的这个对象上。
        self._activeTasks: dict[str, TaskRecord] = {}

    # ---------- 对外操作 ----------

    async def createTask(self, sessionId: str, repoUrl: str, requirement: str) -> TaskRecord:
        normalizedUrl = validateRepoUrl(repoUrl)
        async with self._lock:
            session = self._store.requireSession(sessionId)
            self._assertNoRunningTask()
            self._assertSessionQuota(session)
            await self._assertModelConfigured()
            task = self._buildTask(sessionId, normalizedUrl, requirement)
            await self._store.addTask(sessionId, task)
            self._activeTasks[task.id] = task
            task.asyncio_task = asyncio.create_task(self._runTaskSafely(task))
            return task

    async def rerunTask(self, sourceTaskId: str) -> tuple[TaskRecord, TaskRecord]:
        async with self._lock:
            source = self._store.requireTask(sourceTaskId)
            if source.status not in {"failed", "stopped"}:
                raise conflict(
                    "TASK_NOT_RERUNNABLE",
                    "仅失败或已停止的任务可以重新运行",
                    {"task_id": source.id, "status": source.status},
                )
            session = self._store.requireSession(source.session_id)
            self._assertNoRunningTask()
            self._assertSessionQuota(session)
            await self._assertModelConfigured()
            task = self._buildTask(session.id, source.repo_url, source.requirement)
            await self._store.addTask(session.id, task)
            self._activeTasks[task.id] = task
            task.asyncio_task = asyncio.create_task(self._runTaskSafely(task))
            return source, task

    async def stopTask(self, taskId: str) -> TaskRecord:
        async with self._lock:
            task = self._activeTasks.get(taskId) or self._store.requireTask(taskId)
            if task.status != "running":
                raise conflict(
                    "TASK_NOT_RUNNING",
                    "任务不在运行中，无法停止",
                    {"task_id": task.id, "status": task.status},
                )
            task.stop_requested = True
            if task.process is not None:
                try:
                    task.process.kill()
                except Exception:
                    pass
            await self._docker.killTaskContainers(list(task.containers))
            if task.asyncio_task is not None:
                task.asyncio_task.cancel()
            return task

    async def deleteSession(self, sessionId: str, cancelRunning: bool) -> None:
        async with self._lock:
            session = self._store.requireSession(sessionId)
            taskIds = list(session.task_ids)
            runningTasks = []
            for taskId in taskIds:
                task = self._activeTasks.get(taskId) or self._store.getTask(taskId)
                if task is not None and task.status == "running":
                    runningTasks.append(task)
            if runningTasks and not cancelRunning:
                raise conflict(
                    "SESSION_HAS_RUNNING_TASK",
                    "会话中存在运行中的任务，需显式允许取消后删除",
                    {"task_id": runningTasks[0].id, "session_id": sessionId},
                )
            for task in runningTasks:
                task.stop_requested = True
                if task.process is not None:
                    try:
                        task.process.kill()
                    except Exception:
                        pass
                await self._docker.killTaskContainers(list(task.containers))
                if task.asyncio_task is not None:
                    task.asyncio_task.cancel()
            pending = [task.asyncio_task for task in runningTasks if task.asyncio_task is not None]
            if pending:
                try:
                    await asyncio.wait_for(
                        asyncio.gather(*pending, return_exceptions=True), timeout=10
                    )
                except asyncio.TimeoutError:
                    logger.warning("取消运行任务超时：session=%s", sessionId)

            await self._store.deleteSession(sessionId)
            for taskId in taskIds:
                self._events.dropTask(taskId)
            # 依赖镜像按内容指纹复用，这里只做 LRU 清理，避免每次任务都重新下载依赖
            await self._docker.pruneDepsImages(4)
            await asyncio.to_thread(self._workspace.cleanupTasks, taskIds)

    # ---------- 内部：校验与构造 ----------

    def _assertNoRunningTask(self) -> None:
        running = self._store.findRunningTask()
        if running is not None:
            raise conflict(
                "TASK_ALREADY_RUNNING",
                "已有任务正在运行",
                {"task_id": running.id, "session_id": running.session_id},
            )

    def _assertSessionQuota(self, session: SessionRecord) -> None:
        limit = self._settingsService.appSettings.max_tasks_per_session
        if len(session.task_ids) >= limit:
            raise conflict(
                "SESSION_TASK_LIMIT_REACHED",
                f"会话任务数已达上限（{limit}）",
                {"session_id": session.id, "limit": limit},
            )

    async def _assertModelConfigured(self) -> None:
        states = await self._preflight.check()
        deepseekStatus = str(states["deepseek"]["status"])
        if deepseekStatus != "configured":
            raise environmentUnavailable(str(states["docker"]["status"]), deepseekStatus)

    def _buildTask(self, sessionId: str, repoUrl: str, requirement: str) -> TaskRecord:
        return TaskRecord(
            id=newId("task"),
            session_id=sessionId,
            trace_id=newId("trc"),
            repo_url=repoUrl,
            requirement=requirement,
            config_snapshot=self._settingsService.getSnapshot(),
            created_at=utcNowIso(),
        )

    # ---------- 内部：执行 ----------

    async def _runTaskSafely(self, task: TaskRecord) -> None:
        task.started_at = utcNowIso()
        task.started_monotonic = time.monotonic()
        self._store.saveTask(task)
        timeoutSec = int(task.config_snapshot["task_timeout_sec"])
        executeTask = asyncio.create_task(self._execute(task))
        try:
            while True:
                buildCredit = task.build_elapsed_seconds
                if task.build_in_progress_since is not None:
                    buildCredit += max(0.0, time.monotonic() - task.build_in_progress_since)
                activeElapsed = time.monotonic() - task.started_monotonic - buildCredit
                remaining = timeoutSec - activeElapsed
                if remaining <= 0:
                    if executeTask.done():
                        executeTask.result()
                        break
                    raise asyncio.TimeoutError
                done, _ = await asyncio.wait({executeTask}, timeout=min(remaining, 0.5))
                if executeTask in done:
                    executeTask.result()
                    break
        except asyncio.CancelledError:
            executeTask.cancel()
            with suppress(asyncio.CancelledError):
                await executeTask
            self._markStopped(task)
        except asyncio.TimeoutError:
            executeTask.cancel()
            with suppress(asyncio.CancelledError):
                await executeTask
            self._markFailed(
                task,
                task.current_stage,
                f"任务执行超时（有效时长 {timeoutSec}s；镜像构建时间不计入）",
                None,
            )
        except StageFailure as exc:
            self._markFailed(task, exc.stage, exc.reason, exc.lastLog)
        except LlmError as exc:
            self._markFailed(task, task.current_stage, str(exc), None)
        except Exception:
            logger.exception("任务执行出现未预期异常：task=%s", task.id)
            self._markFailed(task, task.current_stage, "任务执行出现未预期错误", None)
        finally:
            if not executeTask.done():
                executeTask.cancel()
                with suppress(asyncio.CancelledError):
                    await executeTask
            if task.image_tag:
                # 镜像按依赖内容指纹命名并复用，任务结束只做 LRU 清理
                await self._docker.pruneDepsImages(4)
                task.image_tag = None
            task.asyncio_task = None
            self._activeTasks.pop(task.id, None)
            await self._store.touchSession(task.session_id)

    async def _execute(self, task: TaskRecord) -> None:
        await self._cloneStage(task)
        await self._planStage(task)
        await self._contextStage(task)
        if task.task_card and task.task_card.get("read_only"):
            await self._readOnlyReview(task)
        else:
            await self._codeAndVerify(task)
            await self._reviewStage(task)
        self._markDone(task)

    async def _cloneStage(self, task: TaskRecord) -> None:
        timeoutSec = int(task.config_snapshot["clone_timeout_sec"])
        self._startStage(task, "cloning", "克隆仓库中")
        self._workspace.prepareTaskDir(task.id)
        repoDir = self._workspace.repoDir(task.id)
        task.workdir = repoDir.parent
        await cloneRepo(task.repo_url, repoDir, timeoutSec, task)
        task.branch = await getDefaultBranch(repoDir)
        detected = detectLanguage(repoDir)
        if detected is None:
            raise StageFailure("cloning", UNSUPPORTED_MESSAGE)
        task.language = detected.profile.id
        self._logs.add(
            task,
            "info",
            "cloning",
            f"识别仓库主语言：{detected.profile.name}（依据 {detected.marker}）",
        )
        await self._readLinkedItems(task)
        self._finishStage(task, "cloning", f"仓库克隆完成（默认分支 {task.branch}）")

    async def _readLinkedItems(self, task: TaskRecord) -> None:
        """读取需求文本中的同仓 Issue/PR；任何失败都降级为日志，不阻塞任务。"""
        links, notes = extractLinks(task.requirement, task.repo_url)
        for note in notes:
            self._logs.add(task, "info", "cloning", f"TODO:DEGRADED: {note}")
        if not links:
            return
        settings = self._settingsService.appSettings
        try:
            items, failures = await asyncio.to_thread(
                fetchLinkedItems, links, settings.github_token, settings.github_api_timeout_sec
            )
        except Exception:
            logger.exception("Issue/PR 读取出现未预期异常：task=%s", task.id)
            items, failures = [], ["Issue/PR 读取出现未预期异常，已跳过"]
        for note in failures:
            self._logs.add(task, "info", "cloning", f"TODO:DEGRADED: {note}")
        if not items:
            return
        task.linked_items = items
        self._logs.add(
            task,
            "info",
            "cloning",
            "已读取关联 Issue/PR：" + "、".join(f"#{item['number']}" for item in items),
        )
        await asyncio.to_thread(self._store.saveTask, task)

    def _requirementWithBackground(self, task: TaskRecord) -> str:
        background = formatBackground(task.linked_items)
        if not background:
            return task.requirement
        return f"{task.requirement}\n\n关联 Issue/PR 背景：\n{background}"

    async def _planStage(self, task: TaskRecord) -> None:
        self._startStage(task, "planning", "解析需求，生成任务卡")
        from app.prompts.templates import PLANNER_SYSTEM, buildPlannerPrompt

        payload = await self._llm.completeJson(
            PLANNER_SYSTEM,
            buildPlannerPrompt(task.repo_url, self._requirementWithBackground(task)),
            maxTokens=1200,
        )
        goal = payload.get("goal")
        constraints = payload.get("constraints")
        acceptance = payload.get("acceptance")
        if not isinstance(goal, str) or not goal.strip():
            raise StageFailure("planning", "任务卡缺少目标（goal）")
        if not isinstance(constraints, list) or not isinstance(acceptance, list):
            raise StageFailure("planning", "任务卡格式不合法")
        constraintText = " ".join(str(item) for item in constraints)
        readOnly = parseReadOnly(payload.get("read_only"))
        if not readOnly and "不修改代码" in constraintText:
            readOnly = True
        task.task_card = {
            "goal": goal.strip(),
            "constraints": [str(item) for item in constraints][:8],
            "acceptance": [str(item) for item in acceptance][:8],
            "read_only": readOnly,
        }
        language = getProfile(task.language)
        if language is not None:
            task.task_card["constraints"].append(f"仓库主语言：{language.name}（{language.id}）")
        task.last_event_id = self._events.publish(
            task.id,
            "task_card",
            {
                "task_id": task.id,
                "trace_id": task.trace_id,
                "task_card": task.task_card,
                "at": utcNowIso(),
            },
        )
        if readOnly:
            self._logs.add(
                task, "info", "planning", "识别为只读审查任务：将跳过补丁生成与容器验证"
            )
        self._finishStage(task, "planning", "任务卡已生成")

    async def _contextStage(self, task: TaskRecord) -> None:
        self._startStage(task, "context", "定位相关文件与调用关系")
        repoDir = self._workspace.repoDir(task.id)
        gitLog = await getGitLog(repoDir)
        pack, degradedNote = await self._contextBuilder.build(
            repoDir,
            self._requirementWithBackground(task),
            gitLog,
            int(task.config_snapshot["max_context_files"]),
            getProfile(task.language),
        )
        task.context = pack
        task.last_event_id = self._events.publish(
            task.id,
            "context",
            {
                "task_id": task.id,
                "trace_id": task.trace_id,
                "context": pack,
                "at": utcNowIso(),
            },
        )
        if degradedNote:
            self._logs.add(task, "info", "context", degradedNote)
        fileCount = len(pack.get("files") or [])
        self._finishStage(task, "context", f"上下文构建完成，共 {fileCount} 个文件")

    async def _codeAndVerify(self, task: TaskRecord) -> None:
        repoDir = self._workspace.repoDir(task.id)
        maxRounds = int(task.config_snapshot["max_retry_rounds"])
        previousFailure: str | None = None

        self._startStage(task, "coding", "准备验证镜像与基线测试", 1)

        def prepareLog(level: str, message: str) -> None:
            self._logs.add(task, level, "coding", message)

        prepared = await self._verifier.prepare(task, repoDir, prepareLog)
        if prepared.get("status") == "INFRA_ERROR":
            task.setStage("coding", "failed", "基线验证环境异常")
            raise StageFailure(
                "verifying",
                "基线验证环境异常（INFRA_ERROR），请修复 Docker 环境后重新运行",
                prepared.get("log") or prepared.get("message"),
            )
        self._logs.add(
            task, "ok", "coding", f"基线验证准备完成（{task.baseline_status or 'PASS'}）"
        )

        for roundNo in range(1, maxRounds + 1):
            self._startStage(task, "coding", f"Coder 第 {roundNo} 轮生成 diff", roundNo)
            await resetWorkingTree(repoDir, task)
            diffRound = await self._coder.generate(task, repoDir, roundNo, previousFailure)
            task.diffs.append(diffRound)
            task.last_event_id = self._events.publish(
                task.id,
                "diff",
                {
                    "task_id": task.id,
                    "trace_id": task.trace_id,
                    "round": roundNo,
                    "files": diffRound["files"],
                    "at": utcNowIso(),
                },
            )
            self._logs.add(task, "ok", "coding", f"第 {roundNo} 轮 diff 已生成并应用")
            self._finishStage(task, "coding", f"第 {roundNo} 轮 diff 已应用")

            self._startStage(task, "verifying", f"第 {roundNo} 轮容器验证", roundNo)

            def logCallback(level: str, message: str) -> None:
                self._logs.add(task, level, "verifying", message)

            verification = await self._verifier.verify(task, repoDir, roundNo, logCallback)
            logDetail = verification.pop("log", None)
            task.verifications.append(verification)
            task.last_event_id = self._events.publish(
                task.id,
                "verify",
                {
                    "task_id": task.id,
                    "trace_id": task.trace_id,
                    "verification": verification,
                    "at": utcNowIso(),
                },
            )

            status = verification["status"]
            if status == "PASS":
                self._finishStage(task, "verifying", f"第 {roundNo} 轮验证通过")
                return

            lastLog = verification.get("stderr") or verification.get("stdout") or logDetail
            if status == "INFRA_ERROR":
                raise StageFailure(
                    "verifying",
                    "验证环境异常（INFRA_ERROR），请修复 Docker 环境后重新运行",
                    sanitizeForClient(lastLog, 4000),
                )

            previousFailure = sanitizeForClient(
                (verification.get("stderr") or "") + "\n" + (verification.get("stdout") or ""),
                6000,
            )
            if roundNo >= maxRounds:
                raise StageFailure(
                    "verifying",
                    f"验证失败，已达最大重试轮次（{maxRounds}）",
                    previousFailure,
                )
            task.setStage("verifying", "retry", f"第 {roundNo} 轮验证失败，回传 Coder 重试", roundNo)
            self._emitStage(task, "verifying", "retry", f"第 {roundNo} 轮验证失败，准备重试", roundNo)
            self._logs.add(task, "err", "verifying", f"第 {roundNo} 轮验证失败，准备进入下一轮")
            self._store.saveTask(task)

    async def _readOnlyReview(self, task: TaskRecord) -> None:
        skipMessage = "只读审查模式：已跳过"
        for stage in ("coding", "verifying"):
            task.setStage(stage, "skipped", skipMessage)
            self._emitStage(task, stage, "skipped", skipMessage, None)
        self._store.saveTask(task)
        self._logs.add(
            task, "info", "reviewing", "只读审查模式：跳过补丁生成与容器验证"
        )

        self._startStage(task, "reviewing", "执行只读代码审查")
        review = await self._reviewer.reviewReadOnly(task)
        task.review = review
        task.last_event_id = self._events.publish(
            task.id,
            "review",
            {
                "task_id": task.id,
                "trace_id": task.trace_id,
                "review": review,
                "at": utcNowIso(),
            },
        )
        self._finishStage(task, "reviewing", "只读代码审查完成")

    async def _reviewStage(self, task: TaskRecord) -> None:
        self._startStage(task, "reviewing", "执行语义审查")
        review = await self._reviewer.review(task)
        task.review = review
        task.last_event_id = self._events.publish(
            task.id,
            "review",
            {
                "task_id": task.id,
                "trace_id": task.trace_id,
                "review": review,
                "at": utcNowIso(),
            },
        )
        self._finishStage(task, "reviewing", "语义审查完成")

    # ---------- 内部：状态与事件 ----------

    def _startStage(self, task: TaskRecord, stage: str, message: str, roundNo: int | None = None) -> None:
        task.current_stage = stage
        task.setStage(stage, "running", message, roundNo)
        self._emitStage(task, stage, "running", message, roundNo)
        self._logs.add(task, "info", stage, message)
        self._store.saveTask(task)

    def _finishStage(self, task: TaskRecord, stage: str, message: str) -> None:
        task.setStage(stage, "done", message)
        self._emitStage(task, stage, "done", message, None)
        self._logs.add(task, "ok", stage, message)
        self._store.saveTask(task)

    def _emitStage(
        self, task: TaskRecord, stage: str, status: str, message: str, roundNo: int | None
    ) -> None:
        task.last_event_id = self._events.publish(
            task.id,
            "stage",
            {
                "task_id": task.id,
                "trace_id": task.trace_id,
                "stage": stage,
                "status": status,
                "message": message,
                "round": roundNo,
                "at": utcNowIso(),
            },
        )

    def _finishMeta(self, task: TaskRecord) -> None:
        task.ended_at = utcNowIso()
        task.duration_ms = int((time.monotonic() - task.started_monotonic) * 1000)

    def _markDone(self, task: TaskRecord) -> None:
        task.status = "done"
        task.current_stage = "done"
        task.setStage("done", "done", "任务完成")
        if task.task_card and task.task_card.get("read_only"):
            task.last_message = "只读审查完成，可查看审查意见"
        else:
            task.last_message = "任务完成，可查看 diff、验证结果与审查意见"
        self._finishMeta(task)
        self._logs.add(task, "ok", "done", task.last_message)
        task.last_event_id = self._events.publish(
            task.id,
            "task_done",
            {
                "task_id": task.id,
                "trace_id": task.trace_id,
                "duration_ms": task.duration_ms,
                "at": utcNowIso(),
            },
        )
        self._store.saveTask(task)

    def _markFailed(
        self, task: TaskRecord, stage: str, reason: str, lastLog: str | None
    ) -> None:
        if task.status == "stopped":
            return
        task.status = "failed"
        task.current_stage = stage
        task.failure = {
            "stage": stage,
            "reason": reason,
            "last_log": sanitizeForClient(lastLog, 4000) or None,
            "at": utcNowIso(),
        }
        task.setStage(stage, "failed", reason)
        task.last_message = reason
        self._finishMeta(task)
        self._logs.add(task, "err", stage, reason)
        task.last_event_id = self._events.publish(
            task.id,
            "task_failed",
            {
                "task_id": task.id,
                "trace_id": task.trace_id,
                "stage": stage,
                "reason": reason,
                "last_log": task.failure["last_log"],
                "at": utcNowIso(),
            },
        )
        self._store.saveTask(task)

    def _markStopped(self, task: TaskRecord) -> None:
        task.status = "stopped"
        task.setStage(task.current_stage, "stopped", "任务已停止")
        task.last_message = "任务已停止，已保留中间结果与日志"
        self._finishMeta(task)
        self._logs.add(task, "info", task.current_stage, task.last_message)
        task.last_event_id = self._events.publish(
            task.id,
            "task_stopped",
            {
                "task_id": task.id,
                "trace_id": task.trace_id,
                "stage": task.current_stage,
                "at": utcNowIso(),
            },
        )
        self._store.saveTask(task)
