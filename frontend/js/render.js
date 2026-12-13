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

export function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function short(text, max) {
  const value = String(text ?? "");
  return value.length > max ? `${value.slice(0, max)}…` : value;
}

export function formatTime(iso, withDate = false) {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const options = withDate
    ? { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false }
    : { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false };
  return date.toLocaleString("zh-CN", options);
}

export function formatDuration(ms) {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

export function statusLabel(status) {
  return STATUS_LABELS[status] || status;
}

export function formatCount(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return Number(value).toLocaleString("zh-CN");
}

export function formatRepoTime(iso) {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

/** 仓库概况卡片；overview 结构为 { status: idle|loading|ready|error, data, error }。 */
export function renderRepoOverview(overview, options = {}) {
  const compact = Boolean(options.compact);
  const className = `repo-overview${compact ? " compact" : ""}`;
  const status = overview?.status || "loading";
  if (!overview?.data) {
    if (status === "error") {
      return `
        <div class="${className} state error">
          <span class="repo-error-title">仓库概况读取失败</span>
          <span class="repo-error-msg">${escapeHtml(overview?.error || "请稍后重试")}</span>
        </div>`;
    }
    return `<div class="${className} state"><span class="repo-spinner" aria-hidden="true"></span>正在读取仓库概况…</div>`;
  }

  const data = overview.data;
  const branches = data.branches || {};
  const branchText =
    branches.count === null || branches.count === undefined
      ? "—"
      : `${branches.approximate ? "≥" : ""}${formatCount(branches.count)}`;
  const licenseText = data.license?.spdx_id || data.license?.name || "未标注";
  const descSourceTag =
    data.description_source === "llm"
      ? '<span class="repo-tag">AI 中文简介</span>'
      : data.description_source === "metadata"
        ? '<span class="repo-tag warn">元数据摘要</span>'
        : "";
  const tags = [
    data.language ? `<span class="repo-tag">${escapeHtml(data.language)}</span>` : "",
    `<span class="repo-tag">${escapeHtml(licenseText)}</span>`,
    data.archived ? `<span class="repo-tag warn">已归档</span>` : "",
    descSourceTag,
  ]
    .filter(Boolean)
    .join("");
  const stats = [
    ["星标", formatCount(data.stars)],
    ["分支", branchText],
    ["Fork", formatCount(data.forks)],
    ["开放 Issue", formatCount(data.open_issues)],
  ]
    .map(
      ([label, value]) =>
        `<div class="repo-stat"><span class="num">${value}</span><span class="label">${label}</span></div>`,
    )
    .join("");
  const notes = [
    data.description_note
      ? `<div class="repo-error-inline">${escapeHtml(data.description_note)}</div>`
      : "",
    branches.note ? `<div class="repo-error-inline">${escapeHtml(branches.note)}</div>` : "",
    overview.error ? `<div class="repo-error-inline">最近一次刷新失败：${escapeHtml(overview.error)}</div>` : "",
  ]
    .filter(Boolean)
    .join("");

  return `
    <div class="${className}">
      <div class="repo-overview-head">
        <a class="repo-name" href="${escapeHtml(data.html_url || data.repo_url)}" target="_blank" rel="noreferrer">${escapeHtml(data.full_name)}</a>
        ${tags}
        ${data.cached ? '<span class="repo-cached">服务端缓存</span>' : ""}
      </div>
      <div class="repo-desc">${escapeHtml(data.description || "暂无中文简介")}</div>
      <div class="repo-stats">${stats}</div>
      <div class="repo-meta">
        <span>主语言 <b>${escapeHtml(data.language || "—")}</b></span>
        <span>开源协议 <b>${escapeHtml(licenseText)}</b></span>
        <span>最后更新 <b>${formatRepoTime(data.updated_at)}</b></span>
        <span>默认分支 <b>${escapeHtml(branches.default_branch || "—")}</b></span>
        <span>最近推送 <b>${formatRepoTime(data.pushed_at)}</b></span>
      </div>
      ${notes}
      <div class="repo-foot">数据来源 GitHub · 拉取于 ${formatTime(data.fetched_at)}${data.cached ? "（缓存命中）" : ""}</div>
    </div>`;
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

export function renderSessionList(sessions, currentSessionId) {
  if (!sessions.length) {
    return `<div class="empty-state" style="margin-top:18px;font-size:12px;">暂无会话，点击上方开始</div>`;
  }
  return sessions
    .map((session) => {
      const active = session.id === currentSessionId ? "active" : "";
      const status = session.last_task_status
        ? `<span class="status ${session.last_task_status}" style="padding:1px 7px;font-size:10px;">${statusLabel(session.last_task_status)}</span>`
        : '<span class="meta">空白会话</span>';
      return `
        <div class="session-item ${active}" data-action="select-session" data-id="${escapeHtml(session.id)}" tabindex="0">
          <div class="title" title="${escapeHtml(session.title)}">${escapeHtml(session.title)}</div>
          <div class="meta"><span>${session.task_count} 个任务</span>${status}</div>
          <button class="session-delete" type="button" data-action="delete-session" data-id="${escapeHtml(session.id)}" title="删除会话" aria-label="删除会话">×</button>
        </div>`;
    })
    .join("");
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

export function renderInputCard({ session, system, submitting, error, overview }) {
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
        <span class="hint" style="align-self:flex-start;">仅支持公开仓库；可省略 https://，提交前会自动补全。</span>
      </div>
      <div class="repo-preview" id="repoPreview">${renderRepoOverview(overview, { compact: true })}</div>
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

function renderRepoOverviewSection(task, ui) {
  if (!task.repo_url) return "";
  const overview = ui?.overviews?.[task.id] || { status: "loading" };
  const refreshing = Boolean(overview.refreshing);
  return `
    <div class="section">
      <div class="section-head">
        <h3>仓库概况</h3>
        <span class="tag">GitHub</span>
        <button class="btn btn-ghost btn-small" type="button" data-action="refresh-overview" data-task="${escapeHtml(task.id)}" ${refreshing ? "disabled" : ""}>${refreshing ? "刷新中…" : "刷新"}</button>
      </div>
      <div class="section-body">${renderRepoOverview(overview)}</div>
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
      ${renderRepoOverviewSection(task, ui)}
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
              ${canStop ? `<button class="btn btn-small btn-danger" type="button" data-action="stop-task" data-id="${escapeHtml(task.id)}">停止</button>` : ""}
              ${canRerun ? `<button class="btn btn-small" type="button" data-action="rerun-task" data-id="${escapeHtml(task.id)}">重新运行</button>` : ""}
            </div>
          </div>
          ${expanded ? renderTaskBody(task, ui) : ""}
        </div>`;
    })
    .join("")}</div>`;
}
