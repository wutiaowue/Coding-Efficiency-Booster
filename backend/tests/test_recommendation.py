"""项目推荐：画像构建、检索式、打分、缓存与降级。"""

from __future__ import annotations

import pytest

from app.core.errors import ApiError
from app.services.recommendation import (
    MAX_ITEMS,
    MAX_PER_LANGUAGE,
    RecommendationService,
    buildProfile,
    buildQueries,
    scoreCandidate,
)
from app.services.repo_overview import GithubHttpError


class FakeStore:
    def __init__(self, signals: dict) -> None:
        self._signals = signals

    def listHistorySignals(self, taskLimit: int = 200, summaryLimit: int = 50) -> dict:
        return self._signals


def makeSignals() -> dict:
    return {
        "tasks": [
            {
                "repo_url": "https://github.com/pallets/flask",
                "language": "python",
                "requirement": "新增推荐接口并补充缓存，使用 fastapi 重构测试",
            },
            {
                "repo_url": "https://github.com/expressjs/express",
                "language": "node",
                "requirement": "修复路由匹配缺陷并补充测试",
            },
        ],
        "summaries": [
            {
                "full_name": "punkpeye/awesome-mcp-servers",
                "language": "Python",
                "topics": ["mcp", "python", "servers"],
            }
        ],
    }


def makeRepo(
    fullName: str,
    *,
    language: str = "Python",
    topics: list[str] | None = None,
    description: str = "a project",
    stars: int = 120,
    fork: bool = False,
    archived: bool = False,
) -> dict:
    return {
        "full_name": fullName,
        "html_url": f"https://github.com/{fullName}",
        "language": language,
        "topics": topics or [],
        "description": description,
        "stargazers_count": stars,
        "fork": fork,
        "archived": archived,
    }


def test_build_profile_collects_languages_topics_keywords_and_repos():
    profile = buildProfile(makeSignals())

    languages = {item["name"]: item["count"] for item in profile["languages"]}
    assert languages["Python"] == 3  # 1 个任务 + 1 条总结按 2 计
    assert languages["JavaScript"] == 1
    assert "mcp" in profile["topics"]
    assert "推荐" in profile["keywords"]
    assert "fastapi" in profile["keywords"]
    assert "修复" not in profile["keywords"]
    assert "pallets/flask" in profile["repos"]
    assert "punkpeye/awesome-mcp-servers" in profile["repos"]


def test_build_queries_prefers_language_topic_and_caps_limit():
    profile = buildProfile(makeSignals())
    queries = buildQueries(profile, 3)
    assert len(queries) == 3
    assert queries[0] == "language:Python topic:mcp archived:false"
    assert all("archived:false" in query for query in queries)

    empty = buildQueries({"languages": [], "topics": [], "keywords": []}, 3)
    assert empty == []


def test_score_candidate_rewards_language_topic_and_keyword():
    profile = buildProfile(makeSignals())
    strong, strongReason = scoreCandidate(
        makeRepo("owner/a", topics=["mcp"], description="推荐缓存 fastapi 工具", stars=5000),
        profile,
    )
    weak, weakReason = scoreCandidate(
        makeRepo("owner/b", language="Ruby", stars=10), profile
    )
    assert strong > weak
    assert "主语言 Python" in strongReason
    assert "mcp" in strongReason
    assert weakReason == ""


def test_recommend_ranks_excludes_owned_and_limits_items():
    calls: list[str] = []
    repos = [
        makeRepo("owner/strong", topics=["mcp"], description="推荐 fastapi 缓存", stars=8000),
        makeRepo("owner/medium", topics=["mcp"], stars=200),
        makeRepo("owner/weak", language="Ruby", stars=5),
        makeRepo("pallets/flask", topics=["mcp"], stars=900),  # 历史项目，需排除
        makeRepo("owner/fork", topics=["mcp"], fork=True),
    ]

    def fakeFetch(url: str, token: str, timeout: int):
        calls.append(url)
        return {"items": repos}, {}

    service = RecommendationService(
        FakeStore(makeSignals()),
        token="",
        timeoutSec=5,
        cacheTtlSec=600,
        queryLimit=1,
        fetchJson=fakeFetch,
    )
    result = service.recommend(limit=MAX_ITEMS)

    assert len(calls) == 1
    names = [item["full_name"] for item in result["items"]]
    assert names[0] == "owner/strong"
    assert "pallets/flask" not in names
    assert "owner/fork" not in names
    assert "owner/weak" not in names
    assert result["items"][0]["match_score"] > result["items"][1]["match_score"]
    assert result["items"][0]["match_reason"]
    assert result["items"][0]["repo_url"].startswith("https://github.com/")
    assert result["reason"] is None


def test_recommend_cache_hit_and_refresh():
    calls: list[str] = []

    def fakeFetch(url: str, token: str, timeout: int):
        calls.append(url)
        return {"items": [makeRepo("owner/strong", topics=["mcp"], stars=9000)]}, {}

    service = RecommendationService(
        FakeStore(makeSignals()),
        token="",
        timeoutSec=5,
        cacheTtlSec=600,
        queryLimit=1,
        fetchJson=fakeFetch,
    )
    first = service.recommend()
    second = service.recommend()
    assert len(calls) == 1
    assert first["cached"] is False
    assert second["cached"] is True

    service.recommend(refresh=True)
    assert len(calls) == 2


def test_recommend_without_history_returns_empty_reason():
    calls: list[str] = []

    def fakeFetch(url: str, token: str, timeout: int):
        calls.append(url)
        return {"items": []}, {}

    service = RecommendationService(
        FakeStore({"tasks": [], "summaries": []}),
        token="",
        timeoutSec=5,
        fetchJson=fakeFetch,
    )
    result = service.recommend()
    assert result["items"] == []
    assert result["reason"] == "NO_HISTORY"
    assert calls == []


