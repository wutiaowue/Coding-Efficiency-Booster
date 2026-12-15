/**
 * 工作台输入框语音转文字与附件上传单元测试。
 * 运行：node --test frontend/tests/chat-voice-attachments.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { renderChatComposer, renderChatThread } from "../js/render.js";

const appSource = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");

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
  "/* ---------------- 工作台语音输入 ---------------- */",
);
const voiceSection = sliceBetween(
  appSource,
  "/* ---------------- 工作台语音输入 ---------------- */",
  "async function loadChatMessages",
);
const sendSection = sliceBetween(
  appSource,
  "async function sendChatMessage",
  "/* ---------------- 数据加载 ---------------- */",
);

test("输入框渲染语音/附件按钮、隐藏文件选择器与附件容器", () => {
  const html = renderChatComposer({ sending: false });
  assert.ok(html.includes('id="chatComposer"'));
  assert.ok(html.includes('id="chatFiles" class="chat-files hidden"'));
  assert.ok(html.includes('id="chatVoiceBtn"'));
  assert.ok(html.includes('data-action="toggle-chat-voice"'));
  assert.ok(html.includes("chat-voice-label"));
  assert.ok(html.includes('id="chatAttachBtn"'));
  assert.ok(html.includes('data-action="chat-attach"'));
  assert.ok(html.includes("chat-attach-label"));
  assert.ok(html.includes('id="chatFileInput" type="file" multiple'));
  // 语音按钮初始禁用，运行时检测到浏览器支持后由 updateChatVoiceButton 启用
  assert.ok(/id="chatVoiceBtn"[^>]*disabled/.test(html));
});

test("用户消息气泡渲染附件缩略图/文件名并做 HTML 转义", () => {
  const html = renderChatThread(
    [
      {
        id: "msg_u1",
        session_id: "sess_1",
        role: "user",
        kind: "user_task",
        content: "带附件的需求",
        task_id: null,
        intent: null,
        status: null,
        task_type: null,
        created_at: "2026-12-15T00:00:00Z",
        attachments: [
          { name: "截图.png", kind: "image", size: 8, data_url: "data:image/png;base64,AA==" },
          { name: "说明.txt", kind: "text", size: 12 },
          { name: "<b>spec.docx</b>", kind: "document", size: 4 },
        ],
      },
    ],
    {},
    {},
  );
  assert.ok(html.includes("chat-msg-attachments"));
  assert.ok(html.includes("chat-attachment-chip"));
  assert.ok(html.includes('src="data:image/png;base64,AA=="'));
  assert.ok(html.includes("截图.png"));
  assert.ok(html.includes("说明.txt"));
  assert.ok(html.includes("&lt;b&gt;spec.docx&lt;/b&gt;"));
  assert.ok(!html.includes("<b>spec.docx</b>"));
});

test("附件类型白名单与大小阈值配置正确", () => {
  assert.ok(attachmentSection.includes("const CHAT_MAX_FILES = 5;"));
  assert.ok(attachmentSection.includes("const CHAT_MAX_TEXT_BYTES = 2 * 1024 * 1024;"));
  assert.ok(attachmentSection.includes("const CHAT_MAX_IMAGE_BYTES = 5 * 1024 * 1024;"));
  assert.ok(attachmentSection.includes("const CHAT_MAX_DOCX_BYTES = 5 * 1024 * 1024;"));
  assert.ok(
    attachmentSection.includes(
      '"txt md markdown json csv yaml yml log xml html py js ts jsx tsx vue java go rs c cpp h cs php rb kt swift sh sql ini toml cfg"',
    ),
  );
  assert.ok(attachmentSection.includes('new Set(["png", "jpg", "jpeg", "webp", "gif"])'));
});

test("附件载荷按类型映射为 text / data_url / file_base64", () => {
  const payloadSource = sliceBetween(
    attachmentSection,
    "function chatAttachmentPayload",
    "async function addChatFiles",
  );
  assert.ok(payloadSource.includes("kind: file.kind"));
  assert.ok(payloadSource.includes("text: file.text"));
  assert.ok(payloadSource.includes("data_url: file.dataUrl"));
  assert.ok(payloadSource.includes("file_base64: file.fileBase64"));
});

