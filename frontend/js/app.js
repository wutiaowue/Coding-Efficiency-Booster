import { api, ApiError, streamAiChat } from "./api.js?v=20261213-36";
import { initTheme } from "./theme.js?v=20261213-21";
import { TaskStreamManager } from "./stream.js?v=20261213-21";
import { RepoOverviewCard } from "./components/repo-overview-card.js?v=20261213-21";
import { renderMarkdown } from "./utils/markdown.js?v=20261213-21";
import {
  AI_PANEL_DEFAULT_WIDTH,
  AI_PANEL_STORAGE_KEY,
  SIDEBAR_DEFAULT_WIDTH,
  SIDEBAR_STORAGE_KEY,
  clampAiPanelWidth,
  clampSidebarWidth,
} from "./utils/layout.js?v=20261213-21";
import {
  escapeHtml,
  filterProjectHistory,
  formatTime,
  normalizeTask,
  renderBanner,
  renderChatComposer,
  renderChatThread,
  renderEnvChips,
  renderFavorites,
  renderInputCard,
  renderProjectHistory,
  renderRecommendations,
  renderRecommendProfile,
  renderSessionList,
  renderTasks,
} from "./render.js?v=20261215-47";

const state = {
  sessions: [],
  currentSessionId: null,
  session: null,
  tasks: {},
  // 多个任务执行详情可同时展开：记录已展开的 task_id 集合
  expandedTaskIds: new Set(),
  ui: { diffRounds: {}, verifyRounds: {} },
  view: "workbench",
  projects: {
    repoUrl: "",
    data: null,
    history: [],
    historyLoading: false,
    historyError: "",
    historyQuery: "",
    activeId: null,
    // 历史总结记录超过 6 条时的展开状态；生成新总结后自动回到折叠态
    historyExpanded: false,
  },
  ai: {
    open: false,
    repoName: "",
    conversationId: null,
    conversationTitle: "",
    model: "",
    configured: true,
    messages: [],
    loadingHistory: false,
    historyError: "",
    streaming: false,
    abort: null,
    quotes: [],
    attachments: [],
    lastPayload: null,
    voice: {
      supported: false,
      listening: false,
      transcribing: false,
      socket: null,
      stream: null,
      context: null,
      source: null,
      processor: null,
      committed: "",
      liveText: "",
      timer: null,
      resetTimer: null,
    },
  },
  aiHistory: {
    mode: "latest",
    q: "",
    page: 1,
    pageSize: 10,
    loading: false,
    error: "",
    data: null,
    collapsed: new Set(),
    seq: 0,
  },
  recommendations: {
    loading: false,
    error: "",
    data: null,
    loaded: false,
  },
  // 我的收藏：items 为后端返回的收藏项目，star 状态由 full_name 小写匹配
  favorites: {
    items: [],
    loading: false,
    error: "",
    loaded: false,
  },
  chat: {
    messages: [],
    loading: false,
    error: "",
    sending: false,
    attachments: [],
    voice: {
      supported: false,
      listening: false,
      transcribing: false,
      socket: null,
      stream: null,
      context: null,
      source: null,
      processor: null,
      committed: "",
      liveText: "",
      timer: null,
      resetTimer: null,
    },
  },
  recommendPreview: {
    seq: 0,
    repoUrl: "",
    fullName: "",
  },
  system: null,
  settings: null,
  searchQuery: "",
  // 会话历史超过 6 条时的展开状态；新增任务后自动回到折叠态
  sessionListExpanded: false,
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
let overviewRequestSeq = 0;
let historyRequestSeq = 0;
let aiHistorySeq = 0;
let chatRequestSeq = 0;
let aiRenderTimer = null;
let aiHistorySearchTimer = null;
let sessionPress = null;
let sessionMenuId = null;
let sessionMenuKind = null;
let renameSessionId = null;
let renameKind = "session";
let projectCard = null;
let recommendPreviewCard = null;
const refreshTimers = new Map();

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
  // 与后端一致：允许 `owner/repo` 简写
  if (/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repo)) {
    repo = `https://github.com/${repo}`;
  } else if (!/^https?:\/\//i.test(repo)) {
    repo = `https://${repo}`;
  }
  return repo.replace(/\.git$/i, "").replace(/\/+$/, "");
}

function updateConnState() {
  const el = document.getElementById("connState");
  if (!el) return;
  const states = Object.values(state.streamStates);
  if (states.includes("open")) {
    el.textContent = "实时连接";
    el.className = "chip stream live";
  } else if (states.includes("error") || states.includes("connecting")) {
    el.textContent = "连接中断 / 重连中";
    el.className = "chip stream dead";
  } else {
    el.textContent = "实时连接待命";
    el.className = "chip stream";
  }
}

/* ---------------- 侧边栏宽度拖拽 ---------------- */

function applySidebarWidth(width) {
  document
    .querySelector(".app-shell")
    ?.style.setProperty("--sidebar-width", `${width}px`);
}

function initSidebarResize() {
  const handle = document.getElementById("sidebarResizer");
  const sidebar = document.getElementById("appSidebar");
  if (!handle || !sidebar) return;
  const stored = Number(localStorage.getItem(SIDEBAR_STORAGE_KEY));
  const hasStored = Number.isFinite(stored) && stored > 0;
  const measured = sidebar.getBoundingClientRect().width;
  let currentWidth = clampSidebarWidth(
    hasStored ? stored : measured || SIDEBAR_DEFAULT_WIDTH,
    window.innerWidth,
  );
  if (hasStored) applySidebarWidth(currentWidth);
  if (window.matchMedia("(max-width: 760px)").matches) return;

  let dragging = false;
  let startX = 0;
  let startWidth = currentWidth;

  const persist = () => localStorage.setItem(SIDEBAR_STORAGE_KEY, String(currentWidth));
  const onMove = (event) => {
    if (!dragging) return;
    currentWidth = clampSidebarWidth(
      startWidth + event.clientX - startX,
      window.innerWidth,
    );
    applySidebarWidth(currentWidth);
  };
  const stopDrag = () => {
    if (!dragging) return;
    dragging = false;
    handle.classList.remove("dragging");
    document.body.classList.remove("sidebar-resizing");
    handle.removeEventListener("pointermove", onMove);
    handle.removeEventListener("pointerup", stopDrag);
    handle.removeEventListener("pointercancel", stopDrag);
    persist();
  };

  handle.addEventListener("pointerdown", (event) => {
    if (window.matchMedia("(max-width: 760px)").matches) return;
    event.preventDefault();
    dragging = true;
    startX = event.clientX;
    startWidth = currentWidth;
    handle.classList.add("dragging");
    document.body.classList.add("sidebar-resizing");
    handle.setPointerCapture?.(event.pointerId);
    handle.addEventListener("pointermove", onMove);
    handle.addEventListener("pointerup", stopDrag);
    handle.addEventListener("pointercancel", stopDrag);
  });

  handle.addEventListener("dblclick", () => {
    currentWidth = SIDEBAR_DEFAULT_WIDTH;
    applySidebarWidth(currentWidth);
    persist();
  });

  handle.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    currentWidth = clampSidebarWidth(
      currentWidth + (event.key === "ArrowLeft" ? -16 : 16),
      window.innerWidth,
    );
    applySidebarWidth(currentWidth);
    persist();
  });

  window.addEventListener("resize", () => {
    if (window.matchMedia("(max-width: 760px)").matches) return;
    const clamped = clampSidebarWidth(currentWidth, window.innerWidth);
    if (clamped !== currentWidth) {
      currentWidth = clamped;
      applySidebarWidth(currentWidth);
    }
  });
}

/* ---------------- AI 面板宽度拖拽 ---------------- */

function applyAiPanelWidth(width) {
  // 面板是 .app-shell 的兄弟节点，变量必须写在根节点才能同时被面板与布局继承
  document.documentElement.style.setProperty("--ai-panel-width", `${width}px`);
}

function initAiPanelResize() {
  const handle = document.getElementById("aiResizer");
  if (!handle) return;
  const stored = Number(localStorage.getItem(AI_PANEL_STORAGE_KEY));
  const hasStored = Number.isFinite(stored) && stored > 0;
  let currentWidth = clampAiPanelWidth(
    hasStored ? stored : AI_PANEL_DEFAULT_WIDTH,
    window.innerWidth,
  );
  if (hasStored) applyAiPanelWidth(currentWidth);

  let dragging = false;
  let startX = 0;
  let startWidth = currentWidth;

  const persist = () => localStorage.setItem(AI_PANEL_STORAGE_KEY, String(currentWidth));
  const onMove = (event) => {
    if (!dragging) return;
    // 向左拖拽增宽，向右拖拽收窄
    currentWidth = clampAiPanelWidth(
      startWidth + startX - event.clientX,
      window.innerWidth,
    );
    applyAiPanelWidth(currentWidth);
  };
  const stopDrag = () => {
    if (!dragging) return;
    dragging = false;
    handle.classList.remove("dragging");
    document.body.classList.remove("ai-panel-resizing");
    handle.removeEventListener("pointermove", onMove);
    handle.removeEventListener("pointerup", stopDrag);
    handle.removeEventListener("pointercancel", stopDrag);
    persist();
  };

  handle.addEventListener("pointerdown", (event) => {
    if (window.matchMedia("(max-width: 900px)").matches) return;
    event.preventDefault();
    dragging = true;
    startX = event.clientX;
    startWidth = currentWidth;
    handle.classList.add("dragging");
    document.body.classList.add("ai-panel-resizing");
    handle.setPointerCapture?.(event.pointerId);
    handle.addEventListener("pointermove", onMove);
    handle.addEventListener("pointerup", stopDrag);
    handle.addEventListener("pointercancel", stopDrag);
  });

  handle.addEventListener("dblclick", () => {
    currentWidth = AI_PANEL_DEFAULT_WIDTH;
    applyAiPanelWidth(currentWidth);
    persist();
  });

  handle.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    currentWidth = clampAiPanelWidth(
      currentWidth + (event.key === "ArrowLeft" ? 16 : -16),
      window.innerWidth,
    );
    applyAiPanelWidth(currentWidth);
    persist();
  });

  window.addEventListener("resize", () => {
    const clamped = clampAiPanelWidth(currentWidth, window.innerWidth);
    if (clamped !== currentWidth) {
      currentWidth = clamped;
      applyAiPanelWidth(currentWidth);
    }
  });
}

/* ---------------- 渲染 ---------------- */

function renderSidebar() {
  document.getElementById("sessionList").innerHTML = renderSessionList(
    state.sessions,
    state.currentSessionId,
    { expanded: state.sessionListExpanded },
  );
  revealActiveSession();
}

/** 让当前会话始终处于可见区域：新增会话后自动滚动到该条目 */
function revealActiveSession() {
  const item = document.querySelector("#sessionList .session-item.active");
  if (item) item.scrollIntoView({ block: "nearest" });
}

/** 就地切换折叠状态，避免重建列表导致高度过渡动画被打断 */
function toggleSessionList(button) {
  const extra = document.querySelector("#sessionList .session-extra");
  if (!extra) return;
  state.sessionListExpanded = !state.sessionListExpanded;
  const expanded = state.sessionListExpanded;
  const inner = extra.querySelector(".session-extra-inner");
  extra.classList.toggle("open", expanded);
  extra.setAttribute("aria-hidden", expanded ? "false" : "true");
  if (inner) inner.inert = !expanded;
  const trigger = button || document.querySelector("#sessionList .session-more");
  if (trigger) {
    trigger.setAttribute("aria-expanded", String(expanded));
    trigger.textContent = expanded ? "收起" : "展开更多";
  }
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
  const host = document.getElementById("inputHost");
  if (!host) return;
  host.innerHTML = renderChatComposer({ sending: state.chat.sending, error: "" });
  state.chat.voice.supported = chatVoiceSupported();
  updateChatVoiceButton();
  renderChatAttachments();
  updateChatScrollButton();
}

/* ---------------- 视图切换与项目展示 ---------------- */

const VIEW_HOSTS = {
  workbench: "workbenchView",
  projects: "projectsView",
  favorites: "favoritesView",
  recommendations: "recommendView",
};

/** 进入项目展示页时预填的仓库：会话草稿 > 展开任务 > 会话最近任务。 */
function currentOverviewRepo() {
  const draftRepo = normalizeRepoUrl(state.session?.draft?.repo_url || "");
  if (REPO_PATTERN.test(draftRepo)) return draftRepo;
  for (const taskId of state.expandedTaskIds) {
    const expanded = state.tasks[taskId];
    if (expanded?.repo_url) return expanded.repo_url;
  }
  const latest = (state.session?.tasks || [])[0];
  return latest?.repo_url || "";
}

function setProjectError(message) {
  const errorBox = document.getElementById("projectError");
  if (!errorBox) return;
  errorBox.textContent = message || "";
  errorBox.classList.toggle("hidden", !message);
}

/** 渲染左侧历史总结记录列表与条数。 */
function renderProjectHistoryArea() {
  const host = document.getElementById("projectHistoryList");
  if (!host) return;
  const projects = state.projects;
  const query = String(projects.historyQuery || "").trim();
  const visibleHistory = filterProjectHistory(projects.history, query);
  host.innerHTML = renderProjectHistory(visibleHistory, projects.activeId, {
    loading: projects.historyLoading && !projects.history.length,
    error: projects.historyError,
    expanded: projects.historyExpanded,
    query,
    favoriteSlugs: favoriteSlugMap(),
  });
  const count = document.getElementById("projectHistoryCount");
  if (count) {
    if (!projects.history.length) count.textContent = "尚未生成";
    else if (query) count.textContent = `匹配 ${visibleHistory.length} / ${projects.history.length} 条`;
    else count.textContent = `${projects.history.length} 条 · 点击回看`;
  }
  revealActiveProjectHistory();
}

