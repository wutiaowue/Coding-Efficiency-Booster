/**
 * 工作台会话「更多」操作菜单结构单元测试。
 * 运行：node --test frontend/tests/session-menu.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
const appSource = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");
const renderSource = readFileSync(new URL("../js/render.js", import.meta.url), "utf8");
const css = readFileSync(new URL("../styles.css", import.meta.url), "utf8");

test("会话操作菜单固定包含 置顶、重命名、删除 三个选项", () => {
  const start = html.indexOf('id="sessionMenu"');
  assert.ok(start >= 0);
  const block = html.slice(start, html.indexOf("</div>", html.indexOf('data-action="session-menu-delete"')));
  const pin = block.indexOf('data-action="session-menu-pin"');
  const rename = block.indexOf('data-action="session-menu-rename"');
  const remove = block.indexOf('data-action="session-menu-delete"');
  assert.ok(pin >= 0 && rename > pin && remove > rename);
  assert.ok(block.includes("<span>置顶</span>"));
  assert.ok(block.includes("<span>重命名</span>"));
  assert.ok(block.includes("<span>删除</span>"));
});

test("三点按钮带「更多」tooltip 与无障碍属性", () => {
  assert.ok(renderSource.includes('data-tip="更多"'));
  assert.ok(renderSource.includes('aria-label="更多"'));
  assert.ok(renderSource.includes('aria-haspopup="menu"'));
  assert.ok(css.includes(".session-menu-trigger[data-tip]::after"));
  assert.ok(css.includes("content: attr(data-tip);"));
});

test("菜单支持点击外部、重复点击按钮、选择选项后关闭", () => {
  assert.ok(appSource.includes("function closeSessionMenu()"));
  assert.ok(appSource.includes("function toggleSessionMenu(button)"));
  assert.ok(appSource.includes('event.target.closest?.("#sessionMenu")'));
  assert.ok(appSource.includes('event.target.closest?.(\'[data-action="toggle-session-menu"]\')'));
});

test("重命名弹窗与后端重命名接口已接通", () => {
  assert.ok(html.includes('id="renameSessionModal"'));
  assert.ok(html.includes('id="renameSessionForm"'));
  assert.ok(appSource.includes("api.renameSession(sessionId, title)"));
  assert.ok(appSource.includes("async function submitRenameSession(event)"));
});

test("项目展示历史总结列表同样使用三点按钮与同一套操作菜单", () => {
  assert.ok(renderSource.includes('data-menu-kind="project-history"'));
  assert.ok(appSource.includes("function openRenameProjectHistory(summaryId)"));
  assert.ok(appSource.includes("api.renameProjectSummary(sessionId, title)"));
  assert.ok(appSource.includes('menuKind === "project-history"'));
  assert.ok(css.includes(".project-history-item:hover .session-menu-trigger"));
});