test("超出数量/大小限制与不支持类型给出明确提示", () => {
  assert.ok(attachmentSection.includes("`单次最多上传 ${CHAT_MAX_FILES} 个附件`"));
  assert.ok(attachmentSection.includes("`图片「${file.name}」超过 5MB`"));
  assert.ok(attachmentSection.includes("`文件「${file.name}」超过 2MB`"));
  assert.ok(attachmentSection.includes("`文档「${file.name}」超过 5MB`"));
  assert.ok(attachmentSection.includes("类型不支持，请上传文本、代码、图片或 .docx"));
});

test("附件读取展示进度条并支持取消上传", () => {
  assert.ok(attachmentSection.includes("reader.onprogress"));
  assert.ok(
    attachmentSection.includes("entry.progress = Math.round((event.loaded / event.total) * 100)"),
  );
  assert.ok(attachmentSection.includes("reader.abort()"));
  assert.ok(attachmentSection.includes('name: "AbortError"'));
  assert.ok(attachmentSection.includes("renderChatAttachments()"));
});

test("拖拽与文件选择均进入同一附件处理入口", () => {
  assert.ok(appSource.includes('document.addEventListener("drop"'));
  assert.ok(appSource.includes('document.addEventListener("dragover"'));
  assert.ok(appSource.includes("event.dataTransfer.files"));
  assert.ok(appSource.includes("addChatFiles(input.files)"));
});

test("浏览器支持语音识别时启用按钮，不支持时禁用并提示", () => {
  const updateSource = sliceBetween(
    voiceSection,
    "function updateChatVoiceButton",
    "function applyChatVoiceInterim",
  );
  assert.ok(updateSource.includes("button.disabled = true;"));
  assert.ok(updateSource.includes("当前浏览器不支持语音识别"));
  assert.ok(updateSource.includes("button.disabled = false;"));
});

test("语音识别：兼容前缀 API、中文连续识别与 10 秒超时", () => {
  assert.ok(voiceSection.includes("window.SpeechRecognition || window.webkitSpeechRecognition"));
  assert.ok(voiceSection.includes('recognition.lang = "zh-CN";'));
  assert.ok(voiceSection.includes("recognition.continuous = true;"));
  assert.ok(voiceSection.includes("recognition.interimResults = true;"));
  assert.ok(voiceSection.includes("}, 10000);"));
});

test("语音识别结果回填输入框并支持连续输入与结果修正", () => {
  assert.ok(voiceSection.includes("voice.baseText"));
  assert.ok(voiceSection.includes("result.isFinal"));
  assert.ok(voiceSection.includes("applyChatVoiceInterim(interim)"));
  assert.ok(
    voiceSection.includes('input.value = `${base}${base && text ? " " : ""}${text}`.slice(0, 2000)'),
  );
});

test("语音错误码映射为用户可读提示", () => {
  for (const code of ["not-allowed", "service-not-allowed", "no-speech", "audio-capture"]) {
    assert.ok(voiceSection.includes(`"${code}"`), `缺少错误码 ${code}`);
  }
  assert.ok(voiceSection.includes("network:"), "缺少错误码 network");
  assert.ok(voiceSection.includes("麦克风权限被拒绝，请在浏览器设置中允许"));
  assert.ok(voiceSection.includes("未检测到语音，请重试"));
  assert.ok(voiceSection.includes("未找到麦克风设备"));
  assert.ok(voiceSection.includes("语音识别网络异常，请重试"));
});

test("发送消息时仅携带已完成附件，成功后清空附件列表", () => {
  assert.ok(sendSection.includes('.filter((item) => item.status === "done")'));
  assert.ok(sendSection.includes(".map((item) => chatAttachmentPayload(item))"));
  assert.ok(sendSection.includes("api.sendSessionMessage(sessionId, content, attachments)"));
  assert.ok(sendSection.includes("state.chat.attachments = [];"));
});
