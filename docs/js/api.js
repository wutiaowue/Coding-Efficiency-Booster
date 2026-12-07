/**
 * 静态演示版 API（仅 docs/ GitHub Pages 演示使用）
 *
 * 接口名称、请求与响应结构与真实后端保持一致，但数据来自浏览器内存中的
 * 模拟运行时 demo-runtime.js，不发起任何网络请求。
 */
import {
  createSession as createSessionRecord,
  createTaskRecord,
  deleteSession as deleteSessionRecord,
  getSessionDetail,
  getTask as getTaskRecord,
  listSessions as listSessionRecords,
  runningTaskRef,
  rerunTaskRecord,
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

export const api = {
  getHealth: async () => {
    await delay();
    return envelope({ status: "ok", mode: "demo" });
  },

  getSystemStatus: async () => {
    await delay();
    const now = new Date().toISOString();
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
    return envelope({
      max_retry_rounds: 3,
      max_context_files: 20,
      clone_timeout_sec: 120,
      container_timeout_sec: 300,
      task_timeout_sec: 900,
    });
  },

  updateSettings: async (partial) => {
    await delay();
    return envelope({
      max_retry_rounds: 3,
      max_context_files: 20,
      clone_timeout_sec: 120,
      container_timeout_sec: 300,
      task_timeout_sec: 900,
      ...partial,
    });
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

  deleteSession: async (sessionId) => {
    await delay();
    deleteSessionRecord(sessionId);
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
