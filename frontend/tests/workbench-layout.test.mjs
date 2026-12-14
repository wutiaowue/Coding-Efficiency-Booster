/**
 * 工作台全高布局与滚动目标静态测试。
 * 运行：node --test frontend/tests/workbench-layout.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const cssSource = readFileSync(new URL("../styles.css", import.meta.url), "utf8");
const appSource = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");

function cssBlock(selector) {
  const start = cssSource.indexOf(`\n${selector} {`);
  assert.ok(start >= 0, `未找到 CSS 规则：${selector}`);
  const end = cssSource.indexOf("}", start);
  return cssSource.slice(start, end);
}

test("工作台主区全高 flex，消息区独立滚动", () => {
  const workbench = cssBlock(".workbench-chat");
  assert.ok(workbench.includes("height: 100%"));
  assert.ok(workbench.includes("align-items: stretch"));

  const main = cssBlock(".workbench-chat-main");
  assert.ok(main.includes("height: 100%"));
  assert.ok(main.includes("min-height: 0"));

  const thread = cssBlock(".chat-thread-host");
  assert.ok(thread.includes("flex: 1 1 auto"));
  assert.ok(thread.includes("min-height: 0"));
  assert.ok(thread.includes("overflow-y: auto"));
});

test("空白会话引导在消息区正中央", () => {
  const thread = cssBlock(".chat-thread");
  assert.ok(thread.includes("min-height: 100%"));
  const empty = cssBlock(".chat-thread > .chat-empty:only-child");
  assert.ok(empty.includes("margin: auto 0"));
});

test("输入区固定在 flex 底部，不再依赖 sticky", () => {
  const composer = cssBlock(".chat-composer-host");
  assert.ok(composer.includes("position: relative"));
  assert.ok(composer.includes("flex: 0 0 auto"));
  assert.ok(!composer.includes("position: sticky"));
});

test("滚动目标优先使用 tasksHost，并监听其滚动", () => {
  const start = appSource.indexOf("function getChatScrollTarget");
  const end = appSource.indexOf("function isNearScrollBottom", start);
  assert.ok(start >= 0 && end > start);
  const source = appSource.slice(start, end);
  assert.ok(source.includes('document.getElementById("tasksHost")'));
  assert.ok(
    appSource.includes('document.getElementById("tasksHost")?.addEventListener("scroll", updateChatScrollButton'),
  );
});

test("新建会话不会复用已有收藏对话", () => {
  const start = appSource.indexOf("const blank = state.sessions.find(");
  const end = appSource.indexOf("if (blank) {", start);
  assert.ok(start >= 0 && end > start);
  const source = appSource.slice(start, end);
  assert.ok(source.includes("task_count === 0"));
  assert.ok(source.includes("chat_message_count"));
});
