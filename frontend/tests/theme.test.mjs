/**
 * 浅色 / 深色双主题切换单元测试。
 * 运行：node --test frontend/tests/theme.test.mjs
 *
 * 覆盖：状态归一化、取反、首屏判定、localStorage 读写容错、组件与样式契约。
 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import {
  THEME_DARK,
  THEME_LIGHT,
  isStoredTheme,
  nextTheme,
  normalizeTheme,
  readStoredTheme,
  resolveInitialTheme,
  writeStoredTheme,
} from "../js/theme.js";

const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
const css = readFileSync(new URL("../styles.css", import.meta.url), "utf8");
const themeSource = readFileSync(new URL("../js/theme.js", import.meta.url), "utf8");

/** 构造一个内存版 Storage 替身 */
function createStorage(initial = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => void data.set(key, String(value)),
    removeItem: (key) => void data.delete(key),
  };
}

test("normalizeTheme：只产出 light / dark 两种值", () => {
  assert.equal(normalizeTheme("light"), "light");
  assert.equal(normalizeTheme("dark"), "dark");
  // 旧的三段式取值与其他脏数据一律收敛为浅色
  assert.equal(normalizeTheme("system"), "light");
  assert.equal(normalizeTheme(undefined), "light");
  assert.equal(normalizeTheme(null), "light");
  assert.equal(normalizeTheme("DARK"), "light");
});

test("isStoredTheme：仅 light / dark 视为已显式选择", () => {
  assert.equal(isStoredTheme("light"), true);
  assert.equal(isStoredTheme("dark"), true);
  assert.equal(isStoredTheme("system"), false);
  assert.equal(isStoredTheme(""), false);
  assert.equal(isStoredTheme(null), false);
});

test("nextTheme：浅色与深色互为取反，脏输入先归一化", () => {
  assert.equal(nextTheme("light"), "dark");
  assert.equal(nextTheme("dark"), "light");
  assert.equal(nextTheme("system"), "dark");
  assert.equal(nextTheme(undefined), "dark");
});

test("resolveInitialTheme：有记录用记录，无记录跟随系统", () => {
  assert.equal(resolveInitialTheme("dark", false), "dark");
  assert.equal(resolveInitialTheme("light", true), "light");
  // 无记录：跟随系统
  assert.equal(resolveInitialTheme(null, true), "dark");
  assert.equal(resolveInitialTheme(null, false), "light");
  // 旧版本遗留的 system 值等同无记录
  assert.equal(resolveInitialTheme("system", true), "dark");
  assert.equal(resolveInitialTheme("system", false), "light");
});

test("readStoredTheme / writeStoredTheme：读写同一键并容错", () => {
  const storage = createStorage();
  assert.equal(readStoredTheme(storage), null);

  assert.equal(writeStoredTheme(storage, "dark"), true);
  assert.equal(readStoredTheme(storage), "dark");
  assert.equal(storage.getItem("ca-theme"), "dark");

  assert.equal(writeStoredTheme(storage, "light"), true);
  assert.equal(readStoredTheme(storage), "light");

  // 非法输入写入时归一化
  assert.equal(writeStoredTheme(storage, "system"), true);
  assert.equal(readStoredTheme(storage), "light");
});

test("存储异常时不抛出：隐私模式下 localStorage 不可用", () => {
  const broken = {
    getItem() {
      throw new Error("SecurityError");
    },
    setItem() {
      throw new Error("QuotaExceededError");
    },
  };
  assert.equal(readStoredTheme(broken), null);
  assert.equal(writeStoredTheme(broken, "dark"), false);
  assert.equal(readStoredTheme(null), null);
  assert.equal(writeStoredTheme(null, "dark"), false);
});

test("页面只保留浅色与深色两个选项，不再出现 System", () => {
  assert.ok(html.includes('data-theme="light"'), "html 初始主题应为浅色，由脚本按存储覆盖");
  assert.ok(html.includes("<theme-toggle"), "应使用日夜开关组件");
  assert.ok(!html.includes('data-theme-value="system"'), "不应残留 System 选项");
  assert.ok(!html.includes(">System<"), "不应残留 System 文案");
  assert.ok(!html.includes('class="theme-switch"'), "三段式切换器应已移除");
});

