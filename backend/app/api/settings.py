"""非敏感运行限额接口。"""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.common import envelope, getRuntime
from app.config import EDITABLE_FIELDS
from app.models.api import SettingsResponse
from app.models.api_requests import SettingsUpdate

router = APIRouter(prefix="/api/v1", tags=["Settings"])


def _settingsData(limits: dict[str, int]) -> dict:
    return {
        **limits,
        "editable_fields": list(EDITABLE_FIELDS),
        "source": "runtime",
    }


@router.get("/settings", response_model=SettingsResponse)
async def getSettings(request: Request) -> dict:
    runtime = getRuntime(request)
    return envelope(_settingsData(runtime.settingsService.getLimits()))


@router.patch("/settings", response_model=SettingsResponse)
async def updateSettings(payload: SettingsUpdate, request: Request) -> dict:
    runtime = getRuntime(request)
    partial = payload.model_dump(exclude_none=True)
    limits = await runtime.settingsService.updateLimits(partial)
    return envelope(_settingsData(limits))
