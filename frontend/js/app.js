import { api, ApiError } from "./api.js?v=20261212-3";
import { initTheme } from "./theme.js?v=20261212-3";
import { TaskStreamManager } from "./stream.js?v=20261212-3";
import {
  formatTime,
  normalizeTask,
  renderBanner,
  renderEnvChips,
  renderInputCard,
  renderRepoOverview,
  renderSessionList,
  renderTasks,
} from "./render.js?v=20261212-3";

const state = {
  sessions: [],
  currentSessionId: null,
  session: null,
  tasks: {},
  expandedTaskId: null,
  ui: { diffRounds: {}, verifyRounds: {}, overviews: {} },
  inputOverview: { repoUrl: "", status: "idle", data: null, error: "" },
  system: null,
  settings: null,
  searchQuery: "",
  submitting: false,
  streamStates: {},
};

const REPO_PATTERN = /^https:\/\/github\.com\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;
const terminalStatuses = new Set(["done", "failed", "stopped"]);

let renderScheduled = false;
let toastTimer = null;
let draftTimer = null;
let searchTimer = null;
let searchSeq = 0;
let confirmResolver = null;
let overviewTimer = null;
let overviewRequestSeq = 0;
const refreshTimers = new Map();

const REPO_OVERVIEW_REFRESH_MS = 60000;

const streams = new TaskStreamManager({
  onEvent: (taskId, type, data) => applyEvent(taskId, type, data),
  onState: (taskId, streamState) => {
    state.streamStates[taskId] = streamState;
    updateConnState();
  },
  onError: () => {
    updateConnState();
  },
});

/* ---------------- 基础工具 ---------------- */

function scheduleRender() {
  if (renderScheduled) return;
  renderScheduled = true;
  requestAnimationFrame(() => {
    renderScheduled = false;
    renderTaskArea();
  });
}

function showToast(message, type = "") {
  const toast = document.getElementById("toast");
  toast.textContent = message;
  toast.className = `toast ${type}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.add("hidden"), 4200);
}

function setInputError(message) {
  const error = document.getElementById("inputError");
  if (!error) {
    if (message) showToast(message, "error");
    return;
  }
  error.textContent = message || "";
  error.classList.toggle("hidden", !message);
}

function normalizeRepoUrl(value) {
  let repo = String(value || "").trim();
  if (!repo) return "";
  repo = repo.replace(/^http:\/\//i, "https://");
  if (!/^https?:\/\//i.test(repo)) repo = `https://${repo}`;
  return repo.replace(/\.git$/i, "").replace(/\/+$/, "");
}

function updateConnState() {
  const el = document.getElementById("connState");
  const states = Object.values(state.streamStates);
  if (states.includes("open")) {
    el.textContent = "实时连接";
    el.className = "chip chip-stream live";
  } else if (states.includes("error") || states.includes("connecting")) {
    el.textContent = "连接中断 / 重连中";
    el.className = "chip chip-stream dead";
  } else {
    el.textContent = "实时连接待命";
    el.className = "chip chip-stream";
  }
}

/* ---------------- 渲染 ---------------- */

function renderSidebar() {
  document.getElementById("sessionList").innerHTML = renderSessionList(
    state.sessions,
    state.currentSessionId,
  );
}

function renderHeader() {
  document.getElementById("envChips").innerHTML = renderEnvChips(state.system);
  document.getElementById("serverTime").textContent = state.system
    ? `服务器时间 ${formatTime(state.system.server_time, true)}`
    : "";
}

function renderBannerArea() {
  const banner = document.getElementById("banner");
  const html = renderBanner(state.system, state.sessions, state.currentSessionId);
  banner.innerHTML = html;
  banner.classList.toggle("hidden", !html);
}

function renderInput() {
  const draftRepoUrl = normalizeRepoUrl(state.session?.draft?.repo_url || "");
  const overview =
    state.inputOverview.repoUrl && state.inputOverview.repoUrl === draftRepoUrl
      ? state.inputOverview
      : null;
  document.getElementById("inputHost").innerHTML = renderInputCard({
    session: state.session,
    system: state.system,
    submitting: state.submitting,
    error: "",
    overview,
  });
}

