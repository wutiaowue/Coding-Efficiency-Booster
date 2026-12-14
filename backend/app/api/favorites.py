"""我的收藏接口：仅收藏项目实体，数据写入本地 SQLite。"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request, Response

from app.api.common import envelope, getRuntime
from app.core.errors import notFound
from app.models.api import FavoriteListResponse, FavoriteResponse
from app.models.api_requests import FavoriteCreate

router = APIRouter(prefix="/api/v1", tags=["Favorites"])


def _normalizeRepoUrl(repoUrl: str, fullName: str) -> str:
    """仓库地址缺省时用 owner/repo 补全，保证收藏卡片可直接跳转。"""
    url = (repoUrl or "").strip()
    if url.startswith("https://github.com/"):
        return url.rstrip("/")
    return f"https://github.com/{fullName}"


def _defaultCoverUrl(fullName: str) -> str:
    """封面取 GitHub 所有者头像地址（公开可访问，无需额外接口）。"""
    owner = fullName.split("/", 1)[0]
    return f"https://github.com/{owner}.png?size=128"


@router.get("/favorites", response_model=FavoriteListResponse)
async def listFavorites(request: Request) -> dict:
    runtime = getRuntime(request)
    items = await asyncio.to_thread(runtime.store.listFavorites)
    return envelope(items)


@router.post("/favorites", status_code=201, response_model=FavoriteResponse)
async def addFavorite(request: Request, payload: FavoriteCreate) -> dict:
    runtime = getRuntime(request)
    fullName = payload.full_name
    favorite = await asyncio.to_thread(
        runtime.store.addFavorite,
        fullName,
        _normalizeRepoUrl(payload.repo_url, fullName),
        tagline=payload.tagline,
        language=payload.language,
        stars=payload.stars,
        coverUrl=(payload.cover_url or "").strip() or _defaultCoverUrl(fullName),
    )
    return envelope(favorite)


@router.delete("/favorites/{favoriteId}", status_code=204)
async def removeFavorite(request: Request, favoriteId: str) -> Response:
    runtime = getRuntime(request)
    favorite = next(
        (
            item
            for item in await asyncio.to_thread(runtime.store.listFavorites)
            if item["id"] == favoriteId or item["full_name"].lower() == favoriteId.lower()
        ),
        None,
    )
    if favorite is None:
        raise notFound("project_favorite", favoriteId)
    await asyncio.to_thread(runtime.store.removeFavorite, favoriteId)
    return Response(status_code=204)
