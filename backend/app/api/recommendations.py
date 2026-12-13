"""项目推荐接口：读接口，不要求 Idempotency-Key。

基于工作台任务与项目展示历史生成技术画像，实时检索 GitHub 公开项目并打分返回。
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Query, Request

from app.api.common import envelope, getRuntime
from app.models.api import RecommendationResponse

router = APIRouter(prefix="/api/v1", tags=["Recommendations"])


@router.get("/recommendations", response_model=RecommendationResponse)
async def listRecommendations(
    request: Request,
    limit: int = Query(6, ge=1, le=6, description="返回条数上限，最多 6 条"),
    refresh: bool = Query(False, description="true 时跳过服务端缓存重新检索"),
) -> dict:
    runtime = getRuntime(request)
    data = await asyncio.to_thread(runtime.recommendation.recommend, limit, refresh)
    return envelope(data)
