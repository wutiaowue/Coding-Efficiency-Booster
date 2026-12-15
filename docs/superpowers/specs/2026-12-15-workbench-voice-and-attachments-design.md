# 工作台输入框语音转文字与附件上传设计

- 日期：2026-12-15
- 状态：方案已确认，待实现
- 涉及模块：工作台输入框、工作台对话消息、消息气泡渲染、后端消息接口
- 依据：用户需求、现有 AI 面板附件模式、`renderChatComposer`、`sendChatMessage`、`WorkbenchChatService`

## 1. 目标

为工作台输入框新增两项能力：

1. 语音转文字：点击按钮启动/停止语音识别，识别结果自动填入输入框。
2. 附件上传：支持点击选择与拖拽上传，文件随消息一起提交到后端并展示在对话气泡中。

## 2. 已确认决策

1. 附件随 `POST /api/v1/sessions/{session_id}/messages` 的 JSON 请求体提交，不新增独立上传接口。
2. 附件仅保存与展示，不参与任务路由或 LLM 回答。
3. 浏览器不支持语音识别时，语音按钮禁用并给出 tooltip 提示。
4. 附件类型：文本/代码类 ≤2MB、图片类 ≤5MB、.docx ≤5MB，单次最多 5 个。
5. 附件读取方式沿用现有 AI 面板：文本读 `text`，图片转 `data_url`，docx 转 `file_base64`。
6. 语音识别使用 `SpeechRecognition` / `webkitSpeechRecognition`，`continuous=true`、`interimResults=true`、`lang=zh-CN`。

## 3. 范围

### 3.1 本次包含

- 工作台输入框脚部新增语音输入按钮与附件上传按钮。
- 语音识别状态机、异常处理、超时与结果回填。
- 附件选择、拖拽、读取进度、取消、删除与 chips 展示。
- 发送消息时携带附件并清空输入区附件状态。
- 用户消息气泡展示附件缩略图/文件名。
- 后端消息接口接收、存储、返回附件元数据。
- `chat_messages` 表新增 `attachments_json` 列并补列。
- OpenAPI、API 设计文档同步。
- 前端单元测试与后端测试。

### 3.2 本次不包含

- 独立文件上传接口、真实网络上传进度。
- 附件参与任务需求解析或意图路由。
- 修改现有任务创建、问答、收藏逻辑。

> 变更说明（2026-12-15）：原「不包含语音识别的服务端转写」已作废——Web Speech API 在国内不可用，现改为浏览器录音 + 后端代理转写（见 4.2）。

## 4. 前端设计

### 4.1 状态

`state.chat` 新增：

```text
attachments: []
voice: { supported, listening, transcribing, error, stream, context, source, processor, chunks, sampleRate, timer }
```

附件对象：

```text
{ name, kind: "text" | "image" | "document", size, text? | dataUrl? | fileBase64? }
```

### 4.2 语音识别

> 实现变更（2026-12-15）：原方案的浏览器 `SpeechRecognition`（Web Speech API）依赖 Google 语音后端，国内网络不可用，已改为「浏览器 Web Audio 录音 + 后端流式转写」。下方为当前实现。

- **两个输入框共用同一套语音控制器**：工作台 `#chatInput`（`#chatVoiceBtn`）与「问 AI」面板 `#aiInput`（`#aiVoiceBtn`）都通过 `createVoiceController()` 创建，仅目标输入框与最大长度不同。
- 按钮位于输入框脚部；工作台语音按钮在发送按钮左侧。
- 能力检测：存在 `navigator.mediaDevices.getUserMedia` 且存在 `window.AudioContext || window.webkitAudioContext` 时可用；否则按钮禁用并提示「当前浏览器不支持录音，请使用 Chrome 或 Edge」。
- **流式识别（边说边出字）**：录音期间通过 WebSocket `/api/v1/speech/stream` 持续推送 16kHz 单声道 16bit PCM。后端识别引擎由 `SPEECH_ENGINE` 决定：
  - `local`（默认）：本地 sherpa-onnx 离线识别（流式 Zipformer CTC 中文模型，约 20MB，首次使用自动下载到 `SPEECH_LOCAL_MODEL_DIR`）。CPU 推理，不依赖任何云端 API 与账户余额；推理放到线程池执行以免阻塞事件循环。
  - `cloud`：阿里云百炼实时 ASR（`qwen3-asr-flash-realtime`，`server_vad` 自动断句），需要 `DASHSCOPE_API_KEY` 与账户余额。

  收到 `partial` 帧即实时覆盖输入框中的「实时区」，收到 `final` 帧把该句并入「已定稿区」。`stop` 之后服务端主动关闭连接，保证前端按钮状态一定复位。
- 输入框内容 = 录音开始时的已有文本（`committed`）+ 当前识别文本（`liveText`），因此不会覆盖用户已输入的内容。
- 状态：
  - `idle`：点击开始录音
  - `listening`：录音中，按钮高亮并显示「录音中…」，再次点击结束
  - `transcribing`：已发送 `stop`、等待最终结果，按钮禁用并显示「识别中…」