/** 让当前回看的历史记录处于可见区域 */
function revealActiveProjectHistory() {
  const item = document.querySelector(
    "#projectHistoryList .project-history-item.active",
  );
  if (item) item.scrollIntoView({ block: "nearest" });
}

/** 就地切换历史记录折叠状态，保留高度过渡动画 */
function toggleProjectHistory(button) {
  const root = document.getElementById("projectHistoryList");
  const extra = root?.querySelector(".history-extra");
  if (!extra) return;
  state.projects.historyExpanded = !state.projects.historyExpanded;
  const expanded = state.projects.historyExpanded;
  const inner = extra.querySelector(".history-extra-inner");
  extra.classList.toggle("open", expanded);
  extra.setAttribute("aria-hidden", expanded ? "false" : "true");
  if (inner) inner.inert = !expanded;
  const trigger = button || root.querySelector(".history-more");
  if (trigger) {
    trigger.setAttribute("aria-expanded", String(expanded));
    trigger.textContent = expanded ? "收起" : "展开更多";
  }
}

/** 拉取历史总结列表；selectFullName 用于生成成功后定位刚写入的记录。 */
async function loadProjectHistory(options = {}) {
  const seq = ++historyRequestSeq;
  state.projects.historyLoading = true;
  state.projects.historyError = "";
  // 生成新总结后回到折叠态，保证刚写入的记录出现在可见区域
  if (options.selectFullName) {
    state.projects.historyExpanded = false;
    state.projects.historyQuery = "";
    const searchInput = document.getElementById("projectHistorySearch");
    if (searchInput) searchInput.value = "";
  }
  renderProjectHistoryArea();
  try {
    const payload = await api.listProjectSummaries(30);
    if (seq !== historyRequestSeq) return;
    const items = payload.data || [];
    state.projects.history = items;
    if (options.selectFullName) {
      const needle = String(options.selectFullName).toLowerCase();
      const match = items.find(
        (item) => String(item.full_name).toLowerCase() === needle,
      );
      state.projects.activeId = match ? match.id : null;
    } else if (
      state.projects.activeId &&
      !items.some((item) => item.id === state.projects.activeId)
    ) {
      state.projects.activeId = null;
    }
  } catch (error) {
    if (seq !== historyRequestSeq) return;
    state.projects.historyError = error.message || "历史记录加载失败";
  } finally {
    if (seq === historyRequestSeq) {
      state.projects.historyLoading = false;
      renderProjectHistoryArea();
    }
  }
}

/** 点击历史记录：在右侧展示该条总结，不重新请求 GitHub。 */
async function openProjectSummary(summaryId) {
  const item = state.projects.history.find((entry) => entry.id === summaryId);
  if (!item || state.projects.activeId === summaryId) return;
  const previous = {
    activeId: state.projects.activeId,
    data: state.projects.data,
    repoUrl: state.projects.repoUrl,
  };
  state.projects.activeId = summaryId;
  renderProjectHistoryArea();
  const seq = ++overviewRequestSeq;
  projectCard?.update({ status: "loading", data: null, error: "", refreshing: false });
  try {
    const payload = await api.getProjectSummary(summaryId);
    if (seq !== overviewRequestSeq) return;
    Object.assign(state.projects, {
      repoUrl: payload.data.repo_url || item.repo_url,
      data: payload.data,
    });
    projectCard?.update({
      status: "ready",
      data: payload.data,
      error: "",
      refreshing: false,
    });
    refreshAiContext();
  } catch (error) {
    if (seq !== overviewRequestSeq) return;
    Object.assign(state.projects, previous);
    renderProjectHistoryArea();
    projectCard?.update({
      status: previous.data ? "ready" : "idle",
      data: previous.data,
      error: "",
      refreshing: false,
    });
    refreshAiContext();
    showToast(error.message || "历史总结读取失败", "error");
  }
}

/** 历史总结排序：置顶优先，其余按最近生成时间倒序 */
function sortProjectHistory() {
  state.projects.history.sort((a, b) => {
    if (Boolean(a.pinned) !== Boolean(b.pinned)) return a.pinned ? -1 : 1;
    return String(b.updated_at || "").localeCompare(String(a.updated_at || ""));
  });
}

/** 置顶/取消置顶历史总结，列表即时重排并给出反馈 */
async function toggleProjectPin(summaryId) {
  const item = state.projects.history.find((entry) => entry.id === summaryId);
  if (!item) return;
  const nextPinned = !item.pinned;
  try {
    await api.setProjectSummaryPinned(summaryId, nextPinned);
    item.pinned = nextPinned;
    sortProjectHistory();
    renderProjectHistoryArea();
    showToast(nextPinned ? "已置顶历史总结" : "已取消置顶", "ok");
  } catch (error) {
    showToast(error.message || "置顶操作失败", "error");
  }
}

/** 删除历史总结：二次确认后同步后端并刷新列表 */
async function deleteProjectHistory(summaryId) {
  const item = state.projects.history.find((entry) => entry.id === summaryId);
  if (!item) return;
  const confirmed = await showConfirm(
    "删除历史总结",
    `将删除「${item.full_name}」的历史总结记录，删除后不可恢复。`,
  );
  if (!confirmed) return;
  try {
    await api.deleteProjectSummary(summaryId);
    state.projects.history = state.projects.history.filter(
      (entry) => entry.id !== summaryId,
    );
    if (state.projects.activeId === summaryId) {
      state.projects.activeId = null;
      state.projects.data = null;
      state.projects.repoUrl = "";
      projectCard?.update({ status: "idle", data: null, error: "", refreshing: false });
      refreshAiContext();
    }
    renderProjectHistoryArea();
    invalidateRecommendations();
    showToast("已删除历史总结", "ok");
  } catch (error) {
    showToast(error.message || "删除历史总结失败", "error");
  }
}

/* ---------------- 我的收藏 ---------------- */

/** 收藏状态索引：仓库全名小写 → 收藏记录 ID，供历史列表、推荐卡片与收藏页共用 */
function favoriteSlugMap() {
  const map = new Map();
  for (const item of state.favorites.items) {
    const slug = String(item.full_name || "").toLowerCase();
    if (slug) map.set(slug, item.id);
  }
  return map;
}

function renderFavoritesArea() {
  const host = document.getElementById("favoritesList");
  if (!host) return;
  const favorites = state.favorites;
  host.innerHTML = renderFavorites(favorites.items, {
    loading: favorites.loading,
    error: favorites.error,
  });
  const count = document.getElementById("favoritesCount");
  if (count) {
    if (favorites.loading && !favorites.items.length) count.textContent = "正在加载收藏…";
    else if (favorites.error && !favorites.items.length) count.textContent = "收藏加载失败";
    else if (!favorites.items.length) count.textContent = "尚未收藏项目";
    else count.textContent = `共 ${favorites.items.length} 个收藏项目`;
  }
}

/** 拉取收藏列表：进入视图时按需加载，刷新按钮强制重新拉取 */
async function loadFavorites(options = {}) {
  const favorites = state.favorites;
  if (favorites.loading) return;
  if (favorites.loaded && !options.refresh) {
    renderFavoritesArea();
    return;
  }
  favorites.loading = true;
  favorites.error = "";
  renderFavoritesArea();
  try {
    const payload = await api.listFavorites();
    favorites.items = Array.isArray(payload?.data) ? payload.data : [];
    favorites.loaded = true;
  } catch (error) {
    favorites.error = error.message || "收藏加载失败";
    if (!favorites.items.length) favorites.loaded = false;
  } finally {
    favorites.loading = false;
    renderFavoritesArea();
    // 星标状态在各列表间共享，加载完成后同步刷新
    renderProjectHistoryArea();
    renderRecommendArea();
  }
}

/** 正在请求中的收藏操作：同一项目在请求返回前不重复提交 */
const favoritePendingSlugs = new Set();

/** 收藏/取消收藏：先就地更新状态保证 100ms 内反馈，失败再回滚 */
async function toggleFavorite(button) {
  const name = String(button?.dataset?.name || "").trim();
  if (!name) return;
  const slug = name.toLowerCase();
  if (favoritePendingSlugs.has(slug)) return;
  favoritePendingSlugs.add(slug);
  const previous = state.favorites.items.slice();
  const existing = previous.find(
    (item) => String(item.full_name || "").toLowerCase() === slug,
  );
  const applyItems = () => {
    renderFavoritesArea();
    renderProjectHistoryArea();
    renderRecommendArea();
  };
  try {
    if (existing) {
      state.favorites.items = previous.filter(
        (item) => String(item.full_name || "").toLowerCase() !== slug,
      );
      applyItems();
      await api.removeFavorite(existing.id || name);
      showToast("已取消收藏", "ok");
      return;
    }
    const repoUrl = String(button.dataset.repo || "").trim() || `https://github.com/${name}`;
    const optimistic = {
      id: `pending:${slug}`,
      full_name: name,
      repo_url: repoUrl,
      tagline: button.dataset.tagline || "",
      language: button.dataset.language || "",
      stars: Number(button.dataset.stars) || 0,
      cover_url: `https://github.com/${name.split("/")[0]}.png?size=128`,
      created_at: new Date().toISOString(),
    };
    state.favorites.items = [optimistic, ...previous];
    applyItems();
    const payload = await api.addFavorite({
      full_name: name,
      repo_url: repoUrl,
      tagline: optimistic.tagline,
      language: optimistic.language,
      stars: optimistic.stars,
    });
    const saved = payload?.data || optimistic;
    state.favorites.items = [
      saved,
      ...state.favorites.items.filter(
        (item) => String(item.full_name || "").toLowerCase() !== slug,
      ),
    ];
    applyItems();
    showToast("已加入我的收藏", "ok");
  } catch (error) {
    state.favorites.items = previous;
    applyItems();
    showToast(error.message || "收藏操作失败", "error");
  } finally {
    favoritePendingSlugs.delete(slug);
  }
}

/* ---------------- 项目推荐 ---------------- */

function renderRecommendArea() {
  const host = document.getElementById("recommendList");
  if (!host) return;
  const reco = state.recommendations;
  host.innerHTML = renderRecommendations(reco.data?.items || [], {
    loading: reco.loading,
    error: reco.error,
    reason: reco.data?.reason,
    favoriteSlugs: favoriteSlugMap(),
  });
  const profileHost = document.getElementById("recommendProfile");
  if (profileHost) {
    profileHost.innerHTML =
      reco.data && !reco.loading && !reco.error
        ? renderRecommendProfile(reco.data.profile)
        : "";
  }
}

/** 拉取推荐：进入视图时按需加载，刷新按钮强制绕过服务端缓存 */
async function loadRecommendations(options = {}) {
  const reco = state.recommendations;
  if (reco.loading) return;
  if (reco.loaded && !options.refresh) return;
  reco.loading = true;
  reco.error = "";
  renderRecommendArea();
  try {
    const payload = await api.getRecommendations({ limit: 6, refresh: Boolean(options.refresh) });
    reco.data = payload.data;
    reco.loaded = true;
  } catch (error) {
    reco.data = null;
    reco.loaded = false;
    reco.error = error.message || "推荐加载失败";
  } finally {
    reco.loading = false;
    renderRecommendArea();
  }
}

/** 历史数据变化后让推荐失效，下次进入视图重新计算 */
function invalidateRecommendations() {
  state.recommendations.loaded = false;
}

/** 弹窗内的中文概要卡片：复用仓库概况组件，加载/异常态与项目展示页一致 */
function initRecommendPreviewCard() {
  const host = document.getElementById("recommendPreviewHost");
  if (!host) return;
  recommendPreviewCard = new RepoOverviewCard(
    host,
    {
      status: "idle",
      variant: "detail",
      showTitle: false,
      showRefresh: false,
      showFooter: false,
      // 弹窗只展示简体中文 About 与核心字段，不再展示 5 章节项目总结
      fields: [
        "description",
        "stars",
        "branches",
        "forks",
        "open_issues",
        "language",
        "license",
        "updated_at",
        "default_branch",
      ],
      emptyText: "选择一张推荐卡片查看简体中文简介",
    },
    { onRetry: () => loadRecommendPreview() },
  );
}

/** 点击推荐卡片非按钮区域：弹窗展示该项目的简体中文概要 */
async function openRecommendPreview(card) {
  const repoUrl = card?.dataset?.repo || "";
  if (!repoUrl) return;
  const preview = state.recommendPreview;
  preview.repoUrl = repoUrl;
  preview.fullName = card.dataset.name || repoUrl;
  const modal = document.getElementById("recommendModal");
  const title = document.getElementById("recommendModalTitle");
  const sub = document.getElementById("recommendModalSub");
  if (title) title.textContent = preview.fullName;
  if (sub) sub.textContent = `匹配度 ${card.dataset.score || "—"}% · 简体中文简介`;
  modal?.classList.remove("hidden");
  await loadRecommendPreview();
}

async function loadRecommendPreview() {
  const preview = state.recommendPreview;
  if (!preview.repoUrl) return;
  const seq = ++preview.seq;
  recommendPreviewCard?.update({ status: "loading", data: null, error: "" });
  try {
    const payload = await api.getRepoPreview(preview.repoUrl);
    if (seq !== preview.seq) return;
    recommendPreviewCard?.update({ status: "ready", data: payload.data, error: "" });
  } catch (error) {
    if (seq !== preview.seq) return;
    recommendPreviewCard?.update({
      status: "error",
      data: null,
      error: error.message || "项目概要读取失败",
    });
  }
}

function closeRecommendPreview() {
  state.recommendPreview.seq += 1;
  state.recommendPreview.repoUrl = "";
  document.getElementById("recommendModal")?.classList.add("hidden");
  recommendPreviewCard?.update({ status: "idle", data: null, error: "" });
}

/* ---------------- AI 对话面板 ---------------- */

