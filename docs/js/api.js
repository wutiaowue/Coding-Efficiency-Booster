/**
 * 静态演示版 API（仅 docs/ 演示站使用）
 *
 * 接口名称、参数与响应结构都与真实后端保持一致，但数据全部来自浏览器内存中的
 * 模拟运行时 demo-runtime.js 与本文件的演示数据，不发起任何网络请求。
 * 因此演示站可以部署到任意静态托管（GitHub Pages / Cloudflare Workers）。
 */
import {
  createSession as createSessionRecord,
  createTaskRecord,
  deleteSession as deleteSessionRecord,
  getSessionDetail,
  getTask as getTaskRecord,
  listSessions as listSessionRecords,
  nowIso,
  rerunTaskRecord,
  runningTaskRef,
  saveDraft as saveDraftRecord,
  stopTaskRecord,
} from "./demo-runtime.js";

const LATENCY = 90;

export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function delay(ms = LATENCY) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function envelope(data) {
  return { data, trace_id: `trc_demo_${Math.random().toString(16).slice(2, 12)}` };
}

function clone(value) {
  return value === undefined ? value : JSON.parse(JSON.stringify(value));
}

/* ---------------- 内存状态：设置 / 收藏 / 项目总结 / 对话 / 附件 ---------------- */

const settingsState = {
  max_retry_rounds: 3,
  max_context_files: 20,
  clone_timeout_sec: 120,
  container_timeout_sec: 300,
  task_timeout_sec: 900,
};

const favoritesState = [
  {
    id: "fav_demo_1",
    kind: "project",
    full_name: "pallets/flask",
    repo_url: "https://github.com/pallets/flask",
    description: "轻量级 Python Web 框架，提供路由、模板与请求上下文等核心能力。",
    tagline: "轻量级 Python Web 框架，提供路由、模板与请求上下文等核心能力。",
    language: "Python",
    stars: 68234,
    avatar_url: "",
    created_at: "2026-12-15T11:20:00Z",
  },
  {
    id: "fav_demo_2",
    kind: "project",
    full_name: "langchain-ai/langchain",
    repo_url: "https://github.com/langchain-ai/langchain",
    description: "构建基于大语言模型应用的开发框架，提供链式调用、工具与检索能力。",
    tagline: "构建基于大语言模型应用的开发框架，提供链式调用、工具与检索能力。",
    language: "Python",
    stars: 95210,
    avatar_url: "",
    created_at: "2026-12-14T09:05:00Z",
  },
];

const projectSummaries = [
  {
    id: "psum_demo_1",
    full_name: "pallets/click",
    repo_url: "https://github.com/pallets/click",
    display_name: "pallets/click",
    description: "命令行界面构建工具，用装饰器方式快速定义命令、参数与帮助信息。",
    language: "Python",
    license: { spdx_id: "BSD-3-Clause", name: "BSD 3-Clause License" },
    stars: 15620,
    forks: 1420,
    open_issues: 42,
    branches: { count: 4, default_branch: "main", approximate: false },
    updated_at: "2026-12-15T08:30:00Z",
    pushed_at: "2026-12-15T08:30:00Z",
    fetched_at: "2026-12-15T08:31:12Z",
    summary_source: "llm",
    pinned: false,
    created_at: "2026-12-15T08:30:00Z",
    summary: [
      "## 项目概况",
      "Click 是 Python 生态中广泛使用的命令行框架，通过装饰器把普通函数转换为带参数解析、帮助输出与子命令能力的 CLI。",
      "## 工作流程",
      "定义命令函数 → 用 option/argument 装饰器声明参数 → 组装为 group 或独立命令 → 由框架负责解析与错误提示。",
      "## 主要功能",
      "- 装饰器式命令定义",
      "- 自动生成帮助文档",
      "- 子命令与命令组",
      "- 参数类型校验与提示",
      "- 可测试的命令调用方式",
      "## 技术与运行方式",
      "纯 Python 实现，无第三方运行时依赖；测试使用 pytest，通过 CliRunner 捕获命令输出。",
      "## 主要限制与注意事项",
      "不内置交互式 TUI；复杂参数补全需额外集成 shell 补全脚本。",
    ].join("\n"),
  },
  {
    id: "psum_demo_2",
    full_name: "wutiaowue/multi-source-research-assistant",
    repo_url: "https://github.com/wutiaowue/multi-source-research-assistant",
    display_name: "multi-source-research-assistant",
    description: "多源检索与研究报告生成工具，聚合搜索结果并输出结构化摘要。",
    language: "Python",
    license: { spdx_id: "MIT", name: "MIT License" },
    stars: 128,
    forks: 12,
    open_issues: 3,
    branches: { count: 2, default_branch: "main", approximate: false },
    updated_at: "2026-12-13T15:42:00Z",
    pushed_at: "2026-12-13T15:40:00Z",
    fetched_at: "2026-12-13T15:43:05Z",
    summary_source: "llm",
    pinned: true,
    created_at: "2026-12-13T15:42:00Z",
    summary: [
      "## 项目概况",
      "面向复杂主题的研究助手，把多个检索源的结果聚合、去重并整理为带引用来源的结构化报告。",
      "## 工作流程",
      "解析问题 → 并发调用多个检索源 → 结果去重与排序 → 按主题聚类 → 生成带引用的报告。",
      "## 主要功能",
      "- 多检索源并发",
      "- 结果去重与相关性排序",
      "- 引用来源可追溯",
      "- 结构化报告输出",
      "## 技术与运行方式",
      "Python + FastAPI，检索层通过适配器接入不同搜索服务，便于替换与扩展。",
      "## 主要限制与注意事项",
      "检索质量受上游服务限制；长报告需要分段生成以控制上下文长度。",
    ].join("\n"),
  },
];

