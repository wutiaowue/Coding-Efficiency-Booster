"""联网搜索服务：Tavily 主源 + SerpApi 备用源，含缓存、清洗、去重、排序与摘要。

设计要点：
1. 主备双源：Tavily 自带 answer 摘要与正文，优先使用；失败或无结果时切 SerpApi（Google 结果）。
2. 清洗去重：剔除无效 URL、空标题与低质内容，按规范化 URL 与标题去重。
3. 相关性排序：结合关键词命中、来源权威性、内容长度与是否含正文打分后排序。
4. 缓存：相同归一化查询在 TTL 内直接复用，降低额度消耗与延迟。
5. 降级：任何异常都不抛给调用方，返回空结果并记录原因，由上层决定如何提示。
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import AppSettings

logger = logging.getLogger(__name__)

# 低质或不可靠来源：聚合站、内容农场、无正文页面
LOW_QUALITY_HOSTS = {
    "pinterest.com",
    "quora.com",
    "answers.yahoo.com",
    "slideshare.net",
    "scribd.com",
}
# 高权威来源加分：官方文档、代码托管与主流技术站
AUTHORITATIVE_HOSTS = {
    "github.com": 3.0,
    "docs.python.org": 3.0,
    "pypi.org": 2.5,
    "developer.mozilla.org": 2.5,
    "stackoverflow.com": 2.0,
    "npmjs.com": 2.0,
    "readthedocs.io": 2.0,
}
# 纯导航页或首页，信息密度低
NAVIGATION_PATTERNS = ("/login", "/signin", "/signup", "/cart", "/tag/", "/category/")

WORD_PATTERN = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]{2,}|[\u4e00-\u9fff]")
WHITESPACE_PATTERN = re.compile(r"\s+")


@dataclass
class SearchSource:
    """单条搜索来源，供模型引用与前端展示。"""

    title: str
    url: str
    snippet: str
    provider: str
    published: str = ""
    score: float = 0.0

    def toDict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "url": self.url,
            "snippet": self.snippet,
            "provider": self.provider,
            "published": self.published,
            "score": round(self.score, 3),
        }


@dataclass
class SearchResult:
    """一次搜索的完整结果：摘要答案 + 排序后的来源列表 + 获取时间。"""

    query: str
    answer: str = ""
    sources: list[SearchSource] = field(default_factory=list)
    provider: str = ""
    fetchedAt: str = ""
    degraded: bool = False
    reason: str = ""

    @property
    def hasContent(self) -> bool:
        return bool(self.answer.strip() or self.sources)

    def toDict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "answer": self.answer,
            "sources": [item.toDict() for item in self.sources],
            "provider": self.provider,
            "fetched_at": self.fetchedAt,
            "degraded": self.degraded,
            "reason": self.reason,
        }


def normalizeQuery(query: str) -> str:
    """归一化查询：小写、压缩空白、去首尾标点，用于缓存键与去重。"""
    text = WHITESPACE_PATTERN.sub(" ", str(query or "")).strip().lower()
    return text.strip("?？。.!！,，;；:：")


def _host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def _tokens(text: str) -> set[str]:
    return {token for token in WORD_PATTERN.findall(str(text or "").lower()) if token}


def relevanceScore(source: SearchSource, query: str) -> float:
    """相关性打分：关键词命中为主，权威性、正文长度与发布时间为辅。"""
    score = 0.0
    queryTokens = _tokens(query)
    if queryTokens:
        haystack = f"{source.title} {source.snippet}".lower()
        hits = sum(1 for token in queryTokens if token in haystack)
        score += 6.0 * (hits / len(queryTokens))
        # 标题命中权重更高
        titleHits = sum(1 for token in queryTokens if token in source.title.lower())
        score += 2.0 * (titleHits / len(queryTokens))
    host = _host(source.url)
    for domain, bonus in AUTHORITATIVE_HOSTS.items():
        if host == domain or host.endswith(f".{domain}"):
            score += bonus
            break
    # 正文越完整信息量越大，但避免超长页面独占
    score += min(len(source.snippet) / 400.0, 2.0)
    if source.published:
        score += 1.0
    if source.provider == "tavily":
        score += 0.5
    return score


def cleanSources(
    raw: list[dict[str, Any]], query: str, provider: str, snippetChars: int
) -> list[SearchSource]:
    """清洗、去重并排序原始结果；过滤无效 URL、空标题与低质来源。"""
    seenUrls: set[str] = set()
    seenTitles: set[str] = set()
    cleaned: list[SearchSource] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        title = WHITESPACE_PATTERN.sub(" ", str(item.get("title") or "")).strip()
        snippet = WHITESPACE_PATTERN.sub(" ", str(item.get("content") or item.get("snippet") or "")).strip()
        if not url.startswith(("http://", "https://")):
            continue
        if not title or not snippet:
            continue
        host = _host(url)
        if not host:
            continue
        if any(host == bad or host.endswith(f".{bad}") for bad in LOW_QUALITY_HOSTS):
            continue
        if any(pattern in url.lower() for pattern in NAVIGATION_PATTERNS):
            continue
        # URL 去掉查询串与锚点后去重，标题小写去重，避免同页多段重复
        canonical = url.split("#", 1)[0].split("?", 1)[0].rstrip("/")
        titleKey = title.lower()
        if canonical in seenUrls or titleKey in seenTitles:
            continue
        seenUrls.add(canonical)
        seenTitles.add(titleKey)
        cleaned.append(
            SearchSource(
                title=title[:200],
                url=url,
                snippet=snippet[:snippetChars],
                provider=provider,
                published=str(item.get("published_date") or item.get("date") or "")[:40],
            )
        )
    for source in cleaned:
        source.score = relevanceScore(source, query)
    cleaned.sort(key=lambda item: item.score, reverse=True)
    return cleaned


class WebSearchService:
    """联网搜索：主备双源 + 缓存 + 降级。对外只暴露 search()，不抛异常。"""

    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings
        self._cache: dict[str, tuple[float, SearchResult]] = {}
        self._lock = asyncio.Lock()

    @property
    def enabled(self) -> bool:
        return bool(self._settings.web_search_enabled and self.configured)

    @property
    def configured(self) -> bool:
        return bool(
            self._settings.tavily_api_key.strip() or self._settings.serpapi_api_key.strip()
        )

    def _now(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    async def search(self, query: str) -> SearchResult:
        """执行搜索；失败或未配置时返回 degraded 结果，绝不抛异常。"""
        text = str(query or "").strip()
        if not text:
            return SearchResult(query="", degraded=True, reason="查询为空")
        if not self._settings.web_search_enabled:
            return SearchResult(query=text, degraded=True, reason="联网搜索已关闭")
        if not self.configured:
            return SearchResult(query=text, degraded=True, reason="未配置搜索服务密钥")

        cacheKey = normalizeQuery(text)
        cached = await self._readCache(cacheKey)
        if cached is not None:
            return cached

        result = await self._searchUncached(text)
        if result.hasContent:
            await self._writeCache(cacheKey, result)
        return result

    async def _searchUncached(self, query: str) -> SearchResult:
        """按 Tavily → SerpApi 顺序尝试，任一成功即返回。"""
        errors: list[str] = []
        if self._settings.tavily_api_key.strip():
            result = await self._searchTavily(query)
            if result.hasContent:
                return result
            if result.reason:
                errors.append(f"Tavily：{result.reason}")
        if self._settings.serpapi_api_key.strip():
            result = await self._searchSerpApi(query)
            if result.hasContent:
                return result
            if result.reason:
                errors.append(f"SerpApi：{result.reason}")
        reason = "；".join(errors) if errors else "搜索服务未返回有效结果"
        return SearchResult(query=query, degraded=True, reason=reason)

    async def _searchTavily(self, query: str) -> SearchResult:
        body = {
            "query": query,
            "search_depth": "basic",
            "max_results": self._settings.web_search_max_results,
            "include_answer": True,
            "include_raw_content": False,
        }
        headers = {
            "Authorization": f"Bearer {self._settings.tavily_api_key.strip()}",
            "Content-Type": "application/json",
        }
        payload = await self._post(
            f"{self._settings.tavily_base_url.rstrip('/')}/search", body, headers
        )
        if payload is None:
            return SearchResult(query=query, degraded=True, reason="请求失败或超时")
        sources = cleanSources(
            payload.get("results") or [],
            query,
            "tavily",
            self._settings.web_search_snippet_chars,
        )
        return SearchResult(
            query=query,
            answer=str(payload.get("answer") or "").strip(),
            sources=sources,
            provider="tavily",
            fetchedAt=self._now(),
        )

    async def _searchSerpApi(self, query: str) -> SearchResult:
        params = {
            "engine": "google",
            "q": query,
            "api_key": self._settings.serpapi_api_key.strip(),
            "num": self._settings.web_search_max_results,
            "hl": "zh-cn",
        }
        payload = await self._get(f"{self._settings.serpapi_base_url.rstrip('/')}/search.json", params)
        if payload is None:
            return SearchResult(query=query, degraded=True, reason="请求失败或超时")
        if payload.get("error"):
            return SearchResult(query=query, degraded=True, reason=str(payload["error"])[:120])
        raw = [
            {
                "title": item.get("title"),
                "url": item.get("link"),
                "snippet": item.get("snippet"),
                "date": item.get("date"),
            }
            for item in (payload.get("organic_results") or [])
            if isinstance(item, dict)
        ]
        sources = cleanSources(
            raw, query, "serpapi", self._settings.web_search_snippet_chars
        )
        answer = ""
        overview = payload.get("ai_overview")
        if isinstance(overview, dict):
            blocks = overview.get("text_blocks") or []
            parts = [
                str(block.get("snippet") or "").strip()
                for block in blocks
                if isinstance(block, dict)
            ]
            answer = " ".join(part for part in parts if part).strip()
        return SearchResult(
            query=query,
            answer=answer,
            sources=sources,
            provider="serpapi",
            fetchedAt=self._now(),
        )

    async def _post(
        self, url: str, body: dict[str, Any], headers: dict[str, str]
    ) -> dict[str, Any] | None:
        try:
            async with httpx.AsyncClient(timeout=self._settings.web_search_timeout_sec) as client:
                response = await client.post(url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            logger.warning("联网搜索请求失败 %s: %s", _host(url), type(exc).__name__)
            return None
        return self._parse(response, url)

    async def _get(self, url: str, params: dict[str, Any]) -> dict[str, Any] | None:
        try:
            async with httpx.AsyncClient(timeout=self._settings.web_search_timeout_sec) as client:
                response = await client.get(url, params=params)
        except httpx.HTTPError as exc:
            logger.warning("联网搜索请求失败 %s: %s", _host(url), type(exc).__name__)
            return None
        return self._parse(response, url)

    def _parse(self, response: httpx.Response, url: str) -> dict[str, Any] | None:
        if response.status_code >= 400:
            logger.info("联网搜索返回 %s：%s", response.status_code, _host(url))
            return None
        try:
            payload = response.json()
        except ValueError:
            logger.info("联网搜索返回非 JSON：%s", _host(url))
            return None
        return payload if isinstance(payload, dict) else None

    async def _readCache(self, key: str) -> SearchResult | None:
        ttl = self._settings.web_search_cache_ttl_sec
        if ttl <= 0:
            return None
        async with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                return None
            expiresAt, result = entry
            if expiresAt <= time.monotonic():
                self._cache.pop(key, None)
                return None
            return result

    async def _writeCache(self, key: str, result: SearchResult) -> None:
        ttl = self._settings.web_search_cache_ttl_sec
        if ttl <= 0:
            return
        async with self._lock:
            # 简单容量控制：超过 128 条时清理已过期项
            if len(self._cache) >= 128:
                now = time.monotonic()
                for cacheKey, (expiresAt, _) in list(self._cache.items()):
                    if expiresAt <= now:
                        self._cache.pop(cacheKey, None)
            self._cache[key] = (time.monotonic() + ttl, result)

    def clearCache(self) -> None:
        self._cache.clear()


def formatSourcesForPrompt(result: SearchResult, maxChars: int = 4000) -> str:
    """把搜索结果拼成给模型的上下文，标注序号、来源与获取时间，便于引用。"""
    if not result.hasContent:
        return ""
    lines: list[str] = [
        f"联网搜索结果（获取时间：{result.fetchedAt}，来源：{result.provider}）："
    ]
    if result.answer.strip():
        lines.append(f"检索摘要：{result.answer.strip()}")
    for index, source in enumerate(result.sources, start=1):
        lines.append(
            f"[{index}] {source.title}\n"
            f"    链接：{source.url}\n"
            f"    发布时间：{source.published or '未知'}\n"
            f"    摘要：{source.snippet}"
        )
    text = "\n".join(lines)
    return text[:maxChars]


def formatSourcesAppendix(result: SearchResult) -> str:
    """生成正文末尾的「参考来源」列表，保证纯文本场景也能看到出处。"""
    if not result.sources:
        return ""
    lines = ["", "---", f"**参考来源**（获取时间：{result.fetchedAt}）"]
    for index, source in enumerate(result.sources, start=1):
        published = f"，发布：{source.published}" if source.published else ""
        lines.append(f"{index}. [{source.title}]({source.url}){published}")
    return "\n".join(lines)
