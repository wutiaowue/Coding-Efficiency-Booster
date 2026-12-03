"""SSE 任务事件流。"""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse

from app.api.common import getRuntime
from app.core.errors import badRequest
from app.core.events import TERMINAL_EVENTS
from app.core.utils import utcNowIso

router = APIRouter(prefix="/api/v1", tags=["Tasks"])

TERMINAL_BY_STATUS = {
    "done": "task_done",
    "failed": "task_failed",
    "stopped": "task_stopped",
}


def _formatEvent(eventId: int, eventType: str, payload: dict) -> str:
    data = json.dumps(payload, ensure_ascii=False)
    return f"id: {eventId}\nevent: {eventType}\ndata: {data}\n\n"


@router.get("/tasks/{task_id}/events")
async def streamTaskEvents(
    task_id: str,
    request: Request,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
) -> StreamingResponse:
    runtime = getRuntime(request)
    task = runtime.store.requireTask(task_id)
    afterId = 0
    if last_event_id:
        try:
            afterId = int(last_event_id)
        except ValueError as exc:
            raise badRequest("Last-Event-ID 必须为非负整数") from exc
        if afterId < 0:
            raise badRequest("Last-Event-ID 必须为非负整数")

    eventBus = runtime.events
    queue = eventBus.subscribe(task.id)

    async def generator():
        sentId = afterId
        terminalSeen = False
        try:
            for eventId, eventType, payload in eventBus.replayAfter(task.id, afterId):
                if eventId <= sentId:
                    continue
                sentId = eventId
                yield _formatEvent(eventId, eventType, payload)
                if eventType in TERMINAL_EVENTS:
                    terminalSeen = True

            if not terminalSeen and task.status in TERMINAL_BY_STATUS:
                terminalType = TERMINAL_BY_STATUS[task.status]
                payload = {
                    "task_id": task.id,
                    "trace_id": task.trace_id,
                    "at": utcNowIso(),
                }
                yield _formatEvent(max(task.last_event_id, sentId), terminalType, payload)
                terminalSeen = True

            while not terminalSeen:
                try:
                    eventId, eventType, payload = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": heartbeat\n\n"
                    continue
                if eventId <= sentId:
                    continue
                sentId = eventId
                yield _formatEvent(eventId, eventType, payload)
                if eventType in TERMINAL_EVENTS:
                    terminalSeen = True
        finally:
            eventBus.unsubscribe(task.id, queue)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
