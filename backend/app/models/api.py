"""API 响应模型，字段与 docs/design/openapi.yaml 保持一致。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None
    trace_id: str


class HealthData(BaseModel):
    status: str
    version: str
    server_time: str


class HealthResponse(BaseModel):
    data: HealthData
    trace_id: str


class EnvironmentState(BaseModel):
    status: str
    message: str | None = None


class Pagination(BaseModel):
    next_cursor: str | None = None
    has_more: bool


class SettingsData(BaseModel):
    max_retry_rounds: int
    max_context_files: int
    clone_timeout_sec: int
    container_timeout_sec: int
    task_timeout_sec: int
    editable_fields: list[str]
    source: str


class SettingsResponse(BaseModel):
    data: SettingsData
    trace_id: str


class Draft(BaseModel):
    repo_url: str
    requirement: str
    updated_at: str


class DraftResponse(BaseModel):
    data: Draft
    trace_id: str


class LinkedItem(BaseModel):
    kind: str
    number: int
    url: str
    title: str
    state: str
    summary: str = ""
    comments_summary: str = ""
    comment_count: int = 0
    fetched_at: str | None = None


class TaskSummary(BaseModel):
    id: str
    session_id: str
    trace_id: str
    repo_url: str
    requirement: str
    status: str
    current_stage: str
    language: str | None = None
    linked_items: list[LinkedItem] = Field(default_factory=list)
    created_at: str
    started_at: str | None = None
    ended_at: str | None = None
    duration_ms: int | None = None
    last_message: str = ""
    last_event_id: int = 0


class SessionSummary(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    pinned: bool = False
    task_count: int
    chat_message_count: int = 0
    last_task_status: str | None = None
    running_task_id: str | None = None


class SessionDetail(SessionSummary):
    draft: Draft
    tasks: list[TaskSummary]


class SessionListResponse(BaseModel):
    data: list[SessionSummary]
    pagination: Pagination
    trace_id: str


class SessionDetailResponse(BaseModel):
    data: SessionDetail
    trace_id: str


class SystemStatusData(BaseModel):
    docker: EnvironmentState
    deepseek: EnvironmentState
    running_task: TaskSummary | None = None
    checked_at: str
    server_time: str
    version: str


class SystemStatusResponse(BaseModel):
    data: SystemStatusData
    trace_id: str


class StageState(BaseModel):
    stage: str
    status: str
    message: str = ""
    round: int | None = None
    started_at: str | None = None
    ended_at: str | None = None


class TaskCard(BaseModel):
    goal: str
    constraints: list[str] = Field(default_factory=list)
    acceptance: list[str] = Field(default_factory=list)
    read_only: bool = False


class ContextFile(BaseModel):
    path: str
    ranges: str
    role: str
    snippet: str | None = None


class ContextPack(BaseModel):
    files: list[ContextFile]
    call_graph: str
    test_files: list[str]
    git_log: str | None = None


class DiffFile(BaseModel):
    path: str
    additions: int
    deletions: int


class DiffRound(BaseModel):
    round: int
    raw: str
    files: list[DiffFile]


class Verification(BaseModel):
    round: int
    status: str
    degraded: bool
    exit_code: int
    cmd: str
    stdout: str = ""
    stderr: str = ""
    duration_ms: int
    image: str = ""
    network: str = ""
    created_at: str | None = None


class ReviewIssue(BaseModel):
    severity: str
    file: str
    line: int
    message: str
    suggestion: str | None = None


class Review(BaseModel):
    summary: str
    issues: list[ReviewIssue]
    created_at: str | None = None


class Failure(BaseModel):
    stage: str
    reason: str
    last_log: str | None = None
    at: str | None = None


class LogEntry(BaseModel):
    at: str
    stage: str
    level: str
    message: str


class TaskDetail(TaskSummary):
    config_snapshot: dict[str, int]
    stages: list[StageState]
    task_card: TaskCard | None = None
    context: ContextPack | None = None
    diffs: list[DiffRound]
    verifications: list[Verification]
    review: Review | None = None
    failure: Failure | None = None
    logs: list[LogEntry]
    logs_truncated: bool


class TaskDetailResponse(BaseModel):
    data: TaskDetail
    trace_id: str


class CreateTaskData(BaseModel):
    task_id: str
    session_id: str
    trace_id: str
    status: str
    current_stage: str
    event_url: str
    created_at: str


class CreateTaskResponse(BaseModel):
    data: CreateTaskData
    trace_id: str


class StopTaskData(BaseModel):
    task_id: str
    stop_requested: bool
    trace_id: str


class StopTaskResponse(BaseModel):
    data: StopTaskData
    trace_id: str


class RerunTaskData(BaseModel):
    source_task_id: str
    task_id: str
    session_id: str
    status: str
    current_stage: str
    event_url: str
    created_at: str


class RerunTaskResponse(BaseModel):
    data: RerunTaskData
    trace_id: str


class RepoLicense(BaseModel):
    spdx_id: str | None = None
    name: str | None = None


class RepoBranches(BaseModel):
    count: int | None = None
    approximate: bool = False
    default_branch: str | None = None
    note: str | None = None


class RepoOverview(BaseModel):
    repo_url: str
    full_name: str
    name: str
    owner: str
    description: str | None = None
    description_source: str | None = None
    summary: str | None = None
    summary_source: str | None = None
    note: str | None = None
    stars: int
    forks: int
    watchers: int = 0
    open_issues: int = 0
    branches: RepoBranches
    language: str | None = None
    license: RepoLicense | None = None
    topics: list[str] = Field(default_factory=list)
    updated_at: str | None = None
    pushed_at: str | None = None
    created_at: str | None = None
    archived: bool = False
    html_url: str
    fetched_at: str
    cached: bool = False


class RepoOverviewResponse(BaseModel):
    data: RepoOverview
    trace_id: str


class ProjectSummaryItem(BaseModel):
    id: str
    full_name: str
    display_name: str | None = None
    repo_url: str
    language: str | None = None
    stars: int = 0
    summary_source: str | None = None
    tagline: str | None = None
    pinned: bool = False
    created_at: str
    updated_at: str


class ProjectSummaryListResponse(BaseModel):
    data: list[ProjectSummaryItem]
    trace_id: str


class ProjectSummaryPinData(BaseModel):
    id: str
    pinned: bool


class ProjectSummaryPinResponse(BaseModel):
    data: ProjectSummaryPinData
    trace_id: str


class ProjectSummaryTitleData(BaseModel):
    id: str
    display_name: str


class ProjectSummaryTitleResponse(BaseModel):
    data: ProjectSummaryTitleData
    trace_id: str


class FavoriteItem(BaseModel):
    id: str
    full_name: str
    repo_url: str
    tagline: str | None = None
    language: str | None = None
    stars: int = 0
    cover_url: str | None = None
    created_at: str


class FavoriteListResponse(BaseModel):
    data: list[FavoriteItem]
    trace_id: str


class FavoriteResponse(BaseModel):
    data: FavoriteItem
    trace_id: str


class RecommendationItem(BaseModel):
    id: str
    full_name: str
    repo_url: str
    description: str | None = None
    intro: str = ""
    language: str | None = None
    stars: int = 0
    topics: list[str] = Field(default_factory=list)
    match_score: int
    match_reason: str


class RecommendationLanguageTag(BaseModel):
    name: str
    count: int


class RecommendationProfile(BaseModel):
    languages: list[RecommendationLanguageTag] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)


class RecommendationData(BaseModel):
    items: list[RecommendationItem] = Field(default_factory=list)
    profile: RecommendationProfile
    reason: str | None = None
    cached: bool = False
    generated_at: str


class RecommendationResponse(BaseModel):
    data: RecommendationData
    trace_id: str


class ProjectSummaryDetailResponse(BaseModel):
    data: RepoOverview
    trace_id: str


class AiChatAttachmentMeta(BaseModel):
    name: str
    kind: str
    size: int = 0


class AiChatMessage(BaseModel):
    id: str
    role: str
    content: str
    quotes: list[str] = Field(default_factory=list)
    attachments: list[AiChatAttachmentMeta] = Field(default_factory=list)
    sources: list[dict[str, Any]] = Field(default_factory=list)
    status: str = "done"
    error: str | None = None
    created_at: str


class AiChatHistoryData(BaseModel):
    repo: str
    conversation_id: str | None = None
    title: str | None = None
    model: str
    provider: str
    configured: bool
    messages: list[AiChatMessage]


class AiChatHistoryResponse(BaseModel):
    data: AiChatHistoryData
    trace_id: str


class AiChatConversation(BaseModel):
    id: str
    repo_slug: str
    repo_full_name: str
    title: str
    operator: str
    message_count: int = 0
    created_at: str
    updated_at: str


class AiChatGroup(BaseModel):
    repo_slug: str
    repo_full_name: str
    total: int
    last_modified: str
    records: list[AiChatConversation] = Field(default_factory=list)


class AiChatPagination(BaseModel):
    page: int
    page_size: int
    total: int
    total_pages: int


class AiChatConversationListData(BaseModel):
    mode: str
    items: list[AiChatConversation] = Field(default_factory=list)
    groups: list[AiChatGroup] = Field(default_factory=list)
    pagination: AiChatPagination


class AiChatConversationListResponse(BaseModel):
    data: AiChatConversationListData
    trace_id: str


class ChatAttachmentMeta(BaseModel):
    name: str
    kind: str
    size: int = 0
    data_url: str | None = None


class ChatMessage(BaseModel):
    id: str
    session_id: str
    role: str
    kind: str
    content: str
    task_id: str | None = None
    intent: str | None = None
    status: str | None = None
    task_type: str | None = None
    attachments: list[ChatAttachmentMeta] = Field(default_factory=list)
    # 联网搜索引用来源：仅问答消息可能非空
    sources: list[dict[str, Any]] = Field(default_factory=list)
    # 联网搜索元信息（provider / fetched_at / query），未联网时为 null
    search: dict[str, Any] | None = None
    created_at: str


class ChatMessageListResponse(BaseModel):
    data: list[ChatMessage]
    trace_id: str


class ChatSendData(BaseModel):
    user_message: ChatMessage
    assistant_message: ChatMessage
    intent: str
    task_id: str | None = None


class ChatSendResponse(BaseModel):
    data: ChatSendData
    trace_id: str


class SpeechTranscriptData(BaseModel):
    text: str


class SpeechTranscriptResponse(BaseModel):
    data: SpeechTranscriptData
    trace_id: str


class AttachmentData(BaseModel):
    """文档附件解析状态：uploading / parsing / done / failed。"""

    id: str
    session_id: str | None = None
    name: str
    kind: str
    size: int = 0
    status: str
    progress: int = 0
    text: str = ""
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None
    provider: str = ""
    created_at: str
    updated_at: str


class AttachmentResponse(BaseModel):
    data: AttachmentData
    trace_id: str
