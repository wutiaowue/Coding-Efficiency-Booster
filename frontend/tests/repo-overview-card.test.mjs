/**
 * 仓库概况卡片组件单元测试（纯渲染层，不依赖 DOM）。
 * 运行：node --test frontend/tests/repo-overview-card.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";

import {
  normalizeRepoCardProps,
  renderRepoOverviewCard,
} from "../js/components/repo-overview-card.js";

const READY_DATA = {
  repo_url: "https://github.com/octocat/Hello-World",
  full_name: "octocat/Hello-World",
  name: "Hello-World",
  owner: "octocat",
  description: "一个用于演示 GitHub 基础操作的示例仓库。",
  description_source: "llm",
  summary: [
    "## 项目概况",
    "这是一个用于练习 GitHub 基础操作的示例仓库。",
    "## 工作流程",
    "按 README 提示创建分支、提交改动并合并。",
    "## 主要功能",
    "包含 README 与示例文件，适合初学者了解仓库创建与提交流程。",
    "## 技术与运行方式",
    "以文档为主，无运行时依赖。",
    "## 主要限制与注意事项",
    "仅用于新手练习，不包含可运行工程。",
  ].join("\n"),
  summary_source: "llm",
  note: null,
  stars: 4067,
  forks: 7992,
  watchers: 1752,
  open_issues: 7650,
  branches: { count: 3, approximate: false, default_branch: "master", note: null },
  language: "Python",
  license: { spdx_id: "MIT", name: "MIT License" },
  topics: ["demo"],
  updated_at: "2026-12-12T12:18:04Z",
  pushed_at: "2024-08-20T23:54:42Z",
  created_at: "2011-01-26T19:01:12Z",
  archived: false,
  html_url: "https://github.com/octocat/Hello-World",
  fetched_at: "2026-12-12T14:50:37Z",
  cached: false,
};

test("空态：无数据时展示空状态文案", () => {
  const html = renderRepoOverviewCard({ status: "idle" });
  assert.match(html, /data-state="idle"/);
  assert.match(html, /暂无项目/);
  assert.doesNotMatch(html, /repo-refresh/);
});

test("加载态：骨架屏 + aria-busy + 提示文案", () => {
  const html = renderRepoOverviewCard({ status: "loading", variant: "sidebar" });
  assert.match(html, /aria-busy="true"/);
  assert.match(html, /repo-skeleton/);
  assert.match(html, /正在读取仓库概况/);
  assert.match(html, /repo-overview--sidebar/);
  assert.doesNotMatch(html, /repo-refresh/);
});

test("异常态：展示错误信息与重试按钮", () => {
  const html = renderRepoOverviewCard({ status: "error", error: "仓库不存在或不是公开仓库" });
  assert.match(html, /data-state="error"/);
  assert.match(html, /仓库概况读取失败/);
  assert.match(html, /仓库不存在或不是公开仓库/);
  assert.match(html, /data-action="repo-retry"/);
});

test("异常态：showRetry=false 时不渲染重试按钮", () => {
  const html = renderRepoOverviewCard({
    status: "error",
    error: "接口超时",
    showRetry: false,
  });
  assert.doesNotMatch(html, /repo-retry/);
});

test("就绪态：核心字段完整渲染", () => {
  const html = renderRepoOverviewCard({ status: "ready", data: READY_DATA, showRefresh: true });
  assert.match(html, /data-state="ready"/);
  assert.match(html, /octocat\/Hello-World/);
  assert.match(html, /一个用于演示 GitHub 基础操作的示例仓库。/);
  assert.match(html, /4,067/);
  assert.match(html, /7,992/);
  assert.match(html, /MIT/);
  assert.match(html, /master/);
  assert.match(html, /项目总结/);
  assert.match(html, /AI 项目总结/);
  assert.match(html, /适合初学者了解仓库创建与提交流程/);
  assert.match(html, /数据来源 GitHub/);
  assert.match(html, /data-action="repo-refresh"/);
});

test("就绪态：showRefresh/showFooter=false 时隐藏对应元素", () => {
  const html = renderRepoOverviewCard({
    status: "ready",
    data: READY_DATA,
    showRefresh: false,
    showFooter: false,
  });
  assert.doesNotMatch(html, /repo-refresh/);
  assert.doesNotMatch(html, /数据来源 GitHub/);
});

test("就绪态：fields 只渲染指定字段", () => {
  const html = renderRepoOverviewCard({
    status: "ready",
    data: READY_DATA,
    fields: ["stars"],
  });
  assert.match(html, /4,067/);
  assert.doesNotMatch(html, /repo-desc/);
  assert.doesNotMatch(html, /repo-summary/);
  assert.doesNotMatch(html, /repo-meta/);
  assert.doesNotMatch(html, /开放 Issue/);
});

test("就绪态：summary 按模板章节渲染并标注来源", () => {
  const html = renderRepoOverviewCard({ status: "ready", data: READY_DATA });
  assert.match(html, /repo-summary/);
  // `## 标题` 渲染为 h4，正文行渲染为 p
  assert.equal((html.match(/<h4>/g) || []).length, 5);
  assert.equal((html.match(/<p>/g) || []).length, 5);
  assert.match(html, /<h4>项目概况<\/h4>/);
  assert.match(html, /<h4>主要限制与注意事项<\/h4>/);
  assert.doesNotMatch(html, /## 项目概况/);
  // 元数据由卡片字段展示，不再出现在项目总结正文
  assert.doesNotMatch(html, /主语言 Python · 开源协议 MIT/);

  const degraded = renderRepoOverviewCard({
    status: "ready",
    data: {
      ...READY_DATA,
      summary: "## 项目概况\n项目总结暂不可用。",
      summary_source: "metadata",
      note: "项目总结生成失败（模型不可用或未配置），仓库核心字段见卡片上方信息",
    },
  });
  assert.match(degraded, /总结不可用/);
  assert.match(degraded, /项目总结生成失败/);
});

test("就绪态：转义不可信文本，避免注入", () => {
  const html = renderRepoOverviewCard({
    status: "ready",
    data: { ...READY_DATA, description: '<script>alert("x")</script>' },
  });
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /&lt;script&gt;/);
});

test("就绪态：分支数近似与缺失的展示", () => {
  const approximate = renderRepoOverviewCard({
    status: "ready",
    data: {
      ...READY_DATA,
      branches: { count: 5000, approximate: true, default_branch: "main", note: null },
    },
  });
  assert.match(approximate, /≥5,000/);

  const missing = renderRepoOverviewCard({
    status: "ready",
    data: {
      ...READY_DATA,
      branches: { count: null, approximate: false, default_branch: "main", note: "分支数读取失败：GitHub 接口限流" },
    },
  });
  assert.match(missing, /分支数读取失败/);
});

test("就绪态：缓存命中标记与刷新失败提示", () => {
  const html = renderRepoOverviewCard({
    status: "ready",
    data: { ...READY_DATA, cached: true },
    error: "GitHub 接口暂不可用",
  });
  assert.match(html, /服务端缓存/);
  assert.match(html, /缓存命中/);
  assert.match(html, /最近一次刷新失败/);
});

test("normalizeRepoCardProps：状态与变体回退", () => {
  const props = normalizeRepoCardProps({ variant: "unknown", status: "weird" });
  assert.equal(props.status, "idle");
  assert.equal(props.variant, "inline");
  const ready = normalizeRepoCardProps({ data: READY_DATA });
  assert.equal(ready.status, "ready");
  assert.ok(ready.fields.includes("description"));
});