const AI_TEXT_EXTENSIONS = new Set(
  "txt md markdown json csv yaml yml log xml html py js ts jsx tsx vue java go rs c cpp h cs php rb kt swift sh sql ini toml cfg".split(
    " ",
  ),
);
const AI_IMAGE_EXTENSIONS = new Set(["png", "jpg", "jpeg", "webp", "gif"]);
const AI_MAX_FILES = 5;
const AI_MAX_TEXT_BYTES = 2 * 1024 * 1024;
const AI_MAX_IMAGE_BYTES = 5 * 1024 * 1024;
const AI_MAX_DOCX_BYTES = 5 * 1024 * 1024;
const AI_TEXT_LIMIT = 20000;
const AI_HIGHLIGHT_NAME = "ai-quote";
let aiHighlight = null;

function aiCurrentRepo() {
  return state.projects.data?.full_name || "";
}

function setAiOpen(open) {
  state.ai.open = open;
  const panel = document.getElementById("aiPanel");
  if (!panel) return;
  panel.classList.toggle("open", open);
  panel.setAttribute("aria-hidden", open ? "false" : "true");
  // 展开时为主体内容预留同宽空间，避免遮挡
  document.querySelector(".app-shell")?.classList.toggle("ai-layout-open", open);
  const opener = document.getElementById("aiOpenBtn");
  if (opener) opener.classList.toggle("active", open);
  if (open) {
    state.ai.voice.supported = voiceSupported();
    updateAiVoiceButton();
    window.setTimeout(() => document.getElementById("aiInput")?.focus(), 240);
  } else {
    // 收起面板时结束录音，避免麦克风与连接被长时间占用
    aiVoice.stop();
  }
}

function toggleAiPanel() {
  if (state.ai.open) setAiOpen(false);
  else openAiPanel();
}

async function openAiPanel() {
  const repo = aiCurrentRepo();
  if (!repo) {
    showToast("请先生成或选择项目总结后再问 AI", "error");
    return;
  }
  refreshAiContext();
  setAiOpen(true);
  if (!state.ai.messages.length && !state.ai.loadingHistory) {
    await loadAiHistory(repo);
  }
}

function setAiButtonState() {
  const button = document.getElementById("aiOpenBtn");
  if (!button) return;
  const hasRepo = Boolean(aiCurrentRepo());
  button.disabled = !hasRepo;
  button.title = hasRepo ? "基于当前项目总结向 AI 提问" : "请先生成或选择项目总结";
}

/** 项目切换时重置引用/附件并加载对应仓库的对话历史。 */
function refreshAiContext() {
  setAiButtonState();
  const repo = aiCurrentRepo();
  if (!repo) {
    if (state.ai.open) setAiOpen(false);
    state.ai.repoName = "";
    updateAiRepoLabel();
    return;
  }
  if (state.ai.repoName === repo) return;
  state.ai.repoName = repo;
  state.ai.conversationId = null;
  state.ai.conversationTitle = "";
  state.ai.model = "";
  state.ai.messages = [];
  state.ai.historyError = "";
  clearAiQuotes();
  clearAiAttachments();
  updateAiRepoLabel();
  if (state.ai.open) loadAiHistory(repo);
}

function updateAiRepoLabel() {
  const label = document.getElementById("aiRepoLabel");
  if (!label) return;
  if (!state.ai.repoName) {
    label.textContent = "未选择项目";
    return;
  }
  const suffix = state.ai.conversationTitle || state.ai.model;
  label.textContent = suffix
    ? `${state.ai.repoName} · ${suffix}`
    : state.ai.repoName;
}

async function loadAiHistory(repo, conversationId = null) {
  const seq = ++aiHistorySeq;
  state.ai.loadingHistory = true;
  state.ai.historyError = "";
  renderAiMessages();
  try {
    const payload = await api.getAiChatHistory(repo, conversationId);
    if (seq !== aiHistorySeq) return;
    const data = payload.data || {};
    state.ai.conversationId = data.conversation_id || null;
    state.ai.conversationTitle = data.title || "";
    state.ai.model = data.model || "";
    state.ai.configured = data.configured !== false;
    state.ai.messages = (data.messages || []).map(normalizeAiMessage);
    updateAiRepoLabel();
  } catch (error) {
    if (seq !== aiHistorySeq) return;
    state.ai.historyError = error.message || "对话历史加载失败";
  } finally {
    if (seq === aiHistorySeq) {
      state.ai.loadingHistory = false;
      renderAiMessages();
    }
  }
}

/** 开启一个尚未落库的新对话：发送首条问题后由后端创建线程。 */
function newAiConversation() {
  const ai = state.ai;
  if (!ai.repoName) {
    showToast("请先生成或选择项目总结后再问 AI", "error");
    return;
  }
  if (ai.streaming) ai.abort?.abort();
  ai.conversationId = null;
  ai.conversationTitle = "";
  ai.messages = [];
  ai.historyError = "";
  ai.lastPayload = null;
  clearAiQuotes();
  clearAiAttachments();
  updateAiRepoLabel();
  renderAiMessages();
  document.getElementById("aiInput")?.focus();
  showToast("已开始新对话", "ok");
}

/* ---------------- AI 历史记录管理 ---------------- */

async function openAiHistory() {
  const modal = document.getElementById("aiHistoryModal");
  if (!modal) return;
  if (!state.ai.repoName) {
    showToast("请先生成或选择项目总结后再问 AI", "error");
    return;
  }
  modal.classList.remove("hidden");
  const search = document.getElementById("aiHistorySearch");
  if (search) search.value = state.aiHistory.q;
  const pageSize = document.getElementById("aiHistoryPageSize");
  if (pageSize) pageSize.value = String(state.aiHistory.pageSize);
  await loadAiHistoryList();
}

function closeAiHistory() {
  document.getElementById("aiHistoryModal")?.classList.add("hidden");
}

/** 两种模式共用同一套 page/q/pageSize，模式切换不重置分页与筛选。 */
async function loadAiHistoryList() {
  const history = state.aiHistory;
  const seq = ++history.seq;
  history.loading = true;
  history.error = "";
  renderAiHistory();
  try {
    const payload = await api.listAiConversations({
      mode: history.mode,
      q: history.q,
      page: history.page,
      pageSize: history.pageSize,
    });
    if (seq !== history.seq) return;
    history.data = payload.data || null;
    history.page = payload.data?.pagination?.page || history.page;
  } catch (error) {
    if (seq !== history.seq) return;
    history.error = error.message || "历史记录加载失败";
    history.data = null;
  } finally {
    if (seq === history.seq) {
      history.loading = false;
      renderAiHistory();
    }
  }
}

function setAiHistoryMode(mode) {
  const history = state.aiHistory;
  if (history.mode === mode) return;
  history.mode = mode;
  // 两种模式数据结构不同，先清空旧数据避免短暂错位；分页与筛选保持不变
  history.data = null;
  loadAiHistoryList();
}

function changeAiHistoryPage(direction) {
  const history = state.aiHistory;
  const pagination = history.data?.pagination;
  if (!pagination) return;
  const nextPage = direction === "prev" ? history.page - 1 : history.page + 1;
  if (nextPage < 1 || nextPage > pagination.total_pages) return;
  history.page = nextPage;
  loadAiHistoryList();
}

function renderAiHistory() {
  const body = document.getElementById("aiHistoryBody");
  if (!body) return;
  const history = state.aiHistory;
  document.querySelectorAll('[data-action="ai-history-mode"]').forEach((button) => {
    button.classList.toggle("active", button.dataset.mode === history.mode);
  });
  if (history.loading && !history.data) {
    body.innerHTML = '<div class="ai-history-state">正在加载历史记录…</div>';
    updateAiHistoryFoot(null);
    return;
  }
  if (history.error) {
    body.innerHTML = `<div class="ai-history-state error">${escapeHtml(history.error)}</div>`;
    updateAiHistoryFoot(null);
    return;
  }
  const data = history.data;
  if (!data) {
    body.innerHTML = '<div class="ai-history-state">暂无历史记录</div>';
    updateAiHistoryFoot(null);
    return;
  }
  if (history.mode === "grouped") {
    body.innerHTML = data.groups.length
      ? data.groups.map(renderAiHistoryGroup).join("")
      : '<div class="ai-history-state">没有匹配的历史记录</div>';
  } else {
    body.innerHTML = data.items.length
      ? data.items.map((item) => renderAiHistoryItem(item, true)).join("")
      : '<div class="ai-history-state">没有匹配的历史记录</div>';
  }
  updateAiHistoryFoot(data.pagination);
}

function renderAiHistoryItem(record, showRepo) {
  return `
    <button class="ai-history-item" type="button" data-action="ai-history-record"
      data-id="${escapeHtml(record.id)}" data-repo="${escapeHtml(record.repo_slug)}">
      <span class="ai-history-item-main">
        <span class="ai-history-title">${escapeHtml(record.title || "未命名对话")}</span>
        <span class="ai-history-meta">
          ${showRepo ? `<span class="ai-history-repo">${escapeHtml(record.repo_full_name)}</span>` : ""}
          <span>${escapeHtml(record.operator || "本机用户")}</span>
          <span>${record.message_count} 条消息</span>
          <span>最后修改 ${formatTime(record.updated_at, true)}</span>
        </span>
      </span>
    </button>`;
}

function renderAiHistoryGroup(group) {
  const open = !state.aiHistory.collapsed.has(group.repo_slug);
  return `
    <details class="ai-history-group" data-repo="${escapeHtml(group.repo_slug)}" ${open ? "open" : ""}>
      <summary>
        <span class="ai-history-group-name">${escapeHtml(group.repo_full_name)}</span>
        <span class="ai-history-group-count">${group.total} 条 · 最后修改 ${formatTime(group.last_modified, true)}</span>
      </summary>
      ${group.records.map((record) => renderAiHistoryItem(record, false)).join("")}
    </details>`;
}

function updateAiHistoryFoot(pagination) {
  const history = state.aiHistory;
  const info = document.getElementById("aiHistoryPageInfo");
  const prev = document.getElementById("aiHistoryPrev");
  const next = document.getElementById("aiHistoryNext");
  const summary = document.getElementById("aiHistorySummary");
  const page = pagination?.page || 1;
  const totalPages = pagination?.total_pages || 1;
  const total = pagination?.total ?? 0;
  if (info) info.textContent = `第 ${page} / ${totalPages} 页`;
  if (prev) prev.disabled = page <= 1;
  if (next) next.disabled = page >= totalPages;
  if (summary) {
    summary.textContent =
      history.mode === "grouped"
        ? `共 ${total} 个仓库分组`
        : `共 ${total} 条记录`;
  }
}

function handleAiHistoryToggle(event) {
  const group = event.target;
  if (!group || group.tagName !== "DETAILS") return;
  const repo = group.dataset.repo;
  if (!repo) return;
  if (group.open) state.aiHistory.collapsed.delete(repo);
  else state.aiHistory.collapsed.add(repo);
}

/** 打开某条历史记录；若属于其他仓库，先切到该项目再加载。 */
async function openAiConversation(recordId, repoSlug) {
  const currentRepo = aiCurrentRepo();
  if (!currentRepo || currentRepo.toLowerCase() !== String(repoSlug).toLowerCase()) {
    const summary = state.projects.history.find(
      (item) => String(item.full_name || "").toLowerCase() === String(repoSlug).toLowerCase(),
    );
    if (!summary) {
      showToast("请先在项目展示中打开该仓库，再查看它的 AI 历史", "error");
      return;
    }
    await openProjectSummary(summary.id);
  }
  closeAiHistory();
  setAiOpen(true);
  await loadAiHistory(aiCurrentRepo(), recordId);
}

function normalizeAiMessage(message) {
  return {
    id: message.id || `ai_${Date.now()}`,
    role: message.role === "assistant" ? "assistant" : "user",
    content: String(message.content || ""),
    quotes: Array.isArray(message.quotes) ? message.quotes : [],
    attachments: Array.isArray(message.attachments) ? message.attachments : [],
    // 历史消息同样保留引用来源，刷新后仍可展示来源卡片
    sources: Array.isArray(message.sources) ? message.sources : [],
    searchMeta: null,
    searching: false,
    status: message.status || "done",
    error: message.error || null,
    created_at: message.created_at || "",
    streaming: false,
  };
}

function renderAiMessages() {
  const host = document.getElementById("aiMessages");
  if (!host) return;
  const ai = state.ai;
  if (ai.loadingHistory && !ai.messages.length) {
    host.innerHTML = '<div class="ai-empty">正在加载对话历史…</div>';
    return;
  }
  if (ai.historyError && !ai.messages.length) {
    host.innerHTML = `<div class="ai-empty">${escapeHtml(ai.historyError)}</div>`;
    return;
  }
  if (!ai.messages.length) {
    host.innerHTML =
      '<div class="ai-empty">基于当前项目总结提问<br />拖拽选中页面内容可自动引用；支持上传文本 / 代码 / Word 文档 / 图片</div>';
    return;
  }
  const nearBottom = host.scrollHeight - host.scrollTop - host.clientHeight < 80;
  host.innerHTML = ai.messages.map(renderAiMessage).join("");
  if (nearBottom) host.scrollTop = host.scrollHeight;
}

