/**
 * AI 回复 Markdown 渲染单元测试。
 * 运行：node --test frontend/tests/markdown.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";

import { renderMarkdown } from "../js/utils/markdown.js";

test("标题：按聊天气泡层级下移", () => {
  assert.equal(renderMarkdown("# 一级标题"), "<h4>一级标题</h4>");
  assert.equal(renderMarkdown("## 二级标题"), "<h5>二级标题</h5>");
  assert.equal(renderMarkdown("#### 四级标题"), "<h6>四级标题</h6>");
});

test("行内格式：粗体、斜体、删除线与行内代码", () => {
  assert.equal(renderMarkdown("**加粗**"), "<p><strong>加粗</strong></p>");
  assert.equal(renderMarkdown("*斜体*"), "<p><em>斜体</em></p>");
  assert.equal(renderMarkdown("~~删除~~"), "<p><del>删除</del></p>");
  assert.equal(renderMarkdown("`print(1)`"), "<p><code>print(1)</code></p>");
  // 行内代码中的 Markdown 符号不参与解析
  assert.equal(renderMarkdown("`**not bold**`"), "<p><code>**not bold**</code></p>");
});

test("列表：无序与有序", () => {
  assert.equal(
    renderMarkdown("- 第一项\n- 第二项"),
    "<ul><li>第一项</li><li>第二项</li></ul>",
  );
  assert.equal(
    renderMarkdown("1. 第一步\n2. 第二步"),
    "<ol><li>第一步</li><li>第二步</li></ol>",
  );
});

test("代码块：保留内容并转义 HTML", () => {
  const html = renderMarkdown("```python\nprint('<b>')\n```");
  assert.ok(html.includes('<pre class="ai-pre"><code>'));
  assert.ok(html.includes("print(&#39;&lt;b&gt;&#39;)"));
  assert.ok(!html.includes("<b>"));
});

test("表格：表头与单元格", () => {
  const html = renderMarkdown("| 优点 | 缺点 |\n|---|---|\n| 简单 | 性能 |");
  assert.ok(html.includes('<table class="ai-table">'));
  assert.ok(html.includes("<th>优点</th><th>缺点</th>"));
  assert.ok(html.includes("<td>简单</td><td>性能</td>"));
});

test("引用与分割线", () => {
  assert.equal(renderMarkdown("> 引用内容"), "<blockquote><p>引用内容</p></blockquote>");
  assert.equal(renderMarkdown("---"), "<hr />");
});

test("段落：单换行渲染为 br", () => {
  assert.equal(renderMarkdown("第一行\n第二行"), "<p>第一行<br />第二行</p>");
});

test("安全性：HTML 注入被转义", () => {
  const html = renderMarkdown('<img src=x onerror="alert(1)">');
  assert.ok(!html.includes("<img"));
  assert.ok(html.includes("&lt;img"));
});

test("安全性：非 http(s) 链接不生成 a 标签", () => {
  const html = renderMarkdown("[点我](javascript:alert(1))");
  assert.ok(!html.includes("<a "));
  assert.ok(html.includes("javascript:alert(1)"));
});

test("链接：http(s) 生成安全外链", () => {
  const html = renderMarkdown("[文档](https://example.com/a)");
  assert.ok(
    html.includes('<a href="https://example.com/a" target="_blank" rel="noreferrer">文档</a>'),
  );
});

test("空内容返回空串", () => {
  assert.equal(renderMarkdown(""), "");
  assert.equal(renderMarkdown(null), "");
});