/* ---------------- 仓库概况 ---------------- */

function currentInputRepoUrl() {
  const repoUrl = normalizeRepoUrl(document.getElementById("repoInput")?.value || "");
  return REPO_PATTERN.test(repoUrl) ? repoUrl : "";
}

function patchRepoPreview() {
  const host = document.getElementById("repoPreview");
  if (!host) return;
  const repoUrl = currentInputRepoUrl();
  const overview =
    repoUrl && state.inputOverview.repoUrl === repoUrl ? state.inputOverview : null;
  host.innerHTML = overview ? renderRepoOverview(overview, { compact: true }) : "";
}

async function loadInputOverview(repoUrl, options = {}) {
  if (!repoUrl) {
    state.inputOverview = { repoUrl: "", status: "idle", data: null, error: "" };
    patchRepoPreview();
    return;
  }
  const seq = ++overviewRequestSeq;
  const previous = state.inputOverview;
  state.inputOverview = {
    repoUrl,
    status: previous.repoUrl === repoUrl && previous.data ? "ready" : "loading",
    data: previous.repoUrl === repoUrl ? previous.data : null,
    error: "",
  };
  patchRepoPreview();
  try {
    const payload = await api.getRepoOverview(repoUrl, options.force);
    if (seq !== overviewRequestSeq) return;
    state.inputOverview = {
      repoUrl,
      status: "ready",
      data: payload.data,
      error: "",
    };
  } catch (error) {
    if (seq !== overviewRequestSeq) return;
    state.inputOverview = {
      repoUrl,
      status: "error",
      data: null,
      error: error.message || "仓库概况读取失败",
    };
  }
  patchRepoPreview();
}

function scheduleInputOverview() {
  clearTimeout(overviewTimer);
  const repoUrl = currentInputRepoUrl();
  if (!repoUrl) {
    state.inputOverview = { repoUrl: "", status: "idle", data: null, error: "" };
    patchRepoPreview();
    return;
  }
  if (state.inputOverview.repoUrl === repoUrl && state.inputOverview.status === "ready") {
    patchRepoPreview();
    return;
  }
  overviewTimer = setTimeout(() => loadInputOverview(repoUrl), 600);
}

async function loadTaskOverview(taskId, options = {}) {
  const task = state.tasks[taskId];
  const repoUrl = task?.repo_url;
  if (!repoUrl) return;
  const previous = state.ui.overviews[taskId];
  state.ui.overviews[taskId] = {
    repoUrl,
    status: previous?.data ? "ready" : "loading",
    refreshing: Boolean(previous?.data),
    data: previous?.data || null,
    error: "",
  };
  scheduleRender();
  try {
    const payload = await api.getRepoOverview(repoUrl, options.force);
    state.ui.overviews[taskId] = {
      repoUrl,
      status: "ready",
      refreshing: false,
      data: payload.data,
      error: "",
    };
  } catch (error) {
    const message = error.message || "仓库概况读取失败";
    state.ui.overviews[taskId] = {
      repoUrl,
      status: previous?.data ? "ready" : "error",
      refreshing: false,
      data: previous?.data || null,
      error: message,
    };
    if (!previous?.data) showToast(message, "error");
  }
  scheduleRender();
}

function ensureTaskOverview(taskId) {
  const task = state.tasks[taskId];
  if (!task?.repo_url) return;
  const existing = state.ui.overviews[taskId];
  if (existing && existing.repoUrl === task.repo_url && existing.status === "ready") return;
  loadTaskOverview(taskId, { force: false });
}

function renderTaskArea() {
  document.getElementById("tasksHost").innerHTML = renderTasks(
    state.session,
    state.tasks,
    state.expandedTaskId,
    state.ui,
  );
  const scrollHost = document.querySelector(
    `[data-log-scroll="${CSS.escape(state.expandedTaskId || "")}"]`,
  );
  if (scrollHost) scrollHost.scrollTop = scrollHost.scrollHeight;
}

