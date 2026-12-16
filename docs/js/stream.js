/**
 * 演示版事件流（仅 docs/ 演示站使用）
 *
 * 与真实版本接口一致（open/close/isOpen/closeAll），但数据源换成
 * demo-runtime.js 的内存事件总线，不发起任何网络请求，
 * 因此静态托管下也能完整演示任务进度。
 */
import { bus } from "./demo-runtime.js";

const TERMINAL_EVENTS = new Set(["task_done", "task_failed", "task_stopped"]);

export class TaskStreamManager {
  constructor({ onEvent, onState, onError }) {
    this.onEvent = onEvent;
    this.onState = onState;
    this.onError = onError;
    this.streams = new Map();
  }

  open(taskId) {
    if (this.streams.has(taskId)) return;
    this.onState(taskId, "connecting");

    const handler = (type, data) => {
      this.onEvent(taskId, type, data);
      if (TERMINAL_EVENTS.has(type)) this.close(taskId);
    };

    // 订阅内存总线：bus.open 会先回放已发生的历史事件，再推送后续事件
    bus.open(taskId, handler);
    this.streams.set(taskId, handler);
    this.onState(taskId, "open");
  }

  close(taskId) {
    const handler = this.streams.get(taskId);
    if (handler) {
      bus.close(taskId, handler);
      this.streams.delete(taskId);
    }
    this.onState(taskId, "closed");
  }

  isOpen(taskId) {
    return this.streams.has(taskId);
  }

  closeAll() {
    for (const taskId of Array.from(this.streams.keys())) this.close(taskId);
  }
}
