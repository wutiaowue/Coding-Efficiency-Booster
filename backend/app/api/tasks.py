"""任务快照、停止与重跑接口。"""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.common import envelope, getRuntime
from app.models.api import (
    RerunTaskResponse,
    StopTaskResponse,
    TaskDetailResponse,
)

router = APIRouter(prefix="/api/v1", tags=["Tasks"])


@router.get("/tasks/{task_id}", response_model=TaskDetailResponse)
async def getTask(task_id: str, request: Request) -> dict:
    runtime = getRuntime(request)
    task = runtime.store.requireTask(task_id)
    return envelope(task.toDetail())


@router.post("/tasks/{task_id}/stop", status_code=202, response_model=StopTaskResponse)
async def stopTask(task_id: str, request: Request) -> dict:
    runtime = getRuntime(request)
    task = await runtime.taskManager.stopTask(task_id)
    return envelope(
        {
            "task_id": task.id,
            "stop_requested": True,
            "trace_id": task.trace_id,
        }
    )


@router.post("/tasks/{task_id}/rerun", status_code=202, response_model=RerunTaskResponse)
async def rerunTask(task_id: str, request: Request) -> dict:
    runtime = getRuntime(request)
    _, task = await runtime.taskManager.rerunTask(task_id)
    return envelope(
        {
            "source_task_id": task_id,
            "task_id": task.id,
            "session_id": task.session_id,
            "status": "running",
            "current_stage": task.current_stage,
            "event_url": f"/api/v1/tasks/{task.id}/events",
            "created_at": task.created_at,
        }
    )