const aiConversations = [
  {
    id: "aiconv_demo_1",
    repo: "pallets/click",
    title: "Click 的参数解析流程是怎样的",
    message_count: 4,
    updated_at: "2026-12-15T16:20:00Z",
  },
  {
    id: "aiconv_demo_2",
    repo: "wutiaowue/multi-source-research-assistant",
    title: "这个项目的检索结果如何去重",
    message_count: 2,
    updated_at: "2026-12-14T10:11:00Z",
  },
];

const aiHistory = new Map();

const sessionMessages = new Map();
const attachments = new Map();

/**
 * 种子会话的对话记录：与 demo-runtime.js 的 seed 任务一一对应，
 * 否则进入工作台时左侧有历史任务、右侧却只剩欢迎空态。
 */
function seedSessionMessages() {
  const sessionId = "sess_demo";
  const rows = [
    {
      role: "user",
      kind: "user_task",
      content:
        "新增一个公开函数 signature_matches(a, b)，使用 hmac.compare_digest 实现常量时间比较，并在 tests 中补充覆盖相等与不相等场景的单元测试。",
      created_at: "2026-12-15T15:12:00Z",
    },
    {
      role: "assistant",
      kind: "assistant_task",
      task_id: "task_demo_modify",
      task_type: "code_change",
      status: "done",
      content: "已按需求完成改动：新增 signature_matches 并补充单元测试，容器验证通过。",
      created_at: "2026-12-15T15:13:05Z",
    },
    {
      role: "user",
      kind: "user_task",
      content:
        "请只审查 itsdangerous 的签名校验实现，指出可能的安全问题并给出改进建议，不要修改任何代码。",
      created_at: "2026-12-15T15:18:00Z",
    },
    {
      role: "assistant",
      kind: "assistant_task",
      task_id: "task_demo_readonly",
      task_type: "read_only",
      status: "done",
      content: "只读审查已完成，共给出 6 条风险点，未修改任何代码。",
      created_at: "2026-12-15T15:18:42Z",
    },
  ];
  sessionMessages.set(
    sessionId,
    rows.map((row, index) => ({
      id: `msg_demo_${index + 1}`,
      session_id: sessionId,
      attachments: [],
      ...row,
    })),
  );
}

seedSessionMessages();

/* ---------------- 演示用仓库概况 ---------------- */

