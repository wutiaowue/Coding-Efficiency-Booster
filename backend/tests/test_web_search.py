"""联网搜索服务测试：主备源、清洗去重排序、缓存与降级，全部用 MockTransport。"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.config import AppSettings
from app.services.web_search import (
    SearchResult,
    SearchSource,
    WebSearchService,
    cleanSources,
    formatSourcesAppendix,
    formatSourcesForPrompt,
    normalizeQuery,
    relevanceScore,
)


def patchTransport(monkeypatch, handler) -> None:
    originalClient = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return originalClient(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)


@pytest.fixture()
def settings() -> AppSettings:
    return AppSettings(
        tavily_api_key="test-tavily",
        serpapi_api_key="test-serpapi",
        web_search_timeout_sec=5,
        web_search_max_results=5,
        web_search_cache_ttl_sec=600,
        web_search_snippet_chars=500,
    )


def tavilyPayload(answer: str = "摘要答案") -> dict:
    return {
        "answer": answer,
        "results": [
            {
                "title": "FastAPI 最新版本",
                "url": "https://fastapi.tiangolo.com/release-notes/",
                "content": "FastAPI 最新版本是 0.168.1，包含多项更新。",
                "published_date": "2026-12-01",
            },
            {
                "title": "PyPI fastapi",
                "url": "https://pypi.org/project/fastapi/",
                "content": "fastapi 0.168.1 已发布，支持 Python 3.11+。",
            },
        ],
    }


def test_normalize_query_strips_and_lowers():
    assert normalizeQuery("  FastAPI 最新版本？ ") == "fastapi 最新版本"
    assert normalizeQuery("Hello   World。") == "hello world"


def test_clean_sources_filters_invalid_and_low_quality():
    raw = [
        {"title": "有效来源", "url": "https://example.com/a", "content": "正文内容"},
        {"title": "", "url": "https://example.com/b", "content": "空标题"},
        {"title": "无正文", "url": "https://example.com/c", "content": ""},
        {"title": "非法协议", "url": "ftp://example.com/d", "content": "内容"},
        {"title": "低质站", "url": "https://www.pinterest.com/x", "content": "内容"},
        {"title": "登录页", "url": "https://example.com/login", "content": "内容"},
    ]
    sources = cleanSources(raw, "测试", "tavily", 500)
    assert len(sources) == 1
    assert sources[0].url == "https://example.com/a"


def test_clean_sources_deduplicates_by_url_and_title():
    raw = [
        {"title": "标题 A", "url": "https://example.com/a?utm=1", "content": "正文一"},
        {"title": "标题 A", "url": "https://example.com/a?utm=2", "content": "正文二"},
        {"title": "标题 B", "url": "https://example.com/a", "content": "正文三"},
    ]
    sources = cleanSources(raw, "测试", "tavily", 500)
    assert len(sources) == 1


def test_clean_sources_sorts_by_relevance():
    raw = [
        {"title": "无关页面", "url": "https://random.example.com/x", "content": "完全无关内容"},
        {
            "title": "FastAPI 最新版本发布说明",
            "url": "https://fastapi.tiangolo.com/release-notes/",
            "content": "FastAPI 最新版本 0.168.1",
        },
        {
            "title": "PyPI fastapi",
            "url": "https://pypi.org/project/fastapi/",
            "content": "fastapi 最新版本",
        },
    ]
    sources = cleanSources(raw, "FastAPI 最新版本", "tavily", 500)
    # 无关页面必须排在最后；权威源（官方文档 / PyPI）排在前面
    assert sources[-1].title == "无关页面"
    assert {sources[0].title, sources[1].title} == {
        "FastAPI 最新版本发布说明",
        "PyPI fastapi",
    }


def test_relevance_prefers_authoritative_host():
    strong = SearchSource(
        title="docs", url="https://docs.python.org/3/", snippet="python docs", provider="serpapi"
    )
    weak = SearchSource(
        title="docs", url="https://blog.example.com/x", snippet="python docs", provider="serpapi"
    )
    assert relevanceScore(strong, "python") > relevanceScore(weak, "python")


def test_clean_sources_truncates_snippet():
    raw = [{"title": "长文", "url": "https://example.com/long", "content": "x" * 3000}]
    sources = cleanSources(raw, "长文", "tavily", 200)
    assert len(sources[0].snippet) == 200


def test_search_uses_tavily_first(settings, monkeypatch):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        assert request.headers["authorization"] == "Bearer test-tavily"
        return httpx.Response(200, json=tavilyPayload())

    patchTransport(monkeypatch, handler)
    result = asyncio.run(WebSearchService(settings).search("FastAPI 最新版本"))
    assert result.provider == "tavily"
    assert result.answer == "摘要答案"
    assert len(result.sources) == 2
    assert result.fetchedAt.endswith("Z")
    assert calls == ["/search"]


def test_search_falls_back_to_serpapi(settings, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if "tavily" in str(request.url) or request.url.path == "/search" and "api_key" not in str(request.url):
            return httpx.Response(500, json={"error": "boom"})
        return httpx.Response(
            200,
            json={
                "organic_results": [
                    {
                        "title": "FastAPI 0.168.1",
                        "link": "https://pypi.org/project/fastapi/",
                        "snippet": "最新版本发布",
                        "date": "2026-12-01",
                    }
                ]
            },
        )

    patchTransport(monkeypatch, handler)
    result = asyncio.run(WebSearchService(settings).search("FastAPI 最新版本"))
    assert result.provider == "serpapi"
    assert len(result.sources) == 1


def test_search_degrades_when_all_sources_fail(settings, monkeypatch):
    patchTransport(monkeypatch, lambda request: httpx.Response(503))
    result = asyncio.run(WebSearchService(settings).search("FastAPI 最新版本"))
    assert result.degraded is True
    assert result.hasContent is False
    assert "Tavily" in result.reason or "SerpApi" in result.reason


def test_search_degrades_on_timeout(settings, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout")

    patchTransport(monkeypatch, handler)
    result = asyncio.run(WebSearchService(settings).search("实时股价"))
    assert result.degraded is True
    assert result.hasContent is False


def test_search_degrades_when_not_configured():
    service = WebSearchService(AppSettings(tavily_api_key="", serpapi_api_key=""))
    assert service.enabled is False
    result = asyncio.run(service.search("最新新闻"))
    assert result.degraded is True
    assert "未配置" in result.reason


def test_search_degrades_when_disabled():
    service = WebSearchService(
        AppSettings(tavily_api_key="k", web_search_enabled=False)
    )
    assert service.enabled is False
    result = asyncio.run(service.search("最新新闻"))
    assert result.degraded is True


def test_search_empty_query_degrades(settings):
    result = asyncio.run(WebSearchService(settings).search("   "))
    assert result.degraded is True


def test_cache_reuses_result(settings, monkeypatch):
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(200, json=tavilyPayload())

    patchTransport(monkeypatch, handler)
    service = WebSearchService(settings)
    first = asyncio.run(service.search("FastAPI 最新版本"))
    second = asyncio.run(service.search("  fastapi   最新版本？ "))
    assert first.hasContent and second.hasContent
    assert calls["count"] == 1


def test_cache_disabled_when_ttl_zero(monkeypatch):
    settings = AppSettings(
        tavily_api_key="k", web_search_cache_ttl_sec=0, web_search_timeout_sec=5
    )
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(200, json=tavilyPayload())

    patchTransport(monkeypatch, handler)
    service = WebSearchService(settings)
    asyncio.run(service.search("同一查询"))
    asyncio.run(service.search("同一查询"))
    assert calls["count"] == 2


def test_degraded_result_not_cached(settings, monkeypatch):
    state = {"fail": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if state["fail"]:
            return httpx.Response(503)
        return httpx.Response(200, json=tavilyPayload())

    patchTransport(monkeypatch, handler)
    service = WebSearchService(settings)
    first = asyncio.run(service.search("FastAPI 最新版本"))
    assert first.degraded is True
    state["fail"] = False
    second = asyncio.run(service.search("FastAPI 最新版本"))
    assert second.hasContent is True


def test_format_sources_for_prompt_contains_metadata():
    result = SearchResult(
        query="FastAPI 最新版本",
        answer="最新版本 0.168.1",
        sources=[
            SearchSource(
                title="发布说明",
                url="https://fastapi.tiangolo.com/release-notes/",
                snippet="0.168.1",
                provider="tavily",
                published="2026-12-01",
            )
        ],
        provider="tavily",
        fetchedAt="2026-12-15T10:00:00Z",
    )
    text = formatSourcesForPrompt(result)
    assert "获取时间：2026-12-15T10:00:00Z" in text
    assert "[1] 发布说明" in text
    assert "https://fastapi.tiangolo.com/release-notes/" in text
    assert "发布时间：2026-12-01" in text


def test_format_sources_appendix_marks_links():
    result = SearchResult(
        query="q",
        sources=[
            SearchSource(title="标题一", url="https://a.example.com", snippet="s", provider="tavily")
        ],
        fetchedAt="2026-12-15T10:00:00Z",
    )
    text = formatSourcesAppendix(result)
    assert "**参考来源**" in text
    assert "[标题一](https://a.example.com)" in text
    assert "获取时间：2026-12-15T10:00:00Z" in text


def test_format_sources_appendix_empty_when_no_sources():
    assert formatSourcesAppendix(SearchResult(query="q")) == ""
    assert formatSourcesForPrompt(SearchResult(query="q")) == ""
