"""系统与预检接口。"""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.common import envelope, getRuntime
from app.core.utils import utcNowIso
from app.models.api import HealthResponse, SystemStatusResponse

APP_VERSION = "0.1.0"

router = APIRouter(prefix="/api/v1", tags=["System"])


@router.get("/health", response_model=HealthResponse)
async def getHealth() -> dict:
    return envelope(
        {
            "status": "ok",
            "version": APP_VERSION,
            "server_time": utcNowIso(),
        }
    )


@router.get("/system/status", response_model=SystemStatusResponse)
async def getSystemStatus(request: Request) -> dict:
    runtime = getRuntime(request)
    states = await runtime.preflight.check()
    running = runtime.store.findRunningTask()
    now = utcNowIso()
    return envelope(
        {
            "docker": states["docker"],
            "deepseek": states["deepseek"],
            "running_task": running.toSummary() if running else None,
            "checked_at": now,
            "server_time": now,
            "version": APP_VERSION,
        }
    )
