import { escapeHtml, formatCount, formatTime } from "./utils/format.js?v=20261213-18";
import { renderMarkdown } from "./utils/markdown.js?v=20261213-18";

export { escapeHtml, formatTime };

const STAGE_LABELS = {
  cloning: "克隆",
  planning: "解析",
  context: "定位",
  coding: "生成",
  verifying: "验证",
  reviewing: "审查",
  done: "完成",
};
const STATUS_LABELS = {
  running: "运行中",
  done: "已完成",
  failed: "失败",
  stopped: "已停止",
};
const STAGE_STATUS_LABELS = {
  pending: "待执行",
  running: "进行中",
  done: "完成",
  failed: "失败",
  retry: "重试",
  stopped: "已停止",
  skipped: "已跳过",
};
const STAGES = ["cloning", "planning", "context", "coding", "verifying", "reviewing", "done"];

function short(text, max) {
  const value = String(text ?? "");
  return value.length > max ? `${value.slice(0, max)}…` : value;
}

export function formatDuration(ms) {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

export function statusLabel(status) {
  return STATUS_LABELS[status] || status;
}

export function normalizeTask(task) {
  return {
    id: task.id,
    session_id: task.session_id,
    trace_id: task.trace_id,
    repo_url: task.repo_url || "",
    requirement: task.requirement || "",
    status: task.status || "running",
    current_stage: task.current_stage || "cloning",
    created_at: task.created_at,
    started_at: task.started_at || null,
    ended_at: task.ended_at || null,
    duration_ms: task.duration_ms ?? null,
    last_message: task.last_message || "",
    last_event_id: task.last_event_id || 0,
    config_snapshot: task.config_snapshot || null,
    stages: Array.isArray(task.stages) ? task.stages : [],
    task_card: task.task_card || null,
    linked_items: Array.isArray(task.linked_items) ? task.linked_items : [],
    context: task.context || null,
    diffs: Array.isArray(task.diffs) ? task.diffs : [],
    verifications: Array.isArray(task.verifications) ? task.verifications : [],
    review: task.review || null,
    failure: task.failure || null,
    logs: Array.isArray(task.logs) ? task.logs : [],
    logs_truncated: Boolean(task.logs_truncated),
    _full: Boolean(task._full),
  };
}

export function renderEnvChips(system) {
  if (!system) {
    return '<span class="chip">环境检查中…</span>';
  }
  const docker = system.docker || { status: "unknown" };
  const deepseek = system.deepseek || { status: "not_configured" };
  const dockerOk = docker.status === "available";
  const deepseekOk = deepseek.status === "configured";
  const dockerText = dockerOk ? "Docker 可用" : "Docker 不可用";
  const deepseekText = deepseekOk ? "DeepSeek 已配置" : "DeepSeek 未配置";
  return [
    `<span class="chip ${dockerOk ? "ok" : "bad"}" title="${escapeHtml(docker.message || "")}">${dockerText}</span>`,
    `<span class="chip ${deepseekOk ? "ok" : "bad"}" title="${escapeHtml(deepseek.message || "")}">${deepseekText}</span>`,
    `<span class="chip">v${escapeHtml(system.version || "0.1.0")}</span>`,
  ].join("");
}

const SESSION_COLLAPSE_LIMIT = 6;

/** 置顶图钉图标：会话列表与历史总结记录共用 */
const PIN_ICON =
  '<svg viewBox="0 0 16 16" width="11" height="11" aria-hidden="true" focusable="false"><path d="M8 1.4a2.6 2.6 0 0 1 2.6 2.6v3.1l1.9 2.2v1.1H9.1l-.3 4.6H7.2l-.3-4.6H3.5V9.3l1.9-2.2V4A2.6 2.6 0 0 1 8 1.4z" fill="currentColor"/></svg>';

/** 会话条目「更多」三点按钮图标：水平排列 */
const MORE_ICON =
  '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"><circle cx="5" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="19" cy="12" r="1.6" fill="currentColor"/></svg>';

/** 收藏星标图标：未收藏为描边，收藏后由 CSS 填充当前色 */
const STAR_ICON =
  '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"><path d="M12 3.6l2.6 5.3 5.8.8-4.2 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.2-4.1 5.8-.8z"/></svg>';

function renderSessionItem(session, currentSessionId) {
  const classes = [
    "session-item",
    session.id === currentSessionId ? "active" : "",
    session.pinned ? "pinned" : "",
  ]
    .filter(Boolean)
    .join(" ");
  const pinned = Boolean(session.pinned);
  const status = session.last_task_status
    ? `<span class="status ${session.last_task_status}" style="padding:1px 7px;font-size:10px;">${statusLabel(session.last_task_status)}</span>`
    : (session.chat_message_count || 0) > 0
      ? '<span class="meta">对话记录</span>'
      : '<span class="meta">空白会话</span>';
  return `
    <div class="${classes}" data-action="select-session" data-id="${escapeHtml(session.id)}" tabindex="0">
      <div class="title" title="${escapeHtml(session.title)}">${escapeHtml(session.title)}</div>
      <div class="meta">${pinned ? '<span class="pin-flag">置顶</span>' : ""}<span>${session.task_count} 个任务</span>${status}</div>
      <button class="session-menu-trigger" type="button" data-action="toggle-session-menu" data-id="${escapeHtml(session.id)}" data-tip="更多" aria-label="更多" aria-haspopup="menu" aria-expanded="false">${MORE_ICON}</button>
    </div>`;
}

/**
 * 会话历史列表：超过 6 条时只展示最近 6 条，其余收进可展开区域。
 * @param {{expanded?: boolean}} options 折叠状态由调用方维护
 */
export function renderSessionList(sessions, currentSessionId, options = {}) {
  // 空白会话不展示；有任务或有工作台对话消息的会话进入历史
  const visible = sessions.filter(
    (session) => (session.task_count || 0) > 0 || (session.chat_message_count || 0) > 0,
  );
  if (!visible.length) {
    return `<div class="empty-state" style="margin-top:18px;font-size:12px;">暂无会话，点击上方开始</div>`;
  }
  const collapsible = visible.length > SESSION_COLLAPSE_LIMIT;
  const head = collapsible ? visible.slice(0, SESSION_COLLAPSE_LIMIT) : visible;
  const extra = collapsible ? visible.slice(SESSION_COLLAPSE_LIMIT) : [];
  const expanded = Boolean(options.expanded);
  const headHtml = head.map((session) => renderSessionItem(session, currentSessionId)).join("");
  const extraHtml = extra.length
    ? `<div class="session-extra ${expanded ? "open" : ""}" aria-hidden="${expanded ? "false" : "true"}">
        <div class="session-extra-inner" ${expanded ? "" : "inert"}>
          ${extra.map((session) => renderSessionItem(session, currentSessionId)).join("")}
        </div>
      </div>
      <button class="session-more" type="button" data-action="toggle-session-list" aria-expanded="${expanded}">
        ${expanded ? "收起" : "展开更多"}
      </button>`
    : "";
  return `${headHtml}${extraHtml}`;
}

export function renderBanner(system, sessions, currentSessionId) {
  const running = system?.running_task;
  if (!running || running.session_id === currentSessionId) return "";
  const session = sessions.find((item) => item.id === running.session_id);
  const title = session?.title || "其他会话";
  return `
    <span>会话「${escapeHtml(title)}」有任务正在运行：${escapeHtml(short(running.requirement, 40))}</span>
    <button class="btn btn-small" type="button" data-action="go-running" data-session="${escapeHtml(running.session_id)}" data-task="${escapeHtml(running.id)}">查看任务</button>`;
}

export function renderInputCard({ session, system, submitting, error }) {
  const draft = session?.draft || { repo_url: "", requirement: "" };
  const deepseekOk = system?.deepseek?.status === "configured";
  const dockerOk = system?.docker?.status === "available";
  let warning = "";
  if (system && !deepseekOk) {
    warning = `<span class="env-warning">DeepSeek 未配置，启动任务会被拒绝。</span>`;
  } else if (system && !dockerOk) {
    warning = `<span class="env-warning">Docker 不可用：代码修改任务将在验证阶段失败；只读审查仍可运行。</span>`;
  }
  const title = session ? `在「${escapeHtml(short(session.title, 24))}」中发起任务` : "开始一个新任务";
  const subtitle = session
    ? "提交新的仓库与需求，将在当前会话中生成一个独立任务；任务之间不自动继承上下文。"
    : "输入公开 GitHub Python 仓库与自然语言需求，系统将克隆仓库、生成补丁、在容器中验证并输出审查报告。";
  const submitText = session ? "启动任务" : "创建会话并启动任务";
  return `
    <div class="input-card">
      <h2>${title}</h2>
      <div class="sub">${subtitle}</div>
      <div class="pipeline-preview" aria-hidden="true">
        <span><b>01</b>接入</span>
        <span><b>02</b>解析</span>
        <span><b>03</b>定位</span>
        <span><b>04</b>生成</span>
        <span><b>05</b>验证</span>
        <span><b>06</b>审查</span>
      </div>
      <div class="field">
        <label for="repoInput">GitHub 仓库地址</label>
        <input id="repoInput" type="text" placeholder="https://github.com/owner/repo" value="${escapeHtml(draft.repo_url)}" autocomplete="off" spellcheck="false" />
        <span class="hint" style="align-self:flex-start;">仅支持公开仓库；可省略 https://，提交前会自动补全。仓库概况可在左侧栏「项目展示」查看。</span>
      </div>
      <div class="field">
        <label for="reqInput">需求描述</label>
        <textarea id="reqInput" maxlength="2000" placeholder="例如：修复空输入下返回 None 的缺陷，并补充回归测试">${escapeHtml(draft.requirement)}</textarea>
        <span class="counter" id="charCount">${draft.requirement.length} / 2000</span>
      </div>
      <div class="input-actions">
        ${warning || "<span></span>"}
        <button class="btn btn-primary" id="submitTaskBtn" type="button" data-action="submit-task" ${submitting ? "disabled" : ""}>${submitting ? "正在启动…" : submitText}</button>
      </div>
      <div class="form-error ${error ? "" : "hidden"}" id="inputError">${escapeHtml(error || "")}</div>
    </div>`;
}

function renderStageTrack(task) {
  const stageMap = new Map((task.stages || []).map((item) => [item.stage, item]));
  const nodes = STAGES.map((stage) => {
    const state = stageMap.get(stage) || { status: "pending" };
    const round = state.round ? ` · 第 ${state.round} 轮` : "";
    return `
      <div class="stage-node ${state.status}">
        <div class="name">${STAGE_LABELS[stage]}</div>
        <div class="state">${STAGE_STATUS_LABELS[state.status] || state.status}${round}</div>
      </div>`;
  }).join("");
  return `<div class="stage-track">${nodes}</div>`;
}

function renderTaskCardSection(taskCard) {
  if (!taskCard) return "";
  const constraints = (taskCard.constraints || [])
    .map((item) => `<li>${escapeHtml(item)}</li>`)
    .join("");
  const acceptance = (taskCard.acceptance || [])
    .map((item) => `<li>${escapeHtml(item)}</li>`)
    .join("");
  return `
    <div class="section">
      <div class="section-head"><h3>任务卡</h3><span class="tag">Orchestrator</span></div>
      <div class="section-body">
        <div class="kv"><div class="k">目标</div><div class="v">${escapeHtml(taskCard.goal)}</div></div>
        <div class="kv" style="margin-top:8px;"><div class="k">约束</div><div class="v"><ul class="bullet-list">${constraints || "<li>—</li>"}</ul></div></div>
        <div class="kv" style="margin-top:8px;"><div class="k">验收建议</div><div class="v"><ul class="bullet-list">${acceptance || "<li>—</li>"}</ul></div></div>
      </div>
    </div>`;
}

function renderLinkedItemsSection(items) {
  if (!Array.isArray(items) || !items.length) return "";
  const rows = items
    .map((item) => {
      const label = item.kind === "pull" ? "PR" : "Issue";
      const meta = `#${escapeHtml(String(item.number))} · ${escapeHtml(item.state || "")}${
        item.comment_count ? ` · ${item.comment_count} 条评论` : ""
      }`;
      return `
        <div class="linked-item">
          <div class="linked-head">
            <span class="tag">${label}</span>
            <a href="${escapeHtml(item.url)}" target="_blank" rel="noreferrer">${escapeHtml(item.title || "")}</a>
            <span class="range">${meta}</span>
          </div>
          ${item.summary ? `<div class="linked-summary">${escapeHtml(item.summary)}</div>` : ""}
          ${item.comments_summary ? `<div class="linked-summary muted">评论：${escapeHtml(item.comments_summary)}</div>` : ""}
        </div>`;
    })
    .join("");
  return `
    <div class="section">
      <div class="section-head"><h3>关联 Issue/PR</h3><span class="tag">${items.length} 条</span></div>
      <div class="section-body"><div class="linked-list">${rows}</div></div>
    </div>`;
}

function renderContextSection(context) {
  if (!context) return "";
  const files = (context.files || [])
    .map(
      (file, index) => `
        <details class="file-item" ${index === 0 ? "open" : ""}>
          <summary><span class="path">${escapeHtml(file.path)}</span><span class="range">${escapeHtml(file.ranges)}</span></summary>
          <pre class="code small">${escapeHtml(file.snippet || "（无片段）")}</pre>
        </details>`,
    )
    .join("");
  const tests = (context.test_files || [])
    .map((item) => `<span class="chip">${escapeHtml(item)}</span>`)
    .join("");
  return `
    <div class="section">
      <div class="section-head"><h3>上下文包</h3><span class="tag">${(context.files || []).length} 个文件</span></div>
      <div class="section-body">
        <div class="file-list">${files || '<div class="empty-state" style="margin:0;">未匹配到具体文件（未编造文件）。</div>'}</div>
        ${tests ? `<div class="section-head" style="margin-top:10px;"><h3>相关测试</h3></div><div class="chips">${tests}</div>` : ""}
        <details style="margin-top:10px;">
          <summary style="cursor:pointer;font-size:12px;color:var(--text-dim);">调用关系与仓库概览</summary>
          <pre class="code small" style="margin-top:8px;">${escapeHtml(context.call_graph || "（无）")}</pre>
        </details>
        ${context.git_log ? `<div class="kv" style="margin-top:8px;"><div class="k">最近提交</div><div class="v" style="font-family:var(--mono);font-size:11px;">${escapeHtml(context.git_log)}</div></div>` : ""}
      </div>
    </div>`;
}

function renderDiff(raw) {
  if (!raw) return '<div class="empty-state" style="margin:0;font-size:12px;">diff 内容加载中…</div>';
  const lines = raw.split("\n").map((line) => {
    let cls = "";
    if (line.startsWith("@@")) cls = "hunk";
    else if (line.startsWith("+++") || line.startsWith("---")) cls = "";
    else if (line.startsWith("+")) cls = "add";
    else if (line.startsWith("-")) cls = "del";
    return `<span class="diff-line ${cls}">${escapeHtml(line) || " "}</span>`;
  });
  return `<pre class="code">${lines.join("\n")}</pre>`;
}

function renderDiffsSection(task, ui) {
  if (!task.diffs.length) return "";
  const rounds = task.diffs.slice().sort((a, b) => a.round - b.round);
  const activeRound = ui.diffRounds[task.id] || rounds[rounds.length - 1].round;
  const current = rounds.find((item) => item.round === activeRound) || rounds[rounds.length - 1];
  const tabs = rounds
    .map(
      (item) =>
        `<button class="tab ${item.round === current.round ? "active" : ""}" type="button" data-action="diff-round" data-task="${escapeHtml(task.id)}" data-round="${item.round}">第 ${item.round} 轮</button>`,
    )
    .join("");
  const fileTags = (current.files || [])
    .map(
      (file) =>
        `<span class="chip">${escapeHtml(file.path)} <span style="color:var(--green)">+${file.additions}</span> <span style="color:var(--red)">-${file.deletions}</span></span>`,
    )
    .join("");
  return `
    <div class="section">
      <div class="section-head"><h3>补丁预览</h3><span class="tag">unified diff</span>
        <button class="btn btn-small" style="margin-left:auto;" type="button" data-action="copy-diff" data-task="${escapeHtml(task.id)}" data-round="${current.round}">复制 diff</button>
      </div>
      <div class="tabs">${tabs}</div>
      ${fileTags ? `<div class="chips" style="margin-bottom:8px;">${fileTags}</div>` : ""}
      <div class="section-body" style="padding:0;overflow:hidden;">${renderDiff(current.raw)}</div>
    </div>`;
}

function renderVerificationsSection(task, ui) {
  if (!task.verifications.length) return "";
  const rounds = task.verifications.slice().sort((a, b) => a.round - b.round);
  const activeRound = ui.verifyRounds[task.id] || rounds[rounds.length - 1].round;
  const current = rounds.find((item) => item.round === activeRound) || rounds[rounds.length - 1];
  const tabs = rounds
    .map(
      (item) =>
        `<button class="tab ${item.round === current.round ? "active" : ""}" type="button" data-action="verify-round" data-task="${escapeHtml(task.id)}" data-round="${item.round}">第 ${item.round} 轮 · ${escapeHtml(item.status)}</button>`,
    )
    .join("");
  return `
    <div class="section">
      <div class="section-head"><h3>容器验证</h3><span class="tag">container · network none</span></div>
      <div class="tabs">${tabs}</div>
      <div class="section-body">
        <div class="verify-head">
          <span class="badge badge-${escapeHtml(current.status)}">${escapeHtml(current.status)}</span>
          <span>exit=${current.exit_code}</span>
          <span>${formatDuration(current.duration_ms)}</span>
          <span style="font-family:var(--mono);">${escapeHtml(current.cmd)}</span>
          ${current.degraded ? '<span class="chip warn">TODO:DEGRADED</span>' : ""}
        </div>
        ${current.stdout ? `<div class="section-head"><h3>stdout</h3></div><pre class="code small">${escapeHtml(current.stdout)}</pre>` : ""}
        ${current.stderr ? `<div class="section-head" style="margin-top:8px;"><h3>stderr</h3></div><pre class="code small">${escapeHtml(current.stderr)}</pre>` : ""}
        ${!current.stdout && !current.stderr ? '<div class="empty-state" style="margin:0;font-size:12px;">无输出</div>' : ""}
      </div>
    </div>`;
}

function renderReviewSection(review) {
  if (!review) return "";
  const issues = (review.issues || [])
    .map(
      (issue) => `
        <div class="issue ${escapeHtml(issue.severity)}">
          <div class="head">
            <span class="sev" style="color:${issue.severity === "high" ? "var(--red)" : issue.severity === "medium" ? "var(--amber)" : "var(--accent)"};">${escapeHtml(issue.severity)}</span>
            <span class="loc">${escapeHtml(issue.file)}:${issue.line}</span>
          </div>
          <div>${escapeHtml(issue.message)}</div>
          ${issue.suggestion ? `<div class="sug">建议：${escapeHtml(issue.suggestion)}</div>` : ""}
        </div>`,
    )
    .join("");
  return `
    <div class="section">
      <div class="section-head"><h3>语义审查</h3><span class="tag">${(review.issues || []).length} 个问题</span></div>
      <div class="section-body">
        <div style="margin-bottom:8px;">${escapeHtml(review.summary)}</div>
        ${issues || '<div class="chip ok">未发现问题</div>'}
      </div>
    </div>`;
}

function renderFailure(failure) {
  if (!failure) return "";
  return `
    <div class="failure-box">
      <div class="stage-label">失败阶段：${escapeHtml(STAGE_LABELS[failure.stage] || failure.stage)}</div>
      <div class="reason">${escapeHtml(failure.reason)}</div>
      ${failure.last_log ? `<pre class="code small" style="margin-top:8px;">${escapeHtml(failure.last_log)}</pre>` : ""}
    </div>`;
}

function renderLogs(task) {
  if (!task.logs.length) return "";
  const lines = task.logs
    .slice(-200)
    .map(
      (log) =>
        `<div class="log-line ${escapeHtml(log.level)}"><span class="time">${formatTime(log.at)}</span><span class="stage">${escapeHtml(log.stage)}</span><span class="msg">${escapeHtml(log.message)}</span></div>`,
    )
    .join("");
  return `
    <div class="section">
      <div class="section-head"><h3>运行日志</h3><span class="tag">${task.logs.length} 条${task.logs_truncated ? " · 已裁剪" : ""}</span></div>
      <div class="section-body" style="padding:6px;">
        <div class="log-list" data-log-scroll="${escapeHtml(task.id)}">${lines}</div>
      </div>
    </div>`;
}

function renderTaskBody(task, ui) {
  const loading =
    task.status === "running" &&
    !task.diffs.length &&
    !task.verifications.length &&
    !task.logs.length;
  return `
    <div class="task-body">
      ${renderStageTrack(task)}
      ${task.failure ? renderFailure(task.failure) : ""}
      ${renderTaskCardSection(task.task_card)}
      ${renderLinkedItemsSection(task.linked_items)}
      ${renderContextSection(task.context)}
      ${task.task_card?.read_only ? '<div class="readonly-note">只读审查任务：未生成补丁，未执行容器验证。</div>' : ""}
      ${renderDiffsSection(task, ui)}
      ${renderVerificationsSection(task, ui)}
      ${renderReviewSection(task.review)}
      ${renderLogs(task)}
      ${loading ? '<div class="empty-state" style="margin:16px 0 0;font-size:12px;">任务正在执行，阶段事件会实时推送到这里…</div>' : ""}
      <div class="kv" style="margin-top:16px;font-size:11px;color:var(--text-faint);">
        <div class="k">任务 ID</div><div class="v" style="font-family:var(--mono);">${escapeHtml(task.id)}</div>
        <div class="k">Trace ID</div><div class="v" style="font-family:var(--mono);">${escapeHtml(task.trace_id)}</div>
        ${task.config_snapshot ? `<div class="k">配置快照</div><div class="v">重试 ${task.config_snapshot.max_retry_rounds} 轮 · 上下文 ${task.config_snapshot.max_context_files} 个文件 · 任务超时 ${task.config_snapshot.task_timeout_sec}s</div>` : ""}
      </div>
    </div>`;
}

export function renderTasks(session, tasks, expandedTaskId, ui) {
  if (!session) return "";
  const order = [];
  (session.tasks || []).forEach((item) => order.push(item.id));
  Object.values(tasks)
    .filter((task) => task.session_id === session.id && !order.includes(task.id))
    .sort((a, b) => new Date(b.created_at) - new Date(a.created_at))
    .forEach((task) => order.push(task.id));

  if (!order.length) {
    return `<div class="empty-state"><div class="big">⌁</div>当前会话还没有任务，填写上方仓库与需求开始。</div>`;
  }

  return `<div class="tasks">${order
    .map((taskId) => {
      const task = tasks[taskId];
      if (!task) return "";
      const expanded = task.id === expandedTaskId;
      const canStop = task.status === "running";
      const canRerun = task.status === "failed" || task.status === "stopped";
      return `
        <div class="task-card ${expanded ? "active" : ""}">
          <div class="task-head" data-action="toggle-task" data-id="${escapeHtml(task.id)}">
            <div class="task-head-main">
              <div class="task-title">${escapeHtml(short(task.requirement, 90))}</div>
              <div class="task-repo">${escapeHtml(task.repo_url)}</div>
              <div class="task-meta">
                <span>创建 ${formatTime(task.created_at, true)}</span>
                <span>耗时 ${formatDuration(task.duration_ms)}</span>
                <span>${escapeHtml(short(task.last_message || "—", 60))}</span>
              </div>
            </div>
            <div class="task-actions" data-stop-propagation="1">
              <span class="status ${escapeHtml(task.status)}">${statusLabel(task.status)}</span>
              ${task.repo_url ? `<button class="btn btn-small" type="button" data-action="open-project" data-repo="${escapeHtml(task.repo_url)}">项目展示</button>` : ""}
              ${canStop ? `<button class="btn btn-small btn-danger" type="button" data-action="stop-task" data-id="${escapeHtml(task.id)}">停止</button>` : ""}
              ${canRerun ? `<button class="btn btn-small" type="button" data-action="rerun-task" data-id="${escapeHtml(task.id)}">重新运行</button>` : ""}
            </div>
          </div>
          ${expanded ? renderTaskBody(task, ui) : ""}
        </div>`;
    })
    .join("")}</div>`;
}

const PROJECT_HISTORY_COLLAPSE_LIMIT = 6;

/** 收藏状态索引：slug（仓库全名小写）→ 收藏记录 ID，供列表与卡片判断星标状态 */
function toFavoriteMap(value) {
  if (value instanceof Map) return value;
  if (value instanceof Set) return new Map([...value].map((slug) => [slug, ""]));
  return new Map();
}

const FAVORITE_URL_PATTERN = /^https:\/\/github\.com\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;
const FAVORITE_NAME_PATTERN = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;

/** 只把合法的 GitHub 仓库地址写进收藏载荷，其余按 owner/repo 重新拼装 */
function favoriteRepoUrl(item) {
  const url = String(item.repo_url || "").trim();
  if (FAVORITE_URL_PATTERN.test(url)) return url;
  const name = String(item.full_name || "").trim();
  return FAVORITE_NAME_PATTERN.test(name) ? `https://github.com/${name}` : "";
}

/** 收藏星标按钮：项目卡片与历史总结列表共用 */
function renderFavoriteButton(item, favorited, extraClass = "", favoriteId = "") {
  const classes = ["favorite-toggle", favorited ? "on" : "", extraClass]
    .filter(Boolean)
    .join(" ");
  const label = favorited ? "取消收藏" : "收藏项目";
  return `<button class="${classes}" type="button" data-action="toggle-favorite"
        data-name="${escapeHtml(item.full_name || "")}"
        data-repo="${escapeHtml(favoriteRepoUrl(item))}"
        data-tagline="${escapeHtml(item.tagline || item.intro || "")}"
        data-language="${escapeHtml(item.language || "")}"
        data-stars="${Number(item.stars) || 0}"
        data-favorite-id="${escapeHtml(favoriteId || item.favorite_id || item.id || "")}"
        aria-pressed="${favorited ? "true" : "false"}"
        title="${label}" aria-label="${label}">${STAR_ICON}</button>`;
}

function renderProjectHistoryItem(item, activeId, favoriteSlugs) {
  const active = item.id === activeId;
  const pinned = Boolean(item.pinned);
  const displayName = item.display_name || item.full_name;
  const slug = String(item.full_name || "").toLowerCase();
  const favorited = favoriteSlugs.has(slug);
  const classes = [
    "project-history-item",
    active ? "active" : "",
    pinned ? "pinned" : "",
  ]
    .filter(Boolean)
    .join(" ");
  const degraded =
    item.summary_source && item.summary_source !== "llm"
      ? '<span class="warn">总结不可用</span>'
      : "";
  return `
    <div class="${classes}">
      <button class="project-history-main" type="button"
        data-action="open-project-history" data-id="${escapeHtml(item.id)}"
        aria-pressed="${active ? "true" : "false"}"
        title="${escapeHtml(item.repo_url || item.full_name)}">
        <span class="project-history-name">${escapeHtml(displayName)}</span>
        ${item.tagline ? `<span class="project-history-tagline">${escapeHtml(item.tagline)}</span>` : ""}
        <span class="project-history-meta">
          ${pinned ? '<span class="pin-flag">置顶</span>' : ""}
          <span>${escapeHtml(item.language || "未知语言")}</span>
          <span>★ ${formatCount(item.stars)}</span>
          <span>${formatTime(item.updated_at, true)}</span>
          ${degraded}
        </span>
      </button>
      ${renderFavoriteButton(item, favorited, "favorite-toggle-inline", favoriteSlugs.get(slug) || "")}
      <button class="session-menu-trigger" type="button" data-action="toggle-session-menu" data-menu-kind="project-history" data-id="${escapeHtml(item.id)}" data-tip="更多" aria-label="更多" aria-haspopup="menu" aria-expanded="false">${MORE_ICON}</button>
    </div>`;
}

/**
 * 历史总结记录关键词过滤：匹配显示名称、仓库全名、仓库地址、简介与语言。
 */
export function filterProjectHistory(items = [], query = "") {
  const needle = String(query || "").trim().toLowerCase();
  if (!needle) return items;
  return items.filter((item) =>
    [item.display_name, item.full_name, item.repo_url, item.tagline, item.language].some(
      (value) => String(value || "").toLowerCase().includes(needle),
    ),
  );
}

/**
 * 历史总结记录列表（项目展示页左侧）。
 * 超过 6 条时只展示最近 6 条，其余收进可展开区域，与工作台会话列表保持一致。
 * @param {Array} items 历史记录，字段见 GET /api/v1/repos/summaries
 * @param {string|null} activeId 当前在右侧展示的记录 ID
 * @param {{loading?: boolean, error?: string, expanded?: boolean, query?: string, favoriteSlugs?: Map<string, string>|Set<string>}} options 加载、异常、折叠、查找与收藏状态
 */
export function renderProjectHistory(items = [], activeId = null, options = {}) {
  if (options.loading) {
    return '<div class="project-history-state">正在加载历史记录…</div>';
  }
  if (options.error) {
    return `<div class="project-history-state error">${escapeHtml(options.error)}</div>`;
  }
  if (!items.length) {
    if (String(options.query || "").trim()) {
      return '<div class="project-history-state">没有匹配的历史总结记录</div>';
    }
    return '<div class="project-history-state">暂无历史记录<br />生成一次项目总结后会自动记录在这里</div>';
  }
  const favoriteSlugs = toFavoriteMap(options.favoriteSlugs);
  const collapsible = items.length > PROJECT_HISTORY_COLLAPSE_LIMIT;
  const head = collapsible ? items.slice(0, PROJECT_HISTORY_COLLAPSE_LIMIT) : items;
  const extra = collapsible ? items.slice(PROJECT_HISTORY_COLLAPSE_LIMIT) : [];
  const expanded = Boolean(options.expanded);
  const headHtml = head
    .map((item) => renderProjectHistoryItem(item, activeId, favoriteSlugs))
    .join("");
  const extraHtml = extra.length
    ? `<div class="history-extra ${expanded ? "open" : ""}" aria-hidden="${expanded ? "false" : "true"}">
        <div class="history-extra-inner" ${expanded ? "" : "inert"}>
          ${extra.map((item) => renderProjectHistoryItem(item, activeId, favoriteSlugs)).join("")}
        </div>
      </div>
      <button class="history-more" type="button" data-action="toggle-project-history" aria-expanded="${expanded}">
        ${expanded ? "收起" : "展开更多"}
      </button>`
    : "";
  return `${headHtml}${extraHtml}`;
}

const RECOMMEND_LIMIT = 6;
const RECOMMEND_URL_PATTERN = /^https:\/\/github\.com\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;
const RECOMMEND_NAME_PATTERN = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;

/** 只接受合法的 GitHub 仓库地址，避免把不可信内容写进 href */
function recommendHref(item) {
  const url = String(item?.repo_url || "");
  if (RECOMMEND_URL_PATTERN.test(url)) return url;
  const name = String(item?.full_name || "");
  if (RECOMMEND_NAME_PATTERN.test(name)) return `https://github.com/${name}`;
  return "";
}

function renderRecommendCard(item, favoriteSlugs = new Map()) {
  const href = recommendHref(item);
  const tags = [item.language, ...(item.topics || [])]
    .filter(Boolean)
    .slice(0, 4)
    .map((tag) => `<span class="recommend-tag">${escapeHtml(tag)}</span>`)
    .join("");
  const score = Math.max(0, Math.min(99, Number(item.match_score) || 0));
  const intro = String(item.intro || "").trim() || "开源项目推荐。";
  const slug = String(item.full_name || "").toLowerCase();
  // 项目名称可点击：直接跳转 GitHub 原项目页（与原「打开项目」按钮目标一致）
  const nameHtml = href
    ? `<a class="recommend-name recommend-name-link" href="${escapeHtml(href)}" target="_blank" rel="noreferrer" data-action="open-recommend-link" title="打开 ${escapeHtml(item.full_name)} 的 GitHub 页面">${escapeHtml(item.full_name)}</a>`
    : `<span class="recommend-name">${escapeHtml(item.full_name)}</span>`;
  // 整卡点击（名称与星标以外区域）打开中文说明弹窗
  return `
    <article class="recommend-card" role="button" tabindex="0"
      data-action="open-recommend-preview"
      data-repo="${escapeHtml(href || item.full_name || "")}"
      data-name="${escapeHtml(item.full_name)}"
      data-score="${score}"
      aria-label="查看 ${escapeHtml(item.full_name)} 的中文简介">
      <span class="recommend-card-head">
        ${nameHtml}
        <span class="recommend-score">匹配 ${score}%</span>
      </span>
      <span class="recommend-desc">${escapeHtml(intro)}</span>
      <span class="recommend-tags">${tags || '<span class="recommend-tag">未标注技术栈</span>'}</span>
      <span class="recommend-reason">${escapeHtml(item.match_reason || "技术方向与历史项目相近")}</span>
      <span class="recommend-foot">
        <span>★ ${formatCount(item.stars)}</span>
        ${renderFavoriteButton(item, favoriteSlugs.has(slug), "favorite-toggle-card", favoriteSlugs.get(slug) || "")}
      </span>
    </article>`;
}

function renderRecommendSkeleton() {
  const cards = Array.from(
    { length: RECOMMEND_LIMIT },
    () => `
      <article class="recommend-card is-skeleton" aria-hidden="true">
        <span class="repo-skeleton-line w70"></span>
        <span class="repo-skeleton-line w95"></span>
        <span class="repo-skeleton-line w95"></span>
        <span class="repo-skeleton-line w70"></span>
      </article>`,
  ).join("");
  return `<div class="recommend-list" aria-busy="true">${cards}</div>`;
}

/**
 * 项目推荐列表：加载态 / 异常态 / 空态 / 卡片列表。
 * @param {Array} items 推荐项目，字段见 GET /api/v1/recommendations
 * @param {{loading?: boolean, error?: string, reason?: string, favoriteSlugs?: Map<string, string>|Set<string>}} options
 */
export function renderRecommendations(items = [], options = {}) {
  if (options.loading) return renderRecommendSkeleton();
  if (options.error) {
    return `
      <div class="recommend-state error">
        <span class="recommend-state-title">推荐加载失败</span>
        <span>${escapeHtml(options.error)}</span>
        <button class="btn btn-small" type="button" data-action="refresh-recommendations">重试</button>
      </div>`;
  }
  if (!items.length) {
    const text =
      options.reason === "NO_HISTORY"
        ? "还没有可分析的历史项目。先到「工作台」发起一个任务，或在「项目展示」生成一次总结，推荐会随历史自动更新。"
        : "暂未匹配到合适的项目。补充更多历史任务后再试，或点击「刷新推荐」重新检索。";
    return `
      <div class="recommend-state">
        <span class="recommend-state-title">暂无推荐</span>
        <span>${text}</span>
      </div>`;
  }
  const favoriteSlugs = toFavoriteMap(options.favoriteSlugs);
  return `<div class="recommend-list">${items
    .slice(0, RECOMMEND_LIMIT)
    .map((item) => renderRecommendCard(item, favoriteSlugs))
    .join("")}</div>`;
}

/** 推荐依据：把画像里的语言、主题与关键词展示成一行，便于用户理解匹配逻辑 */
export function renderRecommendProfile(profile) {
  if (!profile) return "";
  const languages = (profile.languages || [])
    .slice(0, 3)
    .map((item) => `${item.name} ×${item.count}`);
  const tags = [...languages, ...(profile.topics || []).slice(0, 3), ...(profile.keywords || []).slice(0, 3)];
  if (!tags.length) return "";
  return `匹配依据：${tags.map((tag) => escapeHtml(String(tag))).join(" · ")}`;
}

/* ---------------- 我的收藏 ---------------- */

const FAVORITE_COVER_PATTERN = /^https:\/\//i;

/** 封面：优先展示封面图，加载失败或无地址时回退到首字母方块 */
function renderFavoriteCover(item) {
  const name = String(item.full_name || "");
  const letter = (name.split("/")[0] || name || "?").slice(0, 1).toUpperCase();
  const cover = String(item.cover_url || "").trim();
  const img = FAVORITE_COVER_PATTERN.test(cover)
    ? `<img class="favorite-cover-img" src="${escapeHtml(cover)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" />`
    : "";
  return `<span class="favorite-cover" aria-hidden="true"><span class="favorite-cover-fallback">${escapeHtml(letter)}</span>${img}</span>`;
}

function renderFavoriteCard(item) {
  const href = recommendHref(item);
  const name = escapeHtml(item.full_name || "未知项目");
  const nameHtml = href
    ? `<a class="favorite-name" href="${escapeHtml(href)}" target="_blank" rel="noreferrer" title="打开 ${name} 的 GitHub 页面">${name}</a>`
    : `<span class="favorite-name">${name}</span>`;
  const tagline = String(item.tagline || item.intro || "").trim() || "暂无项目简介";
  const meta = [
    item.language ? `<span>${escapeHtml(item.language)}</span>` : "",
    `<span>★ ${formatCount(item.stars)}</span>`,
    item.created_at ? `<span>收藏于 ${formatTime(item.created_at, true)}</span>` : "",
  ]
    .filter(Boolean)
    .join("");
  return `
    <article class="favorite-card" data-id="${escapeHtml(item.id || "")}">
      ${renderFavoriteCover(item)}
      <div class="favorite-body">
        <div class="favorite-head">
          ${nameHtml}
          ${renderFavoriteButton(item, true, "favorite-toggle-card", item.id || "")}
        </div>
        <p class="favorite-tagline">${escapeHtml(tagline)}</p>
        <div class="favorite-meta">${meta}</div>
      </div>
    </article>`;
}

/**
 * 我的收藏列表：加载态 / 异常态 / 空态 / 收藏卡片网格。
 * @param {Array} items 收藏项目，字段见 GET /api/v1/favorites
 * @param {{loading?: boolean, error?: string}} options
 */
export function renderFavorites(items = [], options = {}) {
  const list = Array.isArray(items) ? items : [];
  if (options.loading && !list.length) {
    const cards = Array.from(
      { length: 4 },
      () => `
        <article class="favorite-card is-skeleton" aria-hidden="true">
          <span class="favorite-cover"></span>
          <span class="favorite-body">
            <span class="repo-skeleton-line w70"></span>
            <span class="repo-skeleton-line w95"></span>
            <span class="repo-skeleton-line w70"></span>
          </span>
        </article>`,
    ).join("");
    return `<div class="favorites-grid" aria-busy="true">${cards}</div>`;
  }
  if (options.error && !list.length) {
    return `
      <div class="favorites-empty error">
        <span class="favorites-empty-title">收藏加载失败</span>
        <span>${escapeHtml(options.error)}</span>
        <span class="favorites-empty-actions">
          <button class="btn btn-small" type="button" data-action="refresh-favorites">重试</button>
        </span>
      </div>`;
  }
  if (!list.length) {
    return `
      <div class="favorites-empty">
        <span class="favorites-empty-icon" aria-hidden="true">${STAR_ICON}</span>
        <span class="favorites-empty-title">还没有收藏任何项目</span>
        <span>在「项目展示」历史记录或「项目推荐」卡片上点击星标即可收藏；收藏项目会集中展示在这里，刷新页面或重启服务后依然保留。</span>
        <span class="favorites-empty-actions">
          <button class="btn btn-ghost btn-small" type="button" data-action="switch-view" data-view="projects">去项目展示</button>
          <button class="btn btn-ghost btn-small" type="button" data-action="switch-view" data-view="recommendations">去项目推荐</button>
        </span>
      </div>`;
  }
  return `<div class="favorites-grid">${list.map((item) => renderFavoriteCard(item)).join("")}</div>`;
}

/* ---------------- 工作台对话流 ---------------- */

const CHAT_STATUS_LABELS = {
  pending: "待处理",
  running: "执行中",
  done: "已完成",
  failed: "异常失败",
  stopped: "已终止",
};
const CHAT_TASK_TYPE_LABELS = {
  code_change: "代码修改任务",
  read_only: "只读审查任务",
};

export function chatStatusLabel(status) {
  return CHAT_STATUS_LABELS[status] || CHAT_STATUS_LABELS.pending;
}

function renderChatStatusBadge(status) {
  const key = CHAT_STATUS_LABELS[status] ? status : "pending";
  return `<span class="chat-status ${key}">${CHAT_STATUS_LABELS[key]}</span>`;
}

function renderChatText(text) {
  return escapeHtml(String(text || "")).replace(/\n/g, "<br />");
}

/** 仅允许 http/https 链接，避免 javascript: 等协议注入。 */
function safeHttpUrl(value) {
  const raw = String(value || "").trim();
  if (!/^https?:\/\//i.test(raw)) return "";
  return raw;
}

/**
 * 联网搜索引用来源卡片：展示来源渠道、获取时间与可点击链接列表。
 * 无来源时返回空串，保证未联网的回答渲染结果不变。
 */
function renderChatSources(message) {
  const sources = Array.isArray(message.sources) ? message.sources : [];
  if (!sources.length) return "";
  const search = message.search && typeof message.search === "object" ? message.search : {};
  const meta = [];
  if (search.provider) meta.push(escapeHtml(String(search.provider)));
  if (search.fetched_at) meta.push(`获取时间 ${escapeHtml(formatTime(search.fetched_at, true))}`);
  const items = sources
    .map((source, index) => {
      const url = safeHttpUrl(source?.url);
      const title = escapeHtml(source?.title || "未命名来源");
      const published = source?.published
        ? `<span class="ai-source-date">${escapeHtml(String(source.published))}</span>`
        : "";
      const label = `<span class="ai-source-index">[${index + 1}]</span>`;
      return url
        ? `<li>${label}<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${title}</a>${published}</li>`
        : `<li>${label}<span>${title}</span>${published}</li>`;
    })
    .join("");
  return `
    <div class="ai-sources">
      <div class="ai-sources-head">
        <span class="ai-sources-title">引用来源 ${sources.length} 条</span>
        ${meta.length ? `<span class="ai-sources-meta">${meta.join(" · ")}</span>` : ""}
      </div>
      <ol class="ai-sources-list">${items}</ol>
    </div>`;
}

function renderChatTaskBubble(message, task, expanded, ui) {
  const taskId = String(message.task_id || "");
  const status = task?.status || message.status || "pending";
  const taskType = message.task_type || (task?.task_card?.read_only ? "read_only" : task ? "code_change" : null);
  const typeBadge = taskType
    ? `<span class="chat-task-type">${CHAT_TASK_TYPE_LABELS[taskType] || escapeHtml(taskType)}</span>`
    : "";
  const detail = expanded && task ? `<div class="chat-task-detail">${renderTaskBody(task, ui)}</div>` : "";
  const progress = task?.last_message
    ? `<div class="chat-task-progress">${escapeHtml(task.last_message)}</div>`
    : "";
  return `
    <div class="chat-msg chat-msg-assistant">
      <div class="chat-avatar" aria-hidden="true">AI</div>
      <div class="chat-bubble chat-bubble-assistant chat-task-bubble">
        <div class="chat-bubble-meta">
          <span class="chat-role">助手</span>
          ${renderChatStatusBadge(status)}
          ${typeBadge}
        </div>
        <div class="chat-text">${renderChatText(message.content)}</div>
        ${progress}
        <div class="chat-task-actions">
          <button class="btn btn-small" type="button" data-action="toggle-task" data-id="${escapeHtml(taskId)}">${expanded ? "收起执行详情" : "展开执行详情"}</button>
          ${
            status === "running"
              ? `<button class="btn btn-small btn-danger" type="button" data-action="stop-task" data-id="${escapeHtml(taskId)}">终止任务</button>`
              : ""
          }
        </div>
        ${detail}
      </div>
    </div>`;
}

/**
 * 工作台对话线程：用户气泡（右）+ 助手气泡（左），按时间顺序展示。
 * @param {Array} messages 对话消息
 * @param {Object} tasks 任务快照（state.tasks）
 * @param {Object} ui 任务详情 UI 状态（diff/验证轮次）
 * @param {{pending?: boolean, loading?: boolean, error?: string, expandedTaskIds?: Set<string>|string[], expandedTaskId?: string}} options
 */
function renderChatAttachmentChips(attachments = []) {
  const items = Array.isArray(attachments) ? attachments : [];
  if (!items.length) return "";
  return `<div class="chat-msg-attachments">${items
    .map((item) => {
      const name = escapeHtml(item.name || "附件");
      if (item.kind === "image" && typeof item.data_url === "string" && item.data_url) {
        return `<span class="chat-attachment-chip"><img src="${escapeHtml(item.data_url)}" alt="" loading="lazy" /><span class="name">${name}</span></span>`;
      }
      const ext = String(item.name || "").toLowerCase().split(".").pop();
      const icon = item.kind === "document" ? (ext === "pdf" ? "📕" : ext && ext.startsWith("xls") ? "📊" : "📄") : "📄";
      return `<span class="chat-attachment-chip"><span class="file-icon" aria-hidden="true">${icon}</span><span class="name">${name}</span></span>`;
    })
    .join("")}</div>`;
}

export function renderChatThread(messages = [], tasks = {}, ui = {}, options = {}) {
  if (options.loading && !messages.length) {
    return '<div class="chat-empty chat-empty-loading">正在加载对话记录…</div>';
  }
  const expandedTaskIds = new Set(
    options.expandedTaskIds
      ? Array.from(options.expandedTaskIds)
      : options.expandedTaskId
        ? [options.expandedTaskId]
        : [],
  );
  const parts = [];
  if (!messages.length) {
    parts.push(`
      <div class="chat-empty">
        <span class="chat-empty-mark" aria-hidden="true">&gt;_</span>
        <div class="chat-empty-title">你好，我是你的编码提效助手</div>
        <p class="chat-empty-text">在下方输入需求发起第一个任务，例如「修复 https://github.com/pallets/click 的空输入缺陷」。</p>
      </div>`);
  }
  for (const message of messages) {
    if (message.role === "user") {
      parts.push(`
        <div class="chat-msg chat-msg-user">
          <div class="chat-bubble chat-bubble-user">${renderChatText(message.content)}${renderChatAttachmentChips(message.attachments)}</div>
        </div>`);
    } else if (message.kind === "assistant_task") {
      const task = message.task_id ? tasks[message.task_id] : null;
      parts.push(
        renderChatTaskBubble(message, task, expandedTaskIds.has(String(message.task_id || "")), ui),
      );
    } else {
      parts.push(`
        <div class="chat-msg chat-msg-assistant">
          <div class="chat-avatar" aria-hidden="true">AI</div>
          <div class="chat-bubble chat-bubble-assistant">
            <div class="chat-bubble-meta"><span class="chat-role">助手</span><span class="chat-task-type">回答</span></div>
            <div class="chat-text ai-md">${renderMarkdown(message.content)}</div>
            ${renderChatSources(message)}
          </div>
        </div>`);
    }
  }
  if (options.pending) {
    parts.push(`
      <div class="chat-msg chat-msg-assistant">
        <div class="chat-avatar" aria-hidden="true">AI</div>
        <div class="chat-bubble chat-bubble-assistant">
          <div class="chat-bubble-meta"><span class="chat-role">助手</span>${renderChatStatusBadge("pending")}</div>
          <div class="chat-text">正在识别任务并派发执行…</div>
        </div>
      </div>`);
  }
  if (options.error) {
    parts.push(`<div class="chat-error">${escapeHtml(options.error)}</div>`);
  }
  return `<div class="chat-thread">${parts.join("")}</div>`;
}

/** 工作台对话输入框（替代原任务输入卡） */
export function renderChatComposer({ sending = false, error = "" } = {}) {
  return `
    <button class="chat-scroll-bottom hidden" id="chatScrollBottomBtn" type="button"
      data-action="chat-scroll-bottom" aria-label="回到会话底部" title="回到会话底部">
      <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false">
        <path d="M12 5v13M6.5 13 12 18.5 17.5 13" fill="none" stroke="currentColor"
          stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"></path>
      </svg>
    </button>
    <div class="chat-composer" id="chatComposer">
      <div id="chatFiles" class="chat-files hidden" aria-live="polite"></div>
      <textarea id="chatInput" class="chat-input" maxlength="2000" rows="2"
        placeholder="用自然语言描述你的需求，可带 GitHub 仓库链接，例如：修复 https://github.com/pallets/click 的空输入缺陷"></textarea>
      <div class="chat-composer-foot">
        <div class="chat-composer-tools">
          <button class="btn btn-ghost btn-icon" id="chatAttachBtn" type="button"
            data-action="chat-attach" aria-label="添加附件" title="添加附件">
            <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">
              <path d="M8.5 12.5 15 6a3.5 3.5 0 1 1 5 5l-7 7a5.5 5.5 0 1 1-7.8-7.8l7.2-7.2"
                fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"></path>
            </svg>
            <span class="chat-attach-label">附件</span>
          </button>
          <input id="chatFileInput" type="file" multiple class="hidden"
            accept=".txt,.md,.markdown,.json,.csv,.yaml,.yml,.log,.xml,.html,.py,.js,.ts,.jsx,.tsx,.vue,.java,.go,.rs,.c,.cpp,.h,.cs,.php,.rb,.kt,.swift,.sh,.sql,.ini,.toml,.cfg,.png,.jpg,.jpeg,.webp,.gif,.doc,.docx,.pdf,.xls,.xlsx"
            aria-hidden="true" tabindex="-1" />
        </div>
        <span class="counter" id="chatCharCount">0 / 2000</span>
        <button class="btn btn-ghost btn-icon" id="chatVoiceBtn" type="button"
          data-action="toggle-chat-voice" aria-label="语音输入" title="语音输入" disabled>
          <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">
            <path d="M12 15.2a3.2 3.2 0 0 0 3.2-3.2V6a3.2 3.2 0 1 0-6.4 0v6a3.2 3.2 0 0 0 3.2 3.2z"
              fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"></path>
            <path d="M6.5 11.2a5.5 5.5 0 0 0 11 0M12 16.7v3.3" fill="none" stroke="currentColor"
              stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"></path>
          </svg>
          <span class="chat-voice-label">语音</span>
        </button>
        <button class="btn btn-primary" id="chatSendBtn" type="button" data-action="send-chat" ${sending ? "disabled" : ""}>${sending ? "执行中…" : "发送"}</button>
      </div>
      <div class="form-error hidden" id="chatError">${escapeHtml(error || "")}</div>
    </div>`;
}