/** 演示仓库档案：按仓库名给出不同的简介与指标，避免所有仓库显示同一份数据 */
const REPO_PROFILES = {
  "pallets/click": {
    description: "命令行界面构建工具，用装饰器方式快速定义命令、参数与帮助信息。",
    language: "Python",
    license: { spdx_id: "BSD-3-Clause", name: "BSD 3-Clause License" },
    stars: 15620,
    forks: 1420,
    watchers: 380,
    open_issues: 42,
    topics: ["python", "cli", "command-line"],
    summary: [
      "## 项目概况",
      "Click 是 Python 生态中广泛使用的命令行框架，通过装饰器把普通函数转换为带参数解析、帮助输出与子命令能力的 CLI。",
      "## 工作流程",
      "定义命令函数 → 用 option/argument 装饰器声明参数 → 组装为 group 或独立命令 → 由框架负责解析与错误提示。",
      "## 主要功能",
      "- 装饰器式命令定义",
      "- 自动生成帮助文档",
      "- 子命令与命令组",
      "- 参数类型校验与提示",
      "- 可测试的命令调用方式",
      "## 技术与运行方式",
      "纯 Python 实现，无第三方运行时依赖；测试使用 pytest，通过 CliRunner 捕获命令输出。",
      "## 主要限制与注意事项",
      "不内置交互式 TUI；复杂参数补全需额外集成 shell 补全脚本。",
    ].join("\n"),
  },
  "pallets/flask": {
    description: "轻量级 Python Web 框架，提供路由、模板与请求上下文等核心能力。",
    language: "Python",
    license: { spdx_id: "BSD-3-Clause", name: "BSD 3-Clause License" },
    stars: 68234,
    forks: 15240,
    watchers: 2100,
    open_issues: 12,
    topics: ["python", "web", "framework"],
    summary: [
      "## 项目概况",
      "Flask 是轻量级 Python Web 框架，核心保持精简，通过扩展提供数据库、表单与鉴权等能力。",
      "## 工作流程",
      "创建应用实例 → 注册路由与视图 → 请求进入时匹配路由 → 调用视图并返回响应。",
      "## 主要功能",
      "- 基于装饰器的路由注册",
      "- Jinja2 模板渲染",
      "- 请求上下文与应用上下文",
      "- 蓝图拆分大型应用",
      "## 技术与运行方式",
      "纯 Python 实现，依赖 Werkzeug 与 Jinja2；测试使用 pytest。",
      "## 主要限制与注意事项",
      "默认不含 ORM 与后台管理；大型项目需自行组织蓝图与扩展。",
    ].join("\n"),
  },
  "langchain-ai/langchain": {
    description: "构建基于大语言模型应用的开发框架，提供链式调用、工具与检索能力。",
    language: "Python",
    license: { spdx_id: "MIT", name: "MIT License" },
    stars: 95210,
    forks: 15420,
    watchers: 1200,
    open_issues: 320,
    topics: ["llm", "framework", "ai"],
    summary: [
      "## 项目概况",
      "LangChain 把大语言模型调用、提示词、工具与检索统一为可组合的抽象，便于构建多步推理应用。",
      "## 工作流程",
      "定义提示模板 → 绑定模型与工具 → 组装为链或智能体 → 执行并解析结构化输出。",
      "## 主要功能",
      "- 链式调用组合",
      "- 工具与函数调用",
      "- 向量检索集成",
      "- 对话记忆管理",
      "## 技术与运行方式",
      "Python 为主，配套 JavaScript 实现；模型接入层支持多种厂商的 OpenAI 兼容接口。",
      "## 主要限制与注意事项",
      "抽象层较多，简单场景可能过重；版本迭代快，升级需留意破坏性变更。",
    ].join("\n"),
  },
  "significant-gravitas/autogpt": {
    description: "自主智能体框架，通过任务拆解与工具调用自动完成复杂目标。",
    language: "Python",
    license: { spdx_id: "MIT", name: "MIT License" },
    stars: 168240,
    forks: 43210,
    watchers: 2400,
    open_issues: 180,
    topics: ["ai", "agents", "automation"],
    summary: [
      "## 项目概况",
      "AutoGPT 把大语言模型包装为可自主规划、调用工具并迭代修正的智能体，是早期自主智能体方向的代表项目。",
      "## 工作流程",
      "接收目标 → 拆解为可执行子任务 → 选择并调用工具 → 观察结果 → 修正计划并继续，直到目标完成或达到步数上限。",
      "## 主要功能",
      "- 目标自动拆解",
      "- 工具与插件调用",
      "- 长期记忆与向量存储",
      "- 前端可视化任务进度",
      "## 技术与运行方式",
      "Python 后端配合前端界面，依赖向量数据库保存记忆，模型接入支持 OpenAI 兼容接口。",
      "## 主要限制与注意事项",
      "自主循环成本较高，需设置步数与预算上限；开放工具调用存在安全风险，建议在隔离环境运行。",
    ].join("\n"),
  },
  "browser-use/browser-use": {
    description: "让大语言模型直接操作浏览器的自动化框架，支持多步任务执行。",
    language: "Python",
    license: { spdx_id: "MIT", name: "MIT License" },
    stars: 42380,
    forks: 4120,
    watchers: 320,
    open_issues: 96,
    topics: ["automation", "llm", "browser"],
    summary: [
      "## 项目概况",
      "browser-use 把网页元素抽象为大模型可理解的表示，让模型通过点击、输入与滚动完成浏览器操作任务。",
      "## 工作流程",
      "解析当前页面结构 → 交给模型选择下一步动作 → 执行动作并等待页面更新 → 循环直到任务完成。",
      "## 主要功能",
      "- 页面元素结构化抽取",
      "- 多步任务循环执行",
      "- 截图与 DOM 双通道输入",
      "- 与主流模型接口适配",
      "## 技术与运行方式",
      "Python 实现，通过浏览器自动化驱动真实浏览器实例；模型侧需配置可用的接口与密钥。",
      "## 主要限制与注意事项",
      "对复杂动态页面稳定性有限；真实操作会产生外部副作用，建议在测试账号与沙箱环境使用。",
    ].join("\n"),
  },
  "tiangolo/fastapi": {
    description: "现代高性能 Python Web 框架，基于类型注解自动生成接口文档。",
    language: "Python",
    license: { spdx_id: "MIT", name: "MIT License" },
    stars: 82460,
    forks: 7120,
    watchers: 940,
    open_issues: 620,
    topics: ["python", "web", "api"],
    summary: [
      "## 项目概况",
      "FastAPI 基于 Starlette 与 Pydantic，用类型注解同时完成参数校验、序列化与 OpenAPI 文档生成。",
      "## 工作流程",
      "定义路径操作函数与 Pydantic 模型 → 框架解析请求并校验参数 → 注入依赖 → 执行函数并序列化响应。",
      "## 主要功能",
      "- 类型注解驱动的参数校验",
      "- 自动生成 OpenAPI 与交互文档",
      "- 依赖注入机制",
      "- 原生异步支持",
      "## 技术与运行方式",
      "纯 Python 实现，ASGI 服务运行；测试使用 pytest 与 TestClient。",
      "## 主要限制与注意事项",
      "异步代码中误用同步阻塞调用会拖慢事件循环；大型项目需自行规划分层与依赖组织。",
    ].join("\n"),
  },
  "psf/requests": {
    description: "简洁易用的 Python HTTP 客户端库，广泛用于接口调用与爬取。",
    language: "Python",
    license: { spdx_id: "Apache-2.0", name: "Apache License 2.0" },
    stars: 52480,
    forks: 9340,
    watchers: 1480,
    open_issues: 240,
    topics: ["http", "client", "python"],
    summary: [
      "## 项目概况",
      "Requests 以极简的 API 封装 HTTP 通信细节，把会话、编码、重定向与认证等常见需求收敛为少量方法。",
      "## 工作流程",
      "构造请求方法与地址 → 传入参数与请求头 → 发起请求并自动处理重定向与编码 → 返回响应对象。",
      "## 主要功能",
      "- 会话复用连接",
      "- 自动处理重定向与编码",
      "- 多种认证方式",
      "- 文件上传与流式下载",
      "## 技术与运行方式",
      "纯 Python 实现，依赖 urllib3 与 certifi；测试使用 pytest。",
      "## 主要限制与注意事项",
      "默认同步阻塞，不适合高并发异步场景；维护模式以稳定为主，新特性引入较谨慎。",
    ].join("\n"),
  },
};

