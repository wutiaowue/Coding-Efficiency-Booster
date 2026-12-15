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
  "/* ---------------- 语音输入（工作台 / 问 AI 共用） ---------------- */",
);
const voiceSection = sliceBetween(
  appSource,
  "/* ---------------- 语音输入（工作台 / 问 AI 共用） ---------------- */",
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

test("输入框脚部不再显示 Enter 提示文案", () => {
  const html = renderChatComposer({ sending: false });
  assert.ok(!html.includes("chat-hint"));
  assert.ok(!html.includes("Enter 发送"));
  assert.ok(!html.includes("自动识别"));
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
  // 文档附件（Word / PDF / Excel）改为独立上传 + 解析，阈值按类型区分
  assert.ok(attachmentSection.includes("const CHAT_MAX_DOCUMENT_BYTES = 10 * 1024 * 1024;"));
  assert.ok(attachmentSection.includes("const CHAT_MAX_SHEET_BYTES = 5 * 1024 * 1024;"));
  assert.ok(
    attachmentSection.includes(
      '"txt md markdown json csv yaml yml log xml html py js ts jsx tsx vue java go rs c cpp h cs php rb kt swift sh sql ini toml cfg"',
    ),
  );
  assert.ok(attachmentSection.includes('new Set(["png", "jpg", "jpeg", "webp", "gif"])'));
  assert.ok(attachmentSection.includes('new Set(["doc", "docx", "pdf", "xls", "xlsx"])'));
});

test("附件载荷按类型映射为 text / data_url，文档附件只传 attachment_id", () => {
  const payloadSource = sliceBetween(
    attachmentSection,
    "function chatAttachmentPayload",
    "async function addChatFiles",
  );
  assert.ok(payloadSource.includes("kind: file.kind"));
  assert.ok(payloadSource.includes("text: file.text"));
  assert.ok(payloadSource.includes("data_url: file.dataUrl"));
  // 文档正文由后端解析并存储，前端不再上传 base64
  assert.ok(!payloadSource.includes("file_base64: file.fileBase64"));
});

test("超出数量/大小限制与不支持类型给出明确提示", () => {
  assert.ok(attachmentSection.includes("`单次最多上传 ${CHAT_MAX_FILES} 个附件`"));
  assert.ok(attachmentSection.includes("`图片「${file.name}」超过 5MB`"));
  assert.ok(attachmentSection.includes("`文件「${file.name}」超过 2MB`"));
  assert.ok(attachmentSection.includes("`文档「${file.name}」超过 ${chatDocumentLimitLabel(ext)}`"));
  assert.ok(attachmentSection.includes("类型不支持，请上传文本、代码、图片或 Word/PDF/Excel 文档"));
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

test("语音按钮位于发送按钮之前，录音能力检测不依赖 Web Speech API", () => {
  const html = renderChatComposer({ sending: false });
  const voiceIndex = html.indexOf('id="chatVoiceBtn"');
  const sendIndex = html.indexOf('id="chatSendBtn"');
  assert.ok(voiceIndex > 0 && sendIndex > 0);
  assert.ok(voiceIndex < sendIndex, "语音按钮应在发送按钮之前");
  assert.ok(!html.includes("SpeechRecognition"));

  const supportedSource = sliceBetween(
    voiceSection,
    "function voiceSupported",
    "/** 浮点采样转 16bit PCM",
  );
  assert.ok(supportedSource.includes("navigator.mediaDevices?.getUserMedia"));
  assert.ok(supportedSource.includes("AudioContext"));
});

test("语音输入走 WebSocket 流式转写，边录边出字", () => {
  assert.ok(voiceSection.includes("/api/v1/speech/stream"));
  assert.ok(voiceSection.includes("new WebSocket("));
  assert.ok(voiceSection.includes('type: "audio"'));
  assert.ok(voiceSection.includes('type: "stop"'));
  // 增量文本实时写入输入框，而不是结束后一次性回填
  assert.ok(voiceSection.includes('payload.type === "partial"'));
  assert.ok(voiceSection.includes("voice.liveText = String(payload.text || \"\")"));
  assert.ok(voiceSection.includes("writeValue(`${voice.committed}${voice.liveText}`)"));
  assert.ok(voiceSection.includes('payload.type === "final"'));
});

test("录音音频编码为 16bit PCM 并按 16kHz 降采样", () => {
  assert.ok(voiceSection.includes("function pcm16Base64"));
  assert.ok(voiceSection.includes("view.setInt16(index * 2"));
  assert.ok(voiceSection.includes("function downsampleTo16k"));
  assert.ok(voiceSection.includes("sampleRate: 16000"));
  assert.ok(voiceSection.includes("createScriptProcessor"));
});

test("工作台与问 AI 两个输入框共用同一套语音控制器", () => {
  assert.ok(voiceSection.includes("function createVoiceController"));
  assert.ok(voiceSection.includes('inputId: "chatInput"'));
  assert.ok(voiceSection.includes('inputId: "aiInput"'));
  assert.ok(voiceSection.includes('buttonId: "chatVoiceBtn"'));
  assert.ok(voiceSection.includes('buttonId: "aiVoiceBtn"'));
  assert.ok(appSource.includes('action === "toggle-ai-voice"'));
  assert.ok(appSource.includes("await aiVoice.toggle()"));
});

test("录音状态提示：录音中 / 识别中 / 空闲", () => {
  const updateSource = sliceBetween(
    voiceSection,
    "function updateButton",
    "function releaseMedia",
  );
  assert.ok(updateSource.includes("当前浏览器不支持录音"));
  assert.ok(updateSource.includes("正在识别语音…"));
  assert.ok(updateSource.includes("录音中…"));
  assert.ok(updateSource.includes("停止录音"));
  assert.ok(updateSource.includes("button.disabled = Boolean(voice.transcribing);"));
});

test("录音异常场景给出可读提示并释放麦克风", () => {
  assert.ok(voiceSection.includes("NotAllowedError"));
  assert.ok(voiceSection.includes("麦克风权限被拒绝，请在浏览器设置中允许"));
  assert.ok(voiceSection.includes("未找到可用的麦克风设备"));
  assert.ok(voiceSection.includes("录音已达 60 秒上限，已自动结束"));
  assert.ok(voiceSection.includes("track.stop()"));
  assert.ok(voiceSection.includes("voice.context.close()"));
});

test("转写失败时展示后端返回的错误信息", () => {
  assert.ok(voiceSection.includes('payload.message || "语音识别失败，请重试"'));
  assert.ok(voiceSection.includes("voice.transcribing = false;"));
});

test("停止语音后按钮状态一定会复位，不会卡在识别中", () => {
  const resetSource = sliceBetween(
    voiceSection,
    "function resetVoiceState",
    "function stop",
  );
  // 兜底复位必须同时清掉 listening / transcribing 并恢复按钮
  assert.ok(resetSource.includes("voice.listening = false;"));
  assert.ok(resetSource.includes("voice.transcribing = false;"));
  assert.ok(resetSource.includes("releaseMedia(voice);"));
  assert.ok(resetSource.includes("closeSocket(voice);"));
  assert.ok(resetSource.includes("updateButton();"));

  const stopSource = sliceBetween(voiceSection, "function stop()", "async function start");
  // 发送 stop 后启动 300ms 兜底定时器
  assert.ok(stopSource.includes("voice.resetTimer = setTimeout(() => resetVoiceState(voice), 300);"));
  // send 抛异常时立即复位，而不是把异常吞掉后停在识别中
  assert.ok(stopSource.includes("resetVoiceState(voice);"));
});

test("socket 异常、错误帧与关闭都会复位按钮状态", () => {
  const startSource = sliceBetween(voiceSection, "async function start()", "async function toggle");
  // 三种回调都必须调用统一复位入口
  const errorHandler = sliceBetween(startSource, 'if (payload.type === "error")', "};");
  assert.ok(errorHandler.includes("resetVoiceState(voice);"));
  const onerrorHandler = sliceBetween(startSource, "socket.onerror", "socket.onclose");
  assert.ok(onerrorHandler.includes("resetVoiceState(voice);"));
  const oncloseHandler = sliceBetween(startSource, "socket.onclose", "const context = new AudioContextClass");
  assert.ok(oncloseHandler.includes("resetVoiceState(getState());"));
});

test("兜底定时器在资源释放时被清理，避免误复位后续录音", () => {
  const releaseSource = sliceBetween(
    voiceSection,
    "function releaseMedia",
    "function closeSocket",
  );
  assert.ok(releaseSource.includes("voice.resetTimer"));
  assert.ok(releaseSource.includes("clearTimeout(voice.resetTimer);"));
  assert.ok(releaseSource.includes("voice.resetTimer = null;"));
});

test("发送消息时仅携带已完成附件，成功后清空附件列表", () => {
  assert.ok(sendSection.includes('item.status === "done" && item.kind !== "document"'));
  assert.ok(sendSection.includes(".map((item) => chatAttachmentPayload(item))"));
  assert.ok(sendSection.includes("attachmentIds"));
  assert.ok(sendSection.includes("api.sendSessionMessage("));
  assert.ok(sendSection.includes("state.chat.attachments = [];"));
});
