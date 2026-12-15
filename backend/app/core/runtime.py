"""进程内运行时组装。"""

from __future__ import annotations

from dataclasses import dataclass

from app.agents.coder import CoderAgent
from app.agents.context_builder import ContextBuilderAgent
from app.agents.reviewer import ReviewerAgent
from app.agents.verifier import VerifierAgent
from app.config import LOOPBACK_HOSTS, AppSettings, SettingsService
from app.core.events import TaskEventBus
from app.core.task_logging import TaskLogSink
from app.core.task_manager import TaskManager
from app.services.docker import DockerService
from app.services.attachments import AttachmentService
from app.services.ai_chat import AiChatService
from app.services.llm import LlmClient
from app.services.preflight import PreflightService
from app.services.recommendation import RecommendationService
from app.services.repo_overview import RepoOverviewService
from app.services.speech import SpeechService
from app.services.speech_local import LocalSpeechService
from app.services.summary_llm import SummaryClient
from app.services.workbench_chat import WorkbenchChatService
from app.services.web_search import WebSearchService
from app.services.workspace import WorkspaceService
from app.sessions.store import SqliteStore


@dataclass
class Runtime:
    settings: AppSettings
    settingsService: SettingsService
    store: SqliteStore
    events: TaskEventBus
    logs: TaskLogSink
    preflight: PreflightService
    workspace: WorkspaceService
    repoOverview: RepoOverviewService
    recommendation: RecommendationService
    docker: DockerService
    llm: LlmClient
    aiChat: AiChatService
    contextBuilder: ContextBuilderAgent
    coder: CoderAgent
    verifier: VerifierAgent
    reviewer: ReviewerAgent
    taskManager: TaskManager
    workbenchChat: WorkbenchChatService
    speech: SpeechService
    speechLocal: LocalSpeechService
    attachments: AttachmentService
    webSearch: WebSearchService


def validateStartup(settings: AppSettings) -> None:
    if settings.app_host.strip().lower() not in LOOPBACK_HOSTS:
        raise RuntimeError(
            f"安全约束：APP_HOST={settings.app_host} 不是回环地址；首版仅允许 127.0.0.1/localhost/::1"
        )
    if not settings.deepseek_api_key.strip():
        raise RuntimeError(
            "缺少必要配置 DEEPSEEK_API_KEY；请在 backend/.env 中填写后重启服务"
        )


def buildRuntime(settings: AppSettings) -> Runtime:
    store = SqliteStore(
        settings.dbPath,
        maxTasksPerSession=settings.max_tasks_per_session,
        maxLogsPerTask=settings.max_logs_per_task,
        maxEventsPerTask=settings.max_events_per_task,
    )
    settingsService = SettingsService(settings, store)
    eventBus = TaskEventBus(store)
    logSink = TaskLogSink(eventBus, settings.max_logs_per_task, store)
    preflight = PreflightService(settings)
    workspace = WorkspaceService(settings.workspacePath)
    llm = LlmClient(settings)
    summaryClient = SummaryClient(settings)
    repoOverview = RepoOverviewService(
        token=settings.github_token,
        timeoutSec=settings.github_api_timeout_sec,
        cacheTtlSec=settings.repo_overview_cache_ttl_sec,
        summaryClient=summaryClient,
        summaryTtlSec=settings.repo_overview_description_ttl_sec,
    )
    dockerService = DockerService(settings)
    aiChat = AiChatService(settings)
    recommendation = RecommendationService(
        store,
        token=settings.github_token,
        timeoutSec=settings.github_api_timeout_sec,
        cacheTtlSec=settings.recommend_cache_ttl_sec,
        queryLimit=settings.recommend_query_limit,
    )

    contextBuilder = ContextBuilderAgent(llm)
    coder = CoderAgent(llm)
    verifier = VerifierAgent(dockerService, settings)
    reviewer = ReviewerAgent(llm)
    taskManager = TaskManager(
        store=store,
        settingsService=settingsService,
        eventBus=eventBus,
        logSink=logSink,
        preflight=preflight,
        workspace=workspace,
        contextBuilder=contextBuilder,
        coder=coder,
        verifier=verifier,
        reviewer=reviewer,
        dockerService=dockerService,
        llm=llm,
    )
    webSearch = WebSearchService(settings)
    workbenchChat = WorkbenchChatService(
        store=store, taskManager=taskManager, llm=llm, webSearch=webSearch
    )
    speech = SpeechService(settings)
    speechLocal = LocalSpeechService(settings)
    attachments = AttachmentService(store=store, settings=settings)
    return Runtime(
        settings=settings,
        settingsService=settingsService,
        store=store,
        events=eventBus,
        logs=logSink,
        preflight=preflight,
        workspace=workspace,
        repoOverview=repoOverview,
        recommendation=recommendation,
        docker=dockerService,
        llm=llm,
        aiChat=aiChat,
        contextBuilder=contextBuilder,
        coder=coder,
        verifier=verifier,
        reviewer=reviewer,
        taskManager=taskManager,
        workbenchChat=workbenchChat,
        speech=speech,
        speechLocal=speechLocal,
        attachments=attachments,
        webSearch=webSearch,
    )