test("开关组件带无障碍语义：switch 角色与 aria-checked", () => {
  assert.ok(themeSource.includes('setAttribute("role", "switch")'));
  assert.ok(themeSource.includes('setAttribute("aria-checked"'));
  assert.ok(themeSource.includes("customElements.define(\"theme-toggle\""));
  // 键盘可达：Enter 与空格都能切换
  assert.ok(themeSource.includes('["Enter", " ", "Spacebar"]'));
});

test("主题下发统一走 applyThemeDom：属性 + colorScheme + 组件同步", () => {
  assert.ok(themeSource.includes('root.setAttribute("data-theme", value)'));
  assert.ok(themeSource.includes("root.style.colorScheme = value"));
  assert.ok(themeSource.includes('document.querySelectorAll("theme-toggle")'));
});

test("切换使用 View Transition 圆形扩散，并支持降级", () => {
  assert.ok(themeSource.includes("document.startViewTransition"));
  assert.ok(themeSource.includes("prefers-reduced-motion: reduce"));
  // 圆心与半径通过 CSS 变量传给样式表，动画本身声明在 CSS 里
  assert.ok(themeSource.includes('setProperty("--vt-x"'));
  assert.ok(themeSource.includes('setProperty("--vt-y"'));
  assert.ok(themeSource.includes('setProperty("--vt-r"'));
  assert.ok(css.includes("::view-transition-new(root)"));
  assert.ok(css.includes("::view-transition-old(root)"));
  assert.ok(css.includes("ca-theme-reveal"));
  assert.ok(css.includes("clip-path: circle("));
});

test("首屏预置脚本先于样式表执行，避免闪白", () => {
  const scriptIndex = html.indexOf('localStorage.getItem("ca-theme")');
  const linkIndex = html.indexOf('rel="stylesheet"');
  assert.ok(scriptIndex >= 0, "应在 head 内预置主题");
  assert.ok(linkIndex > scriptIndex, "主题预置脚本必须在样式表之前");
});

test("动画启用条件只取决于浏览器能力与动效偏好，不按页面元素数量降级", () => {
  const start = themeSource.indexOf("function shouldUseViewTransition()");
  const end = themeSource.indexOf("}", themeSource.indexOf("return typeof document", start));
  assert.ok(start >= 0 && end > start);
  const source = themeSource.slice(start, end);
  // 只允许两个判断条件：减少动效偏好 + API 可用性
  assert.ok(source.includes("prefersReducedMotion()"));
  assert.ok(source.includes('typeof document.startViewTransition === "function"'));
  // 禁止再出现基于 DOM 规模的门控（曾导致内容多的页面静默无动画）
  assert.ok(!/querySelectorAll\(["']\*["']\)/.test(source), "不应按元素数量决定是否播放动画");
  assert.ok(!themeSource.includes("VT_ELEMENT_BUDGET"), "不应保留元素数量阈值常量");
});

test("两种主题的 CSS 变量都完整定义，覆盖全部语义色", () => {
  const lightStart = css.indexOf('html[data-theme="light"] {');
  const darkStart = css.indexOf('html[data-theme="dark"] {');
  assert.ok(lightStart >= 0 && darkStart >= 0);

  const required = [
    "--canvas",
    "--sidebar",
    "--surface",
    "--surface-2",
    "--ink",
    "--muted",
    "--faint",
    "--line",
    "--line-soft",
    "--line-strong",
    "--accent",
    "--accent-soft",
    "--green",
    "--red",
    "--amber",
    "--focus",
  ];

  const readBlock = (start) => css.slice(start, css.indexOf("}", start));
  const lightBlock = readBlock(lightStart);
  const darkBlock = readBlock(darkStart);

  for (const token of required) {
    assert.ok(lightBlock.includes(token), `浅色主题缺少 ${token}`);
    assert.ok(darkBlock.includes(token), `深色主题缺少 ${token}`);
  }
});
