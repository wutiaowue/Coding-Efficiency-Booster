/**
 * 静态演示版事件流（仅 docs/ GitHub Pages 演示使用）
 *
 * 与真实 stream.js 暴露相同的 TaskStreamManager 接口，但事件来自浏览器内的
 * 模拟事件总线，不使用 EventSource / SSE。
 */
import { bus } from "./demo-runtime.js";

const TERMINAL_EVENTS = new Set(["task_done", "task_failed", "task_stopped"]);

export class TaskStreamManager {
  constructor({ onEvent, onState, onError }) {
    this.onEvent = onEvent;
    this.onState = onState;
    this.onError = onError;
    this.streams = new Map();
    this.handlers = new Map();
  }

  open(taskId) {
    if (this.streams.has(taskId)) return;
    const handler = (type, data) => {
      this.onEvent(taskId, type, data);
      if (TERMINAL_EVENTS.has(type)) this.close(taskId);
    };
    this.streams.set(taskId, true);
    this.handlers.set(taskId, handler);
    this.onState(taskId, "open");
    bus.open(taskId, handler);
  }

  close(taskId) {
    const handler = this.handlers.get(taskId);
    if (handler) bus.close(taskId, handler);
    this.handlers.delete(taskId);
    this.streams.delete(taskId);
    if (this.onState) this.onState(taskId, "closed");
  }

  isOpen(taskId) {
    return this.streams.has(taskId);
  }

  closeAll() {
    Array.from(this.streams.keys()).forEach((taskId) => this.close(taskId));
  }
}