- 异常处理：
  - `NotAllowedError` / `SecurityError`：toast「麦克风权限被拒绝，请在浏览器设置中允许」
  - 无可用设备：toast「未找到可用的麦克风设备」
  - 达到 60 秒上限：自动结束并 toast「录音已达 60 秒上限，已自动结束」
  - 后端/上游错误：直接展示返回的 `message`
- 资源释放：结束后统一 `track.stop()`、断开 `source`/`processor`、`context.close()`、关闭 WebSocket；收起「问 AI」面板时也会结束录音。

### 4.3 附件上传

- 输入框脚部新增附件按钮；`.chat-composer` 容器支持 `dragover` / `drop`。
- 拖拽到输入框区域时添加拖拽高亮，释放后进入文件读取。
- 文件校验顺序：数量上限 → 类型 → 大小，超出均 toast 明确提示。
- 读取：
  - 文本/代码：`FileReader.readAsText`，截断到 20000 字符。
  - 图片：`readAsDataURL`。
  - docx：`arrayBuffer` 转 base64。
- 进度：`FileReader.onprogress` 更新 chips 内进度百分比；读取完成转为附件 chip。
- 取消：保存 `FileReader` 引用，删除 chip 或读取中点击取消时调用 `reader.abort()`。
- 附件 chips 展示在输入框上方，缩略图（图片）或文件名（文本/文档）+ 删除按钮。

### 4.4 发送与气泡

- `sendChatMessage` 读取 `state.chat.attachments`，构造 `{ content, attachments }` 提交。
- 发送成功后清空 `state.chat.attachments` 并重新渲染输入区。
- 用户消息气泡在正文下方展示附件 chips（图片缩略图 / 文件图标 + 文件名），不支持的数据不注入 DOM。

## 5. 后端设计

### 5.1 请求模型

`ChatMessageRequest` 新增：

```text
attachments: list[ChatAttachmentPayload] = Field(default_factory=list, max_length=5)
```

`ChatAttachmentPayload`：

```text
name: str 1–200
kind: enum [text, image, document]
size: int ge=0 le=5*1024*1024
text: str | None ≤20000（kind=text 必填）
data_url: str | None（kind=image 必填，data:image/ 前缀，≤7MB）
file_base64: str | None（kind=document 必填，≤7MB）
```

### 5.2 存储

- `chat_messages` 表新增 `attachments_json TEXT NOT NULL DEFAULT '[]'`。
- 在 `_ensureColumns` 中为历史库补列。
- `addChatMessage` 新增 `attachments: list | None` 参数并写入。
- `_toChatMessage` 返回 `attachments`。
- `ChatMessage` 模型新增 `attachments: list[ChatAttachmentMeta] = []`。

### 5.3 接口

`POST /api/v1/sessions/{session_id}/messages` 保持响应结构不变；附件随消息写入并可通过 `GET .../messages` 返回。

## 6. 测试计划

### 前端

- 语音按钮：能力检测静态测试；支持时不渲染禁用、不支持时渲染禁用与提示。
- 附件类型与大小判定函数单测。
- 附件 chips 渲染：文本/图片/docx 三类、删除按钮。
- 拖拽高亮与 drop 处理的静态测试。
- 发送请求体包含 attachments 的静态测试。

### 后端

- `ChatMessageRequest` 附件校验：超 5 个、超大小、kind 与字段不匹配、非法 data_url 前缀。
- 消息写入附件后 `listChatMessages` 能返回附件。
- 历史库补列后写入附件不报错。
- `SpeechService` 用 `httpx.MockTransport` 覆盖：成功取 `choices[0].message.content`、401 鉴权失败、403/`Arrearage` 欠费、空文本、音频过短；额度用尽自动切换备用模型。
- 本地流式识别：用假识别器验证增量 `partial` 递增、重复文本不重发、`stop` 后必关闭、模型异常返回可读错误、非法 base64 帧被丢弃。
- 云端流式识别：验证会话声明 `pcm` + 16000Hz + `server_vad`、欠费错误帧映射为中文提示。
- `POST /api/v1/speech/transcriptions` 接口层：成功、非 WAV 400、非法 base64 400、缺幂等键 400、未配置 503。
- `WS /api/v1/speech/stream`：未配置时回错误帧；上游 `partial`/`final` 事件正确转发；会话声明 `pcm` + 16000Hz + `server_vad`；音频帧与 `commit` 正确上行。

## 7. 验收标准

1. Chrome/Edge 点击语音按钮可录音，说话过程中输入框实时出现文字（不等结束才一次性输出）；权限拒绝给出提示。
2. 不支持语音的浏览器中按钮禁用且有提示。
3. 工作台与「问 AI」两个输入框的语音按钮行为一致。
4. 点击附件选择文件后显示 chip 与进度；超类型/超大小给出提示；可删除和取消。
5. 拖拽文件到输入框可添加附件。
6. 发送消息后，附件随消息保存并在用户气泡展示；刷新后仍可见。
7. 窄屏与移动端按钮不溢出、不遮挡输入区。
8. 后端全量 pytest 与前端 node --test 全部通过。
