/**
 * 工作台会话历史点击与切换模块后的滚动定位单元测试。
 * 运行：node --test frontend/tests/session-scroll.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const appSource = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");

test("点击会话历史切换会话后，直接调用 scrollChatToBottom 定位到对话底部", () => {
  const start = appSource.indexOf("async function selectSession");
  const end = appSource.indexOf("function refreshTaskDetail");
  assert.ok(start >= 0 && end > start);
  const selectSessionSource = appSource.slice(start, end);
  assert.ok(selectSessionSource.includes("scrollChatToBottom()"));
  assert.ok(!selectSessionSource.includes("scrollChatToBottom({ smooth"));
});

test("scrollChatToBottom 直接定位到对话容器最底部，不使用滚动动画", () => {
  const start = appSource.indexOf("function scrollChatToBottom");
  const end = appSource.indexOf("function renderTaskArea");
  const source = appSource.slice(start, end);
  assert.ok(source.includes("target.scrollTop = target.scrollHeight"));
  assert.ok(!source.includes("smooth"));
});

test("从其他模块切换到工作台模块时，直接定位到对话底部", () => {
  const start = appSource.indexOf("function setView");
  const end = appSource.indexOf("function initProjectCard");
  assert.ok(start >= 0 && end > start);
  const source = appSource.slice(start, end);
  assert.ok(source.includes('next === "workbench" && previousView !== "workbench"'));
  assert.ok(source.includes("scrollChatToBottom()"));
});
