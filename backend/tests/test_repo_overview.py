import asyncio
import urllib.error

import pytest

from app.core.errors import ApiError
from app.services import repo_overview
from app.services.repo_overview import (
    MAX_BRANCH_COUNT,
    RepoOverviewService,
    _cleanDescription,
    _lastPage,
    parseRepoInput,
)


class FakeLlm:
    """仅实现 completeJson 的模型替身，用于中文简介生成。"""

    def __init__(self, result: dict | None = None, error: Exception | None = None) -> None:
        self.result = result if result is not None else {"description_zh": "一个用于演示的中文简介。"}
        self.error = error
        self.calls = 0

    async def completeJson(self, systemPrompt, userPrompt, *, maxTokens=2000, temperature=0.2):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.result


def fakeRepo(owner: str = "octocat", name: str = "Hello-World") -> dict:
    return {
        "full_name": f"{owner}/{name}",
        "name": name,
        "owner": {"login": owner},
        "description": "My first repository on GitHub!",
        "stargazers_count": 4067,
        "forks_count": 7992,
        "subscribers_count": 1752,
        "open_issues_count": 7650,
        "default_branch": "master",
        "language": "Python",
        "license": {"spdx_id": "MIT", "name": "MIT License"},
        "topics": ["demo", "sample"],
        "updated_at": "2026-12-12T12:18:04Z",
        "pushed_at": "2024-08-20T23:54:42Z",
        "created_at": "2011-01-26T19:01:12Z",
        "archived": False,
        "html_url": f"https://github.com/{owner}/{name}",
    }


def installGithub(
    monkeypatch,
    calls: list[str],
    branchPayload: object = None,
    branchHeaders: dict | None = None,
    branchError: Exception | None = None,
    repoError: Exception | None = None,
) -> None:
    """替换模块级 _requestJson，按 URL 返回仓库元数据或分支数据。"""

    def fakeRequest(url: str, token: str, timeoutSec: int):
        calls.append(url)
        if "/branches" in url:
            if branchError is not None:
                raise branchError
            if branchPayload is None:
                return [{"name": "master"}], branchHeaders or {}
            return branchPayload, branchHeaders or {}
        if repoError is not None:
            raise repoError
        return fakeRepo(), {}

    monkeypatch.setattr(repo_overview, "_requestJson", fakeRequest)


def test_parse_repo_input_variants():
    assert parseRepoInput("https://github.com/octocat/Hello-World") == ("octocat", "Hello-World")
    assert parseRepoInput("https://github.com/octocat/Hello-World.git") == ("octocat", "Hello-World")
    assert parseRepoInput("https://github.com/octocat/Hello-World/") == ("octocat", "Hello-World")
    assert parseRepoInput("github.com/octocat/Hello-World") == ("octocat", "Hello-World")
    assert parseRepoInput("octocat/Hello-World") == ("octocat", "Hello-World")
    assert parseRepoInput("  octocat/Hello-World?tab=readme  ") == ("octocat", "Hello-World")


def test_parse_repo_input_rejects_invalid():
    assert parseRepoInput("") is None
    assert parseRepoInput("https://gitlab.com/a/b") is None
    assert parseRepoInput("https://github.com/only-owner") is None
    assert parseRepoInput("not a repo") is None


def test_last_page_from_link_header():
    link = (
        '<https://api.github.com/repositories/1/branches?per_page=1&page=2>; rel="next", '
        '<https://api.github.com/repositories/1/branches?per_page=1&page=62>; rel="last"'
    )
    assert _lastPage({"link": link}) == 62
    assert _lastPage({}) is None


