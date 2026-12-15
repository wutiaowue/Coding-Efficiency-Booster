/**
 * 工作台对话联网搜索来源渲染单元测试。
 * 运行：node --test frontend/tests/chat-sources.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";

import { renderChatThread } from "../js/render.js";

function assistantAnswer(overrides = {}) {
  return {
    id: "msg_a1",
    session_id: "sess_1",
    role: "assistant",
    kind: "assistant_answer",
    content: "FastAPI 最新版本是 0.168.1 [1]。",
    task_id: null,
    intent: "question",
    status: null,
    task_type: null,
    attachments: [],
    sources: [],
    search: null,
    created_at: "2026-12-15T10:00:05Z",
    ...overrides,
  };
}

test("问答消息带来源时渲染来源卡片与获取时间", () => {
  const html = renderChatThread(
    [
      assistantAnswer({
        sources: [
          {
            title: "FastAPI Release Notes",
            url: "https://fastapi.tiangolo.com/release-notes/",
            snippet: "FastAPI 0.168.1",
            provider: "tavily",
            published: "2026-12-10",
            score: 9.1,
          },
        ],
        search: {
          provider: "tavily",
          fetched_at: "2026-12-15T10:00:00Z",
          query: "FastAPI 最新版本",
        },
      }),
    ],
    {},
    {},
  );
  assert.ok(html.includes("ai-sources"));
  assert.ok(html.includes("引用来源 1 条"));
  assert.ok(html.includes("tavily"));
  assert.ok(html.includes("获取时间"));
  assert.ok(html.includes('href="https://fastapi.tiangolo.com/release-notes/"'));
  assert.ok(html.includes("[1]"));
  assert.ok(html.includes("2026-12-10"));
  assert.ok(html.includes('rel="noopener noreferrer"'));
});

test("无来源时不渲染来源卡片，保持原有气泡结构", () => {
  const html = renderChatThread([assistantAnswer()], {}, {});
  assert.ok(!html.includes("ai-sources"));
  assert.ok(html.includes("chat-bubble-assistant"));
});

test("拒绝非 http(s) 协议链接，仅渲染纯文本标题", () => {
  const html = renderChatThread(
    [
      assistantAnswer({
        sources: [
          {
            title: "恶意来源",
            url: "javascript:alert(1)",
            snippet: "x",
            provider: "tavily",
            published: "",
            score: 1,
          },
        ],
        search: { provider: "tavily", fetched_at: "2026-12-15T10:00:00Z", query: "q" },
      }),
    ],
    {},
    {},
  );
  assert.ok(!html.includes("javascript:"));
  assert.ok(html.includes("恶意来源"));
});

test("来源标题按 HTML 转义，避免注入", () => {
  const html = renderChatThread(
    [
      assistantAnswer({
        sources: [
          {
            title: "<img src=x onerror=alert(1)>",
            url: "https://example.com/a",
            snippet: "x",
            provider: "serpapi",
            published: "",
            score: 1,
          },
        ],
        search: { provider: "serpapi", fetched_at: "2026-12-15T10:00:00Z", query: "q" },
      }),
    ],
    {},
    {},
  );
  assert.ok(!html.includes("<img src=x"));
  assert.ok(html.includes("&lt;img src=x"));
});