function renderAiMessage(message) {
  const quotes = (message.quotes || [])
    .map((quote) => `<div class="ai-quote-block">${escapeHtml(quote)}</div>`)
    .join("");
  const files = (message.attachments || [])
    .map(
      (file) =>
        `<span class="ai-file-chip"><span class="name">${escapeHtml(file.name || "附件")}</span></span>`,
    )
    .join("");
  const meta = [];
  if (message.created_at) meta.push(escapeHtml(formatTime(message.created_at, true)));
  if (message.role === "assistant") {
    meta.push(
      message.streaming
        ? "生成中"
        : message.status === "error"
          ? "失败"
          : message.status === "stopped"
            ? "已停止"
            : "AI",
    );
  }
  const typing =
    message.streaming && !message.content
      ? '<span class="ai-typing"><i></i><i></i><i></i></span>'
      : "";
  const bubbleClass = [
    "ai-bubble",
    message.status === "error" ? "error" : "",
    message.status === "stopped" ? "stopped" : "",
  ]
    .filter(Boolean)
    .join(" ");
  const body =
    message.content || (message.status === "error" ? "本次回复失败" : "");
  // AI 回复按 Markdown 渲染；用户消息保持纯文本
  const renderedBody =
    message.role === "assistant"
      ? `<div class="ai-md">${renderMarkdown(body)}</div>`
      : escapeHtml(body);
  const errorLine =
    message.status === "error" && message.error
      ? `<div class="ai-msg-meta">${escapeHtml(message.error)}</div>`
      : "";
  const retry =
    message.role === "assistant" && message.status === "error"
      ? '<button class="ai-retry" type="button" data-action="ai-retry">重试</button>'
      : "";
  const searchBlock =
    message.role === "assistant" ? renderAiSearchBlock(message) : "";
  return `
    <div class="ai-msg ${message.role}">
      ${quotes}
      ${files ? `<div class="ai-files">${files}</div>` : ""}
      <div class="${bubbleClass}">${renderedBody}${typing}</div>
      ${errorLine}
      ${searchBlock}
      <div class="ai-msg-meta">${meta.join(" · ")}</div>
      ${retry}
    </div>`;
}