def test_overview_maps_github_fields(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    service = RepoOverviewService("", 15, 60)
    data = service.getOverview("https://github.com/octocat/Hello-World")

    assert data["full_name"] == "octocat/Hello-World"
    assert data["repo_url"] == "https://github.com/octocat/Hello-World"
    assert data["description"] == "My first repository on GitHub!"
    assert data["stars"] == 4067 and data["forks"] == 7992
    assert data["watchers"] == 1752 and data["open_issues"] == 7650
    assert data["language"] == "Python"
    assert data["license"] == {"spdx_id": "MIT", "name": "MIT License"}
    assert data["topics"] == ["demo", "sample"]
    assert data["updated_at"] == "2026-12-12T12:18:04Z"
    assert data["pushed_at"] == "2024-08-20T23:54:42Z"
    assert data["archived"] is False
    assert data["cached"] is False
    assert data["fetched_at"].endswith("Z")
    # 只有 1 个分支且无 Link 头时按 1 计
    assert data["branches"] == {"count": 1, "approximate": False, "default_branch": "master"}
    assert len(calls) == 2


def test_branch_count_uses_last_page(monkeypatch):
    calls: list[str] = []
    link = '<https://api.github.com/repositories/1/branches?per_page=1&page=31>; rel="last"'
    installGithub(monkeypatch, calls, branchPayload=[{"name": "master"}], branchHeaders={"link": link})
    service = RepoOverviewService("", 15, 60)
    data = service.getOverview("octocat/Hello-World")
    assert data["branches"]["count"] == 31
    assert data["branches"]["approximate"] is False


def test_branch_count_capped_and_marked_approximate(monkeypatch):
    calls: list[str] = []
    link = f'<https://api.github.com/repositories/1/branches?per_page=1&page={MAX_BRANCH_COUNT + 20}>; rel="last"'
    installGithub(monkeypatch, calls, branchPayload=[{"name": "main"}], branchHeaders={"link": link})
    service = RepoOverviewService("", 15, 60)
    data = service.getOverview("octocat/Hello-World")
    assert data["branches"]["count"] == MAX_BRANCH_COUNT
    assert data["branches"]["approximate"] is True


def test_branch_failure_degrades_with_note(monkeypatch):
    calls: list[str] = []
    installGithub(
        monkeypatch,
        calls,
        branchError=urllib.error.URLError("boom"),
    )
    service = RepoOverviewService("", 15, 60)
    data = service.getOverview("octocat/Hello-World")
    assert data["branches"]["count"] is None
    assert "分支数读取失败" in data["branches"]["note"]
    assert data["stars"] == 4067


def test_cache_hit_and_force_refresh(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    service = RepoOverviewService("", 15, 60)

    first = service.getOverview("octocat/Hello-World")
    second = service.getOverview("https://github.com/octocat/hello-world")
    assert first["cached"] is False
    assert second["cached"] is True
    assert len(calls) == 2  # 命中缓存不再请求 GitHub

    refreshed = service.getOverview("octocat/Hello-World", forceRefresh=True)
    assert refreshed["cached"] is False
    assert len(calls) == 4


def test_cache_ttl_zero_always_refetches(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    service = RepoOverviewService("", 15, 0)
    service.getOverview("octocat/Hello-World")
    service.getOverview("octocat/Hello-World")
    assert len(calls) == 4


def test_clean_description_strips_prefix_and_quotes():
    assert _cleanDescription("“一个中文简介。”") == "一个中文简介。"
    assert _cleanDescription("中文简介：一个中文简介。") == "一个中文简介。"
    assert len(_cleanDescription("x" * 400)) == repo_overview.DESCRIPTION_ZH_LIMIT + 1


def test_attach_description_uses_llm(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    service = RepoOverviewService("", 15, 60)
    overview = service.getOverview("octocat/Hello-World")
    assert overview["description"] == "My first repository on GitHub!"

    llm = FakeLlm({"description_zh": "一个用于演示的示例仓库，包含最基础的 README 与示例代码。"})
    data = asyncio.run(service.attachDescription(overview, llm))

    assert data["description"] == "一个用于演示的示例仓库，包含最基础的 README 与示例代码。"
    assert data["description_source"] == "llm"
    assert data["description_note"] is None
    assert llm.calls == 1


def test_attach_description_degrades_to_metadata_summary(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    service = RepoOverviewService("", 15, 60)
    overview = service.getOverview("octocat/Hello-World")

    llm = FakeLlm(error=RuntimeError("boom"))
    data = asyncio.run(service.attachDescription(overview, llm))

    assert data["description_source"] == "metadata"
    assert data["description_note"] == "模型生成中文简介失败，已按仓库元数据生成摘要"
    assert "Python" in data["description"]
    assert "4,067" in data["description"]
    assert data["description"] != "My first repository on GitHub!"


def test_attach_description_cached(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    service = RepoOverviewService("", 15, 60)
    overview = service.getOverview("octocat/Hello-World")
    llm = FakeLlm()

    first = asyncio.run(service.attachDescription(overview, llm))
    second = asyncio.run(service.attachDescription(overview, llm))
    assert first["description"] == second["description"]
    # 简介缓存命中时不重复调用模型（手动刷新也只刷新元数据）
    assert llm.calls == 1


def test_attach_description_empty_output_degrades(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    service = RepoOverviewService("", 15, 60)
    overview = service.getOverview("octocat/Hello-World")
    data = asyncio.run(service.attachDescription(overview, FakeLlm({"description_zh": "  "})))
    assert data["description_source"] == "metadata"
    assert data["description_note"] is not None


def test_invalid_repo_url_raises_400(monkeypatch):
    service = RepoOverviewService("", 15, 60)
    with pytest.raises(ApiError) as exc:
        service.getOverview("https://gitlab.com/owner/repo")
    assert exc.value.statusCode == 400
    assert exc.value.code == "INVALID_REPO_URL"


def test_repo_not_found_maps_404(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls, repoError=repo_overview.GithubHttpError(404, {}))
    service = RepoOverviewService("", 15, 60)
    with pytest.raises(ApiError) as exc:
        service.getOverview("octocat/missing")
    assert exc.value.statusCode == 404
    assert exc.value.code == "REPO_NOT_FOUND"


def test_rate_limited_maps_429(monkeypatch):
    calls: list[str] = []
    installGithub(
        monkeypatch,
        calls,
        repoError=repo_overview.GithubHttpError(
            403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1797000000"}
        ),
    )
    service = RepoOverviewService("", 15, 60)
    with pytest.raises(ApiError) as exc:
        service.getOverview("octocat/Hello-World")
    assert exc.value.statusCode == 429
    assert exc.value.code == "GITHUB_RATE_LIMITED"


def test_network_failure_maps_503(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls, repoError=urllib.error.URLError("timeout"))
    service = RepoOverviewService("", 15, 60)
    with pytest.raises(ApiError) as exc:
        service.getOverview("octocat/Hello-World")
    assert exc.value.statusCode == 503
    assert exc.value.code == "GITHUB_UNAVAILABLE"


def test_api_overview_ok(client, monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)

    async def fakeCompleteJson(
        self, systemPrompt, userPrompt, *, maxTokens=2000, temperature=0.2
    ):
        return {"description_zh": "示例仓库的中文简介：用于演示最基本的 Git 操作。"}

    monkeypatch.setattr(
        "app.services.llm.LlmClient.completeJson", fakeCompleteJson, raising=True
    )
    response = client.get("/api/v1/repos/overview", params={"repo_url": "octocat/Hello-World"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["trace_id"].startswith("trc_")
    data = payload["data"]
    assert data["full_name"] == "octocat/Hello-World"
    assert data["stars"] == 4067
    assert data["branches"]["default_branch"] == "master"
    assert data["license"]["spdx_id"] == "MIT"
    assert data["description"] == "示例仓库的中文简介：用于演示最基本的 Git 操作。"
    assert data["description_source"] == "llm"
    assert data["description_note"] is None


def test_api_overview_description_degrades_when_llm_fails(client, monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)

    async def failingCompleteJson(
        self, systemPrompt, userPrompt, *, maxTokens=2000, temperature=0.2
    ):
        raise RuntimeError("model down")

    monkeypatch.setattr(
        "app.services.llm.LlmClient.completeJson", failingCompleteJson, raising=True
    )
    response = client.get("/api/v1/repos/overview", params={"repo_url": "octocat/Hello-World"})
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["description_source"] == "metadata"
    assert data["description_note"] == "模型生成中文简介失败，已按仓库元数据生成摘要"
    assert data["description"] != "My first repository on GitHub!"


def test_api_overview_invalid_url(client):
    response = client.get("/api/v1/repos/overview", params={"repo_url": "https://example.com/a/b"})
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_REPO_URL"


def test_api_overview_not_found(client, monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls, repoError=repo_overview.GithubHttpError(404, {}))
    response = client.get("/api/v1/repos/overview", params={"repo_url": "octocat/missing"})
    assert response.status_code == 404
    assert response.json()["code"] == "REPO_NOT_FOUND"


def test_api_overview_missing_param(client):
    response = client.get("/api/v1/repos/overview")
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
