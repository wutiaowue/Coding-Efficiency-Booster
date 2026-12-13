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
    items = data.get("items") or []
    if items:
        # 卡片简介统一为仓库 About 的简体中文版：命中缓存或已是中文时直接复用，其余一次批量改写
        abouts = await runtime.repoOverview.attachAbouts(
            [
                {
                    "full_name": item.get("full_name"),
                    "language": item.get("language"),
                    "topics": item.get("topics") or [],
                    "stars": item.get("stars"),
                    "description": item.get("description"),
                }
                for item in items
            ]
        )
        for item, about in zip(items, abouts):
            text = str(about.get("description") or "").strip()
            if text:
                item["intro"] = text
    return envelope(data)