/* ---------------- 数据加载 ---------------- */

async function refreshSystemStatus() {
  try {
    const payload = await api.getSystemStatus();
    state.system = payload.data;
    renderHeader();
    renderBannerArea();
    const running = state.system.running_task;
    if (running) {
      if (!state.tasks[running.id]) {
        try {
          await ensureTaskDetail(running.id, true);
        } catch (error) {
          /* 任务可能刚好结束 */
        }
      }
      const task = state.tasks[running.id];
      if (task && task.status === "running" && !streams.isOpen(running.id)) {
        streams.open(running.id);
      }
      if (state.session && running.session_id === state.currentSessionId) {
        scheduleRender();
      }
    }
    if (!state.settings) {
      api.getSettings().then((settings) => {
        state.settings = settings.data;
      }).catch(() => {});
    }
  } catch (error) {
    document.getElementById("envChips").innerHTML =
      '<span class="chip bad">环境检查失败</span>';
  }
}

async function loadSessions(query = state.searchQuery) {
  const seq = ++searchSeq;
  try {
    const payload = await api.listSessions(query);
    if (seq !== searchSeq) return;
    state.sessions = payload.data;
    if (
      state.currentSessionId &&
      !state.sessions.some((item) => item.id === state.currentSessionId)
    ) {
      state.currentSessionId = null;
      state.session = null;
      renderInput();
      renderTaskArea();
    }
    renderSidebar();
  } catch (error) {
    showToast(error.message || "会话列表加载失败", "error");
  }
}

function mergeTaskSummaries(summaries) {
  for (const summary of summaries || []) {
    const existing = state.tasks[summary.id];
    if (existing && existing._full) {
      Object.assign(existing, {
        status: summary.status,
        current_stage: summary.current_stage,
        last_message: summary.last_message,
        last_event_id: summary.last_event_id,
        started_at: summary.started_at,
        ended_at: summary.ended_at,
        duration_ms: summary.duration_ms,
      });
    } else {
      state.tasks[summary.id] = normalizeTask({ ...summary, _full: false });
    }
  }
}

async function ensureTaskDetail(taskId, force = false) {
  const existing = state.tasks[taskId];
  if (existing && existing._full && !force) return existing;
  const payload = await api.getTask(taskId);
  const detail = normalizeTask({ ...payload.data, _full: true });
  state.tasks[taskId] = detail;
  if (state.session) {
    const summary = (state.session.tasks || []).find((item) => item.id === taskId);
    if (summary) {
      Object.assign(summary, {
        status: detail.status,
        current_stage: detail.current_stage,
        last_message: detail.last_message,
        last_event_id: detail.last_event_id,
        started_at: detail.started_at,
        ended_at: detail.ended_at,
        duration_ms: detail.duration_ms,
      });
    }
  }
  return detail;
}

async function selectSession(sessionId, options = {}) {
  if (!sessionId) return;
  if (state.currentSessionId === sessionId && state.session && !options.force) {
    if (options.taskId) {
      state.expandedTaskId = options.taskId;
      await ensureTaskDetail(options.taskId, true).catch(() => {});
      scheduleRender();
    }
    return;
  }
  try {
    const payload = await api.getSession(sessionId);
    state.currentSessionId = sessionId;
    state.session = payload.data;
    state.expandedTaskId = options.taskId || null;
    mergeTaskSummaries(payload.data.tasks);
    const running = (payload.data.tasks || []).filter((task) => task.status === "running");
    await Promise.all(
      running.map((task) => ensureTaskDetail(task.id, true).catch(() => {})),
    );
    if (!state.expandedTaskId) {
      const first = running[0] || (payload.data.tasks || [])[0];
      state.expandedTaskId = first ? first.id : null;
      if (state.expandedTaskId) await ensureTaskDetail(state.expandedTaskId, true).catch(() => {});
    }
    running.forEach((task) => streams.open(task.id));
    if (state.expandedTaskId) ensureTaskOverview(state.expandedTaskId);
    renderInput();
    renderTaskArea();
    renderSidebar();
    renderBannerArea();
  } catch (error) {
    showToast(error.message || "会话加载失败", "error");
  }
}

