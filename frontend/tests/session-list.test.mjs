/**
 * 会话历史列表折叠单元测试。
 * 运行：node --test frontend/tests/session-list.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";

import { renderSessionList } from "../js/render.js";

function makeSessions(count) {
  return Array.from({ length: count }, (_, index) => ({
    id: `sess_${index + 1}`,
    title: `会话 ${index + 1}`,
    task_count: 1,
    last_task_status: "done",
  }));
}

function countItems(html) {
  return (html.match(/class="session-item/g) || []).length;
}

test("少于阈值：全部展示且不出现展开按钮", () => {
  const html = renderSessionList(makeSessions(6), "sess_1");
  assert.equal(countItems(html), 6);
  assert.ok(!html.includes("session-more"));
  assert.ok(!html.includes("session-extra"));
});

test("超过阈值：默认只展示最近 6 条，其余收进折叠区", () => {
  const sessions = makeSessions(9);
  const html = renderSessionList(sessions, "sess_1");
  const extraIndex = html.indexOf('class="session-extra');
  const headHtml = html.slice(0, extraIndex);
  const extraHtml = html.slice(extraIndex);

  // 可见区固定 6 条，顺序靠前的会话可见
  assert.equal(countItems(headHtml), 6);
  for (const index of [1, 2, 3, 4, 5, 6]) {
    assert.ok(headHtml.includes(`会话 ${index}<`));
  }
  // 折叠区承载其余 3 条，且默认不可聚焦
  assert.equal(countItems(extraHtml), 3);
  assert.ok(extraHtml.includes('class="session-extra "'));
  assert.ok(extraHtml.includes('aria-hidden="true"'));
  assert.ok(extraHtml.includes("inert"));
  assert.ok(html.includes("session-more"));
  assert.ok(html.includes("展开更多"));
  assert.ok(html.includes('aria-expanded="false"'));
  assert.ok(!html.includes("收起"));
});

test("展开态：显示收起按钮并解除折叠区隐藏", () => {
  const html = renderSessionList(makeSessions(8), "sess_1", { expanded: true });
  assert.ok(html.includes('class="session-extra open"'));
  assert.ok(html.includes('aria-hidden="false"'));
  assert.ok(!html.includes("inert"));
  assert.ok(html.includes('aria-expanded="true"'));
  assert.ok(html.includes("收起"));
  assert.equal(countItems(html), 8);
});

test("空白会话不计入阈值", () => {
  const sessions = makeSessions(6).concat([
    { id: "sess_blank", title: "新会话", task_count: 0 },
  ]);
  const html = renderSessionList(sessions, "sess_1");
  assert.equal(countItems(html), 6);
  assert.ok(!html.includes("session-more"));
  assert.ok(!html.includes("新会话"));
});

test("有收藏对话但无任务的会话显示在历史中", () => {
  const sessions = [
    { id: "sess_chat", title: "收藏 pallets/click", task_count: 0, chat_message_count: 2 },
    { id: "sess_blank", title: "新会话", task_count: 0, chat_message_count: 0 },
  ];
  const html = renderSessionList(sessions, null);
  assert.equal(countItems(html), 1);
  assert.ok(html.includes("收藏 pallets/click"));
  assert.ok(html.includes("对话记录"));
  assert.ok(!html.includes("空白会话"));
  assert.ok(!html.includes("sess_blank"));
});

test("空列表展示空态", () => {
  const html = renderSessionList([], null);
  assert.ok(html.includes("暂无会话"));
  assert.equal(countItems(html), 0);
});

test("会话标题与 ID 做 HTML 转义", () => {
  const sessions = makeSessions(6).concat([
    {
      id: 'sess_<script>"',
      title: '<img src=x onerror="alert(1)">',
      task_count: 1,
      last_task_status: "done",
    },
  ]);
  const html = renderSessionList(sessions, null, { expanded: true });
  assert.ok(!html.includes("<img src=x"));
  assert.ok(html.includes("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;"));
  assert.ok(html.includes("sess_&lt;script&gt;&quot;"));
});

test("当前会话仍标记为 active", () => {
  const html = renderSessionList(makeSessions(7), "sess_3");
  assert.ok(html.includes('class="session-item active" data-action="select-session" data-id="sess_3"'));
});

test("每个会话只保留一个「更多」三点入口，置顶态有明确标记", () => {
  const sessions = makeSessions(2);
  sessions[0].pinned = true;
  const html = renderSessionList(sessions, "sess_1");
  assert.equal((html.match(/data-action="toggle-session-menu"/g) || []).length, 2);
  assert.equal((html.match(/class="session-menu-trigger"/g) || []).length, 2);
  assert.ok(html.includes('data-tip="更多"'));
  assert.ok(html.includes('aria-label="更多"'));
  assert.ok(html.includes('aria-haspopup="menu"'));
  assert.ok(html.includes('aria-expanded="false"'));
  assert.ok(html.includes('class="session-item active pinned"'));
  assert.ok(html.includes('<span class="pin-flag">置顶</span>'));
  assert.ok(!html.includes('data-action="toggle-session-pin"'));
  assert.ok(!html.includes('data-action="delete-session"'));
  assert.ok(!html.includes('session-pin on'));
});