/** 联网搜索状态与引用来源：检索中显示提示，完成后展示可点击来源列表。 */
function renderAiSearchBlock(message) {
  if (message.searching) {
    return `<div class="ai-search-state"><span class="ai-search-dot"></span>正在联网检索最新信息…</div>`;
  }
  const sources = Array.isArray(message.sources) ? message.sources : [];
  if (!sources.length) return "";
  // 实时流式回复用 searchMeta；从历史还原时只有每条来源自带的 fetched_at
  const fetchedAtValue =
    message.searchMeta?.fetchedAt || sources.find((item) => item?.fetched_at)?.fetched_at || "";
  const fetchedAt = fetchedAtValue
    ? `获取时间 ${escapeHtml(formatTime(fetchedAtValue, true))}`
    : "";
  const providerValue =
    message.searchMeta?.provider || sources.find((item) => item?.provider)?.provider || "";
  const provider = providerValue ? escapeHtml(providerValue) : "";
  const head = [provider, fetchedAt].filter(Boolean).join(" · ");
  const items = sources
    .map((source, index) => {
      const url = safeHttpUrl(source.url);
      const title = escapeHtml(source.title || "未命名来源");
      const published = source.published
        ? `<span class="ai-source-date">${escapeHtml(source.published)}</span>`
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
        ${head ? `<span class="ai-sources-meta">${head}</span>` : ""}
      </div>
      <ol class="ai-sources-list">${items}</ol>
    </div>`;
}

/** 仅允许 http/https 链接，避免 javascript: 等协议注入。 */
function safeHttpUrl(value) {
  const raw = String(value || "").trim();
  if (!/^https?:\/\//i.test(raw)) return "";
  return raw;
}

function scheduleAiRender() {
  if (aiRenderTimer) return;
  aiRenderTimer = window.setTimeout(() => {
    aiRenderTimer = null;
    renderAiMessages();
  }, 60);
}

function updateAiComposeState() {
  const button = document.getElementById("aiSendBtn");
  if (!button) return;
  const streaming = state.ai.streaming;
  button.textContent = streaming ? "停止" : "发送";
  button.classList.toggle("stop", streaming);
  const hint = document.getElementById("aiComposeHint");
  if (hint) hint.textContent = streaming ? "生成中，可点击停止" : "";
}

async function sendAiMessage() {
  const ai = state.ai;
  if (ai.streaming) {
    ai.abort?.abort();
    return;
  }
  const input = document.getElementById("aiInput");
  const content = (input?.value || "").trim();
  if (!content) {
    showToast("请输入问题", "error");
    input?.focus();
    return;
  }
  const repo = aiCurrentRepo();
  if (!repo) {
    showToast("请先生成或选择项目总结后再问 AI", "error");
    return;
  }
  if (!ai.configured) {
    showToast("AI 对话模型未配置，请检查 backend/.env", "error");
    return;
  }
  const attachments = ai.attachments.map((file) => {
    const base = { name: file.name, kind: file.kind, size: file.size };
    if (file.kind === "image") return { ...base, data_url: file.dataUrl };
    if (file.kind === "document") return { ...base, file_base64: file.fileBase64 };
    return { ...base, text: file.text };
  });
  const payload = {
    repo,
    content,
    quotes: ai.quotes.map((quote) => quote.text),
    attachments,
  };
  if (ai.conversationId) payload.conversation_id = ai.conversationId;
  const display = {
    userContent: content,
    quotes: ai.quotes.map((quote) => quote.text),
    attachments: ai.attachments.map((file) => ({
      name: file.name,
      kind: file.kind,
      size: file.size,
    })),
  };
  if (input) {
    input.value = "";
    autosizeAiInput();
  }
  clearAiQuotes();
  clearAiAttachments();
  await sendAiPayload(payload, display);
}

/** 先本地回显用户消息与回复占位，再按 SSE 事件增量更新。 */
async function sendAiPayload(payload, display) {
  const ai = state.ai;
  const now = new Date().toISOString();
  ai.messages.push({
    id: `local_${Date.now()}`,
    role: "user",
    content: display.userContent,
    quotes: display.quotes || [],
    attachments: (display.attachments || []).map((file) => ({
      name: file.name,
      kind: file.kind,
      size: file.size,
    })),
    status: "done",
    error: null,
    created_at: now,
    streaming: false,
  });
  const assistantMessage = {
    id: "pending",
    role: "assistant",
    content: "",
    quotes: [],
    attachments: [],
    sources: [],
    searchMeta: null,
    searching: false,
    status: "streaming",
    error: null,
    created_at: now,
    streaming: true,
  };
  ai.messages.push(assistantMessage);
  ai.streaming = true;
  ai.lastPayload = { payload, display };
  renderAiMessages();
  updateAiComposeState();

  const controller = new AbortController();
  ai.abort = controller;
  try {
    await streamAiChat(payload, {
      signal: controller.signal,
      onEvent: (type, data) => {
        if (type === "start") {
          if (data.conversation_id) {
            ai.conversationId = data.conversation_id;
            // 重试时沿用同一对话，避免重复创建线程
            if (ai.lastPayload) ai.lastPayload.payload.conversation_id = data.conversation_id;
          }
          if (data.title) ai.conversationTitle = data.title;
          if (data.model) ai.model = data.model;
          // 后端已判定需要联网：先展示检索中状态，等 sources 事件回填来源
          assistantMessage.searching = Boolean(data.searching);
          updateAiRepoLabel();
        } else if (type === "sources") {
          assistantMessage.sources = Array.isArray(data.sources) ? data.sources : [];
          assistantMessage.searchMeta = {
            provider: data.provider || "",
            fetchedAt: data.fetched_at || "",
            query: data.query || "",
          };
          assistantMessage.searching = false;
          scheduleAiRender();
        } else if (type === "delta") {
          assistantMessage.content += data.text || "";
          scheduleAiRender();
        } else if (type === "done") {
          assistantMessage.id = data.message_id || assistantMessage.id;
          assistantMessage.content = data.content ?? assistantMessage.content;
          if (Array.isArray(data.sources) && data.sources.length) {
            assistantMessage.sources = data.sources;
          }
          assistantMessage.searching = false;
          assistantMessage.status = "done";
          assistantMessage.streaming = false;
          assistantMessage.created_at = data.created_at || assistantMessage.created_at;
        } else if (type === "error") {
          assistantMessage.status = "error";
          assistantMessage.streaming = false;
          assistantMessage.searching = false;
          assistantMessage.error = data.message || "AI 回复失败";
        }
      },
    });
  } catch (error) {
    if (error?.name === "AbortError") {
      assistantMessage.status = "stopped";
      assistantMessage.streaming = false;
      assistantMessage.error = "已停止生成";
    } else {
      assistantMessage.status = "error";
      assistantMessage.streaming = false;
      assistantMessage.error = error?.message || "AI 请求失败";
    }
  } finally {
    ai.streaming = false;
    ai.abort = null;
    renderAiMessages();
    updateAiComposeState();
  }
}

function retryAiMessage() {
  const ai = state.ai;
  const last = ai.messages[ai.messages.length - 1];
  if (!last || last.status !== "error" || !ai.lastPayload || ai.streaming) return;
  ai.messages.pop();
  sendAiPayload(ai.lastPayload.payload, ai.lastPayload.display);
}

function quoteHighlightSupported() {
  return typeof CSS !== "undefined" && "highlights" in CSS && typeof Highlight !== "undefined";
}

function addAiHighlight(range) {
  if (!quoteHighlightSupported()) return;
  if (!aiHighlight) {
    aiHighlight = new Highlight();
    CSS.highlights.set(AI_HIGHLIGHT_NAME, aiHighlight);
  }
  aiHighlight.add(range);
}

function clearAiHighlights() {
  if (!quoteHighlightSupported()) return;
  CSS.highlights.delete(AI_HIGHLIGHT_NAME);
  aiHighlight = null;
}

function clearAiQuotes() {
  state.ai.quotes = [];
  clearAiHighlights();
  renderAiQuotes();
}

function removeAiQuote(index) {
  const quote = state.ai.quotes[index];
  if (quote?.range && aiHighlight) aiHighlight.delete(quote.range);
  state.ai.quotes.splice(index, 1);
  renderAiQuotes();
}

function renderAiQuotes() {
  const host = document.getElementById("aiQuotes");
  if (!host) return;
  const quotes = state.ai.quotes;
  host.classList.toggle("hidden", !quotes.length);
  if (!quotes.length) {
    host.innerHTML = "";
    return;
  }
  host.innerHTML = `
    <div class="ai-quote-head">
      <span>已引用 ${quotes.length} 段内容</span>
      <button type="button" data-action="ai-clear-quotes">清除</button>
    </div>
    ${quotes
      .map(
        (quote, index) => `
      <div class="ai-quote-item">
        <span class="text">${escapeHtml(quote.text)}</span>
        <button type="button" data-action="ai-remove-quote" data-index="${index}" aria-label="移除引用">×</button>
      </div>`,
      )
      .join("")}`;
}

/** 在项目展示页、工作台或侧边栏拖拽选中文字后自动引用，并用 CSS Highlight 标记范围。 */
function handleAiSelection() {
  const ai = state.ai;
  if (!ai.open) return;
  const panel = document.getElementById("aiPanel");
  const view = document.getElementById("projectsView");
  const workbench = document.getElementById("workbenchView");
  const sidebar = document.getElementById("appSidebar");
  if (!view && !workbench && !sidebar) return;
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed || !selection.rangeCount) return;
  const anchor = selection.anchorNode;
  const focus = selection.focusNode;
  if (!anchor || !focus) return;
  if (panel?.contains(anchor) || panel?.contains(focus)) return;
  const inView = view?.contains(anchor) && view?.contains(focus);
  const inWorkbench = workbench?.contains(anchor) && workbench?.contains(focus);
  const inSidebar = sidebar?.contains(anchor) && sidebar?.contains(focus);
  if (!inView && !inWorkbench && !inSidebar) return;
  const text = selection.toString().trim();
  if (!text || text.length > 4000) return;
  if (ai.quotes.some((quote) => quote.text === text)) return;
  const range = selection.getRangeAt(0).cloneRange();
  ai.quotes.push({ text, range });
  addAiHighlight(range);
  renderAiQuotes();
}

function fileExtension(name) {
  const parts = String(name || "").toLowerCase().split(".");
  return parts.length > 1 ? parts.pop() : "";
}

function readFileAsText(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("文件读取失败"));
    reader.readAsText(file);
  });
}

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("图片读取失败"));
    reader.readAsDataURL(file);
  });
}

function arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  const chunk = 0x8000;
  for (let index = 0; index < bytes.length; index += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(index, index + chunk));
  }
  return btoa(binary);
}

/** 文本/代码直接读取文本；图片转 data URL；docx 交后端解析正文。 */
async function addAiFiles(fileList) {
  const ai = state.ai;
  for (const file of Array.from(fileList || [])) {
    if (ai.attachments.length >= AI_MAX_FILES) {
      showToast(`单次最多上传 ${AI_MAX_FILES} 个文件`, "error");
      break;
    }
    const ext = fileExtension(file.name);
    try {
      if (AI_IMAGE_EXTENSIONS.has(ext)) {
        if (file.size > AI_MAX_IMAGE_BYTES) {
          showToast(`图片「${file.name}」超过 5MB`, "error");
          continue;
        }
        const dataUrl = await readFileAsDataUrl(file);
        ai.attachments.push({ name: file.name, kind: "image", size: file.size, dataUrl });
      } else if (AI_TEXT_EXTENSIONS.has(ext)) {
        if (file.size > AI_MAX_TEXT_BYTES) {
          showToast(`文件「${file.name}」超过 2MB`, "error");
          continue;
        }
        const text = (await readFileAsText(file)).slice(0, AI_TEXT_LIMIT);
        if (!text.trim()) {
          showToast(`文件「${file.name}」没有可读取的文本`, "error");
          continue;
        }
        ai.attachments.push({ name: file.name, kind: "text", size: file.size, text });
      } else if (ext === "docx") {
        if (file.size > AI_MAX_DOCX_BYTES) {
          showToast(`文档「${file.name}」超过 5MB`, "error");
          continue;
        }
        const fileBase64 = arrayBufferToBase64(await file.arrayBuffer());
        ai.attachments.push({ name: file.name, kind: "document", size: file.size, fileBase64 });
      } else {
        showToast(`「${file.name}」类型不支持，请上传文本、代码、.docx 或图片`, "error");
      }
    } catch (error) {
      showToast(error.message || `「${file.name}」读取失败`, "error");
    }
  }
  renderAiFiles();
}

function removeAiFile(index) {
  state.ai.attachments.splice(index, 1);
  renderAiFiles();
}

function clearAiAttachments() {
  state.ai.attachments = [];
  renderAiFiles();
}

function renderAiFiles() {
  const host = document.getElementById("aiFiles");
  if (!host) return;
  const files = state.ai.attachments;
  host.classList.toggle("hidden", !files.length);
  host.innerHTML = files
    .map(
      (file, index) => `
      <span class="ai-file-chip">
        ${file.kind === "image" && file.dataUrl ? `<img src="${file.dataUrl}" alt="" />` : ""}
        <span class="name">${escapeHtml(file.name)}</span>
        <button type="button" data-action="ai-remove-file" data-index="${index}" aria-label="移除附件">×</button>
      </span>`,
    )
    .join("");
}

function applyAiQuickPrompt(prompt) {
  const input = document.getElementById("aiInput");
  if (!input) return;
  input.value = prompt || "";
  input.focus();
  autosizeAiInput();
}

function autosizeAiInput() {
  const input = document.getElementById("aiInput");
  if (!input) return;
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 180)}px`;
}

function setView(view, options = {}) {
  const next = VIEW_HOSTS[view] ? view : "workbench";
  const previousView = state.view;
  state.view = next;
  if (next !== "recommendations") closeRecommendPreview();
  Object.entries(VIEW_HOSTS).forEach(([key, hostId]) => {
    document.getElementById(hostId)?.classList.toggle("hidden", key !== next);
  });
  document.querySelectorAll('[data-action="switch-view"]').forEach((button) => {
    const active = button.dataset.view === next;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  // 从其他模块切回工作台时，直接定位到当前会话的最新消息（最底部）
  if (next === "workbench" && previousView !== "workbench") {
    scrollChatToBottom();
  }
  if (next === "recommendations") {
    setAiOpen(false);
    loadRecommendations();
    return;
  }
  if (next === "favorites") {
    setAiOpen(false);
    loadFavorites();
    return;
  }
  if (next !== "projects") {
    setAiOpen(false);
    return;
  }
  const input = document.getElementById("projectRepoInput");
  if (input) {
    if (options.repo) input.value = options.repo;
    else if (!input.value) input.value = currentOverviewRepo();
    input.focus();
  }
  loadProjectHistory();
  refreshAiContext();
  if (options.generate) generateProject();
}

function initProjectCard() {
  const host = document.getElementById("projectCardHost");
  if (!host) return;
  projectCard = new RepoOverviewCard(
    host,
    {
      status: "idle",
      variant: "detail",
      showTitle: false,
      showRefresh: true,
      emptyText: "从左侧历史记录选择，或输入仓库地址生成总结",
    },
    {
      onRefresh: () => generateProject({ force: true, repoUrl: state.projects.repoUrl }),
      onRetry: () => generateProject({ repoUrl: state.projects.repoUrl }),
    },
  );
}

/** 由用户点击「生成总结」/刷新/重试触发；输入地址本身不会发起请求。 */
async function generateProject(options = {}) {
  const input = document.getElementById("projectRepoInput");
  // 刷新/重试沿用当前展示的仓库（此时输入框可能已被清空）
  const repoUrl = normalizeRepoUrl(options.repoUrl || input?.value || "");
  if (!REPO_PATTERN.test(repoUrl)) {
    setProjectError("仓库地址必须为公开 GitHub 仓库，格式如 https://github.com/owner/repo");
    return;
  }
  setProjectError("");
  const previous = state.projects.repoUrl === repoUrl ? state.projects.data : null;
  const seq = ++overviewRequestSeq;
  const button = document.getElementById("generateProjectBtn");
  if (button) {
    button.disabled = true;
    button.textContent = "生成中…";
  }
  projectCard?.update({
    status: previous ? "ready" : "loading",
    data: previous,
    error: "",
    refreshing: Boolean(previous),
  });
  try {
    const payload = await api.getRepoOverview(repoUrl, Boolean(options.force));
    if (seq !== overviewRequestSeq) return;
    Object.assign(state.projects, { repoUrl, data: payload.data });
    // 生成成功后清空输入框，避免旧地址与已展示的总结混淆
    if (input) input.value = "";
    projectCard?.update({
      status: "ready",
      data: payload.data,
      error: "",
      refreshing: false,
    });
    // 后端已写入历史，刷新列表并选中刚生成的仓库
    loadProjectHistory({ selectFullName: payload.data.full_name });
    invalidateRecommendations();
    refreshAiContext();
  } catch (error) {
    if (seq !== overviewRequestSeq) return;
    const message = error.message || "仓库概况读取失败";
    Object.assign(state.projects, { repoUrl, data: previous });
    // 新仓库生成失败时不再高亮旧的历史记录，避免列表与右侧内容不一致
    if (!previous) {
      state.projects.activeId = null;
      renderProjectHistoryArea();
    }
    projectCard?.update({
      status: previous ? "ready" : "error",
      data: previous,
      error: message,
      refreshing: false,
    });
    refreshAiContext();
    if (!previous) showToast(message, "error");
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = "生成总结";
    }
  }
}

/** 当前聊天滚动容器：桌面端为 #mainContent，窄屏下 document 才是滚动主体 */
function getChatScrollTarget() {
  const thread = document.getElementById("tasksHost");
  if (thread && thread.scrollHeight - thread.clientHeight > 1) return thread;
  const scroller = document.getElementById("mainContent");
  if (scroller && scroller.scrollHeight - scroller.clientHeight > 1) return scroller;
  return document.scrollingElement || document.documentElement;
}

function isNearScrollBottom(target) {
  if (!target) return true;
  return target.scrollHeight - target.scrollTop - target.clientHeight < 80;
}

/** 「回到会话底部」按钮：不在底部时才显示 */
function updateChatScrollButton() {
  const button = document.getElementById("chatScrollBottomBtn");
  if (!button) return;
  button.classList.toggle("hidden", isNearScrollBottom(getChatScrollTarget()));
}

function scrollChatToBottom() {
  const target = getChatScrollTarget();
  if (!target) return;
  target.scrollTop = target.scrollHeight;
  updateChatScrollButton();
}

function renderTaskArea(options = {}) {
  const host = document.getElementById("tasksHost");
  if (!host) return;
  const scrollTarget = getChatScrollTarget();
  const wasNearBottom = isNearScrollBottom(scrollTarget);
  host.innerHTML = renderChatThread(state.chat.messages, state.tasks, state.ui, {
    pending: state.chat.sending,
    loading: state.chat.loading,
    expandedTaskIds: state.expandedTaskIds,
    error: state.chat.error,
  });
  // 只有位于底部（或显式要求）时才跟随新内容贴底；展开/收起详情等局部操作传 autoScroll:false，避免跳走
  const autoScroll = options.autoScroll === undefined ? wasNearBottom : options.autoScroll;
  if (autoScroll) scrollTarget.scrollTop = scrollTarget.scrollHeight;
  host.querySelectorAll("[data-log-scroll]").forEach((node) => {
    node.scrollTop = node.scrollHeight;
  });
  updateChatScrollButton();
}

/* ---------------- 工作台对话 ---------------- */

const CHAT_TEXT_EXTENSIONS = new Set(
  "txt md markdown json csv yaml yml log xml html py js ts jsx tsx vue java go rs c cpp h cs php rb kt swift sh sql ini toml cfg".split(
    " ",
  ),
);
const CHAT_IMAGE_EXTENSIONS = new Set(["png", "jpg", "jpeg", "webp", "gif"]);
/** 文档类附件：Word / PDF / Excel 走独立上传 + 云端解析，展示解析状态 */
const CHAT_DOCUMENT_EXTENSIONS = new Set(["doc", "docx", "pdf", "xls", "xlsx"]);
const CHAT_MAX_FILES = 5;
const CHAT_MAX_TEXT_BYTES = 2 * 1024 * 1024;
const CHAT_MAX_IMAGE_BYTES = 5 * 1024 * 1024;
const CHAT_MAX_DOCUMENT_BYTES = 10 * 1024 * 1024;
const CHAT_MAX_SHEET_BYTES = 5 * 1024 * 1024;
const CHAT_TEXT_LIMIT = 20000;
/** 解析状态轮询间隔与上限：20 次 × 3s ≈ 60s 后停止自动轮询 */
const CHAT_ATTACHMENT_POLL_MS = 3000;
const CHAT_ATTACHMENT_POLL_MAX = 20;

function chatAttachmentPayload(file) {
  return {
    name: file.name,
    kind: file.kind,
    size: file.size,
    ...(file.kind === "text" ? { text: file.text } : {}),
    ...(file.kind === "image" ? { data_url: file.dataUrl } : {}),
  };
}

/** 文档附件上限：Excel 5MB，Word/PDF 10MB，与后端阈值保持一致。 */
function chatDocumentLimit(ext) {
  return ext === "xls" || ext === "xlsx" ? CHAT_MAX_SHEET_BYTES : CHAT_MAX_DOCUMENT_BYTES;
}

function chatDocumentLimitLabel(ext) {
  return ext === "xls" || ext === "xlsx" ? "5MB" : "10MB";
}

/** 上传文档附件并轮询解析状态：uploading → parsing → done / failed。 */
async function uploadChatDocument(file, entry, ext) {
  const fileBase64 = await readFileAsBase64WithProgress(file, entry);
  entry.fileBase64 = "";
  entry.status = "uploading";
  entry.progress = 100;
  renderChatAttachments();
  const payload = await api.uploadAttachment(file.name, fileBase64, state.currentSessionId);
  const data = payload.data || {};
  entry.attachmentId = data.id;
  entry.status = data.status || "parsing";
  entry.error = data.error || "";
  renderChatAttachments();
  await pollChatDocument(entry, ext);
}

/** 轮询解析状态；解析失败时保留条目并展示后端返回的原因。 */
async function pollChatDocument(entry, ext) {
  for (let attempt = 0; attempt < CHAT_ATTACHMENT_POLL_MAX; attempt += 1) {
    if (!state.chat.attachments.some((item) => item.id === entry.id)) return;
    if (entry.status === "done" || entry.status === "failed") return;
    await new Promise((resolve) => setTimeout(resolve, CHAT_ATTACHMENT_POLL_MS));
    if (!state.chat.attachments.some((item) => item.id === entry.id)) return;
    try {
      const payload = await api.getAttachment(entry.attachmentId);
      const data = payload.data || {};
      entry.status = data.status || entry.status;
      entry.error = data.error || "";
      entry.text = data.text || "";
      renderChatAttachments();
      if (entry.status === "done" || entry.status === "failed") return;
    } catch (error) {
      entry.status = "failed";
      entry.error = error.message || "解析状态查询失败";
      renderChatAttachments();
      return;
    }
  }
  if (entry.status !== "done") {
    entry.status = "failed";
    entry.error = `解析超时，请稍后重新上传（.${ext}）`;
    renderChatAttachments();
  }
}

async function addChatFiles(fileList) {
  for (const file of Array.from(fileList || [])) {
    if (state.chat.attachments.length >= CHAT_MAX_FILES) {
      showToast(`单次最多上传 ${CHAT_MAX_FILES} 个附件`, "error");
      break;
    }
    const ext = fileExtension(file.name);
    try {
      if (CHAT_IMAGE_EXTENSIONS.has(ext)) {
        if (file.size > CHAT_MAX_IMAGE_BYTES) {
          showToast(`图片「${file.name}」超过 5MB`, "error");
          continue;
        }
        const entry = {
          id: `att_${Date.now()}_${Math.random().toString(16).slice(2, 8)}`,
          name: file.name,
          kind: "image",
          size: file.size,
          progress: 0,
          status: "reading",
          reader: null,
          dataUrl: "",
        };
        state.chat.attachments.push(entry);
        renderChatAttachments();
        const dataUrl = await readFileAsDataUrlWithProgress(file, entry);
        entry.dataUrl = dataUrl;
        entry.status = "done";
        entry.reader = null;
      } else if (CHAT_TEXT_EXTENSIONS.has(ext)) {
        if (file.size > CHAT_MAX_TEXT_BYTES) {
          showToast(`文件「${file.name}」超过 2MB`, "error");
          continue;
        }
        const entry = {
          id: `att_${Date.now()}_${Math.random().toString(16).slice(2, 8)}`,
          name: file.name,
          kind: "text",
          size: file.size,
          progress: 0,
          status: "reading",
          reader: null,
          text: "",
        };
        state.chat.attachments.push(entry);
        renderChatAttachments();
        const text = (await readFileAsTextWithProgress(file, entry)).slice(0, CHAT_TEXT_LIMIT);
        if (!text.trim()) {
          state.chat.attachments = state.chat.attachments.filter((item) => item.id !== entry.id);
          showToast(`文件「${file.name}」没有可读取的文本`, "error");
          renderChatAttachments();
          continue;
        }
        entry.text = text;
        entry.status = "done";
        entry.reader = null;
      } else if (CHAT_DOCUMENT_EXTENSIONS.has(ext)) {
        if (ext === "doc") {
          showToast(`「${file.name}」为旧版 .doc，请另存为 .docx 后上传`, "error");
          continue;
        }
        if (file.size > chatDocumentLimit(ext)) {
          showToast(`文档「${file.name}」超过 ${chatDocumentLimitLabel(ext)}`, "error");
          continue;
        }
        const entry = {
          id: `att_${Date.now()}_${Math.random().toString(16).slice(2, 8)}`,
          name: file.name,
          kind: "document",
          size: file.size,
          progress: 0,
          status: "reading",
          reader: null,
          attachmentId: "",
          error: "",
          text: "",
        };
        state.chat.attachments.push(entry);
        renderChatAttachments();
        await uploadChatDocument(file, entry, ext);
      } else {
        showToast(
          `「${file.name}」类型不支持，请上传文本、代码、图片或 Word/PDF/Excel 文档`,
          "error",
        );
        continue;
      }
    } catch (error) {
      if (error?.name === "AbortError") continue;
      state.chat.attachments = state.chat.attachments.filter((item) => item.name !== file.name || item.status !== "reading");
      showToast(error.message || `「${file.name}」读取失败`, "error");
    }
    renderChatAttachments();
  }
}

function readFileAsTextWithProgress(file, entry) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    entry.reader = reader;
    reader.onprogress = (event) => {
      if (event.lengthComputable) entry.progress = Math.round((event.loaded / event.total) * 100);
      renderChatAttachments();
    };
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("文件读取失败"));
    reader.onabort = () => reject(Object.assign(new Error("已取消"), { name: "AbortError" }));
    reader.readAsText(file);
  });
}

