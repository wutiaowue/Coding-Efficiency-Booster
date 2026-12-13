/**
 * 仓库概况卡片组件（可复用）
 *
 * 纯渲染：`renderRepoOverviewCard(props)` 返回 HTML 字符串，可在任何模板拼接场景使用。
 * 组件挂载：`new RepoOverviewCard(host, props, handlers)`，支持 `update()` 局部刷新与 `destroy()` 解绑。
 * 交互：hover / 点击反馈由 CSS 提供；刷新与重试按钮通过事件委托回调 `onRefresh` / `onRetry`。
 *
 * 状态：idle（空态）→ loading（骨架屏）→ ready（数据）/ error（异常 + 重试）。
 * 详见 docs/design/05.仓库概况卡片组件说明.md。
 */

import { escapeHtml, formatCount, formatRepoTime, formatTime } from "../utils/format.js?v=20261213-11";

/** 可配置展示字段；新增字段只需在此登记并在渲染中读取。 */
export const REPO_CARD_FIELDS = [
  "description",
  "summary",
  "stars",
  "branches",
  "forks",
  "open_issues",
  "language",
  "license",
  "updated_at",
  "pushed_at",
  "default_branch",
];

const VARIANT_CLASS = {
  sidebar: "repo-overview--sidebar",
  detail: "repo-overview--detail",
  inline: "repo-overview--inline",
};

export function normalizeRepoCardProps(props = {}) {
  const data = props.data || null;
  const status = props.status || (data ? "ready" : "idle");
  const fields = Array.isArray(props.fields) ? props.fields : REPO_CARD_FIELDS;
  return {
    status: ["idle", "loading", "ready", "error"].includes(status) ? status : "idle",
    data,
    error: props.error || "",
    variant: VARIANT_CLASS[props.variant] ? props.variant : "inline",
    fields,
    showTitle: props.showTitle !== false,
    showRefresh: props.showRefresh !== false,
    showRetry: props.showRetry !== false,
    showFooter: props.showFooter !== false,
    refreshing: Boolean(props.refreshing),
    title: props.title || "仓库概况",
    emptyText: props.emptyText || "暂无项目：输入仓库地址或选择任务",
    loadingText: props.loadingText || "正在读取仓库概况…",
    errorText: props.errorText || "仓库概况读取失败",
    retryText: props.retryText || "重试",
    refreshText: props.refreshText || "刷新",
    refreshingText: props.refreshingText || "刷新中…",
  };
}

function renderHead(props) {
  if (!props.showTitle && !props.showRefresh) return "";
  // 刷新按钮只在有数据可刷新时出现，空态/加载态/异常态不展示
  const canRefresh = props.showRefresh && Boolean(props.data);
  const refreshBtn = canRefresh
    ? `<button class="repo-refresh" type="button" data-action="repo-refresh" aria-label="${escapeHtml(props.refreshText)}仓库概况" ${
        props.refreshing ? "disabled" : ""
      }>${props.refreshing ? escapeHtml(props.refreshingText) : escapeHtml(props.refreshText)}</button>`
    : "";
  return `
    <div class="repo-card-head">
      ${props.showTitle ? `<span class="repo-card-title">${escapeHtml(props.title)}</span>` : ""}
      ${refreshBtn}
    </div>`;
}

function renderIdle(props) {
  return `
    <div class="repo-overview-state idle" role="status">
      <span class="repo-state-icon" aria-hidden="true">◇</span>
      <span class="repo-state-text">${escapeHtml(props.emptyText)}</span>
    </div>`;
}

function renderLoading(props) {
  return `
    <div class="repo-skeleton" aria-hidden="true">
      <span class="repo-skeleton-line w70"></span>
      <span class="repo-skeleton-line w95"></span>
      <span class="repo-skeleton-grid"><i></i><i></i><i></i><i></i></span>
    </div>
    <div class="repo-overview-state loading" role="status">
      <span class="repo-spinner" aria-hidden="true"></span>
      <span class="repo-state-text">${escapeHtml(props.loadingText)}</span>
    </div>`;
}

function renderError(props) {
  return `
    <div class="repo-overview-state error" role="alert">
      <span class="repo-error-title">${escapeHtml(props.errorText)}</span>
      <span class="repo-error-msg">${escapeHtml(props.error || "请稍后重试")}</span>
      ${
        props.showRetry
          ? `<button class="btn btn-small" type="button" data-action="repo-retry">${escapeHtml(props.retryText)}</button>`
          : ""
      }
    </div>`;
}