function refreshTaskDetail(taskId, force = true) {
  return ensureTaskDetail(taskId, force)
    .then(() => {
      if (state.tasks[taskId]?.status === "running" && !streams.isOpen(taskId)) {
        streams.open(taskId);
      }
      scheduleRender();
      renderSidebar();
    })
    .catch(() => {});
}

function scheduleTaskRefresh(taskId) {
  clearTimeout(refreshTimers.get(taskId));
  refreshTimers.set(
    taskId,
    setTimeout(() => {
      refreshTimers.delete(taskId);
      refreshTaskDetail(taskId, true);
    }, 300),
  );
}

async function refreshSessionSummary(sessionId) {
  if (state.currentSessionId === sessionId && state.session) {
    try {
      const payload = await api.getSession(sessionId);
      state.session = payload.data;
      mergeTaskSummaries(payload.data.tasks);
      renderTaskArea();
    } catch (error) {
      /* 会话可能已被删除 */
    }
  }
  loadSessions();
  refreshSystemStatus();
}

/* ---------------- 事件处理 ---------------- */

function applyEvent(taskId, type, data) {
  const task = state.tasks[taskId];
  if (!task) {
    ensureTaskDetail(taskId, true).then(() => scheduleRender()).catch(() => {});
    return;
  }

  if (type === "stage") {
    let entry = task.stages.find((item) => item.stage === data.stage);
    if (!entry) {
      entry = {
        stage: data.stage,
        status: data.status,
        message: data.message || "",
        round: data.round ?? null,
        started_at: null,
        ended_at: null,
      };
      task.stages.push(entry);
    }
    entry.status = data.status;
    if (data.message) entry.message = data.message;
    if (data.round !== null && data.round !== undefined) entry.round = data.round;
    if (data.status === "running" && !entry.started_at) entry.started_at = data.at;
    if (["done", "failed", "stopped"].includes(data.status)) entry.ended_at = data.at;
    task.current_stage = data.stage;
    if (data.message) task.last_message = data.message;
  } else if (type === "log") {
    task.logs.push({
      at: data.at,
      stage: data.stage,
      level: data.level,
      message: data.message,
    });
    if (task.logs.length > 200) {
      task.logs.splice(0, task.logs.length - 200);
      task.logs_truncated = true;
    }
    task.last_message = data.message;
  } else if (type === "task_card") {
    task.task_card = data.task_card;
  } else if (type === "context") {
    task.context = data.context;
  } else if (type === "diff") {
    const existing = task.diffs.find((item) => item.round === data.round);
    if (existing) {
      existing.files = data.files || existing.files;
    } else {
      task.diffs.push({ round: data.round, raw: "", files: data.files || [] });
    }
    task.diffs.sort((a, b) => a.round - b.round);
    scheduleTaskRefresh(taskId);
  } else if (type === "verify") {
    const verification = data.verification;
    const index = task.verifications.findIndex((item) => item.round === verification.round);
    if (index >= 0) task.verifications[index] = verification;
    else task.verifications.push(verification);
    task.verifications.sort((a, b) => a.round - b.round);
    task.last_message = `第 ${verification.round} 轮验证：${verification.status}`;
  } else if (type === "review") {
    task.review = data.review;
  } else if (type === "task_done") {
    task.status = "done";
    task.current_stage = "done";
    task.duration_ms = data.duration_ms ?? task.duration_ms;
    task.last_message = "任务完成，可查看 diff、验证结果与审查意见";
    handleTerminal(task);
  } else if (type === "task_failed") {
    task.status = "failed";
    task.current_stage = data.stage || task.current_stage;
    task.failure = {
      stage: data.stage,
      reason: data.reason,
      last_log: data.last_log || null,
      at: data.at,
    };
    task.last_message = data.reason;
    handleTerminal(task);
  } else if (type === "task_stopped") {
    task.status = "stopped";
    task.last_message = "任务已停止，已保留中间结果与日志";
    handleTerminal(task);
  }
  scheduleRender();
}

