/**
 * 我的收藏渲染单元测试。
 * 运行：node --test frontend/tests/favorites.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";

import {
  renderFavorites,
  renderProjectHistory,
  renderRecommendations,
} from "../js/render.js";

function makeFavorite(overrides = {}) {
  return {
    id: "fav_1",
    full_name: "pallets/click",
    repo_url: "https://github.com/pallets/click",
    tagline: "Python 命令行框架",
    language: "Python",
    stars: 15000,
    cover_url: "https://github.com/pallets.png?size=128",
    created_at: "2026-12-14T02:36:00Z",
    ...overrides,
  };
}

function countCards(html) {
  return (html.match(/class="favorite-card"/g) || []).length;
}

test("空态：展示引导文案与两个跳转入口", () => {
  const html = renderFavorites([], {});
  assert.ok(html.includes("还没有收藏任何项目"));
  assert.ok(html.includes("favorites-empty"));
  assert.ok(html.includes('data-action="switch-view" data-view="projects"'));
  assert.ok(html.includes('data-action="switch-view" data-view="recommendations"'));
  assert.equal(countCards(html), 0);
});

test("加载态：骨架屏与 aria-busy", () => {
  const html = renderFavorites([], { loading: true });
  assert.ok(html.includes('aria-busy="true"'));
  assert.equal((html.match(/favorite-card is-skeleton/g) || []).length, 4);
  assert.ok(!html.includes("还没有收藏任何项目"));
});

test("异常态：展示错误信息与重试按钮", () => {
  const html = renderFavorites([], { error: "网络请求失败" });
  assert.ok(html.includes("favorites-empty error"));
  assert.ok(html.includes("网络请求失败"));
  assert.ok(html.includes('data-action="refresh-favorites"'));
});

test("列表：展示封面、名称、简介与取消收藏按钮", () => {
  const html = renderFavorites([
    makeFavorite(),
    makeFavorite({ id: "fav_2", full_name: "psf/requests", stars: 52000 }),
  ]);
  assert.equal(countCards(html), 2);
  assert.ok(html.includes('src="https://github.com/pallets.png?size=128"'));
  assert.ok(html.includes('href="https://github.com/pallets/click"'));
  assert.ok(html.includes("Python 命令行框架"));
  assert.equal((html.match(/data-action="toggle-favorite"/g) || []).length, 2);
  assert.ok(html.includes('aria-pressed="true"'));
  assert.ok(html.includes('data-favorite-id="fav_1"'));
});

test("列表：无封面地址时回退首字母，非法内容被转义", () => {
  const noCover = renderFavorites([makeFavorite({ cover_url: "" })]);
  assert.ok(!noCover.includes("favorite-cover-img"));
  assert.ok(noCover.includes("favorite-cover-fallback\">P<"));

  const unsafe = renderFavorites([
    makeFavorite({
      id: 'fav_<script>"',
      full_name: '<img src=x onerror="alert(1)">',
      repo_url: "javascript:alert(1)",
      cover_url: "javascript:alert(1)",
      tagline: '<script>alert("x")</script>',
    }),
  ]);
  assert.ok(!unsafe.includes("<img src=x"));
  assert.ok(!unsafe.includes("<script>alert"));
  assert.ok(!unsafe.includes('href="javascript:'));
  assert.ok(!unsafe.includes('src="javascript:'));
  assert.ok(unsafe.includes("&lt;script&gt;alert"));
});

test("历史总结列表：按收藏索引点亮星标", () => {
  const items = [
    {
      id: "sum_1",
      full_name: "Pallets/Click",
      repo_url: "https://github.com/pallets/click",
      tagline: "命令行框架",
      language: "Python",
      stars: 15000,
      updated_at: "2026-12-14T02:36:00Z",
    },
  ];
  const favorited = renderProjectHistory(items, null, {
    favoriteSlugs: new Map([["pallets/click", "fav_1"]]),
  });
  assert.ok(favorited.includes('aria-pressed="true"'));
  assert.ok(favorited.includes('class="favorite-toggle on favorite-toggle-inline"'));
  assert.ok(favorited.includes('data-favorite-id="fav_1"'));

  const plain = renderProjectHistory(items, null, { favoriteSlugs: new Map() });
  assert.ok(plain.includes('aria-pressed="false"'));
  assert.ok(!plain.includes("favorite-toggle on"));
});

test("项目推荐卡片：底栏带收藏星标并透传收藏状态", () => {
  const item = {
    id: "owner/repo",
    full_name: "owner/repo",
    repo_url: "https://github.com/owner/repo",
    intro: "Python 开源项目",
    language: "Python",
    stars: 1234,
    topics: ["mcp"],
    match_score: 77,
    match_reason: "主语言一致",
  };
  const plain = renderRecommendations([item]);
  assert.ok(plain.includes('data-action="toggle-favorite"'));
  assert.ok(plain.includes('data-name="owner/repo"'));
  assert.ok(plain.includes('aria-pressed="false"'));

  const favorited = renderRecommendations([item], {
    favoriteSlugs: new Map([["owner/repo", "fav_9"]]),
  });
  assert.ok(favorited.includes('aria-pressed="true"'));
  assert.ok(favorited.includes('data-favorite-id="fav_9"'));
  assert.ok(favorited.includes('class="favorite-toggle on favorite-toggle-card"'));
});
