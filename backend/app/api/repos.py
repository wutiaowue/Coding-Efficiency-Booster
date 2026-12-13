"""公开仓库概况接口：只读，读接口不要求 Idempotency-Key。"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Query, Request

from app.api.common import envelope, getRuntime
from app.models.api import RepoOverviewResponse

router = APIRouter(prefix="/api/v1", tags=["Repos"])


@router.get("/repos/overview", response_model=RepoOverviewResponse)
async def getRepoOverview(
    request: Request,
    repo_url: str = Query(..., min_length=1, max_length=512, description="仓库地址或 owner/repo"),
    refresh: bool = Query(False, description="true 时跳过服务端缓存重新拉取"),
) -> dict:
    runtime = getRuntime(request)
    data = await asyncio.to_thread(runtime.repoOverview.getOverview, repo_url, refresh)
    data = await runtime.repoOverview.attachDescription(data, runtime.llm)
    return envelope(data)