function handleTerminal(task) {
  streams.close(task.id);
  refreshTaskDetail(task.id, true);
  refreshSessionSummary(task.session_id);
  if (task.status === "done") showToast("任务已完成", "ok");
  else if (task.status === "failed") showToast(`任务失败：${task.failure?.reason || ""}`, "error");
  else showToast("任务已停止", "");
}

/* ---------------- 操作 ---------------- */

function insertNewlineAtCursor(textarea) {
  const start = textarea.selectionStart ?? textarea.value.length;
  const end = textarea.selectionEnd ?? textarea.value.length;
  const nextValue =
    textarea.value.slice(0, start) + "\n" + textarea.value.slice(end);
  if (nextValue.length > 2000) return;
  textarea.value = nextValue;
  const cursor = start + 1;
  textarea.selectionStart = cursor;
  textarea.selectionEnd = cursor;
  textarea.dispatchEvent(new Event("input", { bubbles: true }));
}

async function submitTask() {
  if (state.submitting) return;
  const repoValue = document.getElementById("repoInput")?.value || "";
  const requirement = (document.getElementById("reqInput")?.value || "").trim();
  const repoUrl = normalizeRepoUrl(repoValue);
  setInputError("");

  if (!repoUrl || !REPO_PATTERN.test(repoUrl)) {
    setInputError("仓库地址必须为公开 GitHub 仓库，格式如 https://github.com/owner/repo");
    return;
  }
  if (!requirement) {
    setInputError("请填写需求描述");
    return;
  }
  if (requirement.length > 2000) {
    setInputError("需求不能超过 2000 字");
    return;
  }

  const button = document.getElementById("submitTaskBtn");
  state.submitting = true;
  if (button) {
    button.disabled = true;
    button.textContent = "正在启动…";
  }
  try {
    let sessionId = state.currentSessionId;
    let sessionTitle = state.session?.title;
    if (!sessionId) {
      const created = await api.createSession();
      sessionId = created.data.id;
      sessionTitle = created.data.title;
      state.currentSessionId = sessionId;
      state.session = created.data;
      mergeTaskSummaries(created.data.tasks);
      renderInput();
    }
    const response = await api.createTask(sessionId, repoUrl, requirement);
    const data = response.data;
    const newTask = normalizeTask({
      id: data.task_id,
      session_id: data.session_id,
      trace_id: data.trace_id,
      repo_url: repoUrl,
      requirement,
      status: "running",
      current_stage: data.current_stage,
      created_at: data.created_at,
      last_message: "任务已受理，正在克隆仓库",
      last_event_id: 0,
      _full: false,
    });
    state.tasks[newTask.id] = newTask;
    state.expandedTaskId = newTask.id;
    if (state.session) {
      state.session.draft = {
        repo_url: "",
        requirement: "",
        updated_at: new Date().toISOString(),
      };
      state.session.tasks = state.session.tasks || [];
      state.session.tasks.unshift(normalizeTask(newTask));
    }
    state.inputOverview = { repoUrl: "", status: "idle", data: null, error: "" };
    renderInput();
    renderTaskArea();
    streams.open(newTask.id);
    ensureTaskOverview(newTask.id);
    showToast(`任务已创建${sessionTitle ? `（${sessionTitle}）` : ""}`, "ok");
    await Promise.all([loadSessions(), refreshSessionSummary(sessionId)]);
    refreshTaskDetail(newTask.id, true);
  } catch (error) {
    const message = error instanceof ApiError ? error.message : "任务创建失败";
    setInputError(message);
    showToast(message, "error");
  } finally {
    state.submitting = false;
    const currentButton = document.getElementById("submitTaskBtn");
    if (currentButton) {
      currentButton.disabled = false;
      currentButton.textContent = state.session ? "启动任务" : "创建会话并启动任务";
    }
  }
}

