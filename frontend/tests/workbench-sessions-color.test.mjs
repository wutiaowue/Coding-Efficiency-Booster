/**
 * 工作台会话历史面板（.workbench-sessions）配色优化单元测试。
 * 运行：node --test frontend/tests/workbench-sessions-color.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("../styles.css", import.meta.url), "utf8");

test("会话面板底色与主内容卡面统一使用 surface 令牌", () => {
  const start = css.indexOf("\n.workbench-sessions {");
  assert.ok(start >= 0);
  const block = css.slice(start, css.indexOf("}", start));
  assert.ok(block.includes("background: var(--surface);"));
  assert.ok(!block.includes("background: var(--sidebar);"));
});

test("新建会话按钮采用 accent-soft 浅色强调，覆盖主按钮的实心高饱和色", () => {
  assert.ok(css.includes(".btn.new-session {"));
  const start = css.indexOf(".btn.new-session {");
  const block = css.slice(start, css.indexOf("}", start));
  assert.ok(block.includes("background: var(--accent-soft);"));
  assert.ok(block.includes("color: var(--accent-strong);"));
  assert.ok(css.includes(".btn.new-session:hover {"));
});

test("会话元信息、搜索占位符改用 muted 令牌提升小字号对比度", () => {
  const metaStart = css.indexOf(".session-item .meta {");
  assert.ok(metaStart >= 0);
  const metaBlock = css.slice(metaStart, css.indexOf("}", metaStart));
  assert.ok(metaBlock.includes("color: var(--muted);"));
  assert.ok(css.includes(".search-box input::placeholder { color: var(--muted); }"));
});

test("会话面板内状态徽标与图标色在浅色主题下补齐对比度", () => {
  assert.ok(css.includes(".workbench-sessions .status.done { color: color-mix(in srgb, var(--green) 75%, var(--ink)); }"));
  assert.ok(css.includes(".workbench-sessions .session-delete,"));
  assert.ok(css.includes(".workbench-sessions .session-more { color: var(--muted); }"));
});