function readFileAsDataUrlWithProgress(file, entry) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    entry.reader = reader;
    reader.onprogress = (event) => {
      if (event.lengthComputable) entry.progress = Math.round((event.loaded / event.total) * 100);
      renderChatAttachments();
    };
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("图片读取失败"));
    reader.onabort = () => reject(Object.assign(new Error("已取消"), { name: "AbortError" }));
    reader.readAsDataURL(file);
  });
}

function readFileAsBase64WithProgress(file, entry) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    entry.reader = reader;
    reader.onprogress = (event) => {
      if (event.lengthComputable) entry.progress = Math.round((event.loaded / event.total) * 100);
      renderChatAttachments();
    };
    reader.onload = () => {
      const bytes = new Uint8Array(reader.result);
      let binary = "";
      const chunk = 0x8000;
      for (let index = 0; index < bytes.length; index += chunk) {
        binary += String.fromCharCode.apply(null, bytes.subarray(index, index + chunk));
      }
      resolve(btoa(binary));
    };
    reader.onerror = () => reject(new Error("文档读取失败"));
    reader.onabort = () => reject(Object.assign(new Error("已取消"), { name: "AbortError" }));
    reader.readAsArrayBuffer(file);
  });
}

function removeChatFile(fileId) {
  const target = state.chat.attachments.find((item) => item.id === fileId);
  if (target?.reader && target.status === "reading") target.reader.abort();
  state.chat.attachments = state.chat.attachments.filter((item) => item.id !== fileId);
  renderChatAttachments();
}

/** 附件状态文案：上传中 / 解析中 / 解析成功 / 解析失败。 */
const CHAT_ATTACHMENT_STATUS_TEXT = {
  reading: "上传中",
  uploading: "上传中",
  parsing: "解析中",
  done: "解析成功",
  failed: "解析失败",
};

function renderChatAttachments() {
  const host = document.getElementById("chatFiles");
  if (!host) return;
  const files = state.chat.attachments;
  host.classList.toggle("hidden", !files.length);
  host.innerHTML = files
    .map((file) => {
      const isReading = file.status === "reading";
      const progress = isReading
        ? `<span class="chat-file-progress"><span style="width:${file.progress}%"></span></span>`
        : "";
      const statusText = CHAT_ATTACHMENT_STATUS_TEXT[file.status] || "";
      const statusClass = `is-${file.status || "reading"}`;
      const status =
        file.kind === "document" && statusText
          ? `<span class="chat-file-status ${statusClass}">${statusText}</span>`
          : "";
      const reason =
        file.status === "failed" && file.error
          ? `<span class="chat-file-error" title="${escapeHtml(file.error)}">${escapeHtml(file.error)}</span>`
          : "";
      const preview =
        file.kind === "image" && file.dataUrl
          ? `<img class="chat-file-thumb" src="${escapeHtml(file.dataUrl)}" alt="" />`
          : `<span class="chat-file-icon" aria-hidden="true">${chatFileBadge(file)}</span>`;
      return `
        <span class="chat-file-chip ${isReading ? "is-reading" : ""} ${statusClass}">
          ${preview}
          <span class="chat-file-name">${escapeHtml(file.name)}</span>
          ${status}
          ${reason}
          ${progress}
          <button class="chat-file-remove" type="button" data-action="remove-chat-file" data-id="${escapeHtml(file.id)}" aria-label="删除附件">×</button>
        </span>`;
    })
    .join("");
}

/** 附件图标：按扩展名区分 DOC / PDF / XLS，其余沿用 TXT。 */
function chatFileBadge(file) {
  if (file.kind !== "document") return "TXT";
  const ext = fileExtension(file.name);
  if (ext === "pdf") return "PDF";
  if (ext === "xls" || ext === "xlsx") return "XLS";
  return "DOC";
}

/* ---------------- 语音输入（工作台 / 问 AI 共用） ---------------- */

/** 浏览器是否具备录音能力（Web Audio + getUserMedia）。 */
function voiceSupported() {
  return Boolean(
    navigator.mediaDevices?.getUserMedia &&
      (window.AudioContext || window.webkitAudioContext),
  );
}

/** 浮点采样转 16bit PCM 并 base64 编码，供流式接口逐帧推送。 */
function pcm16Base64(samples) {
  const buffer = new ArrayBuffer(samples.length * 2);
  const view = new DataView(buffer);
  for (let index = 0; index < samples.length; index += 1) {
    const value = Math.max(-1, Math.min(1, samples[index]));
    view.setInt16(index * 2, value < 0 ? value * 0x8000 : value * 0x7fff, true);
  }
  return base64FromBytes(new Uint8Array(buffer));
}

function base64FromBytes(bytes) {
  let binary = "";
  const chunk = 0x8000;
  for (let index = 0; index < bytes.length; index += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(index, index + chunk));
  }
  return btoa(binary);
}

/** 线性降采样到 16kHz：浏览器若忽略 sampleRate 选项时兜底。 */
function downsampleTo16k(samples, sampleRate) {
  if (sampleRate === 16000) return samples;
  const ratio = sampleRate / 16000;
  const length = Math.floor(samples.length / ratio);
  const output = new Float32Array(length);
  for (let index = 0; index < length; index += 1) {
    output[index] = samples[Math.floor(index * ratio)];
  }
  return output;
}

/**
 * 语音输入控制器：录音期间把 PCM 持续推给后端实时转写，边识别边写入输入框。
 * 目标输入框在录音开始时记下已有文本作为「已定稿前缀」，识别结果实时覆盖其后部分。
 */
