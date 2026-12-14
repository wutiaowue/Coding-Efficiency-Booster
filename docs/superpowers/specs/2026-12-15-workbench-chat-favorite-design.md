# 工作台对话收藏项目设计

- 日期：2026-12-15
- 状态：设计已确认，待实现计划
- 涉及模块：工作台对话、我的收藏、前端对话流同步
- 依据：现有 `WorkbenchChatService`、`POST /api/v1/sessions/{session_id}/messages`、`project_favorites` 表与「我的收藏」前端实现

## 1. 目标

允许用户在工作台输入框用自然语言让助手收藏或取消收藏指定项目，例如：

- “帮我收藏 pallets/click”
- “收藏这个项目”（当前会话存在任务或草稿仓库时）
- “取消收藏 https://github.com/pallets/click”

收藏操作必须是轻量操作：不创建任务，不进入 Planner、Docker、diff、验证、审查流水线。

## 2. 已确认决策

1. 采用**轻量收藏操作**，不进入代码任务流水线。
2. 采用**LLM 自然语言识别**，由现有工作台意图识别器判断收藏意图并提取仓库。
3. 用户只说“收藏这个项目”且没有给出仓库时，回退到当前会话最近任务仓库或草稿仓库；仍无仓库时返回明确错误。
4. 所有消息先做 LLM 意图分类；首条消息也参与分类，LLM 失败时降级为当前 `new_task` 行为。
5. 因为使用 LLM 分类，响应时间取决于模型调用；只保证不走代码任务流水线，不承诺 100ms。

## 3. 范围

### 3.1 本次包含

- 扩展工作台意图分类，新增 `favorite_add` 与 `favorite_remove`。
- 收藏意图直接调用现有 `SqliteStore.addFavorite` / `removeFavorite`。
- 对话中记录用户消息与助手确认消息。
- 前端根据响应意图刷新「我的收藏」列表、项目展示历史星标与项目推荐星标。
- 补充后端服务测试、API 测试与前端静态/渲染测试。
- 同步更新 API 设计文档与 OpenAPI 中的意图说明。

### 3.2 本次不包含

- 新增收藏专用 HTTP 接口。
- 修改 `project_favorites` 表结构。
- 会话收藏、任务收藏或对话线程收藏。
- 固定指令快捷按钮或前端关键词拦截。
- 改变现有代码任务的 Planner / Docker / 审查流程。

## 4. 架构与数据流

入口仍是 `POST /api/v1/sessions/{session_id}/messages`，由 `WorkbenchChatService.sendMessage` 处理。

处理顺序：

1. 校验文本非空且不超过 2000 字；校验会话存在。
2. 不再按“无历史即 new_task”直接短路；所有消息都调用意图分类器。
3. 意图分类器输出：
   - `intent`：`question` / `new_task` / `favorite_add` / `favorite_remove`
   - `reason`：一句话依据
   - `full_name`：可为空， owner/repo
   - `repo_url`：可为空， GitHub 仓库地址
4. 若 `intent` 为收藏类：
   - 解析仓库：`full_name` → `repo_url` → 文本中的 GitHub 链接或 owner/repo → 当前会话最近任务仓库 → 当前会话草稿仓库。
   - 校验解析结果必须是合法公开 GitHub 仓库标识。
   - 调用现有收藏 store 执行新增或删除。
   - 写入用户消息与助手确认消息。
   - 返回 `intent` 与 `task_id: null`。
5. 若 `intent` 为 `question`，沿用现有回答逻辑。
6. 若 `intent` 为 `new_task`，沿用现有任务创建逻辑。

LLM 分类失败处理：

- 对话历史为空：降级为 `new_task`，保持当前首条消息可直接发起任务的体验。
- 对话历史非空：保持当前 `CHAT_ROUTER_FAILED` 报错行为。

## 5. 仓库解析规则

复用现有 `extractRepoFromText`，并补充会话上下文回退：

1. 使用 LLM 返回的 `full_name`，按 `parseRepoInput` 规范化。
2. 使用 LLM 返回的 `repo_url`，按同一规则规范化。
3. 从用户文本提取 GitHub URL 或 owner/repo。
4. 使用 `lastSessionRepo(sessionId)` 获取会话最近任务仓库。
5. 使用当前会话 `draft.repo_url` 获取草稿仓库。

任何一步得到合法结果即停止。全部失败时返回 `422 VALIDATION_ERROR`，错误信息说明需要补充 owner/repo 或 GitHub 链接。