async function stopTask(taskId) {
  try {
    await api.stopTask(taskId);
    showToast("停止请求已受理，等待任务收尾", "ok");
    setTimeout(() => refreshTaskDetail(taskId, true), 900);
  } catch (error) {
    showToast(error.message || "停止任务失败", "error");
  }
}

async function rerunTask(taskId) {
  try {
    const response = await api.rerunTask(taskId);
    const data = response.data;
    const source = state.tasks[taskId];
    const newTask = normalizeTask({
      id: data.task_id,
      session_id: data.session_id,
      trace_id: data.trace_id,
      repo_url: source?.repo_url || "",
      requirement: source?.requirement || "",
      status: "running",
      current_stage: data.current_stage,
      created_at: data.created_at,
      last_message: "重跑任务已受理",
      last_event_id: 0,
      _full: false,
    });
    state.tasks[newTask.id] = newTask;
    state.expandedTaskId = newTask.id;
    streams.open(newTask.id);
    ensureTaskOverview(newTask.id);
    scheduleRender();
    showToast("已生成新的重跑任务", "ok");
    await Promise.all([loadSessions(), refreshSessionSummary(data.session_id)]);
    refreshTaskDetail(newTask.id, true);
  } catch (error) {
    showToast(error.message || "重跑失败", "error");
  }
}

function showConfirm(title, message) {
  document.getElementById("confirmTitle").textContent = title;
  document.getElementById("confirmMessage").textContent = message;
  document.getElementById("confirmModal").classList.remove("hidden");
  return new Promise((resolve) => {
    confirmResolver = resolve;
  });
}

function closeConfirm(result) {
  document.getElementById("confirmModal").classList.add("hidden");
  if (confirmResolver) {
    confirmResolver(result);
    confirmResolver = null;
  }
}

async function deleteSession(sessionId) {
  const session = state.sessions.find((item) => item.id === sessionId) || state.session;
  const hasRunning = Boolean(session?.running_task_id);
  const confirmed = await showConfirm(
    "删除会话",
    `将删除会话、任务历史、草稿与任务工作目录，删除后不可恢复。${hasRunning ? "该会话有运行中的任务，确认后将先取消任务。" : ""}`,
  );
  if (!confirmed) return;
  try {
    await api.deleteSession(sessionId, hasRunning);
    state.sessions = state.sessions.filter((item) => item.id !== sessionId);
    Object.values(state.tasks)
      .filter((task) => task.session_id === sessionId)
      .forEach((task) => streams.close(task.id));
    if (state.currentSessionId === sessionId) {
      state.currentSessionId = null;
      state.session = null;
      state.expandedTaskId = null;
      if (state.sessions.length) {
        await selectSession(state.sessions[0].id);
      } else {
        renderInput();
        renderTaskArea();
      }
    }
    renderSidebar();
    showToast("会话已删除", "ok");
  } catch (error) {
    showToast(error.message || "删除会话失败", "error");
  }
}

async function openSettings() {
  try {
    const payload = await api.getSettings();
    state.settings = payload.data;
    const form = document.getElementById("settingsForm");
    for (const [key, value] of Object.entries(payload.data)) {
      if (form.elements[key]) form.elements[key].value = value;
    }
    document.getElementById("settingsError").classList.add("hidden");
    document.getElementById("settingsModal").classList.remove("hidden");
  } catch (error) {
    showToast(error.message || "读取配置失败", "error");
  }
}