function renderReady(props) {
  const data = props.data;
  const has = (key) => props.fields.includes(key);
  const branches = data.branches || {};
  const branchText =
    branches.count === null || branches.count === undefined
      ? "—"
      : `${branches.approximate ? "≥" : ""}${formatCount(branches.count)}`;
  const licenseText = data.license?.spdx_id || data.license?.name || "未标注";

  const summarySourceTag =
    data.summary_source === "llm"
      ? '<span class="repo-tag">AI 项目总结</span>'
      : data.summary_source === "metadata"
        ? '<span class="repo-tag warn">总结不可用</span>'
        : "";

  const tags = [
    has("language") && data.language
      ? `<span class="repo-tag">${escapeHtml(data.language)}</span>`
      : "",
    has("license") ? `<span class="repo-tag">${escapeHtml(licenseText)}</span>` : "",
    data.archived ? '<span class="repo-tag warn">已归档</span>' : "",
  ]
    .filter(Boolean)
    .join("");

  // 总结按 `## 章节标题` 解析：标题渲染为 h4，正文按行渲染为 p
  const summaryNodes = has("summary")
    ? String(data.summary || "")
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean)
        .map((line) =>
          line.startsWith("## ")
            ? `<h4>${escapeHtml(line.slice(3).trim())}</h4>`
            : `<p>${escapeHtml(line)}</p>`,
        )
    : [];
  const summaryBlock = summaryNodes.length
    ? `<div class="repo-summary">
        <div class="repo-summary-head">
          <span class="repo-summary-title">项目总结</span>
          ${summarySourceTag}
        </div>
        ${summaryNodes.join("")}
      </div>`
    : "";

  const statItems = [
    ["stars", "星标", formatCount(data.stars)],
    ["branches", "分支", branchText],
    ["forks", "Fork", formatCount(data.forks)],
    ["open_issues", "开放 Issue", formatCount(data.open_issues)],
  ].filter(([key]) => has(key));

  const metaItems = [
    ["language", "主语言", escapeHtml(data.language || "—")],
    ["license", "开源协议", escapeHtml(licenseText)],
    ["updated_at", "最后更新", formatRepoTime(data.updated_at)],
    ["default_branch", "默认分支", escapeHtml(branches.default_branch || "—")],
    ["pushed_at", "最近推送", formatRepoTime(data.pushed_at)],
  ].filter(([key]) => has(key));

  const notes = [
    data.note ? `<div class="repo-error-inline">${escapeHtml(data.note)}</div>` : "",
    branches.note ? `<div class="repo-error-inline">${escapeHtml(branches.note)}</div>` : "",
    props.error
      ? `<div class="repo-error-inline">最近一次刷新失败：${escapeHtml(props.error)}</div>`
      : "",
  ]
    .filter(Boolean)
    .join("");

  return `
    <div class="repo-overview-head">
      <a class="repo-name" href="${escapeHtml(data.html_url || data.repo_url || "#")}" target="_blank" rel="noreferrer">${escapeHtml(data.full_name || data.repo_url || "")}</a>
      ${tags}
      ${data.cached ? '<span class="repo-cached">服务端缓存</span>' : ""}
    </div>
    ${has("description") ? `<div class="repo-desc">${escapeHtml(data.description || "暂无中文简介")}</div>` : ""}
    ${summaryBlock}
    ${statItems.length ? `<div class="repo-stats">${statItems
      .map(
        ([, label, value]) =>
          `<div class="repo-stat"><span class="num">${value}</span><span class="label">${label}</span></div>`,
      )
      .join("")}</div>` : ""}
    ${
      metaItems.length
        ? `<div class="repo-meta">${metaItems
            .map(([, label, value]) => `<span>${label} <b>${value}</b></span>`)
            .join("")}</div>`
        : ""
    }
    ${notes}
    ${
      props.showFooter
        ? `<div class="repo-foot">数据来源 GitHub · 拉取于 ${formatTime(data.fetched_at)}${data.cached ? "（缓存命中）" : ""}</div>`
        : ""
    }`;
}

export function renderRepoOverviewCard(props = {}) {
  const normalized = normalizeRepoCardProps(props);
  const state = normalized.data ? "ready" : normalized.status;
  let body = "";
  if (normalized.status === "error" && !normalized.data) body = renderError(normalized);
  else if (normalized.status === "loading" && !normalized.data) body = renderLoading(normalized);
  else if (normalized.data) body = renderReady(normalized);
  else body = renderIdle(normalized);

  return `
    <section class="repo-overview ${VARIANT_CLASS[normalized.variant]}" data-state="${state}" aria-label="${escapeHtml(normalized.title)}" ${
      normalized.status === "loading" ? 'aria-busy="true"' : ""
    }>
      ${renderHead(normalized)}
      ${body}
    </section>`;
}

export class RepoOverviewCard {
  /**
   * @param {HTMLElement} host 挂载容器
   * @param {object} props 初始属性，见 normalizeRepoCardProps
   * @param {{onRefresh?: () => void, onRetry?: () => void}} handlers 交互回调
   */
  constructor(host, props = {}, handlers = {}) {
    if (!host) throw new Error("RepoOverviewCard 需要有效的挂载容器");
    this.host = host;
    this.props = props;
    this.handlers = handlers;
    this._onClick = this._handleClick.bind(this);
    this.host.addEventListener("click", this._onClick);
    this.render();
  }

  get element() {
    return this.host.firstElementChild;
  }

  update(props = {}, handlers) {
    this.props = { ...this.props, ...props };
    if (handlers) this.handlers = { ...this.handlers, ...handlers };
    this.render();
  }

  render() {
    this.host.innerHTML = renderRepoOverviewCard(this.props);
  }

  destroy() {
    this.host.removeEventListener("click", this._onClick);
    this.host.innerHTML = "";
  }

  _handleClick(event) {
    const target = event.target.closest("[data-action]");
    if (!target || !this.host.contains(target)) return;
    const action = target.dataset.action;
    if (action === "repo-refresh" && !target.disabled) {
      this.handlers.onRefresh?.();
    } else if (action === "repo-retry") {
      (this.handlers.onRetry || this.handlers.onRefresh)?.();
    }
  }
}
