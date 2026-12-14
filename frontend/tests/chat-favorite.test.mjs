/**
 * 工作台对话收藏同步测试。
 * 运行：node --test frontend/tests/chat-favorite.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { renderChatThread } from "../js/render.js";

const appSource = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");

function sendChatSource() {
  const start = appSource.indexOf("async function sendChatMessage");
  const end = appSource.indexOf("/* ---------------- 数据加载 ---------------- */");
  assert.ok(start >= 0 && end > start);
  return appSource.slice(start, end);
}

test("收藏意图触发收藏列表刷新，不展开任务详情", () => {
  const source = sendChatSource();
  assert.ok(source.includes('data.intent === "favorite_add" || data.intent === "favorite_remove"'));
  const refreshIndex = source.indexOf("loadFavorites({ refresh: true })");
  const taskIndex = source.indexOf("state.expandedTaskIds.add(data.task_id)");
  assert.ok(refreshIndex >= 0);
  assert.ok(taskIndex > refreshIndex);
});

test("助手收藏确认消息通过现有回答气泡渲染", () => {
  const html = renderChatThread(
    [
      { role: "user", kind: "user_favorite", content: "帮我收藏 pallets/click" },
      { role: "assistant", kind: "assistant_favorite", content: "已收藏 `pallets/click`。" },
    ],
    {},
    {},
  );
  assert.ok(html.includes("帮我收藏 pallets/click"));
  assert.ok(html.includes("已收藏 <code>pallets/click</code>"));
  assert.ok(html.includes("chat-bubble-assistant"));
  assert.ok(!html.includes("chat-task-bubble"));
  assert.ok(!html.includes("chat-task-detail"));
});