function createVoiceController({ inputId, buttonId, labelSelector, getState, maxChars }) {
  function readInput() {
    return document.getElementById(inputId);
  }

  function writeValue(text) {
    const input = readInput();
    if (!input) return;
    input.value = text.slice(0, maxChars);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function updateButton() {
    const button = document.getElementById(buttonId);
    const label = button?.querySelector(labelSelector);
    if (!button) return;
    const voice = getState();
    if (!voice.supported) {
      button.disabled = true;
      button.title = "当前浏览器不支持录音，请使用 Chrome 或 Edge";
      if (label) label.textContent = "语音";
      return;
    }
    button.disabled = Boolean(voice.transcribing);
    button.classList.toggle("is-listening", Boolean(voice.listening));
    if (voice.transcribing) {
      button.title = "正在识别语音…";
      if (label) label.textContent = "识别中…";
      return;
    }
    button.title = voice.listening ? "停止录音" : "语音输入";
    if (label) label.textContent = voice.listening ? "录音中…" : "语音";
  }

  function releaseMedia(voice) {
    if (voice.timer) {
      clearTimeout(voice.timer);
      voice.timer = null;
    }
    if (voice.resetTimer) {
      clearTimeout(voice.resetTimer);
      voice.resetTimer = null;
    }
    if (voice.processor) {
      try {
        voice.processor.disconnect();
      } catch (error) {
        /* 已断开时忽略 */
      }
      voice.processor = null;
    }
    if (voice.source) {
      try {
        voice.source.disconnect();
      } catch (error) {
        /* 已断开时忽略 */
      }
      voice.source = null;
    }
    if (voice.stream) {
      voice.stream.getTracks().forEach((track) => track.stop());
      voice.stream = null;
    }
    if (voice.context) {
      voice.context.close().catch(() => {});
      voice.context = null;
    }
  }

  function closeSocket(voice) {
    if (voice.socket) {
      try {
        voice.socket.close();
      } catch (error) {
        /* 已关闭时忽略 */
      }
      voice.socket = null;
    }
  }

  /** 兜底复位：无论 socket 是否回调 onclose，都把按钮恢复到可点击状态。 */
  function resetVoiceState(voice) {
    if (voice.resetTimer) {
      clearTimeout(voice.resetTimer);
      voice.resetTimer = null;
    }
    voice.listening = false;
    voice.transcribing = false;
    releaseMedia(voice);
    closeSocket(voice);
    updateButton();
  }

  function stop() {
    const voice = getState();
    if (!voice.listening && !voice.socket && !voice.transcribing) return;
    voice.listening = false;
    releaseMedia(voice);
    if (voice.socket && voice.socket.readyState === WebSocket.OPEN) {
      try {
        voice.socket.send(JSON.stringify({ type: "stop" }));
        voice.transcribing = true;
        updateButton();
        // 正常由 onclose 复位；若上游/网络异常导致 onclose 未到，300ms 后强制复位
        voice.resetTimer = setTimeout(() => resetVoiceState(voice), 300);
      } catch (error) {
        resetVoiceState(voice);
      }
    } else {
      resetVoiceState(voice);
    }
  }

  async function start() {
    const voice = getState();
    if (!voice.supported) {
      showToast("当前浏览器不支持录音，请使用 Chrome 或 Edge", "error");
      return;
    }
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (error) {
      const denied = error?.name === "NotAllowedError" || error?.name === "SecurityError";
      showToast(
        denied ? "麦克风权限被拒绝，请在浏览器设置中允许" : "未找到可用的麦克风设备",
        "error",
      );
      return;
    }

    const input = readInput();
    const committed = input ? input.value : "";
    voice.committed = committed;
    voice.liveText = "";

    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(`${protocol}//${window.location.host}/api/v1/speech/stream`);
    voice.socket = socket;
    voice.transcribing = false;
    voice.pending = [];

    socket.onopen = () => {
      voice.listening = true;
      updateButton();
      showToast("正在录音，再次点击结束", "ok");
    };
    socket.onmessage = (event) => {
      let payload;
      try {
        payload = JSON.parse(event.data);
      } catch (error) {
        return;
      }
      if (payload.type === "ready") return;
      if (payload.type === "partial") {
        voice.liveText = String(payload.text || "");
        writeValue(`${voice.committed}${voice.liveText}`);
        return;
      }
      if (payload.type === "final") {
        const text = String(payload.text || "").trim();
        if (text) {
          const base = voice.committed.trim();
          voice.committed = `${base}${base ? " " : ""}${text}`;
          voice.liveText = "";
          writeValue(voice.committed);
        }
        return;
      }
      if (payload.type === "error") {
        showToast(payload.message || "语音识别失败，请重试", "error");
        resetVoiceState(voice);
      }
    };
    socket.onerror = () => {
      showToast("语音识别连接失败，请重试", "error");
      resetVoiceState(voice);
    };
    socket.onclose = () => {
      resetVoiceState(getState());
    };

    const context = new AudioContextClass({ sampleRate: 16000 });
    const source = context.createMediaStreamSource(stream);
    const processor = context.createScriptProcessor(4096, 1, 1);
    processor.onaudioprocess = (event) => {
      if (socket.readyState !== WebSocket.OPEN) return;
      const raw = new Float32Array(event.inputBuffer.getChannelData(0));
      const pcm = downsampleTo16k(raw, context.sampleRate);
      socket.send(JSON.stringify({ type: "audio", audio: pcm16Base64(pcm) }));
    };
    source.connect(processor);
    processor.connect(context.destination);

    voice.stream = stream;
    voice.context = context;
    voice.source = source;
    voice.processor = processor;
    voice.supported = true;
    // 单次录音上限 60 秒，避免长时间占用麦克风与连接
    voice.timer = setTimeout(() => {
      stop();
      showToast("录音已达 60 秒上限，已自动结束", "ok");
    }, 60000);
  }

  async function toggle() {
    const voice = getState();
    if (voice.transcribing) return;
    if (voice.listening) {
      stop();
      return;
    }
    await start();
  }

  return { updateButton, toggle, stop };
}

const chatVoice = createVoiceController({
  inputId: "chatInput",
  buttonId: "chatVoiceBtn",
  labelSelector: ".chat-voice-label",
  getState: () => state.chat.voice,
  maxChars: 2000,
});

const aiVoice = createVoiceController({
  inputId: "aiInput",
  buttonId: "aiVoiceBtn",
  labelSelector: ".ai-voice-label",
  getState: () => state.ai.voice,
  maxChars: 8000,
});

function chatVoiceSupported() {
  return voiceSupported();
}

function updateChatVoiceButton() {
  chatVoice.updateButton();
}

function updateAiVoiceButton() {
  aiVoice.updateButton();
}

async function loadChatMessages(sessionId) {
  const seq = ++chatRequestSeq;
  state.chat.loading = true;
  state.chat.error = "";
  renderTaskArea();
  try {
    const payload = await api.listSessionMessages(sessionId);
    if (seq !== chatRequestSeq || state.currentSessionId !== sessionId) return;
    state.chat.messages = payload.data || [];
    state.chat.loading = false;
    renderTaskArea();
  } catch (error) {
    if (seq !== chatRequestSeq) return;
    state.chat.loading = false;
    state.chat.error = error.message || "对话记录加载失败";
    renderTaskArea();
  }
}

function setChatError(message) {
  state.chat.error = message || "";
  const box = document.getElementById("chatError");
  if (box) {
    box.textContent = message || "";
    box.classList.toggle("hidden", !message);
  }
}

/**
 * 拼接可读错误文案：字段校验失败时附带具体字段与原因，
 * 避免只显示笼统的「请求字段校验失败」而无法定位。
 */
function apiErrorMessage(error, fallback) {
  const message = error?.message || fallback;
  const fields = error?.details?.fields;
  if (Array.isArray(fields) && fields.length) {
    const detail = fields
      .map((item) => `${item.field || "body"}：${item.message || "参数不合法"}`)
      .join("；");
    return `${message}（${detail}）`;
  }
  return message;
}

function setChatBusy(busy) {
  const button = document.getElementById("chatSendBtn");
  if (button) {
    button.disabled = busy;
    button.textContent = busy ? "执行中…" : "发送";
  }
}

/** 工作台对话发送：自动识别任务类型 / 追问由后端意图分类路由 */
async function sendChatMessage() {
  if (state.chat.sending) return;
  const input = document.getElementById("chatInput");
  const content = (input?.value || "").trim();
  if (!content) {
    setChatError("请输入内容");
    return;
  }
  if (content.length > 2000) {
    setChatError("内容不能超过 2000 字");
    return;
  }
  // 文档仍在解析或解析失败时不允许发送，避免把半成品交给模型
  const pendingDocs = state.chat.attachments.filter(
    (item) => item.kind === "document" && item.status !== "done" && item.status !== "failed",
  );
  if (pendingDocs.length) {
    setChatError(`「${pendingDocs[0].name}」仍在解析中，请等待解析完成后再发送`);
    return;
  }
  const failedDocs = state.chat.attachments.filter(
    (item) => item.kind === "document" && item.status === "failed",
  );
  if (failedDocs.length) {
    setChatError(`「${failedDocs[0].name}」解析失败，请删除后重新上传`);
    return;
  }
  setChatError("");
  let sessionId = state.currentSessionId;
  try {
    if (!sessionId) {
      const created = await api.createSession();
      sessionId = created.data.id;
      state.currentSessionId = sessionId;
      state.session = created.data;
      state.chat.messages = [];
      mergeTaskSummaries(created.data.tasks || []);
    }
    state.chat.sending = true;
    setChatBusy(true);
    renderTaskArea();
    const attachments = state.chat.attachments
      .filter((item) => item.status === "done" && item.kind !== "document")
      .map((item) => chatAttachmentPayload(item));
    // 文档附件已在服务端解析完成，只提交 attachment_id，正文由后端回填
    const attachmentIds = state.chat.attachments
      .filter((item) => item.status === "done" && item.kind === "document")
      .map((item) => item.attachmentId)
      .filter(Boolean);
    const payload = await api.sendSessionMessage(
      sessionId,
      content,
      attachments,
      attachmentIds,
    );
    const data = payload.data || {};
    if (input) input.value = "";
    state.chat.attachments = [];
    renderChatAttachments();
    const counter = document.getElementById("chatCharCount");
    if (counter) counter.textContent = "0 / 2000";
    await loadChatMessages(sessionId);
    if (data.intent === "favorite_add" || data.intent === "favorite_remove") {
      // 工作台收藏是轻量操作：同步收藏页与两处星标，不展开任务详情
      await loadFavorites({ refresh: true });
    }
    if (data.task_id) {
      state.expandedTaskIds.add(data.task_id);
      await ensureTaskDetail(data.task_id, true).catch(() => {});
      const task = state.tasks[data.task_id];
      if (task && task.status === "running") streams.open(data.task_id);
    }
    await Promise.all([loadSessions(), refreshSessionSummary(sessionId)]);
    renderTaskArea();
  } catch (error) {
    const message = apiErrorMessage(error, "发送失败");
    setChatError(message);
    showToast(message, "error");
  } finally {
    state.chat.sending = false;
    setChatBusy(false);
    renderTaskArea();
  }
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
      state.chat.messages = [];
      state.chat.error = "";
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
      state.expandedTaskIds.add(options.taskId);
      await ensureTaskDetail(options.taskId, true).catch(() => {});
      scheduleRender();
    } else {
      // 重复点击当前会话条目时也定位到最新消息
      scrollChatToBottom();
    }
    return;
  }
  try {
    const payload = await api.getSession(sessionId);
    state.currentSessionId = sessionId;
    state.session = payload.data;
    state.expandedTaskIds = new Set(options.taskId ? [options.taskId] : []);
    state.chat.messages = [];
    state.chat.error = "";
    mergeTaskSummaries(payload.data.tasks);
    const running = (payload.data.tasks || []).filter((task) => task.status === "running");
    await Promise.all(
      running.map((task) => ensureTaskDetail(task.id, true).catch(() => {})),
    );
    if (!state.expandedTaskIds.size) {
      const first = running[0] || (payload.data.tasks || [])[0];
      if (first) {
        state.expandedTaskIds.add(first.id);
        await ensureTaskDetail(first.id, true).catch(() => {});
      }
    }
    running.forEach((task) => streams.open(task.id));
    await loadChatMessages(sessionId);
    renderInput();
    renderTaskArea();
    renderSidebar();
    renderBannerArea();
    // 点击会话历史切换后，直接定位到该会话的最新消息（最底部），不做滚动动画
    scrollChatToBottom();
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
    state.expandedTaskIds.add(newTask.id);
    if (state.session) {
      state.session.draft = {
        repo_url: "",
        requirement: "",
        updated_at: new Date().toISOString(),
      };
      state.session.tasks = state.session.tasks || [];
      state.session.tasks.unshift(normalizeTask(newTask));
    }
    renderInput();
    renderTaskArea();
    streams.open(newTask.id);
    showToast(`任务已创建${sessionTitle ? `（${sessionTitle}）` : ""}`, "ok");
    // 新会话/新任务会改变会话顺序，回到折叠态以保证新条目出现在可见区域
    state.sessionListExpanded = false;
    invalidateRecommendations();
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
    state.expandedTaskIds.add(newTask.id);
    streams.open(newTask.id);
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
      state.expandedTaskIds = new Set();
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

/** 会话排序：置顶优先，其余按最近任务时间倒序，与后端 ORDER BY 一致 */
function sortSessionList() {
  state.sessions.sort((a, b) => {
    if (Boolean(a.pinned) !== Boolean(b.pinned)) return a.pinned ? -1 : 1;
    const byUpdated = String(b.updated_at || "").localeCompare(String(a.updated_at || ""));
    if (byUpdated !== 0) return byUpdated;
    return String(b.created_at || "").localeCompare(String(a.created_at || ""));
  });
}

/** 置顶/取消置顶会话，列表即时重排并给出反馈 */
async function toggleSessionPin(sessionId) {
  const session = state.sessions.find((item) => item.id === sessionId);
  if (!session) return;
  const nextPinned = !session.pinned;
  try {
    await api.setSessionPinned(sessionId, nextPinned);
    session.pinned = nextPinned;
    if (state.session && state.session.id === sessionId) {
      state.session.pinned = nextPinned;
    }
    sortSessionList();
    renderSidebar();
    showToast(nextPinned ? "已置顶会话" : "已取消置顶", "ok");
  } catch (error) {
    showToast(error.message || "置顶操作失败", "error");
  }
}

/* ---------------- 会话操作菜单与重命名 ---------------- */

function closeSessionMenu() {
  const menu = document.getElementById("sessionMenu");
  if (menu) menu.classList.add("hidden");
  document
    .querySelectorAll('[data-action="toggle-session-menu"][aria-expanded="true"]')
    .forEach((button) => button.setAttribute("aria-expanded", "false"));
  sessionMenuId = null;
  sessionMenuKind = null;
}

function openSessionMenu(button) {
  const menu = document.getElementById("sessionMenu");
  if (!menu) return;
  const sessionId = button.dataset.id;
  const kind = button.dataset.menuKind || "session";
  sessionMenuId = sessionId;
  sessionMenuKind = kind;
  menu.dataset.id = sessionId;
  const target =
    kind === "project-history"
      ? state.projects.history.find((item) => item.id === sessionId)
      : state.sessions.find((item) => item.id === sessionId);
  const pinItem = menu.querySelector('[data-action="session-menu-pin"]');
  if (pinItem) pinItem.setAttribute("aria-pressed", String(Boolean(target?.pinned)));
  menu.classList.remove("hidden");
  const rect = button.getBoundingClientRect();
  const menuRect = menu.getBoundingClientRect();
  const gap = 6;
  let top = rect.bottom + gap;
  if (top + menuRect.height > window.innerHeight - 8) {
    top = Math.max(8, rect.top - menuRect.height - gap);
  }
  const left = Math.min(
    Math.max(8, rect.right - menuRect.width),
    window.innerWidth - menuRect.width - 8,
  );
  menu.style.top = `${Math.round(top)}px`;
  menu.style.left = `${Math.round(left)}px`;
  button.setAttribute("aria-expanded", "true");
}

function toggleSessionMenu(button) {
  const menu = document.getElementById("sessionMenu");
  if (sessionMenuId === button.dataset.id && menu && !menu.classList.contains("hidden")) {
    closeSessionMenu();
    return;
  }
  closeSessionMenu();
  openSessionMenu(button);
}

function openRenameSession(sessionId) {
  const session =
    state.sessions.find((item) => item.id === sessionId) ||
    (state.session && state.session.id === sessionId ? state.session : null);
  if (!session) return;
  renameSessionId = sessionId;
  renameKind = "session";
  const modal = document.getElementById("renameSessionModal");
  const input = document.getElementById("renameSessionInput");
  const errorBox = document.getElementById("renameSessionError");
  if (!modal || !input) return;
  document.getElementById("renameSessionTitle").textContent = "重命名会话";
  document.querySelector('label[for="renameSessionInput"]').textContent = "会话标题";
  input.value = session.title || "";
  errorBox.textContent = "";
  errorBox.classList.add("hidden");
  modal.classList.remove("hidden");
  input.focus();
  input.select();
}

function openRenameProjectHistory(summaryId) {
  const item = state.projects.history.find((entry) => entry.id === summaryId);
  if (!item) return;
  renameSessionId = summaryId;
  renameKind = "project-history";
  const modal = document.getElementById("renameSessionModal");
  const input = document.getElementById("renameSessionInput");
  const errorBox = document.getElementById("renameSessionError");
  if (!modal || !input) return;
  document.getElementById("renameSessionTitle").textContent = "重命名历史记录";
  document.querySelector('label[for="renameSessionInput"]').textContent = "显示名称";
  input.value = item.display_name || item.full_name || "";
  errorBox.textContent = "";
  errorBox.classList.add("hidden");
  modal.classList.remove("hidden");
  input.focus();
  input.select();
}

function closeRenameSessionModal() {
  document.getElementById("renameSessionModal")?.classList.add("hidden");
  renameSessionId = null;
  renameKind = "session";
}

async function submitRenameSession(event) {
  event.preventDefault();
  const sessionId = renameSessionId;
  if (!sessionId) return;
  const input = document.getElementById("renameSessionInput");
  const errorBox = document.getElementById("renameSessionError");
  const title = (input?.value || "").trim();
  if (!title) {
    errorBox.textContent = renameKind === "project-history" ? "显示名称不能为空" : "会话标题不能为空";
    errorBox.classList.remove("hidden");
    input?.focus();
    return;
  }
  if (title.length > 100) {
    errorBox.textContent =
      renameKind === "project-history" ? "显示名称不能超过 100 字" : "会话标题不能超过 100 字";
    errorBox.classList.remove("hidden");
    input?.focus();
    return;
  }
  try {
    if (renameKind === "project-history") {
      const payload = await api.renameProjectSummary(sessionId, title);
      const item = state.projects.history.find((entry) => entry.id === sessionId);
      if (item) item.display_name = payload.data.display_name;
      closeRenameSessionModal();
      renderProjectHistoryArea();
      showToast("历史记录已重命名", "ok");
      return;
    }
    const payload = await api.renameSession(sessionId, title);
    const updated = payload.data;
    const session = state.sessions.find((item) => item.id === sessionId);
    if (session) session.title = updated.title;
    if (state.session && state.session.id === sessionId) state.session.title = updated.title;
    closeRenameSessionModal();
    renderSidebar();
    showToast("会话已重命名", "ok");
  } catch (error) {
    errorBox.textContent = error.message || "重命名失败";
    errorBox.classList.remove("hidden");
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
      const blank = state.sessions.find(
        (item) => item.task_count === 0 && (item.chat_message_count || 0) === 0,
      );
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
  document.getElementById("projectHistoryReload")?.addEventListener("click", () => {
    loadProjectHistory();
  });
  document.getElementById("aiCloseBtn")?.addEventListener("click", () => setAiOpen(false));
  document.getElementById("aiSendBtn")?.addEventListener("click", sendAiMessage);
  document.getElementById("aiAttachBtn")?.addEventListener("click", () => {
    document.getElementById("aiFileInput")?.click();
  });
  document.getElementById("aiFileInput")?.addEventListener("change", async (event) => {
    const input = event.target;
    await addAiFiles(input.files);
    input.value = "";
  });
  document.getElementById("aiInput")?.addEventListener("input", autosizeAiInput);
  document.getElementById("aiHistorySearch")?.addEventListener("input", (event) => {
    const history = state.aiHistory;
    history.q = event.target.value.trim();
    history.page = 1;
    clearTimeout(aiHistorySearchTimer);
    aiHistorySearchTimer = window.setTimeout(() => loadAiHistoryList(), 300);
  });
  document.getElementById("aiHistoryPageSize")?.addEventListener("change", (event) => {
    state.aiHistory.pageSize = Number(event.target.value) || 10;
    state.aiHistory.page = 1;
    loadAiHistoryList();
  });
  document.getElementById("aiHistoryBody")?.addEventListener("toggle", handleAiHistoryToggle, true);
  const aiHistoryModal = document.getElementById("aiHistoryModal");
  aiHistoryModal?.addEventListener("click", (event) => {
    if (event.target === aiHistoryModal) closeAiHistory();
  });
  document.getElementById("settingsForm").addEventListener("submit", saveSettings);
  document.getElementById("confirmCancel").addEventListener("click", () => closeConfirm(false));
  document.getElementById("confirmOk").addEventListener("click", () => closeConfirm(true));
  document.getElementById("renameSessionForm")?.addEventListener("submit", submitRenameSession);
  const renameModal = document.getElementById("renameSessionModal");
  renameModal?.addEventListener("click", (event) => {
    if (event.target === renameModal) closeRenameSessionModal();
  });

  document.addEventListener("click", async (event) => {
    const target = event.target.closest("[data-action]");
    if (!target) return;
    const action = target.dataset.action;
    if (action === "select-session") {
      // 拖拽划词或已选中该条目文本时不切换会话，避免重建列表打断选区
      const moved =
        sessionPress &&
        (Math.abs(event.clientX - sessionPress.x) > 4 ||
          Math.abs(event.clientY - sessionPress.y) > 4);
      const selection = window.getSelection();
      const selectingInside =
        selection &&
        !selection.isCollapsed &&
        selection.toString().trim() &&
        selection.anchorNode &&
        target.contains(selection.anchorNode);
      sessionPress = null;
      if (moved || selectingInside) return;
      await selectSession(target.dataset.id);
    } else if (action === "toggle-session-menu") {
      event.stopPropagation();
      toggleSessionMenu(target);
    } else if (action === "session-menu-pin") {
      event.stopPropagation();
      const menuSessionId = sessionMenuId;
      const menuKind = sessionMenuKind;
      closeSessionMenu();
      if (menuSessionId) {
        if (menuKind === "project-history") await toggleProjectPin(menuSessionId);
        else await toggleSessionPin(menuSessionId);
      }
    } else if (action === "session-menu-rename") {
      event.stopPropagation();
      const menuSessionId = sessionMenuId;
      const menuKind = sessionMenuKind;
      closeSessionMenu();
      if (menuSessionId) {
        if (menuKind === "project-history") openRenameProjectHistory(menuSessionId);
        else openRenameSession(menuSessionId);
      }
    } else if (action === "session-menu-delete") {
      event.stopPropagation();
      const menuSessionId = sessionMenuId;
      const menuKind = sessionMenuKind;
      closeSessionMenu();
      if (menuSessionId) {
        if (menuKind === "project-history") await deleteProjectHistory(menuSessionId);
        else await deleteSession(menuSessionId);
      }
    } else if (action === "close-rename-session") {
      closeRenameSessionModal();
    } else if (action === "delete-session") {
      event.stopPropagation();
      await deleteSession(target.dataset.id);
    } else if (action === "toggle-session-pin") {
      event.stopPropagation();
      await toggleSessionPin(target.dataset.id);
    } else if (action === "toggle-session-list") {
      event.stopPropagation();
      toggleSessionList(target);
    } else if (action === "submit-task") {
      await submitTask();
    } else if (action === "send-chat") {
      await sendChatMessage();
    } else if (action === "chat-scroll-bottom") {
      scrollChatToBottom();
    } else if (action === "toggle-chat-voice") {
      event.stopPropagation();
      await chatVoice.toggle();
    } else if (action === "toggle-ai-voice") {
      event.stopPropagation();
      await aiVoice.toggle();
    } else if (action === "chat-attach") {
      event.stopPropagation();
      document.getElementById("chatFileInput")?.click();
    } else if (action === "remove-chat-file") {
      event.stopPropagation();
      removeChatFile(target.dataset.id);
    } else if (action === "toggle-task") {
      const taskId = target.dataset.id;
      if (state.expandedTaskIds.has(taskId)) {
        state.expandedTaskIds.delete(taskId);
        renderTaskArea({ autoScroll: false });
        return;
      }
      state.expandedTaskIds.add(taskId);
      renderTaskArea({ autoScroll: false });
      await ensureTaskDetail(taskId, true).catch(() => {});
      if (state.tasks[taskId]?.status === "running") streams.open(taskId);
      renderTaskArea({ autoScroll: false });
    } else if (action === "switch-view") {
      setView(target.dataset.view);
    } else if (action === "generate-project") {
      await generateProject();
    } else if (action === "refresh-recommendations") {
      await loadRecommendations({ refresh: true });
    } else if (action === "toggle-favorite") {
      // 星标可能嵌在可点击卡片内，阻止冒泡避免同时打开项目简介或历史记录
      event.stopPropagation();
      await toggleFavorite(target);
    } else if (action === "refresh-favorites") {
      await loadFavorites({ refresh: true });
    } else if (action === "open-recommend-preview") {
      // 拖拽划词时不弹窗，避免打断选区
      const selection = window.getSelection();
      const selectingInside =
        selection &&
        !selection.isCollapsed &&
        selection.toString().trim() &&
        selection.anchorNode &&
        target.contains(selection.anchorNode);
      if (selectingInside) return;
      await openRecommendPreview(target);
    } else if (action === "open-recommend-link") {
      // 项目名称链接自身完成跳转，不再触发中文简介弹窗
      event.stopPropagation();
    } else if (action === "close-recommend-preview") {
      closeRecommendPreview();
    } else if (action === "open-project-history") {
      await openProjectSummary(target.dataset.id);
    } else if (action === "toggle-project-history") {
      event.stopPropagation();
      toggleProjectHistory(target);
    } else if (action === "toggle-project-pin") {
      event.stopPropagation();
      await toggleProjectPin(target.dataset.id);
    } else if (action === "delete-project-history") {
      event.stopPropagation();
      await deleteProjectHistory(target.dataset.id);
    } else if (action === "open-ai") {
      toggleAiPanel();
    } else if (action === "open-ai-history") {
      await openAiHistory();
    } else if (action === "close-ai-history") {
      closeAiHistory();
    } else if (action === "ai-history-mode") {
      setAiHistoryMode(target.dataset.mode);
    } else if (action === "ai-history-page") {
      changeAiHistoryPage(target.dataset.page);
    } else if (action === "ai-history-record") {
      await openAiConversation(target.dataset.id, target.dataset.repo);
    } else if (action === "ai-new-chat") {
      newAiConversation();
    } else if (action === "ai-quick") {
      applyAiQuickPrompt(target.dataset.prompt);
    } else if (action === "ai-remove-quote") {
      removeAiQuote(Number(target.dataset.index));
    } else if (action === "ai-clear-quotes") {
      clearAiQuotes();
    } else if (action === "ai-remove-file") {
      removeAiFile(Number(target.dataset.index));
    } else if (action === "ai-retry") {
      retryAiMessage();
    } else if (action === "open-project") {
      setView("projects", { repo: target.dataset.repo, generate: true });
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
      state.expandedTaskIds.add(taskId);
      await ensureTaskDetail(taskId, true).catch(() => {});
      renderTaskArea();
    } else if (action === "close-settings") {
      document.getElementById("settingsModal").classList.add("hidden");
    }
  });

  // 封面图加载失败时隐藏图片，露出底层的首字母回退块
  document.addEventListener(
    "error",
    (event) => {
      const img = event.target;
      if (img instanceof HTMLImageElement && img.classList.contains("favorite-cover-img")) {
        img.classList.add("is-broken");
      }
    },
    true,
  );

  document.addEventListener("input", (event) => {
    if (event.target.id === "sessionSearch") {
      state.searchQuery = event.target.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => loadSessions(state.searchQuery), 300);
    } else if (event.target.id === "projectHistorySearch") {
      state.projects.historyQuery = event.target.value;
      state.projects.historyExpanded = false;
      renderProjectHistoryArea();
    } else if (event.target.id === "chatInput") {
      const counter = document.getElementById("chatCharCount");
      if (counter) counter.textContent = `${event.target.value.length} / 2000`;
      setChatError("");
    } else if (event.target.id === "reqInput") {
      const counter = document.getElementById("charCount");
      if (counter) counter.textContent = `${event.target.value.length} / 2000`;
      scheduleDraftSave();
    } else if (event.target.id === "repoInput") {
      scheduleDraftSave();
    } else if (event.target.id === "projectRepoInput") {
      // 仅输入地址不发起请求，由「生成总结」按钮决定
      setProjectError("");
    }
  });

  document.addEventListener("change", async (event) => {
    if (event.target.id === "chatFileInput") {
      const input = event.target;
      await addChatFiles(input.files);
      input.value = "";
    }
  });

  document.addEventListener("dragover", (event) => {
    if (!event.target.closest?.("#chatComposer")) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    document.getElementById("chatComposer")?.classList.add("is-dragging");
  });

  document.addEventListener("dragleave", (event) => {
    if (event.target.closest?.("#chatComposer") && !event.relatedTarget?.closest?.("#chatComposer")) {
      document.getElementById("chatComposer")?.classList.remove("is-dragging");
    }
  });

  document.addEventListener("drop", async (event) => {
    const composer = event.target.closest?.("#chatComposer");
    if (!composer) return;
    event.preventDefault();
    composer.classList.remove("is-dragging");
    if (event.dataTransfer?.files?.length) {
      await addChatFiles(event.dataTransfer.files);
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      if (sessionMenuId) {
        closeSessionMenu();
        return;
      }
      const renameSessionModal = document.getElementById("renameSessionModal");
      if (renameSessionModal && !renameSessionModal.classList.contains("hidden")) {
        closeRenameSessionModal();
        return;
      }
      const historyModal = document.getElementById("aiHistoryModal");
      if (historyModal && !historyModal.classList.contains("hidden")) {
        closeAiHistory();
        return;
      }
      const recommendModal = document.getElementById("recommendModal");
      if (recommendModal && !recommendModal.classList.contains("hidden")) {
        closeRecommendPreview();
        return;
      }
      if (state.ai.open) {
        setAiOpen(false);
        return;
      }
    }
    if (event.target.id === "aiInput" && event.key === "Enter") {
      if (event.isComposing) return;
      // Enter 发送；Shift/Ctrl/Alt/Meta + Enter 显式换行
      if (event.shiftKey || event.ctrlKey || event.altKey || event.metaKey) return;
      event.preventDefault();
      sendAiMessage();
      return;
    }
    if (event.target.id === "chatInput" && event.key === "Enter") {
      if (event.isComposing) return;
      // Enter 发送；Shift/Ctrl/Alt/Meta + Enter 换行
      if (event.shiftKey || event.ctrlKey || event.altKey || event.metaKey) return;
      event.preventDefault();
      sendChatMessage();
      return;
    }
    if (event.target.id === "projectRepoInput" && event.key === "Enter") {
      if (event.isComposing) return;
      event.preventDefault();
      generateProject();
      return;
    }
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
      return;
    }
    // 项目名称本身就是跳转链接：保留浏览器原生回车跳转，不触发概要弹窗
    if (event.target.closest?.(".recommend-name-link")) return;
    // 收藏星标自身处理回车/空格，不触发卡片概要弹窗
    if (event.target.closest?.(".favorite-toggle")) return;
    const recommendCard = event.target.closest?.(
      '.recommend-card[data-action="open-recommend-preview"]',
    );
    if (recommendCard) {
      event.preventDefault();
      openRecommendPreview(recommendCard);
    }
  });

  const settingsModal = document.getElementById("settingsModal");
  settingsModal.addEventListener("click", (event) => {
    if (event.target === settingsModal) settingsModal.classList.add("hidden");
  });
  const recommendModal = document.getElementById("recommendModal");
  recommendModal?.addEventListener("click", (event) => {
    if (event.target === recommendModal) closeRecommendPreview();
  });

  // 点击会话操作菜单外部任意区域时关闭菜单
  document.addEventListener("click", (event) => {
    if (!sessionMenuId) return;
    if (event.target.closest?.("#sessionMenu")) return;
    if (event.target.closest?.('[data-action="toggle-session-menu"]')) return;
    closeSessionMenu();
  });
  // 页面滚动或尺寸变化时关闭菜单，避免菜单与触发按钮脱节
  window.addEventListener("scroll", () => { if (sessionMenuId) closeSessionMenu(); }, true);
  window.addEventListener("resize", () => { if (sessionMenuId) closeSessionMenu(); });

  // 记录会话条目的按下位置，用于区分点击切换与拖拽划词
  document.addEventListener("mousedown", (event) => {
    const item = event.target.closest?.(".session-item");
    sessionPress = item ? { x: event.clientX, y: event.clientY } : null;
  });

  // 拖拽选中项目展示页或侧边栏内容后自动引用（延后读取，等待浏览器完成选区更新）
  document.addEventListener("mouseup", () => {
    window.setTimeout(handleAiSelection, 0);
  });
  document.addEventListener("keyup", (event) => {
    if (!event.shiftKey && event.key !== "Shift") return;
    window.setTimeout(handleAiSelection, 0);
  });

  window.addEventListener("beforeunload", () => streams.closeAll());

  // 滚动位置变化时同步「回到会话底部」按钮的显隐
  document.getElementById("tasksHost")?.addEventListener("scroll", updateChatScrollButton, {
    passive: true,
  });
  document.getElementById("mainContent")?.addEventListener("scroll", updateChatScrollButton, {
    passive: true,
  });
  window.addEventListener("scroll", updateChatScrollButton, { passive: true });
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

async function bootstrap() {
  initTheme();
  initSidebarResize();
  initAiPanelResize();
  initProjectCard();
  initRecommendPreviewCard();
  bindEvents();
  setView("workbench");
  setAiButtonState();
  renderHeader();
  renderSidebar();
  updateConnState();
  await Promise.allSettled([refreshSystemStatus(), loadSessions(), loadFavorites()]);
  if (!state.currentSessionId && state.sessions.length) {
    await selectSession(state.sessions[0].id);
  } else {
    renderInput();
    renderTaskArea();
  }
  setInterval(refreshSystemStatus, 15000);
  setInterval(pollRunningTasks, 5000);
}

bootstrap();