const DEFAULT_PROFILE = {
  description: "公开开源项目，演示模式下展示模拟的仓库元数据与项目总结。",
  language: "Python",
  license: { spdx_id: "MIT", name: "MIT License" },
  stars: 1280,
  forks: 96,
  watchers: 24,
  open_issues: 5,
  topics: ["demo"],
  summary: [
    "## 项目概况",
    "这是演示模式下生成的模拟项目总结，用于展示「项目展示」模块的完整界面。",
    "## 工作流程",
    "读取仓库元数据 → 解析 README 与目录结构 → 生成结构化总结 → 写入历史记录。",
    "## 主要功能",
    "- 仓库元数据展示",
    "- 中文项目总结",
    "- 历史记录回看",
    "- 收藏与置顶",
    "## 技术与运行方式",
    "演示数据由浏览器内存生成，不访问真实仓库。",
    "## 主要限制与注意事项",
    "演示模式下所有内容均为模拟数据，真实分析需在本地启动服务。",
  ].join("\n"),
};

function normalizeRepoName(repoUrl) {
  return (
    String(repoUrl || "")
      .replace(/^https?:\/\/github\.com\//i, "")
      .replace(/\.git$/i, "")
      .replace(/^\/+|\/+$/g, "") || "pallets/click"
  );
}

function buildRepoOverview(repoUrl) {
  const fullName = normalizeRepoName(repoUrl);
  const profile = REPO_PROFILES[fullName.toLowerCase()] || DEFAULT_PROFILE;
  return {
    full_name: fullName,
    html_url: `https://github.com/${fullName}`,
    description: profile.description,
    language: profile.language,
    // 组件读取 license.spdx_id / license.name
    license: profile.license,
    stars: profile.stars,
    forks: profile.forks,
    watchers: profile.watchers,
    open_issues: profile.open_issues,
    // 组件读取 branches.count / branches.default_branch / branches.approximate
    branches: { count: 4, default_branch: "main", approximate: false },
    default_branch: "main",
    archived: false,
    updated_at: "2026-12-15T08:30:00Z",
    pushed_at: "2026-12-15T08:30:00Z",
    topics: profile.topics,
    // 组件按 `## 章节` 解析字符串，这里必须是字符串而非对象
    summary: profile.summary,
    summary_source: "llm",
    cached: false,
    fetched_at: nowIso(),
  };
}

/* ---------------- API ---------------- */

export const api = {
  getHealth: async () => {
    await delay();
    return envelope({ status: "ok", mode: "demo" });
  },

  getSystemStatus: async () => {
    await delay();
    const now = nowIso();
    return envelope({
      docker: { status: "available", message: null },
      deepseek: { status: "configured", message: null },
      running_task: runningTaskRef(),
      checked_at: now,
      server_time: now,
      version: "0.1.0-demo",
    });
  },

  getSettings: async () => {
    await delay();
    return envelope({ ...settingsState });
  },

  updateSettings: async (partial) => {
    await delay();
    Object.assign(settingsState, partial || {});
    return envelope({ ...settingsState });
  },

  listSessions: async (query = "") => {
    await delay();
    return { data: listSessionRecords(query), trace_id: "trc_demo_list" };
  },

  createSession: async () => {
    await delay();
    return envelope(createSessionRecord());
  },

  getSession: async (sessionId) => {
    await delay();
    const detail = getSessionDetail(sessionId);
    if (!detail) throw new ApiError(404, "SESSION_NOT_FOUND", "会话不存在或已被删除", null);
    return envelope(detail);
  },

  listSessionMessages: async (sessionId) => {
    await delay();
    if (!getSessionDetail(sessionId)) {
      throw new ApiError(404, "SESSION_NOT_FOUND", "会话不存在或已被删除", null);
    }
    return envelope(clone(sessionMessages.get(sessionId) || []));
  },

  sendSessionMessage: async (sessionId, content, attachmentList = [], attachmentIds = []) => {
    await delay(160);
    const detail = getSessionDetail(sessionId);
    if (!detail) throw new ApiError(404, "SESSION_NOT_FOUND", "会话不存在或已被删除", null);
    const list = sessionMessages.get(sessionId) || [];
    const now = nowIso();
    list.push({
      id: `msg_${Date.now()}_${list.length}`,
      role: "user",
      content,
      attachments: clone(attachmentList),
      attachment_ids: clone(attachmentIds),
      created_at: now,
    });
    // 演示：识别「收藏 / 取消收藏」这类轻量意图，直接返回意图标记
    const text = String(content || "");
    let intent = null;
    if (/收藏/.test(text) && !/取消/.test(text)) intent = "favorite_add";
    else if (/取消收藏/.test(text)) intent = "favorite_remove";

    // 其余消息按「代码修改任务」演示：创建任务并返回 task_id
    let taskId = null;
    if (!intent) {
      if (runningTaskRef()) {
        throw new ApiError(429, "TASK_LIMIT", "当前已有任务在运行，请等待结束或先停止", null);
      }
      const repoMatch = text.match(/github\.com\/([\w.-]+\/[\w.-]+)/i);
      const repoUrl = repoMatch ? `https://github.com/${repoMatch[1]}` : "https://github.com/pallets/click";
      const task = createTaskRecord(sessionId, repoUrl, text);
      taskId = task.id;
      list.push({
        id: `msg_${Date.now()}_${list.length}`,
        role: "assistant",
        kind: "assistant_task",
        task_id: task.id,
        content: "",
        created_at: nowIso(),
      });
    }
    sessionMessages.set(sessionId, list);
    return envelope({ intent, task_id: taskId, message_id: list[list.length - 1].id });
  },

  uploadAttachment: async (name, contentBase64, sessionId = null) => {
    await delay(140);
    const id = `att_${Date.now()}_${Math.random().toString(16).slice(2, 8)}`;
    const record = {
      id,
      name,
      session_id: sessionId,
      kind: /\.(png|jpe?g|webp|gif)$/i.test(name) ? "image" : "document",
      size: Math.round((String(contentBase64 || "").length * 3) / 4),
      created_at: nowIso(),
    };
    attachments.set(id, record);
    return envelope(record);
  },

  getAttachment: async (attachmentId) => {
    await delay();
    const record = attachments.get(attachmentId);
    if (!record) throw new ApiError(404, "ATTACHMENT_NOT_FOUND", "附件不存在", null);
    return envelope(clone(record));
  },

  transcribeSpeech: async () => {
    await delay(200);
    return envelope({ text: "（演示模式）语音转写结果占位" });
  },

  setSessionPinned: async (sessionId, pinned) => {
    await delay();
    const detail = getSessionDetail(sessionId);
    if (!detail) throw new ApiError(404, "SESSION_NOT_FOUND", "会话不存在或已被删除", null);
    detail.pinned = Boolean(pinned);
    return envelope(detail);
  },

  renameSession: async (sessionId, title) => {
    await delay();
    const detail = getSessionDetail(sessionId);
    if (!detail) throw new ApiError(404, "SESSION_NOT_FOUND", "会话不存在或已被删除", null);
    detail.title = title;
    return envelope(detail);
  },

  deleteSession: async (sessionId) => {
    await delay();
    deleteSessionRecord(sessionId);
    sessionMessages.delete(sessionId);
    return null;
  },

  saveDraft: async (sessionId, draft) => {
    await delay();
    const saved = saveDraftRecord(sessionId, draft);
    if (!saved) throw new ApiError(404, "SESSION_NOT_FOUND", "会话不存在或已被删除", null);
    return envelope(saved);
  },

  createTask: async (sessionId, repoUrl, requirement) => {
    await delay(160);
    const detail = getSessionDetail(sessionId);
    if (!detail) throw new ApiError(404, "SESSION_NOT_FOUND", "会话不存在或已被删除", null);
    if (runningTaskRef()) {
      throw new ApiError(429, "TASK_LIMIT", "当前已有任务在运行，请等待结束或先停止", null);
    }
    const task = createTaskRecord(sessionId, repoUrl, requirement);
    return envelope({
      task_id: task.id,
      session_id: task.session_id,
      trace_id: task.trace_id,
      status: "running",
      current_stage: task.current_stage,
      event_url: `/api/v1/tasks/${task.id}/events`,
      created_at: task.created_at,
    });
  },

  getTask: async (taskId) => {
    await delay();
    const task = getTaskRecord(taskId);
    if (!task) throw new ApiError(404, "TASK_NOT_FOUND", "任务不存在", null);
    return envelope(task);
  },

  getRepoOverview: async (repoUrl) => {
    await delay(400);
    const overview = buildRepoOverview(repoUrl);
    // 生成后写入历史，保证「项目展示」历史列表与右侧内容一致
    const existing = projectSummaries.find(
      (item) => item.full_name.toLowerCase() === overview.full_name.toLowerCase(),
    );
    if (!existing) {
      projectSummaries.unshift({
        id: `psum_${Date.now()}`,
        full_name: overview.full_name,
        repo_url: overview.html_url,
        display_name: overview.full_name,
        description: overview.description,
        language: overview.language,
        license: overview.license,
        stars: overview.stars,
        forks: overview.forks,
        open_issues: overview.open_issues,
        branches: overview.branches,
        updated_at: overview.updated_at,
        pushed_at: overview.pushed_at,
        fetched_at: overview.fetched_at,
        pinned: false,
        created_at: nowIso(),
        summary: overview.summary,
        summary_source: overview.summary_source,
      });
    }
    return envelope(overview);
  },

  getRepoPreview: async (repoUrl) => {
    await delay(200);
    // 弹窗同样使用 repo-overview 卡片渲染，返回与 overview 一致的结构
    return envelope(buildRepoOverview(repoUrl));
  },

  listProjectSummaries: async (limit = 30) => {
    await delay();
    // 历史列表需要 tagline 展示简介，这里从 description 映射
    const items = projectSummaries.slice(0, limit).map((item) => ({
      id: item.id,
      full_name: item.full_name,
      repo_url: item.repo_url,
      display_name: item.display_name,
      description: item.description,
      tagline: item.description,
      language: item.language,
      stars: item.stars,
      pinned: item.pinned,
      created_at: item.created_at,
      // 列表时间列渲染 formatTime(item.updated_at, true)，缺失会显示「—」
      updated_at: item.updated_at || item.created_at,
      summary_source: item.summary_source,
    }));
    return envelope(items);
  },

  getProjectSummary: async (summaryId) => {
    await delay();
    const item = projectSummaries.find((row) => row.id === summaryId);
    if (!item) throw new ApiError(404, "SUMMARY_NOT_FOUND", "总结记录不存在", null);
    return envelope(clone(item));
  },

  setProjectSummaryPinned: async (summaryId, pinned) => {
    await delay();
    const item = projectSummaries.find((row) => row.id === summaryId);
    if (!item) throw new ApiError(404, "SUMMARY_NOT_FOUND", "总结记录不存在", null);
    item.pinned = Boolean(pinned);
    return envelope(clone(item));
  },

  renameProjectSummary: async (summaryId, displayName) => {
    await delay();
    const item = projectSummaries.find((row) => row.id === summaryId);
    if (!item) throw new ApiError(404, "SUMMARY_NOT_FOUND", "总结记录不存在", null);
    item.display_name = displayName;
    return envelope(clone(item));
  },

  deleteProjectSummary: async (summaryId) => {
    await delay();
    const index = projectSummaries.findIndex((row) => row.id === summaryId);
    if (index >= 0) projectSummaries.splice(index, 1);
    return null;
  },

  listFavorites: async () => {
    await delay();
    return envelope(clone(favoritesState));
  },

  addFavorite: async (payload = {}) => {
    await delay();
    const fullName = String(payload.full_name || payload.repo_url || "unknown/repo");
    const existing = favoritesState.find((item) => item.full_name === fullName);
    if (existing) return envelope(clone(existing));
    // 收藏卡渲染读取 tagline（回退 intro），与 description 同源，避免显示「暂无项目简介」
    const fallbackText = payload.tagline || payload.description || "演示模式收藏的项目。";
    const record = {
      id: `fav_${Date.now()}`,
      kind: payload.kind || "project",
      full_name: fullName,
      repo_url: payload.repo_url || `https://github.com/${fullName}`,
      description: payload.description || fallbackText,
      tagline: fallbackText,
      language: payload.language || "Python",
      stars: payload.stars || 0,
      avatar_url: payload.avatar_url || "",
      created_at: nowIso(),
    };
    favoritesState.unshift(record);
    return envelope(clone(record));
  },

  removeFavorite: async (favoriteId) => {
    await delay();
    const index = favoritesState.findIndex((item) => item.id === favoriteId);
    if (index >= 0) favoritesState.splice(index, 1);
    return null;
  },

  getRecommendations: async ({ limit = 6 } = {}) => {
    await delay(300);
    const pool = [
      {
        full_name: "Significant-Gravitas/AutoGPT",
        html_url: "https://github.com/Significant-Gravitas/AutoGPT",
        intro: "自主智能体框架，通过任务拆解与工具调用自动完成复杂目标。",
        language: "Python",
        stars: 168000,
        topics: ["ai", "agents"],
        match_score: 92,
        match_reason: "与历史任务的智能体编排方向一致",
      },
      {
        full_name: "browser-use/browser-use",
        html_url: "https://github.com/browser-use/browser-use",
        intro: "让大语言模型直接操作浏览器的自动化框架，支持多步任务执行。",
        language: "Python",
        stars: 42000,
        topics: ["automation", "llm"],
        match_score: 88,
        match_reason: "涉及浏览器自动化与工具调用",
      },
      {
        full_name: "langchain-ai/langchain",
        html_url: "https://github.com/langchain-ai/langchain",
        intro: "构建大语言模型应用的开发框架，提供链式调用与检索能力。",
        language: "Python",
        stars: 95210,
        topics: ["llm", "framework"],
        match_score: 85,
        match_reason: "技术栈为 Python 且涉及 LLM 编排",
      },
      {
        full_name: "pallets/flask",
        html_url: "https://github.com/pallets/flask",
        intro: "轻量级 Python Web 框架，提供路由、模板与请求上下文等核心能力。",
        language: "Python",
        stars: 68234,
        topics: ["web", "framework"],
        match_score: 78,
        match_reason: "同为 Python 服务端框架，结构可借鉴",
      },
      {
        full_name: "tiangolo/fastapi",
        html_url: "https://github.com/tiangolo/fastapi",
        intro: "现代高性能 Python Web 框架，基于类型注解自动生成接口文档。",
        language: "Python",
        stars: 82000,
        topics: ["web", "api"],
        match_score: 76,
        match_reason: "与本项目后端技术栈一致",
      },
      {
        full_name: "psf/requests",
        html_url: "https://github.com/psf/requests",
        intro: "简洁易用的 Python HTTP 客户端库，广泛用于接口调用与爬取。",
        language: "Python",
        stars: 52400,
        topics: ["http", "client"],
        match_score: 72,
        match_reason: "常用于网络请求场景，与检索类任务相关",
      },
    ];
    return envelope({
      profile: {
        // 契约（openapi.yaml RecommendProfile）要求 languages 为 {name, count} 对象数组
        languages: [{ name: "Python", count: 5 }],
        topics: ["智能体编排", "命令行工具", "Web 服务"],
        keywords: ["llm", "cli", "fastapi"],
      },
      items: pool.slice(0, limit),
    });
  },

  getAiChatHistory: async (repo, conversationId = null) => {
    await delay();
    const key = conversationId || repo;
    const messages = aiHistory.get(key) || [];
    return envelope({ repo, conversation_id: conversationId, messages: clone(messages) });
  },

  listAiConversations: async ({ mode = "latest", q = "", repo = "", page = 1, pageSize = 10 } = {}) => {
    await delay();
    let rows = aiConversations.slice();
    if (q) {
      const needle = String(q).toLowerCase();
      rows = rows.filter(
        (item) =>
          item.title.toLowerCase().includes(needle) || item.repo.toLowerCase().includes(needle),
      );
    }
    if (repo) rows = rows.filter((item) => item.repo === repo);
    rows.sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at)));
    const total = rows.length;
    const start = (page - 1) * pageSize;
    return envelope({
      mode,
      items: clone(rows.slice(start, start + pageSize)),
      total,
      page,
      page_size: pageSize,
    });
  },

  stopTask: async (taskId) => {
    await delay();
    const stopped = stopTaskRecord(taskId);
    if (!stopped) throw new ApiError(409, "TASK_NOT_RUNNING", "任务已结束，无需停止", null);
    const task = getTaskRecord(taskId);
    return envelope({
      task_id: taskId,
      status: "stopping",
      current_stage: task ? task.current_stage : null,
    });
  },

  rerunTask: async (taskId) => {
    await delay(160);
    if (runningTaskRef()) {
      throw new ApiError(429, "TASK_LIMIT", "当前已有任务在运行，请等待结束或先停止", null);
    }
    const task = rerunTaskRecord(taskId);
    if (!task) throw new ApiError(404, "TASK_NOT_FOUND", "任务不存在", null);
    return envelope({
      source_task_id: taskId,
      task_id: task.id,
      session_id: task.session_id,
      trace_id: task.trace_id,
      status: "running",
      current_stage: task.current_stage,
      event_url: `/api/v1/tasks/${task.id}/events`,
      created_at: task.created_at,
    });
  },
};

