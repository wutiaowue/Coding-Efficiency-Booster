/**
 * 工作台 Word / PDF / Excel 附件上传与解析状态单元测试。
 * 运行：node --test frontend/tests/chat-documents.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { renderChatComposer, renderChatThread } from "../js/render.js";

const appSource = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");
const apiSource = readFileSync(new URL("../js/api.js", import.meta.url), "utf8");

function sliceBetween(source, startMarker, endMarker) {
  const start = source.indexOf(startMarker);
  const end = source.indexOf(endMarker, start);
  assert.ok(start >= 0, `缺少起始标记：${startMarker}`);
  assert.ok(end > start, `缺少结束标记：${endMarker}`);
  return source.slice(start, end);
}

const attachmentSection = sliceBetween(
  appSource,
  "/* ---------------- 工作台对话 ---------------- */",
  "/* ---------------- 语音输入（工作台 / 问 AI 共用） ---------------- */",
);
const uploadSection = sliceBetween(
  attachmentSection,
  "async function uploadChatDocument",
  "async function addChatFiles",
);
const renderSection = sliceBetween(
  appSource,
  "function renderChatAttachments",
  "/* ---------------- 语音输入（工作台 / 问 AI 共用） ---------------- */",
);
const sendSection = sliceBetween(
  appSource,
  "async function sendChatMessage",
  "/* ---------------- 数据加载 ---------------- */",
);

test("文件选择器接受 Word / PDF / Excel 扩展名", () => {
  const html = renderChatComposer({ sending: false });
  const accept = /id="chatFileInput"[^>]*accept="([^"]+)"/.exec(html);
  assert.ok(accept, "缺少文件选择器 accept 配置");
  for (const ext of [".doc", ".docx", ".pdf", ".xls", ".xlsx"]) {
    assert.ok(accept[1].includes(ext), `accept 缺少 ${ext}`);
  }
});

test("文档扩展名白名单与大小阈值与后端一致", () => {
  assert.ok(attachmentSection.includes('new Set(["doc", "docx", "pdf", "xls", "xlsx"])'));
  assert.ok(attachmentSection.includes("const CHAT_MAX_DOCUMENT_BYTES = 10 * 1024 * 1024;"));
  assert.ok(attachmentSection.includes("const CHAT_MAX_SHEET_BYTES = 5 * 1024 * 1024;"));
  assert.ok(attachmentSection.includes('return ext === "xls" || ext === "xlsx" ? CHAT_MAX_SHEET_BYTES : CHAT_MAX_DOCUMENT_BYTES;'));
  assert.ok(attachmentSection.includes('return ext === "xls" || ext === "xlsx" ? "5MB" : "10MB";'));
});

test("超出大小与不支持类型给出明确提示", () => {
  assert.ok(attachmentSection.includes("`文档「${file.name}」超过 ${chatDocumentLimitLabel(ext)}`"));
  assert.ok(
    attachmentSection.includes("类型不支持，请上传文本、代码、图片或 Word/PDF/Excel 文档"),
  );
  assert.ok(attachmentSection.includes("请另存为 .docx 后上传"));
});

test("文档附件走独立上传接口并轮询解析状态", () => {
  assert.ok(uploadSection.includes("api.uploadAttachment(file.name, fileBase64, state.currentSessionId)"));
  assert.ok(uploadSection.includes("api.getAttachment(entry.attachmentId)"));
  assert.ok(attachmentSection.includes("const CHAT_ATTACHMENT_POLL_MS"));
  assert.ok(attachmentSection.includes("const CHAT_ATTACHMENT_POLL_MAX"));
  assert.ok(uploadSection.includes("解析超时，请稍后重新上传"));
  assert.ok(apiSource.includes('request("POST", "/api/v1/attachments"'));
  assert.ok(apiSource.includes("/api/v1/attachments/${encodeURIComponent(attachmentId)}"));
});

test("解析状态覆盖上传中 / 解析中 / 解析成功 / 解析失败", () => {
  assert.ok(attachmentSection.includes("uploading: \"上传中\""));
  assert.ok(attachmentSection.includes("parsing: \"解析中\""));
  assert.ok(attachmentSection.includes("done: \"解析成功\""));
  assert.ok(attachmentSection.includes("failed: \"解析失败\""));
  assert.ok(renderSection.includes("chat-file-status"));
  assert.ok(renderSection.includes("chat-file-error"));
});

test("附件图标按扩展名区分 PDF / XLS / DOC", () => {
  assert.ok(renderSection.includes('if (ext === "pdf") return "PDF";'));
  assert.ok(renderSection.includes('if (ext === "xls" || ext === "xlsx") return "XLS";'));
  assert.ok(renderSection.includes('return "DOC";'));
});

test("发送消息时文档附件只提交 attachment_id", () => {
  assert.ok(sendSection.includes('item.status === "done" && item.kind !== "document"'));
  assert.ok(sendSection.includes('item.status === "done" && item.kind === "document"'));
  assert.ok(sendSection.includes(".map((item) => item.attachmentId)"));
  assert.ok(sendSection.includes("attachmentIds,"));
  assert.ok(apiSource.includes("attachment_ids: attachmentIds"));
});

test("解析中或解析失败时禁止发送并提示原因", () => {
  assert.ok(sendSection.includes("仍在解析中，请等待解析完成后再发送"));
  assert.ok(sendSection.includes("解析失败，请删除后重新上传"));
});

test("用户气泡对文档附件展示差异化图标并做 HTML 转义", () => {
  const html = renderChatThread(
    [
      {
        id: "msg_doc",
        session_id: "sess_1",
        role: "user",
        kind: "user_task",
        content: "按附件实现需求",
        task_id: null,
        intent: null,
        status: null,
        task_type: null,
        created_at: "2026-12-15T00:00:00Z",
        attachments: [
          { name: "需求.pdf", kind: "document", size: 10 },
          { name: "清单.xlsx", kind: "document", size: 20 },
          { name: "<b>方案.docx</b>", kind: "document", size: 30 },
        ],
      },
    ],
    {},
    {},
  );
  assert.ok(html.includes("📕"));
  assert.ok(html.includes("📊"));
  assert.ok(html.includes("📄"));
  assert.ok(html.includes("&lt;b&gt;方案.docx&lt;/b&gt;"));
  assert.ok(!html.includes("<b>方案.docx</b>"));
});

test("删除解析中的附件会清理轮询", () => {
  assert.ok(attachmentSection.includes("state.chat.attachments.some((item) => item.id === entry.id)"));
  assert.ok(attachmentSection.includes("if (target?.reader && target.status === \"reading\") target.reader.abort();"));
});
