# 工作台会话历史与输入区固定布局设计

- 日期：2026-12-15
- 状态：设计已确认，待实现计划
- 涉及模块：工作台会话列表、工作台对话流、会话摘要 API、工作台布局样式
- 依据：用户截图反馈、`renderSessionList`、`listSessions`、`WorkbenchChatService`、工作台 CSS

## 1. 问题

1. 用户在工作台发送收藏指令后，左侧会话历史没有出现对应会话。
2. 对话内容较短时，需求输入框紧跟消息下方，没有固定在可视区域底部。

## 2. 根因

1. 收藏是轻量操作，不创建 Task；`renderSessionList` 只显示 `task_count > 0` 的会话，因此只有收藏对话、没有任务的会话被隐藏。
2. `.chat-composer-host` 使用 `position: sticky; bottom: 0`。sticky 仅当内容超过滚动视口且元素将滚出视口时吸附；短对话没有滚动空间，所以输入区停在消息下方。
3. 收藏会话创建后标题仍为“新会话”，因为现有标题只在 `addTask` 时由任务需求生成。

## 3. 已确认决策

1. 有对话消息但无任务的会话也要显示在历史列表中。
2. 会话摘要新增真实 `chat_message_count`，不伪造 `task_count`。
3. 收藏会话标题由 LLM 生成；触达时机为首条消息成功后同步生成。
4. 标题生成失败或结果为空时，回退到首条消息前 24 字。
5. 正常任务会话继续沿用“首任务需求前 24 字”，不增加额外 LLM 调用。
6. 工作台采用“消息区独立滚动 + 输入区固定在底部”的全高 flex 布局。
7. 窄屏保持单列，会话面板在上，消息区与输入区在下，输入区仍位于底部。

## 4. 范围

### 4.1 本次包含

- `listSessions` 返回 `chat_message_count`。
- `SessionSummary` OpenAPI schema 与 API 文档同步新增字段。
- 前端会话列表显示条件改为“有任务或有对话消息”。
- “新建会话”只复用 `task_count === 0 && chat_message_count === 0` 的会话，避免误选已有收藏对话的会话。
- 收藏会话首条消息成功后生成 LLM 标题并写回 `sessions.title`。
- 工作台全高 flex 布局调整。
- 滚动目标从整页/主内容区改为 `#tasksHost`。
- 补充后端、前端测试与文档更新。

### 4.2 本次不包含

- 修改任务标题生成规则。
- 修改会话置顶、搜索、折叠或删除逻辑。
- 修改收藏接口与收藏表结构。
- 把无任务会话伪装成任务会话。

## 5. 会话历史数据模型

`listSessions` 查询新增子查询：

```sql
(SELECT COUNT(*) FROM chat_messages cm WHERE cm.session_id = s.id) AS chat_message_count
```

返回摘要新增：

```json
{
  "id": "sess_...",
  "title": "帮我收藏 pallets/click",
  "task_count": 0,
  "chat_message_count": 2,
  "last_task_status": null,
  "running_task_id": null
}
```

`SessionSummary` 模型新增 `chat_message_count: int`。该字段只读，不由前端写入。

前端 `renderSessionList` 的可见条件：

```text
task_count > 0 || chat_message_count > 0
```

空会话仍隐藏，避免“新建会话”按钮产生大量占位条目。

## 6. LLM 会话标题生成

触发条件：

- 意图为 `favorite_add` 或 `favorite_remove`；
- 该会话此前没有对话消息；
- 当前会话标题为“新会话”。

流程：

1. 收藏操作完成并写入用户消息、助手确认消息。
2. 调用轻量 LLM，根据首条用户消息生成不超过 24 字的简体中文标题。
3. 过滤换行和多余空白，截断到 24 字。
4. 调用现有 `setSessionTitle(sessionId, title)` 写回标题；该方法不修改 `updated_at`。
5. LLM 调用失败、返回空或格式异常时，使用首条消息前 24 字作为标题。
6. 标题生成失败不得让收藏操作失败，也不得改变 `sendMessage` 的响应。

正常 `new_task` 会话不调用该标题生成器，仍由 `addTask` 使用任务需求前 24 字命名。

## 7. 工作台布局

结构保持：

```text
.workbench-chat
├── .workbench-sessions
└── .workbench-chat-main
    ├── #tasksHost.chat-thread-host
    └── #inputHost.chat-composer-host
```

样式调整：

- `.workbench-chat`：占满内容区高度，`align-items: stretch`。
- `.workbench-chat-main`：全高 flex 列，`min-height: 0`。
- `.chat-thread-host`：`flex: 1; min-height: 0; overflow-y: auto`。
- `.chat-composer-host`：作为 flex 最后一项，`flex: 0 0 auto`，移除 sticky 依赖。
- 窄屏媒体查询中 `.workbench-chat` 单列，会话面板固定最大高度，主列仍全高 flex。

JS 调整：

- `getChatScrollTarget()` 优先返回 `#tasksHost`（当它存在且可滚动时），否则回退到 `#mainContent`。
- `scrollChatToBottom()`、`updateChatScrollButton()`、`renderTaskArea()` 继续使用统一滚动目标。
- 滚动监听新增 `#tasksHost`，继续监听 `#mainContent` 与 window 作为兜底。

## 8. 测试计划

### 8.1 后端

- `listSessions` 返回 `chat_message_count`，无消息为 0，有收藏对话为 2。
- `SessionSummary` 模型包含 `chat_message_count`。
- API 测试通过 `GET /sessions` 能看到只有收藏消息的任务数为 0、对话数为 2。
- 收藏首条消息成功后，会话标题由 mock LLM 返回值写回。
- LLM 标题生成失败时，标题回退为首条消息前 24 字。
- `new_task` 首条消息不调用标题生成 LLM。

### 8.2 前端

- `renderSessionList` 单测：有任务、有对话、空会话三类过滤结果正确。
- 静态校验工作台 CSS：`tasksHost` 使用 flex + overflow，composer 不再依赖 sticky。
- 静态校验 `getChatScrollTarget` 优先返回 `#tasksHost`。
- 全部既有前端测试无回归。

## 9. 验收标准

1. 在工作台发送收藏指令后，左侧会话历史出现该会话，且标题不是“新会话”。
2. 该会话 `task_count` 仍为 0，`chat_message_count` 大于 0，不伪造任务。
3. 点击该会话仍能恢复收藏对话。
4. 对话内容较短时，输入框位于可视区域底部；内容较长时，消息区内部滚动，输入框保持可见。
5. 从工作台切换到其他模块再切回，输入区位置正确。
6. 窄屏下布局不重叠、无横向溢出。
7. 后端全量 pytest 与前端 node --test 全部通过。

## 10. 风险

- LLM 标题生成增加首条收藏消息耗时：限制 maxTokens 并在失败时同步回退，避免失败阻塞。
- 有对话无任务会话进入历史后，列表条目变多：仍过滤真正空会话，并沿用 6 条折叠规则。
- 布局调整可能影响旧滚动逻辑：统一滚动目标并保留 `#mainContent` / window 兜底。