def test_recommend_reports_no_match_when_scores_too_low():
    def fakeFetch(url: str, token: str, timeout: int):
        return {"items": [makeRepo("owner/weak", language="Ruby", stars=1)]}, {}

    service = RecommendationService(
        FakeStore(makeSignals()),
        token="",
        timeoutSec=5,
        queryLimit=1,
        fetchJson=fakeFetch,
    )
    result = service.recommend()
    assert result["items"] == []
    assert result["reason"] == "NO_MATCH"


def test_recommend_maps_github_failures_to_api_errors():
    def rateLimited(url: str, token: str, timeout: int):
        raise GithubHttpError(403, {"x-ratelimit-remaining": "0"})

    service = RecommendationService(
        FakeStore(makeSignals()), token="", timeoutSec=5, queryLimit=1, fetchJson=rateLimited
    )
    with pytest.raises(ApiError) as excInfo:
        service.recommend()
    assert excInfo.value.statusCode == 429
    assert excInfo.value.code == "GITHUB_RATE_LIMITED"

    def broken(url: str, token: str, timeout: int):
        raise GithubHttpError(500, {})

    service = RecommendationService(
        FakeStore(makeSignals()), token="", timeoutSec=5, queryLimit=1, fetchJson=broken
    )
    with pytest.raises(ApiError) as excInfo:
        service.recommend()
    assert excInfo.value.statusCode == 503
    assert excInfo.value.code == "GITHUB_UNAVAILABLE"


def test_recommend_clamps_limit_to_six():
    def fakeFetch(url: str, token: str, timeout: int):
        return {
            "items": [
                makeRepo(f"owner/repo{index}", topics=["mcp"], stars=5000 - index)
                for index in range(9)
            ]
        }, {}

    service = RecommendationService(
        FakeStore(makeSignals()), token="", timeoutSec=5, queryLimit=1, fetchJson=fakeFetch
    )
    assert len(service.recommend(limit=20)["items"]) == MAX_ITEMS

def test_task_language_normalizes_detected_profiles_and_github_names():
    profile = buildProfile(
        {
            "tasks": [
                {"repo_url": "https://github.com/a/b", "language": "java-maven", "requirement": ""},
                {"repo_url": "https://github.com/c/d", "language": "java-gradle", "requirement": ""},
                {"repo_url": "https://github.com/e/f", "language": "node", "requirement": ""},
            ],
            "summaries": [
                {"full_name": "g/h", "language": "Jupyter Notebook", "topics": []},
            ],
        }
    )
    languages = {item["name"]: item["count"] for item in profile["languages"]}
    assert languages["Java"] == 2
    assert languages["JavaScript"] == 1
    assert languages["Jupyter Notebook"] == 2


def test_keyword_scoring_uses_word_boundary():
    profile = {"languages": [], "topics": [], "keywords": ["int"]}
    score, reason = scoreCandidate(makeRepo("owner/x", language="Ruby", description="integration platform"), profile)
    assert score == 0
    assert reason == ""


def test_recommend_skips_invalid_query_and_keeps_other_results():
    calls: list[str] = []

    def fakeFetch(url: str, token: str, timeout: int):
        calls.append(url)
        if len(calls) == 1:
            raise GithubHttpError(422, {})
        return {"items": [makeRepo("owner/strong", topics=["mcp"], stars=7000)]}, {}

    service = RecommendationService(
        FakeStore(makeSignals()),
        token="",
        timeoutSec=5,
        queryLimit=2,
        fetchJson=fakeFetch,
    )
    result = service.recommend()
    assert len(calls) == 2
    assert result["items"][0]["full_name"] == "owner/strong"

def test_recommend_keeps_language_diversity():
    repos = [
        makeRepo(f"owner/py{index}", language="Python", topics=["mcp"], stars=900 - index)
        for index in range(3)
    ] + [
        makeRepo(f"owner/js{index}", language="JavaScript", topics=["mcp"], stars=800 - index)
        for index in range(4)
    ]

    def fakeFetch(url: str, token: str, timeout: int):
        return {"items": repos}, {}

    service = RecommendationService(
        FakeStore(makeSignals()), token="", timeoutSec=5, queryLimit=1, fetchJson=fakeFetch
    )
    items = service.recommend()["items"]
    languages = [item["language"] for item in items]
    assert len(items) == MAX_ITEMS
    assert set(languages) == {"Python", "JavaScript"}
    assert languages.count("JavaScript") == MAX_PER_LANGUAGE


def test_chinese_intro_prefers_cjk_description_and_falls_back_to_metadata():
    from app.services.recommendation import chineseIntro

    assert chineseIntro({"description": "一个中文简介", "language": "Python"}) == "一个中文简介"
    intro = chineseIntro(
        {
            "description": "English about text",
            "language": "Java",
            "topics": ["ai-agents", "api"],
            "stargazers_count": 1800,
        }
    )
    assert intro == "Java 开源项目，方向：ai-agents、api，GitHub 星标 1,800。"


def test_recommend_items_include_chinese_intro():
    def fakeFetch(url: str, token: str, timeout: int):
        return {"items": [makeRepo("owner/strong", topics=["mcp"], stars=8000)]}, {}

    service = RecommendationService(
        FakeStore(makeSignals()), token="", timeoutSec=5, queryLimit=1, fetchJson=fakeFetch
    )
    item = service.recommend()["items"][0]
    assert item["intro"]
    assert "开源项目" in item["intro"]
    assert "a project" not in item["intro"]