/**
 * AI 对话流式接口（演示版）：按真实 SSE 的节奏逐步回调，不发起网络请求。
 */
export async function streamAiChat(payload, options = {}) {
  const content = String(payload?.content || "");
  const key = payload?.conversation_id || payload?.repo || "demo";
  const list = aiHistory.get(key) || [];
  list.push({ role: "user", content, created_at: nowIso() });

  const reply =
    "这是演示模式下的模拟回答，不会调用真实模型。\n\n" +
    "从项目结构看，核心流程可以拆成三步：\n\n" +
    "1. **入口解析**：把用户输入转换为结构化任务，识别仓库与需求类型。\n" +
    "2. **上下文定位**：按关键词与依赖关系筛出相关文件，截取必要片段。\n" +
    "3. **结果校验**：在隔离环境中运行测试，只有新增失败才判定为失败。\n\n" +
    "如果你希望看到真实分析，请在本地按 README 启动服务并配置模型密钥。";

  const chunks = reply.match(/[\s\S]{1,12}/g) || [];
  for (const chunk of chunks) {
    await delay(28);
    options.onEvent?.("delta", { content: chunk });
  }
  list.push({ role: "assistant", content: reply, created_at: nowIso() });
  aiHistory.set(key, list);
  options.onEvent?.("done", { content: reply });
}
