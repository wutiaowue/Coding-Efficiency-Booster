"""SQLite 连接与表结构定义。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    draft_json TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS session_tasks (
    session_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    PRIMARY KEY (session_id, task_id)
);

CREATE INDEX IF NOT EXISTS idx_session_tasks_session
    ON session_tasks (session_id, position DESC);

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    repo_url TEXT NOT NULL,
    requirement TEXT NOT NULL,
    config_json TEXT NOT NULL,
    language TEXT,
    status TEXT NOT NULL,
    current_stage TEXT NOT NULL,
    created_at TEXT NOT NULL,
    started_at TEXT,
    ended_at TEXT,
    duration_ms INTEGER,
    last_message TEXT NOT NULL DEFAULT '',
    last_event_id INTEGER NOT NULL DEFAULT 0,
    stages_json TEXT NOT NULL,
    task_card_json TEXT,
    context_json TEXT,
    diffs_json TEXT NOT NULL,
    verifications_json TEXT NOT NULL,
    review_json TEXT,
    failure_json TEXT,
    linked_items_json TEXT NOT NULL DEFAULT '[]',
    logs_truncated INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_tasks_session ON tasks (session_id);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks (status);

CREATE TABLE IF NOT EXISTS task_logs (
    task_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    at TEXT NOT NULL,
    stage TEXT NOT NULL,
    level TEXT NOT NULL,
    message TEXT NOT NULL,
    PRIMARY KEY (task_id, seq)
);

CREATE TABLE IF NOT EXISTS task_events (
    task_id TEXT NOT NULL,
    event_id INTEGER NOT NULL,
    type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (task_id, event_id)
);

CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_summaries (
    id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    repo_url TEXT NOT NULL,
    language TEXT,
    stars INTEGER NOT NULL DEFAULT 0,
    summary_source TEXT,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    display_name TEXT
);

CREATE INDEX IF NOT EXISTS idx_project_summaries_updated
    ON project_summaries (updated_at DESC);

CREATE TABLE IF NOT EXISTS ai_messages (
    id TEXT PRIMARY KEY,
    repo_slug TEXT NOT NULL,
    repo_full_name TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    quotes_json TEXT NOT NULL DEFAULT '[]',
    attachments_json TEXT NOT NULL DEFAULT '[]',
    sources_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'done',
    error TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ai_messages_repo
    ON ai_messages (repo_slug, created_at);

CREATE TABLE IF NOT EXISTS ai_conversations (
    id TEXT PRIMARY KEY,
    repo_slug TEXT NOT NULL,
    repo_full_name TEXT NOT NULL,
    title TEXT NOT NULL,
    operator TEXT NOT NULL,
    message_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ai_conversations_updated
    ON ai_conversations (updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_ai_conversations_repo
    ON ai_conversations (repo_slug, updated_at DESC);

CREATE TABLE IF NOT EXISTS chat_messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    kind TEXT NOT NULL,
    content TEXT NOT NULL,
    task_id TEXT,
    intent TEXT,
    meta_json TEXT NOT NULL DEFAULT '{}',
    attachments_json TEXT NOT NULL DEFAULT '[]',
    sources_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chat_messages_session
    ON chat_messages (session_id, created_at);

CREATE TABLE IF NOT EXISTS project_favorites (
    id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    repo_url TEXT NOT NULL,
    tagline TEXT,
    language TEXT,
    stars INTEGER NOT NULL DEFAULT 0,
    cover_url TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_project_favorites_created
    ON project_favorites (created_at DESC);

CREATE TABLE IF NOT EXISTS attachments (
    id TEXT PRIMARY KEY,
    session_id TEXT,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0,
    text TEXT NOT NULL DEFAULT '',
    blocks_json TEXT NOT NULL DEFAULT '[]',
    error TEXT,
    provider TEXT NOT NULL DEFAULT '',
    remote_task_id TEXT,
    remote_batch_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_attachments_session
    ON attachments (session_id, created_at);
"""


def _ensureColumns(connection: sqlite3.Connection) -> None:
    """为历史库补齐新增列（SQLite 不支持 IF NOT EXISTS 加列）。"""
    taskColumns = {row[1] for row in connection.execute("PRAGMA table_info(tasks)")}
    if "language" not in taskColumns:
        connection.execute("ALTER TABLE tasks ADD COLUMN language TEXT")
        connection.commit()
    if "linked_items_json" not in taskColumns:
        connection.execute(
            "ALTER TABLE tasks ADD COLUMN linked_items_json TEXT NOT NULL DEFAULT '[]'"
        )
        connection.commit()
    messageColumns = {row[1] for row in connection.execute("PRAGMA table_info(ai_messages)")}
    if "conversation_id" not in messageColumns:
        connection.execute("ALTER TABLE ai_messages ADD COLUMN conversation_id TEXT")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_ai_messages_conversation"
            " ON ai_messages (conversation_id, created_at)"
        )
        connection.commit()
    # 置顶字段：会话列表与项目总结历史都支持置顶
    sessionColumns = {row[1] for row in connection.execute("PRAGMA table_info(sessions)")}
    if "pinned" not in sessionColumns:
        connection.execute(
            "ALTER TABLE sessions ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0"
        )
        connection.commit()
    summaryColumns = {
        row[1] for row in connection.execute("PRAGMA table_info(project_summaries)")
    }
    if "pinned" not in summaryColumns:
        connection.execute(
            "ALTER TABLE project_summaries ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0"
        )
        connection.commit()
    if "display_name" not in summaryColumns:
        connection.execute("ALTER TABLE project_summaries ADD COLUMN display_name TEXT")
        connection.commit()
    chatColumns = {row[1] for row in connection.execute("PRAGMA table_info(chat_messages)")}
    if "attachments_json" not in chatColumns:
        connection.execute(
            "ALTER TABLE chat_messages ADD COLUMN attachments_json TEXT NOT NULL DEFAULT '[]'"
        )
        connection.commit()
    # 联网搜索引用来源：问答消息与 AI 对话消息都需持久化，刷新后仍可展示
    if "sources_json" not in chatColumns:
        connection.execute(
            "ALTER TABLE chat_messages ADD COLUMN sources_json TEXT NOT NULL DEFAULT '[]'"
        )
        connection.commit()
    if "sources_json" not in messageColumns:
        connection.execute(
            "ALTER TABLE ai_messages ADD COLUMN sources_json TEXT NOT NULL DEFAULT '[]'"
        )
        connection.commit()


def connectDb(dbPath: Path) -> sqlite3.Connection:
    """建立连接并确保表结构存在；WAL 模式兼顾读写并发与写入成本。"""
    dbPath.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(dbPath), check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.execute("PRAGMA busy_timeout=5000")
    connection.executescript(SCHEMA_SQL)
    _ensureColumns(connection)
    connection.commit()
    return connection
