"""会话、草稿与任务创建接口。"""

from __future__ import annotations

from fastapi import APIRouter, Query, Request, Response

from app.api.common import envelope, getRuntime, listEnvelope
from app.models.api import (
    CreateTaskResponse,
    DraftResponse,
    SessionDetailResponse,
    SessionListResponse,
)
from app.models.api_requests import CreateTaskRequest, DraftUpdate, PinUpdate, SessionTitleUpdate

router = APIRouter(prefix="/api/v1", tags=["Sessions"])


@router.get("/sessions", response_model=SessionListResponse)
async def listSessions(
    request: Request,
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None),
) -> dict:
    runtime = getRuntime(request)
    items, pagination = runtime.store.listSessions(q, limit, cursor)
    return listEnvelope(items, pagination)


@router.post("/sessions", status_code=201, response_model=SessionDetailResponse)
async def createSession(request: Request) -> dict:
    runtime = getRuntime(request)
    session = await runtime.store.createSession()
    return envelope(runtime.store.getSessionDetail(session.id))


@router.get("/sessions/{session_id}", response_model=SessionDetailResponse)
async def getSession(session_id: str, request: Request) -> dict:
    runtime = getRuntime(request)
    return envelope(runtime.store.getSessionDetail(session_id))


@router.patch("/sessions/{session_id}", response_model=SessionDetailResponse)
async def updateSession(session_id: str, payload: PinUpdate, request: Request) -> dict:
    """置顶/取消置顶会话；只影响列表排序，不改变会话更新时间。"""
    runtime = getRuntime(request)
    runtime.store.setSessionPinned(session_id, payload.pinned)
    return envelope(runtime.store.getSessionDetail(session_id))


@router.patch("/sessions/{session_id}/title", response_model=SessionDetailResponse)
async def updateSessionTitle(
    session_id: str, payload: SessionTitleUpdate, request: Request
) -> dict:
    """重命名会话；只修改标题，不改变会话更新时间与置顶状态。"""
    runtime = getRuntime(request)
    runtime.store.setSessionTitle(session_id, payload.title)
    return envelope(runtime.store.getSessionDetail(session_id))


@router.delete("/sessions/{session_id}", status_code=204)
async def deleteSession(
    session_id: str,
    request: Request,
    cancel_running: bool = Query(default=False),
) -> Response:
    runtime = getRuntime(request)
    await runtime.taskManager.deleteSession(session_id, cancel_running)
    return Response(status_code=204)


@router.put("/sessions/{session_id}/draft", response_model=DraftResponse)
async def updateSessionDraft(
    session_id: str, payload: DraftUpdate, request: Request
) -> dict:
    runtime = getRuntime(request)
    draft = await runtime.store.updateDraft(session_id, payload.repo_url, payload.requirement)
    return envelope(draft.toDict())


@router.post(
    "/sessions/{session_id}/tasks", status_code=202, response_model=CreateTaskResponse
)
async def createTask(session_id: str, payload: CreateTaskRequest, request: Request) -> dict:
    runtime = getRuntime(request)
    task = await runtime.taskManager.createTask(
        session_id, payload.repo_url, payload.requirement
    )
    return envelope(
        {
            "task_id": task.id,
            "session_id": task.session_id,
            "trace_id": task.trace_id,
            "status": "running",
            "current_stage": task.current_stage,
            "event_url": f"/api/v1/tasks/{task.id}/events",
            "created_at": task.created_at,
        }
    )
