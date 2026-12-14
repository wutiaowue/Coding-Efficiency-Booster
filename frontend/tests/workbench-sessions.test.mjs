/**
 * 工作台会话区迁移结构测试：新建会话 / 会话搜索 / 会话历史列表位于 workbenchView 内，不再位于 appSidebar 内。
 * 运行：node --test frontend/tests/workbench-sessions.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");

function between(startMarker, endMarker) {
  const start = html.indexOf(startMarker);
  assert.ok(start >= 0, `找不到 ${startMarker}`);
  const end = html.indexOf(endMarker, start);
  assert.ok(end >= 0, `找不到 ${endMarker}`);
  return html.slice(start, end);
}

test("新建会话、搜索框、会话历史列表已迁入 workbenchView", () => {
  const workbench = between('id="workbenchView"', 'id="projectsView"');
  assert.ok(workbench.includes('class="workbench-sessions"'));
  for (const id of ["newSessionBtn", "sessionSearch", "sessionList"]) {
    assert.ok(workbench.includes(`id="${id}"`), `${id} 不在 workbenchView 内`);
  }
});

test("主侧边栏不再保留三个组件的原占位（无重复渲染）", () => {
  const sidebar = between('id="appSidebar"', "</aside>");
  for (const id of ["newSessionBtn", "sessionSearch", "sessionList"]) {
    assert.ok(!sidebar.includes(`id="${id}"`), `${id} 仍残留在 appSidebar 内`);
    assert.equal(html.split(`id="${id}"`).length - 1, 1, `${id} 应当只有一处`);
  }
});
