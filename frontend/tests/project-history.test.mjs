/**
 * 历史总结记录列表折叠单元测试。
 * 运行：node --test frontend/tests/project-history.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { filterProjectHistory, renderProjectHistory } from "../js/render.js";

const indexHtml = readFileSync(new URL("../index.html", import.meta.url), "utf8");
const appSource = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");

function makeItems(count) {
  return Array.from({ length: count }, (_, index) => ({
    id: `sum_${index + 1}`,
    full_name: `owner${index + 1}/repo${index + 1}`,
    repo_url: `https://github.com/owner${index + 1}/repo${index + 1}`,
    tagline: `第 ${index + 1} 个总结`,
    language: "Python",
    stars: index,
    updated_at: "2026-12-14T02:36:00Z",
    summary_source: "llm",
  }));
}

function countItems(html) {
  return (html.match(/class="project-history-item/g) || []).length;
}

test("少于阈值：全部展示且不出现展开按钮", () => {
  const html = renderProjectHistory(makeItems(6), "sum_1");
  assert.equal(countItems(html), 6);
  assert.ok(!html.includes("history-more"));
  assert.ok(!html.includes("history-extra"));
});

test("超过阈值：默认只展示最近 6 条，其余收进折叠区", () => {
  const html = renderProjectHistory(makeItems(9), "sum_1");
  const extraIndex = html.indexOf('class="history-extra');
  const headHtml = html.slice(0, extraIndex);
  const extraHtml = html.slice(extraIndex);

  assert.equal(countItems(headHtml), 6);
  for (const index of [1, 2, 3, 4, 5, 6]) {
    assert.ok(headHtml.includes(`owner${index}/repo${index}`));
  }
  assert.equal(countItems(extraHtml), 3);
  assert.ok(extraHtml.includes('class="history-extra "'));
  assert.ok(extraHtml.includes('aria-hidden="true"'));
  assert.ok(extraHtml.includes("inert"));
  assert.ok(html.includes('data-action="toggle-project-history"'));
  assert.ok(html.includes("展开更多"));
  assert.ok(html.includes('aria-expanded="false"'));
  assert.ok(!html.includes("收起"));
});

test("展开态：显示收起按钮并解除折叠区隐藏", () => {
  const html = renderProjectHistory(makeItems(8), "sum_1", { expanded: true });
  assert.ok(html.includes('class="history-extra open"'));
  assert.ok(html.includes('aria-hidden="false"'));
  assert.ok(!html.includes("inert"));
  assert.ok(html.includes('aria-expanded="true"'));
  assert.ok(html.includes("收起"));
  assert.equal(countItems(html), 8);
});

test("当前回看的记录标记为 active", () => {
  const html = renderProjectHistory(makeItems(8), "sum_3");
  assert.ok(html.includes('<div class="project-history-item active">'));
  assert.ok(html.includes('<button class="project-history-main"'));
  assert.ok(html.includes('aria-pressed="true"'));
});

test("每条记录只有一个「更多」三点入口，置顶态有明确标记", () => {
  const items = makeItems(2);
  items[0].pinned = true;
  const html = renderProjectHistory(items, "sum_1");
  assert.equal((html.match(/data-action="toggle-session-menu"/g) || []).length, 2);
  assert.equal((html.match(/data-menu-kind="project-history"/g) || []).length, 2);
  assert.ok(html.includes('data-tip="更多"'));
  assert.ok(html.includes('aria-label="更多"'));
  assert.ok(html.includes('aria-haspopup="menu"'));
  assert.ok(html.includes('aria-expanded="false"'));
  assert.ok(html.includes('<div class="project-history-item active pinned">'));
  assert.ok(html.includes('<span class="pin-flag">置顶</span>'));
  assert.ok(!html.includes('data-action="toggle-project-pin"'));
  assert.ok(!html.includes('data-action="delete-project-history"'));
  assert.ok(!html.includes('project-history-pin on'));
});

test("display_name 存在时优先作为历史记录显示名", () => {
  const items = makeItems(2);
  items[0].display_name = "我的自定义名称";
  const html = renderProjectHistory(items, "sum_1");
  assert.ok(html.includes('<span class="project-history-name">我的自定义名称</span>'));
  assert.ok(html.includes('<span class="project-history-name">owner2/repo2</span>'));
});

test("加载、异常与空态不受折叠影响", () => {
  assert.ok(renderProjectHistory([], null, { loading: true }).includes("正在加载"));
  assert.ok(renderProjectHistory([], null, { error: "失败" }).includes("失败"));
  const empty = renderProjectHistory([], null);
  assert.ok(empty.includes("暂无历史记录"));
  assert.equal(countItems(empty), 0);
});

test("仓库名与失败标记正确转义", () => {
  const items = makeItems(6).concat([
    {
      id: 'sum_<script>"',
      full_name: '<img src=x onerror="alert(1)">',
      repo_url: "https://github.com/a/b",
      language: "Python",
      stars: 1,
      updated_at: "2026-12-14T02:36:00Z",
      summary_source: "fallback",
    },
  ]);
  const html = renderProjectHistory(items, null, { expanded: true });
  assert.ok(!html.includes("<img src=x"));
  assert.ok(html.includes("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;"));
  assert.ok(html.includes("总结不可用"));
});

test("历史总结记录支持按显示名、仓库、简介与语言关键词过滤", () => {
  const items = makeItems(3);
  items[0].display_name = "我的自定义名称";
  assert.deepEqual(filterProjectHistory(items, "自定义"), [items[0]]);
  assert.equal(filterProjectHistory(items, "owner2").length, 1);
  assert.equal(filterProjectHistory(items, "第 3 个总结").length, 1);
  assert.equal(filterProjectHistory(items, "python").length, 3);
  assert.equal(filterProjectHistory(items, "  ").length, 3);
  assert.equal(filterProjectHistory(items, "不存在").length, 0);
});

test("查找无匹配时显示无结果空态", () => {
  const html = renderProjectHistory([], null, { query: "不存在" });
  assert.ok(html.includes("没有匹配的历史总结记录"));
  assert.ok(!html.includes("暂无历史记录"));
});

test("项目展示历史总结记录提供搜索入口并监听输入", () => {
  assert.ok(indexHtml.includes('id="projectHistorySearch"'));
  assert.ok(appSource.includes('event.target.id === "projectHistorySearch"'));
  assert.ok(appSource.includes("filterProjectHistory(projects.history, query)"));
});
