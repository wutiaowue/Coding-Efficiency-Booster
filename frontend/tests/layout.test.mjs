/**
 * 侧边栏宽度约束单元测试。
 * 运行：node --test frontend/tests/layout.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";

import {
  SIDEBAR_DEFAULT_WIDTH,
  SIDEBAR_MAX_WIDTH,
  SIDEBAR_MIN_WIDTH,
  clampSidebarWidth,
} from "../js/utils/layout.js";

test("默认值：非法输入回退到默认宽度", () => {
  assert.equal(clampSidebarWidth(undefined), SIDEBAR_DEFAULT_WIDTH);
  assert.equal(clampSidebarWidth("abc"), SIDEBAR_DEFAULT_WIDTH);
  assert.equal(clampSidebarWidth(0), SIDEBAR_DEFAULT_WIDTH);
  assert.equal(clampSidebarWidth(-10), SIDEBAR_DEFAULT_WIDTH);
});

test("下限：小于最小宽度时收敛到 240", () => {
  assert.equal(clampSidebarWidth(120), SIDEBAR_MIN_WIDTH);
  assert.equal(clampSidebarWidth(239), SIDEBAR_MIN_WIDTH);
});

test("上限：大于最大宽度时收敛到 520", () => {
  assert.equal(clampSidebarWidth(800), SIDEBAR_MAX_WIDTH);
  assert.equal(clampSidebarWidth(521), SIDEBAR_MAX_WIDTH);
});

test("视口限制：不超过视口一半且不低于最小值", () => {
  assert.equal(clampSidebarWidth(500, 800), 400);
  assert.equal(clampSidebarWidth(500, 700), 350);
  assert.equal(clampSidebarWidth(500, 600), 300);
  // 视口极窄时仍保证最小宽度
  assert.equal(clampSidebarWidth(500, 400), 240);
});

test("取整：小数宽度四舍五入", () => {
  assert.equal(clampSidebarWidth(300.6), 301);
});
