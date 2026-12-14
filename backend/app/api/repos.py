"""公开仓库概况接口：只读为主；置顶与删除历史总结属于写接口。

每次生成总结后按仓库 upsert 一条历史记录，供「项目展示」页回看。
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Query, Request, Response

from app.api.common import envelope, getRuntime
from app.core.errors import notFound
from app.models.api import (
    ProjectSummaryDetailResponse,
    ProjectSummaryListResponse,
    ProjectSummaryPinResponse,
    ProjectSummaryTitleResponse,
    RepoOverviewResponse,
)
from app.models.api_requests import PinUpdate, ProjectSummaryTitleUpdate

router = APIRouter(prefix="/api/v1", tags=["Repos"])


@router.get("/repos/overview", response_model=RepoOverviewResponse)
async def getRepoOverview(
    request: Request,
    repo_url: str = Query(..., min_length=1, max_length=512, description="仓库地址或 owner/repo"),
    refresh: bool = Query(False, description="true 时跳过服务端缓存重新拉取"),
) -> dict:
    runtime = getRuntime(request)
    data = await asyncio.to_thread(runtime.repoOverview.getOverview, repo_url, refresh)
    data = await runtime.repoOverview.attachSummary(data)
    # 生成成功即写入历史（同一仓库只保留最新一条）
    await asyncio.to_thread(runtime.store.saveProjectSummary, data)
    return envelope(data)


@router.get("/repos/preview", response_model=RepoOverviewResponse)
async def previewRepoOverview(
    request: Request,
    repo_url: str = Query(..., min_length=1, max_length=512, description="仓库地址或 owner/repo"),
) -> dict:
    """项目推荐的卡片预览：生成简体中文 About，但不生成 5 章节总结、不写入历史。"""
    runtime = getRuntime(request)
    data = await asyncio.to_thread(runtime.repoOverview.getOverview, repo_url, False)
    data = await runtime.repoOverview.attachAbout(data)
    return envelope(data)


@router.get("/repos/summaries", response_model=ProjectSummaryListResponse)
async def listProjectSummaries(
    request: Request,
    limit: int = Query(30, ge=1, le=100, description="返回条数上限"),
) -> dict:
    runtime = getRuntime(request)
    items = await asyncio.to_thread(runtime.store.listProjectSummaries, limit)
    return envelope(items)


@router.get("/repos/summaries/{summaryId}", response_model=ProjectSummaryDetailResponse)
async def getProjectSummary(request: Request, summaryId: str) -> dict:
    runtime = getRuntime(request)
    data = await asyncio.to_thread(runtime.store.getProjectSummary, summaryId)
    if data is None:
        raise notFound("project_summary", summaryId)
    return envelope(data)


@router.patch("/repos/summaries/{summaryId}", response_model=ProjectSummaryPinResponse)
async def updateProjectSummary(
    request: Request, summaryId: str, payload: PinUpdate
) -> dict:
    """置顶/取消置顶历史总结；只影响列表排序，不改变记录更新时间。"""
    runtime = getRuntime(request)
    await asyncio.to_thread(
        runtime.store.setProjectSummaryPinned, summaryId, payload.pinned
    )
    return envelope({"id": summaryId, "pinned": payload.pinned})


@router.delete("/repos/summaries/{summaryId}", status_code=204)
async def deleteProjectSummary(request: Request, summaryId: str) -> Response:
    runtime = getRuntime(request)
    await asyncio.to_thread(runtime.store.deleteProjectSummary, summaryId)
    return Response(status_code=204)


@router.patch(
    "/repos/summaries/{summaryId}/title", response_model=ProjectSummaryTitleResponse
)
async def updateProjectSummaryTitle(
    request: Request, summaryId: str, payload: ProjectSummaryTitleUpdate
) -> dict:
    """重命名历史总结的列表显示名称；不改变记录更新时间和置顶状态。"""
    runtime = getRuntime(request)
    await asyncio.to_thread(
        runtime.store.setProjectSummaryDisplayName, summaryId, payload.display_name
    )
    return envelope({"id": summaryId, "display_name": payload.display_name})
