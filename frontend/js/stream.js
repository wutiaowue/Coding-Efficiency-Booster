const EVENT_TYPES = [
  "stage",
  "task_card",
  "context",
  "diff",
  "verify",
  "review",
  "log",
  "task_done",
  "task_failed",
  "task_stopped",
];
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
    const source = new EventSource(`/api/v1/tasks/${encodeURIComponent(taskId)}/events`);
    this.streams.set(taskId, source);
    this.onState(taskId, "connecting");
    source.onopen = () => {
      this.onState(taskId, "open");
    };
    source.onerror = () => {
      this.onState(taskId, "error");
      this.onError?.(taskId);
    };
    EVENT_TYPES.forEach((type) => {
      source.addEventListener(type, (event) => {
        let payload = null;
        try {
          payload = JSON.parse(event.data);
        } catch (error) {
          return;
        }
        this.onEvent(taskId, type, payload);
        if (TERMINAL_EVENTS.has(type)) this.close(taskId);
      });
    });
  }

  close(taskId) {
    const source = this.streams.get(taskId);
    if (source) {
      source.close();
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