async function saveSettings(event) {
  event.preventDefault();
  const form = document.getElementById("settingsForm");
  const errorBox = document.getElementById("settingsError");
  const values = {};
  for (const key of [
    "max_retry_rounds",
    "max_context_files",
    "clone_timeout_sec",
    "container_timeout_sec",
    "task_timeout_sec",
  ]) {
    values[key] = Number(form.elements[key].value);
  }
  if (values.task_timeout_sec < values.container_timeout_sec) {
    errorBox.textContent = "任务总超时必须大于等于单轮容器超时";
    errorBox.classList.remove("hidden");
    return;
  }
  try {
    const payload = await api.updateSettings(values);
    state.settings = payload.data;
    document.getElementById("settingsModal").classList.add("hidden");
    showToast("运行配置已更新（仅当前进程生效）", "ok");
  } catch (error) {
    errorBox.textContent = error.message || "保存配置失败";
    errorBox.classList.remove("hidden");
  }
}

function scheduleDraftSave() {
  if (!state.currentSessionId) return;
  const sessionId = state.currentSessionId;
  clearTimeout(draftTimer);
  draftTimer = setTimeout(async () => {
    if (state.currentSessionId !== sessionId) return;
    const repoUrl = document.getElementById("repoInput")?.value || "";
    const requirement = document.getElementById("reqInput")?.value || "";
    try {
      const payload = await api.saveDraft(sessionId, {
        repo_url: repoUrl,
        requirement,
      });
      if (state.session && state.session.id === sessionId) {
        state.session.draft = payload.data;
      }
    } catch (error) {
      /* 草稿保存失败不打断输入，提交时会再次校验 */
    }
  }, 700);
}

/* ---------------- 事件绑定 ---------------- */

function bindEvents() {
  document.getElementById("newSessionBtn").addEventListener("click", async () => {
    const button = document.getElementById("newSessionBtn");
    if (button.dataset.busy === "1") return;
    button.dataset.busy = "1";
    try {
      state.searchQuery = "";
      const searchInput = document.getElementById("sessionSearch");
      if (searchInput) searchInput.value = "";
      await loadSessions("");
      const blank = state.sessions.find((item) => item.task_count === 0);
      if (blank) {
        if (blank.id === state.currentSessionId) {
          document.getElementById("repoInput")?.focus();
          return;
        }
        await selectSession(blank.id);
        return;
      }
      const created = await api.createSession();
      state.sessions.unshift(created.data);
      await selectSession(created.data.id, { force: true });
    } catch (error) {
      showToast(error.message || "新建会话失败", "error");
    } finally {
      delete button.dataset.busy;
    }
  });

  document.getElementById("settingsBtn").addEventListener("click", openSettings);
  document.getElementById("settingsForm").addEventListener("submit", saveSettings);
  document.getElementById("confirmCancel").addEventListener("click", () => closeConfirm(false));
  document.getElementById("confirmOk").addEventListener("click", () => closeConfirm(true));

  document.addEventListener("click", async (event) => {
    const target = event.target.closest("[data-action]");
    if (!target) return;
    const action = target.dataset.action;
    if (action === "select-session") {
      await selectSession(target.dataset.id);
    } else if (action === "delete-session") {
      event.stopPropagation();
      await deleteSession(target.dataset.id);
    } else if (action === "submit-task") {
      await submitTask();
    } else if (action === "toggle-task") {
      const taskId = target.dataset.id;
      if (state.expandedTaskId === taskId) {
        state.expandedTaskId = null;
        renderTaskArea();
        return;
      }
      state.expandedTaskId = taskId;
      renderTaskArea();
      await ensureTaskDetail(taskId, true).catch(() => {});
      ensureTaskOverview(taskId);
      if (state.tasks[taskId]?.status === "running") streams.open(taskId);
      renderTaskArea();
    } else if (action === "refresh-overview") {
      await loadTaskOverview(target.dataset.task, { force: true });
    } else if (action === "stop-task") {
      await stopTask(target.dataset.id);
    } else if (action === "rerun-task") {
      await rerunTask(target.dataset.id);
    } else if (action === "diff-round") {
      state.ui.diffRounds[target.dataset.task] = Number(target.dataset.round);
      renderTaskArea();
    } else if (action === "verify-round") {
      state.ui.verifyRounds[target.dataset.task] = Number(target.dataset.round);
      renderTaskArea();
    } else if (action === "copy-diff") {
      const task = state.tasks[target.dataset.task];
      const round = Number(target.dataset.round);
      const diff = task?.diffs.find((item) => item.round === round);
      if (diff?.raw) {
        await navigator.clipboard.writeText(diff.raw);
        showToast("diff 已复制", "ok");
      }
    } else if (action === "go-running") {
      await selectSession(target.dataset.session, { taskId: target.dataset.task });
      const taskId = target.dataset.task;
      state.expandedTaskId = taskId;
      await ensureTaskDetail(taskId, true).catch(() => {});
      ensureTaskOverview(taskId);
      renderTaskArea();
    } else if (action === "close-settings") {
      document.getElementById("settingsModal").classList.add("hidden");
    }
  });

  document.addEventListener("input", (event) => {
    if (event.target.id === "sessionSearch") {
      state.searchQuery = event.target.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => loadSessions(state.searchQuery), 300);
    } else if (event.target.id === "reqInput") {
      const counter = document.getElementById("charCount");
      if (counter) counter.textContent = `${event.target.value.length} / 2000`;
      scheduleDraftSave();
    } else if (event.target.id === "repoInput") {
      scheduleDraftSave();
      scheduleInputOverview();
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.target.id === "reqInput" && event.key === "Enter") {
      if (event.isComposing) return;
      // Enter 发起任务；Ctrl/Shift/Alt/Meta + Enter 显式插入换行
      if (event.ctrlKey || event.shiftKey || event.altKey || event.metaKey) {
        event.preventDefault();
        insertNewlineAtCursor(event.target);
        return;
      }
      event.preventDefault();
      submitTask();
      return;
    }
    if (event.key !== "Enter" && event.key !== " ") return;
    const item = event.target.closest?.(".session-item[data-action='select-session']");
    if (item) {
      event.preventDefault();
      selectSession(item.dataset.id);
    }
  });

  const settingsModal = document.getElementById("settingsModal");
  settingsModal.addEventListener("click", (event) => {
    if (event.target === settingsModal) settingsModal.classList.add("hidden");
  });

  window.addEventListener("beforeunload", () => streams.closeAll());
}

