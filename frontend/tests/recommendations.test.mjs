/**
 * 项目推荐卡片渲染单元测试。
 * 运行：node --test frontend/tests/recommendations.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";

import { renderRecommendations, renderRecommendProfile } from "../js/render.js";

function makeItem(overrides = {}) {
  return {
    id: "owner/repo",
    full_name: "owner/repo",
    repo_url: "https://github.com/owner/repo",
    description: "一个用于验证的推荐项目",
    intro: "Python 开源项目，方向：mcp、agent，GitHub 星标 1,234。",
    language: "Python",
    stars: 1234,
    topics: ["mcp", "agent"],
    match_score: 77,
    match_reason: "主语言 Python 与历史项目一致（3 次）；共同主题：mcp",
    ...overrides,
  };
}

function countCards(html) {
  return (html.match(/class="recommend-card[ "]/g) || []).length;
}

test("加载态：骨架屏 + aria-busy，6 张占位卡片", () => {
  const html = renderRecommendations([], { loading: true });
  assert.ok(html.includes('aria-busy="true"'));
  assert.equal(countCards(html), 6);
  assert.ok(!html.includes("recommend-card-link"));
});

test("异常态：展示错误信息与重试按钮", () => {
  const html = renderRecommendations([], { error: "GitHub 接口暂不可用" });
  assert.ok(html.includes("recommend-state error"));
  assert.ok(html.includes("GitHub 接口暂不可用"));
  assert.ok(html.includes('data-action="refresh-recommendations"'));
  assert.equal(countCards(html), 0);
});

test("空态：无历史与无匹配给出不同提示", () => {
  const noHistory = renderRecommendations([], { reason: "NO_HISTORY" });
  assert.ok(noHistory.includes("还没有可分析的历史项目"));
  const noMatch = renderRecommendations([], { reason: "NO_MATCH" });
  assert.ok(noMatch.includes("暂未匹配到合适的项目"));
  assert.equal(countCards(noHistory), 0);
});

test("卡片：名称、中文简介、技术栈标签、匹配度与匹配说明完整", () => {
  const html = renderRecommendations([makeItem()]);
  assert.equal(countCards(html), 1);
  assert.ok(html.includes(">owner/repo</a>"));
  assert.ok(html.includes("Python 开源项目，方向：mcp、agent"));
  assert.ok(html.includes("匹配 77%"));
  assert.ok(html.includes("主语言 Python 与历史项目一致"));
  assert.ok(html.includes(">Python<"));
  assert.ok(html.includes(">mcp<"));
  assert.ok(html.includes(">agent<"));
  assert.ok(html.includes("1,234"));
});

test("项目名称即跳转入口：是 GitHub 外链链接，移除「打开项目」按钮", () => {
  const html = renderRecommendations([makeItem()]);
  // 名称渲染为可点击链接，跳转目标与参数和原按钮一致
  assert.ok(
    html.includes(
      '<a class="recommend-name recommend-name-link" href="https://github.com/owner/repo" target="_blank" rel="noreferrer" data-action="open-recommend-link"',
    ),
  );
  assert.ok(html.includes(">owner/repo</a>"));
  // 原「打开项目」按钮已移除，且跳转入口只有名称链接一处
  assert.ok(!html.includes(">打开项目<"));
  assert.ok(!html.includes("recommend-open"));
  assert.equal((html.match(/data-action="open-recommend-link"/g) || []).length, 1);
  // 整卡仍承载中文简介弹窗动作
  assert.ok(html.includes('role="button"'));
  assert.ok(html.includes('data-action="open-recommend-preview"'));
  assert.ok(html.includes('aria-label="查看 owner/repo 的中文简介"'));
});

test("最多展示 6 条推荐", () => {
  const items = Array.from({ length: 9 }, (_, index) =>
    makeItem({ id: `owner/repo${index}`, full_name: `owner/repo${index}` }),
  );
  const html = renderRecommendations(items);
  assert.equal(countCards(html), 6);
  assert.ok(!html.includes("owner/repo6"));
});

test("非法链接不生成可点击名称，也不渲染跳转入口", () => {
  const fallback = renderRecommendations([
    makeItem({ repo_url: "javascript:alert(1)" }),
  ]);
  assert.ok(!fallback.includes("javascript:alert(1)"));
  // 回退到按 full_name 拼装的合法 GitHub 地址
  assert.ok(fallback.includes('href="https://github.com/owner/repo"'));

  const unsafe = renderRecommendations([
    makeItem({ repo_url: "", full_name: '<img src=x onerror="alert(1)">' }),
  ]);
  assert.ok(!unsafe.includes("<img src=x"));
  assert.ok(!unsafe.includes("open-recommend-link"));
  assert.ok(!unsafe.includes("<a "));
  // 名称仍以纯文本展示
  assert.ok(unsafe.includes('class="recommend-name"'));
});

test("卡片文本做 HTML 转义，避免注入", () => {
  const html = renderRecommendations([
    makeItem({
      full_name: "owner/repo",
      intro: '<script>alert("x")</script>',
      match_reason: '<b>加粗</b>',
      topics: ['"><img src=x>'],
    }),
  ]);
  assert.ok(!html.includes("<script>alert"));
  assert.ok(html.includes("&lt;script&gt;"));
  assert.ok(html.includes("&lt;b&gt;加粗&lt;/b&gt;"));
  assert.ok(!html.includes("<img src=x>"));
});

test("匹配依据：展示语言、主题与关键词", () => {
  const html = renderRecommendProfile({
    languages: [{ name: "Python", count: 3 }],
    topics: ["mcp"],
    keywords: ["推荐"],
  });
  assert.ok(html.startsWith("匹配依据："));
  assert.ok(html.includes("Python ×3"));
  assert.ok(html.includes("mcp"));
  assert.ok(html.includes("推荐"));
  assert.equal(renderRecommendProfile(null), "");
  assert.equal(renderRecommendProfile({ languages: [], topics: [], keywords: [] }), "");
});
