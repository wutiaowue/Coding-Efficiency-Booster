"""任务事件总线：有界缓冲 + SSE 订阅。"""

from __future__ import annotations

import asyncio
from typing import Any

TERMINAL_EVENTS = {"task_done", "task_failed", "task_stopped"}


class TaskEventBus:
    def __init__(self, maxEventsPerTask: int) -> None:
        self._maxEvents = maxEventsPerTask
        self._events: dict[str, list[tuple[int, str, dict[str, Any]]]] = {}
        self._lastIds: dict[str, int] = {}
        self._subscribers: dict[str, set[asyncio.Queue]] = {}

    def publish(self, taskId: str, eventType: str, payload: dict[str, Any]) -> int:
        eventId = self._lastIds.get(taskId, 0) + 1
        self._lastIds[taskId] = eventId
        buffer = self._events.setdefault(taskId, [])
        buffer.append((eventId, eventType, payload))
        if len(buffer) > self._maxEvents:
            del buffer[: len(buffer) - self._maxEvents]
        for queue in list(self._subscribers.get(taskId, set())):
            try:
                queue.put_nowait((eventId, eventType, payload))
            except asyncio.QueueFull:
                # 慢消费者：丢弃最旧事件，保证任务执行不被阻塞
                try:
                    queue.get_nowait()
                    queue.put_nowait((eventId, eventType, payload))
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    continue
        return eventId

    def replayAfter(self, taskId: str, lastEventId: int) -> list[tuple[int, str, dict[str, Any]]]:
        return [item for item in self._events.get(taskId, []) if item[0] > lastEventId]

    def subscribe(self, taskId: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._subscribers.setdefault(taskId, set()).add(queue)
        return queue

    def unsubscribe(self, taskId: str, queue: asyncio.Queue) -> None:
        subscribers = self._subscribers.get(taskId)
        if not subscribers:
            return
        subscribers.discard(queue)
        if not subscribers:
            self._subscribers.pop(taskId, None)

    def dropTask(self, taskId: str) -> None:
        self._events.pop(taskId, None)
        self._lastIds.pop(taskId, None)
        self._subscribers.pop(taskId, None)
