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
- 语音识别的服务端转写。
- 修改现有任务创建、问答、收藏逻辑。

## 4. 前端设计

### 4.1 状态

`state.chat` 新增：

```text
attachments: []
voice: { supported, listening, error }
```

附件对象：

```text
{ name, kind: "text" | "image" | "document", size, text? | dataUrl? | fileBase64? }
```

### 4.2 语音识别

- 按钮位于 `chat-composer-foot` 左侧，图标风格与现有按钮一致。
- 能力检测：存在 `window.SpeechRecognition || window.webkitSpeechRecognition` 且为 http(s) 页面时可用。
- 状态：
  - `idle`：点击启动
  - `listening`：录音中，按钮高亮并显示“录音中”
  - `recognizing`：识别中，输入框实时显示中间结果
  - `done`：识别完成，最终结果追加到输入框
  - `error`：失败提示，不写入结果
- 结果处理：
  - `interimResults` 实时回填到输入框末尾，不打断手动编辑的稳定性（连续识别期间允许用户继续输入，最终结果追加）。
  - 最终结果按需加空格追加到现有文本末尾。
- 异常处理：
  - `not-allowed`：toast“麦克风权限被拒绝，请在浏览器设置中允许”
  - `no-speech`：toast“未检测到语音”
  - `network` / `aborted` / `audio-capture`：toast 对应说明
  - 10 秒无结果自动停止并提示“语音识别超时”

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

## 7. 验收标准

1. Chrome/Edge 点击语音按钮可录音并回填文本；权限拒绝/无语音/超时给出提示。
2. 不支持语音的浏览器中按钮禁用且有提示。
3. 点击附件选择文件后显示 chip 与进度；超类型/超大小给出提示；可删除和取消。
4. 拖拽文件到输入框可添加附件。
5. 发送消息后，附件随消息保存并在用户气泡展示；刷新后仍可见。
6. 窄屏与移动端按钮不溢出、不遮挡输入区。
7. 后端全量 pytest 与前端 node --test 全部通过。