/* ---------------- 轮询兜底 ---------------- */

async function pollRunningTasks() {
  const running = Object.values(state.tasks).filter((task) => task.status === "running");
  for (const task of running) {
    if (streams.isOpen(task.id)) continue;
    try {
      const payload = await api.getTask(task.id);
      const detail = normalizeTask({ ...payload.data, _full: true });
      state.tasks[task.id] = detail;
      if (terminalStatuses.has(detail.status)) {
        handleTerminal(detail);
      }
      scheduleRender();
    } catch (error) {
      /* 忽略单次轮询错误 */
    }
  }
}

/* ---------------- 启动 ---------------- */

function refreshVisibleOverview() {
  if (document.hidden || !state.expandedTaskId) return;
  const overview = state.ui.overviews[state.expandedTaskId];
  if (!overview || overview.status !== "ready" || overview.refreshing) return;
  loadTaskOverview(state.expandedTaskId, { force: false });
}

async function bootstrap() {
  initTheme();
  bindEvents();
  renderHeader();
  renderSidebar();
  await Promise.allSettled([refreshSystemStatus(), loadSessions()]);
  if (!state.currentSessionId && state.sessions.length) {
    await selectSession(state.sessions[0].id);
  } else {
    renderInput();
    renderTaskArea();
  }
  const draftRepoUrl = currentInputRepoUrl();
  if (draftRepoUrl) loadInputOverview(draftRepoUrl);
  setInterval(refreshSystemStatus, 15000);
  setInterval(pollRunningTasks, 5000);
  setInterval(refreshVisibleOverview, REPO_OVERVIEW_REFRESH_MS);
}

bootstrap();
