/**
 * 工作台对话流渲染单元测试。
 * 运行：node --test frontend/tests/chat-thread.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";

import { renderChatComposer, renderChatThread, chatStatusLabel } from "../js/render.js";

const baseTask = {
  id: "task_1",
  status: "running",
  last_message: "正在克隆仓库",
  task_card: null,
  stages: [],
  diffs: [],
  verifications: [],
  logs: [],
  requirement: "修复空输入缺陷",
};

function userMessage(overrides = {}) {
  return {
    id: "msg_u1",
    session_id: "sess_1",
    role: "user",
    kind: "user_task",
    content: "修复 https://github.com/pallets/click 的空输入缺陷",
    task_id: "task_1",
    intent: null,
    status: null,
    task_type: null,
    created_at: "2026-12-14T04:00:00Z",
    ...overrides,
  };
}

function assistantTaskMessage(overrides = {}) {
  return {
    id: "msg_a1",
    session_id: "sess_1",
    role: "assistant",
    kind: "assistant_task",
    content: "已受理任务，正在执行：修复空输入缺陷",
    task_id: "task_1",
    intent: null,
    status: "running",
    task_type: null,
    created_at: "2026-12-14T04:00:01Z",
    ...overrides,
  };
}

test("空对话提示用户发起第一个任务", () => {
  const html = renderChatThread([], {});
  assert.ok(html.includes("chat-empty"));
  assert.ok(html.includes("你好，我是你的编码提效助手"));
  assert.ok(html.includes("chat-empty-mark"));
  assert.ok(html.includes("chat-empty-title"));
  assert.ok(html.includes("chat-empty-text"));
  assert.ok(html.includes("在下方输入需求发起第一个任务"));
});

test("加载态：显示正在加载提示", () => {
  const html = renderChatThread([], {}, {}, { loading: true });
  assert.ok(html.includes("正在加载对话记录"));
});

test("用户气泡与助手气泡按时间顺序输出", () => {
  const messages = [
    userMessage(),
    assistantTaskMessage(),
    {
      ...userMessage({ id: "msg_u2", kind: "user_followup", content: "具体改了哪些文件？", intent: "question" }),
    },
    {
      ...assistantTaskMessage({
        id: "msg_a2",
        kind: "assistant_answer",
        content: "修改了 utils.py 的 validate 函数。",
        intent: "question",
      }),
    },
  ];
  const html = renderChatThread(messages, { task_1: baseTask }, {});
  assert.ok(html.includes("chat-msg-user"));
  assert.ok(html.includes("chat-bubble-user"));
  assert.ok(html.includes("修复 https://github.com/pallets/click 的空输入缺陷"));
  assert.ok(html.includes("具体改了哪些文件？"));
  assert.ok(html.includes("修改了 utils.py 的 validate 函数。"));
  assert.ok(html.indexOf("修复 https://github.com/pallets/click 的空输入缺陷") < html.indexOf("具体改了哪些文件？"));
});

test("任务气泡展示状态标识：执行中 / 已完成 / 异常失败 / 待处理", () => {
  const running = renderChatThread([assistantTaskMessage()], { task_1: baseTask }, {});
  assert.ok(running.includes("chat-status running"));
  assert.ok(running.includes("执行中"));

  const done = renderChatThread(
    [assistantTaskMessage({ status: "done" })],
    { task_1: { ...baseTask, status: "done" } },
    {},
  );
  assert.ok(done.includes("已完成"));

  const failed = renderChatThread(
    [assistantTaskMessage({ status: "failed" })],
    { task_1: { ...baseTask, status: "failed" } },
    {},
  );
  assert.ok(failed.includes("异常失败"));

  const pending = renderChatThread([], {}, {}, { pending: true });
  assert.ok(pending.includes("待处理"));

  assert.equal(chatStatusLabel("stopped"), "已终止");
  assert.equal(chatStatusLabel("unknown"), "待处理");
});

test("任务气泡：执行中给出终止入口，展开按钮切换详情", () => {
  const collapsed = renderChatThread([assistantTaskMessage()], { task_1: baseTask }, {});
  assert.ok(collapsed.includes('data-action="stop-task"'));
  assert.ok(collapsed.includes("终止任务"));
  assert.ok(collapsed.includes("展开执行详情"));
  assert.ok(!collapsed.includes("chat-task-detail"));

  const expanded = renderChatThread([assistantTaskMessage()], { task_1: baseTask }, {}, { expandedTaskId: "task_1" });
  assert.ok(expanded.includes("收起执行详情"));
  assert.ok(expanded.includes("chat-task-detail"));
});

test("多个任务执行详情可以同时展开", () => {
  const messages = [
    assistantTaskMessage({ id: "msg_a1", task_id: "task_1" }),
    assistantTaskMessage({ id: "msg_a2", task_id: "task_2" }),
  ];
  const tasks = { task_1: baseTask, task_2: { ...baseTask, id: "task_2" } };

  const both = renderChatThread(messages, tasks, {}, {
    expandedTaskIds: new Set(["task_1", "task_2"]),
  });
  assert.equal((both.match(/chat-task-detail/g) || []).length, 2);
  assert.equal((both.match(/收起执行详情/g) || []).length, 2);

  const one = renderChatThread(messages, tasks, {}, {
    expandedTaskIds: new Set(["task_1"]),
  });
  assert.equal((one.match(/chat-task-detail/g) || []).length, 1);
  assert.ok(one.includes("展开执行详情"));
});

test("只读审查任务显示对应类型标签", () => {
  const html = renderChatThread(
    [assistantTaskMessage({ task_type: "read_only" })],
    { task_1: baseTask },
    {},
  );
  assert.ok(html.includes("只读审查任务"));
});

test("对话内容做 HTML 转义", () => {
  const html = renderChatThread(
    [userMessage({ content: '<script>alert("x")</script>' })],
    {},
    {},
  );
  assert.ok(!html.includes("<script>alert"));
  assert.ok(html.includes("&lt;script&gt;"));
});

test("错误提示与发送中占位气泡", () => {
  const html = renderChatThread([userMessage()], {}, {}, { error: "发送失败" });
  assert.ok(html.includes("chat-error"));
  assert.ok(html.includes("发送失败"));
});

test("助手回答气泡渲染 Markdown 并保持 HTML 转义", () => {
  const html = renderChatThread(
    [
      assistantTaskMessage({
        id: "msg_a3",
        kind: "assistant_answer",
        content: "**结论**：\n- 第一项\n- <script>x</script>",
      }),
    ],
    {},
    {},
  );
  assert.ok(html.includes("<strong>结论</strong>"));
  assert.ok(html.includes("<li>第一项</li>"));
  assert.ok(!html.includes("<script>x</script>"));
});

test("输入框：文本域、计数、发送按钮与发送中禁用态", () => {
  const html = renderChatComposer({ sending: false });
  assert.ok(html.includes('id="chatInput"'));
  assert.ok(html.includes('data-action="send-chat"'));
  assert.ok(html.includes("发送"));
  assert.ok(html.includes('id="chatCharCount"'));

  const busy = renderChatComposer({ sending: true });
  assert.ok(busy.includes("disabled"));
  assert.ok(busy.includes("执行中…"));
});

test("输入框上方有回到会话底部的圆形箭头按钮（默认隐藏）", () => {
  const html = renderChatComposer({});
  assert.ok(html.includes('id="chatScrollBottomBtn"'));
  assert.ok(html.includes('data-action="chat-scroll-bottom"'));
  assert.ok(html.includes('aria-label="回到会话底部"'));
  assert.ok(html.includes("chat-scroll-bottom hidden"));
  assert.ok(html.includes("<svg"));
});