## 6. 接口与数据模型

### 6.1 HTTP 接口

不新增接口。扩展现有接口的意图取值说明。

`POST /api/v1/sessions/{session_id}/messages` 成功响应中：

- `data.intent` 新增 `favorite_add`、`favorite_remove`
- 收藏意图下 `data.task_id` 为 `null`
- `data.user_message` / `data.assistant_message` 返回新写入的对话消息

### 6.2 数据库

不新增表、不补列。

写入两张既有表：

- `chat_messages`
  - 用户消息 `kind = "user_favorite"`
  - 助手消息 `kind = "assistant_favorite"`
  - `intent` 写 `favorite_add` 或 `favorite_remove`
  - `task_id` 为 `null`
  - `meta_json` 保存 `full_name`、`repo_url`
- `project_favorites`
  - 由现有 `addFavorite` / `removeFavorite` 写入或删除

### 6.3 前端同步

`sendChatMessage` 收到 `data.intent` 为收藏类后：

1. 不把 `task_id` 加入 `expandedTaskIds`。
2. 不打开任务流。
3. 调用 `loadFavorites({ refresh: true })` 刷新收藏状态。
4. `loadFavorites` 内部继续刷新项目展示历史与项目推荐的星标状态。
5. 助手确认消息通过现有对话渲染链路显示。

## 7. 业务规则与错误处理

| 场景 | 行为 |
|---|---|
| 收藏成功 | 写入或更新 `project_favorites`，助手回复“已收藏 owner/repo” |
| 重复收藏 | 复用现有 upsert 语义，返回成功，助手回复“已收藏 owner/repo” |
| 取消收藏成功 | 删除记录，助手回复“已取消收藏 owner/repo” |
| 取消未收藏项目 | 返回成功但不删除，助手回复“该项目未收藏，无需取消” |
| 未识别到有效仓库 | 返回 `422 VALIDATION_ERROR`，不创建任务、不写助手确认消息 |
| LLM 分类失败且无历史 | 降级为 `new_task` |
| LLM 分类失败且已有历史 | 返回现有 `CHAT_ROUTER_FAILED` 错误 |
| 收藏写库失败 | 抛出统一 500 错误；不伪装为成功 |

## 8. 测试计划

### 8.1 后端服务测试

- mock LLM 返回 `favorite_add`，验证不调用 `TaskManager.createTask`，收藏表新增记录。
- mock LLM 返回 `favorite_remove`，验证收藏表删除记录。
- 收藏消息写入两条 `chat_messages`，`kind` 与 `intent` 正确，`task_id` 为空。
- 用户只说“收藏这个项目”时，回退到最近任务仓库。
- 非法仓库返回 `422 VALIDATION_ERROR`。
- 取消未收藏项目返回成功提示且不抛 404。
- LLM 分类失败且无历史时降级为 `new_task`。

### 8.2 API 测试

- 通过 `POST /sessions/{id}/messages` 触发收藏意图，返回 200/201 语义由消息接口统一为 200，`intent` 为 `favorite_add`。
- 再通过同一接口触发取消收藏，验证收藏列表为空。

### 8.3 前端测试

- 静态校验 `sendChatMessage` 在收藏意图下调用 `loadFavorites({ refresh: true })`。
- 静态校验收藏意图不会加入 `expandedTaskIds`。
- 渲染测试确认 `user_favorite` / `assistant_favorite` 能走现有回答气泡渲染，不产生空内容。

## 9. 验收标准

1. 在工作台输入“帮我收藏 pallets/click”，助手回复已收藏；「我的收藏」出现该卡片。
2. 输入“收藏这个项目”，当前会话有任务或草稿仓库时，助手收藏该仓库；无仓库时明确提示补充。
3. 输入“取消收藏 pallets/click”，助手回复已取消收藏；「我的收藏」移除该卡片。
4. 全流程不创建新 Task，不出现任务阶段、diff、验证或审查气泡。
5. 刷新页面后，对话中的收藏确认消息与收藏列表均保留。
6. 后端全量 pytest 与前端 node --test 全部通过。
7. OpenAPI 与 `03.API接口设计.md` 中意图取值说明与实现一致。

## 10. 风险

- LLM 误判普通任务为收藏：通过明确 prompt、输出字段约束、仓库合法性校验和失败降级降低风险。
- 首次任务消息增加 LLM 调用：保留失败降级为 `new_task`，避免阻断原有任务入口。
- 自然语言识别不满足严格 100ms：已在需求确认中接受该性能边界。
