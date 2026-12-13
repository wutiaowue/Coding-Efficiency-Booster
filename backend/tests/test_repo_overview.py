import base64
import urllib.error

import pytest

from app.core.errors import ApiError
from app.services import repo_overview
from app.services.repo_overview import (
    MAX_BRANCH_COUNT,
    RepoOverviewService,
    _cleanSection,
    _cleanTagline,
    _lastPage,
    _stripReadme,
    parseRepoInput,
)

README_TEXT = "# Hello-World\n\nThis is a demo repository for GitHub beginners."


class FakeSummary:
    """仅实现 completeJson 的项目总结模型替身。"""

    def __init__(self, result: dict | None = None, error: Exception | None = None) -> None:
        self.result = result or {
            "tagline": "一个用于演示 GitHub 基础操作的示例仓库。",
            "sections": {
                "overview": "这是一个用于练习 GitHub 基础操作的示例仓库，覆盖仓库创建与提交流程。",
                "workflow": "打开仓库 README，按示例完成分支创建、提交与合并，再核对提交记录。",
                "features": "提供 README 与示例文件，演示 Issue、分支和 Pull Request 的基本用法。",
                "tech": "仓库以 README 文档为主，无运行时依赖，直接在 GitHub 网页操作即可。",
                "limits": "仅用于新手练习，不包含可运行工程，也不适合作为生产项目模板。",
            },
        }
        self.error = error
        self.calls = 0
        self.lastUserPrompt = ""

    async def completeJson(self, systemPrompt, userPrompt, *, maxTokens=900, temperature=0.4):
        self.calls += 1
        self.lastUserPrompt = userPrompt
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
    readmeError: Exception | None = None,
) -> None:
    """替换模块级 _requestJson，按 URL 返回仓库元数据、README 或分支数据。"""

    def fakeRequest(url: str, token: str, timeoutSec: int):
        calls.append(url)
        if "/readme" in url:
            if readmeError is not None:
                raise readmeError
            return {
                "encoding": "base64",
                "content": base64.b64encode(README_TEXT.encode("utf-8")).decode("ascii"),
            }, {}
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


def makeService(summary: FakeSummary | None = None, ttl: int = 60, summaryTtl: int = 86400):
    return RepoOverviewService("", 15, ttl, summary or FakeSummary(), summaryTtl)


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


def test_clean_tagline_and_section():
    assert _cleanTagline("“一个中文定位。”") == "一个中文定位。"
    assert _cleanTagline("项目定位：一个中文定位。") == "一个中文定位。"
    assert _cleanSection("## 项目概况\n\n第一段。\n- 第二段。") == "项目概况\n第一段。\n第二段。"
    assert len(_cleanSection("x" * 1200)) == repo_overview.SECTION_LIMIT + 1

def test_strip_readme_removes_noise():
    raw = "# 标题\n![badge](https://x/y.svg)\n```py\nprint(1)\n```\n正文内容"
    cleaned = _stripReadme(raw)
    assert "badge" not in cleaned
    assert "print(1)" not in cleaned
    assert "正文内容" in cleaned


def test_overview_maps_github_fields(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    service = makeService()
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
    # 内部字段：README 摘录供模型总结使用
    assert "This is a demo repository" in data["readme"]
    # 只有 1 个分支且无 Link 头时按 1 计
    assert data["branches"] == {"count": 1, "approximate": False, "default_branch": "master"}
    assert len(calls) == 3  # 元数据 + README + 分支


def test_branch_count_uses_last_page(monkeypatch):
    calls: list[str] = []
    link = '<https://api.github.com/repositories/1/branches?per_page=1&page=31>; rel="last"'
    installGithub(monkeypatch, calls, branchPayload=[{"name": "master"}], branchHeaders={"link": link})
    data = makeService().getOverview("octocat/Hello-World")
    assert data["branches"]["count"] == 31
    assert data["branches"]["approximate"] is False


def test_branch_count_capped_and_marked_approximate(monkeypatch):
    calls: list[str] = []
    link = f'<https://api.github.com/repositories/1/branches?per_page=1&page={MAX_BRANCH_COUNT + 20}>; rel="last"'
    installGithub(monkeypatch, calls, branchPayload=[{"name": "main"}], branchHeaders={"link": link})
    data = makeService().getOverview("octocat/Hello-World")
    assert data["branches"]["count"] == MAX_BRANCH_COUNT
    assert data["branches"]["approximate"] is True


def test_branch_failure_degrades_with_note(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls, branchError=urllib.error.URLError("boom"))
    data = makeService().getOverview("octocat/Hello-World")
    assert data["branches"]["count"] is None
    assert "分支数读取失败" in data["branches"]["note"]
    assert data["stars"] == 4067


def test_readme_failure_degrades_without_blocking(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls, readmeError=urllib.error.URLError("boom"))
    data = makeService().getOverview("octocat/Hello-World")
    assert data["readme"] == ""
    assert data["stars"] == 4067


def test_cache_hit_and_force_refresh(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    service = makeService()

    first = service.getOverview("octocat/Hello-World")
    second = service.getOverview("https://github.com/octocat/hello-world")
    assert first["cached"] is False
    assert second["cached"] is True
    assert len(calls) == 3  # 命中缓存不再请求 GitHub

    refreshed = service.getOverview("octocat/Hello-World", forceRefresh=True)
    assert refreshed["cached"] is False
    assert len(calls) == 6


def test_cache_ttl_zero_always_refetches(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    service = makeService(ttl=0)
    service.getOverview("octocat/Hello-World")
    service.getOverview("octocat/Hello-World")
    assert len(calls) == 6


def test_attach_summary_uses_model(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    summary = FakeSummary(
        {
            "tagline": "面向初学者的 GitHub 示例仓库。",
            "sections": {
                "overview": "这是一个用于演示 GitHub 基础操作的仓库，覆盖仓库创建与提交。",
                "workflow": "按 README 提示创建分支、提交改动并合并到主分支。",
                "features": "包含 README 与示例文件，演示 Issue 与 Pull Request 流程。",
                "tech": "以文档为主，无运行时依赖，直接在 GitHub 上操作。",
                "limits": "仅用于新手练习，不包含可运行工程。",
            },
        }
    )
    service = makeService(summary)
    overview = service.getOverview("octocat/Hello-World")
    assert overview["description"] == "My first repository on GitHub!"

    import asyncio

    data = asyncio.run(service.attachSummary(overview))

    assert data["description"] == "面向初学者的 GitHub 示例仓库。"
    assert data["description_source"] == "llm"
    assert data["summary"].startswith("## 项目概况\n")
    # 五个章节标题齐全且顺序固定；元数据由卡片字段展示，总结正文不再重复
    for title in repo_overview.SECTION_TITLES.values():
        assert f"## {title}" in data["summary"]
    assert data["summary"].index("## 项目概况") < data["summary"].index("## 工作流程")
    assert "主语言 Python" not in data["summary"]
    assert "这是一个用于演示 GitHub 基础操作的仓库" in data["summary"]
    assert data["summary_source"] == "llm"
    assert data["note"] is None
    assert summary.calls == 1
    # README 摘录与元数据都参与提示词
    assert "This is a demo repository" in summary.lastUserPrompt
    assert '"stars": 4067' in summary.lastUserPrompt
    assert '"license": "MIT"' in summary.lastUserPrompt
    assert '"default_branch": "master"' in summary.lastUserPrompt


def test_attach_summary_degrades_to_metadata(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    service = makeService(FakeSummary(error=RuntimeError("boom")))
    overview = service.getOverview("octocat/Hello-World")

    import asyncio

    data = asyncio.run(service.attachSummary(overview))

    assert data["summary_source"] == "metadata"
    assert data["description_source"] == "metadata"
    assert data["note"] == "项目总结生成失败（模型不可用或未配置），仓库核心字段见卡片上方信息"
    assert "Python" in data["description"]
    assert "项目总结暂不可用" in data["summary"]
    assert "## 项目概况" in data["summary"]
    # 降级时缺失章节如实标注，不编造内容，也不重复展示元数据
    assert "未获取到该章节信息。" in data["summary"]
    assert "主语言 Python" not in data["summary"]
    assert data["summary"] != "My first repository on GitHub!"


def test_attach_summary_cached(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    summary = FakeSummary()
    service = makeService(summary)
    overview = service.getOverview("octocat/Hello-World")

    import asyncio

    first = asyncio.run(service.attachSummary(overview))
    second = asyncio.run(service.attachSummary(overview))
    assert first["summary"] == second["summary"]
    # 总结缓存命中时不重复调用模型（手动刷新也只刷新元数据）
    assert summary.calls == 1


def test_attach_summary_empty_output_degrades(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    service = makeService(FakeSummary({"tagline": "", "summary": ""}))
    overview = service.getOverview("octocat/Hello-World")

    import asyncio

    data = asyncio.run(service.attachSummary(overview))
    assert data["summary_source"] == "metadata"
    assert data["note"] is not None


def test_invalid_repo_url_raises_400(monkeypatch):
    service = makeService()
    with pytest.raises(ApiError) as exc:
        service.getOverview("https://gitlab.com/owner/repo")
    assert exc.value.statusCode == 400
    assert exc.value.code == "INVALID_REPO_URL"


def test_repo_not_found_maps_404(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls, repoError=repo_overview.GithubHttpError(404, {}))
    with pytest.raises(ApiError) as exc:
        makeService().getOverview("octocat/missing")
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
    with pytest.raises(ApiError) as exc:
        makeService().getOverview("octocat/Hello-World")
    assert exc.value.statusCode == 429
    assert exc.value.code == "GITHUB_RATE_LIMITED"


def test_network_failure_maps_503(monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls, repoError=urllib.error.URLError("timeout"))
    with pytest.raises(ApiError) as exc:
        makeService().getOverview("octocat/Hello-World")
    assert exc.value.statusCode == 503
    assert exc.value.code == "GITHUB_UNAVAILABLE"


def fakeSummaryComplete(success: bool = True):
    async def completeJson(self, systemPrompt, userPrompt, *, maxTokens=900, temperature=0.4):
        if not success:
            raise RuntimeError("model down")
        return {
            "tagline": "示例仓库的中文定位。",
            "sections": {
                "overview": "第一段：示例仓库的项目概况。",
                "workflow": "第二段：从克隆仓库到提交改动的流程。",
                "features": "第三段：示例仓库提供的主要功能。",
                "tech": "第四段：技术栈与运行方式。",
                "limits": "第五段：使用限制与注意事项。",
            },
        }

    return completeJson


def test_api_overview_ok(client, monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    monkeypatch.setattr(
        "app.services.summary_llm.SummaryClient.completeJson",
        fakeSummaryComplete(True),
        raising=True,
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
    assert data["description"] == "示例仓库的中文定位。"
    assert data["summary"].startswith("## 项目概况\n")
    assert "第一段：示例仓库的项目概况。" in data["summary"]
    assert "## 主要限制与注意事项" in data["summary"]
    assert data["summary_source"] == "llm"
    assert data["note"] is None
    assert "readme" not in data


def test_api_overview_summary_degrades_when_model_fails(client, monkeypatch):
    calls: list[str] = []
    installGithub(monkeypatch, calls)
    monkeypatch.setattr(
        "app.services.summary_llm.SummaryClient.completeJson",
        fakeSummaryComplete(False),
        raising=True,
    )
    response = client.get("/api/v1/repos/overview", params={"repo_url": "octocat/Hello-World"})
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["summary_source"] == "metadata"
    assert data["note"] == "项目总结生成失败（模型不可用或未配置），仓库核心字段见卡片上方信息"
    assert "项目总结暂不可用" in data["summary"]
    assert "主语言 Python" not in data["summary"]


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

def test_attach_about_uses_model_and_skips_sections(monkeypatch):
    import asyncio

    calls: list[str] = []
    installGithub(monkeypatch, calls)
    summary = FakeSummary({"about": "面向初学者的 GitHub 示例仓库，演示 Issue 与分支流程。"})
    service = makeService(summary)
    overview = service.getOverview("octocat/Hello-World")

    data = asyncio.run(service.attachAbout(overview))
    assert data["description"] == "面向初学者的 GitHub 示例仓库，演示 Issue 与分支流程。"
    assert data["description_source"] == "llm"
    assert data["summary"] is None
    assert summary.calls == 1
    assert '"about": "My first repository on GitHub!"' in summary.lastUserPrompt

    cached = asyncio.run(service.attachAbout(overview))
    assert cached["description"] == data["description"]
    assert summary.calls == 1


def test_attach_about_degrades_to_metadata(monkeypatch):
    import asyncio

    calls: list[str] = []
    installGithub(monkeypatch, calls)
    service = makeService(FakeSummary(error=RuntimeError("boom")))
    overview = service.getOverview("octocat/Hello-World")

    data = asyncio.run(service.attachAbout(overview))
    assert data["description_source"] == "metadata"
    assert data["summary"] is None
    assert data["note"]
    assert "Python 语言开源仓库" in data["description"]

def test_attach_abouts_batch_translates_and_caches(monkeypatch):
    import asyncio

    calls: list[str] = []
    installGithub(monkeypatch, calls)
    summary = FakeSummary(
        {
            "items": [
                {"full_name": "octocat/Hello-World", "about": "面向初学者的 GitHub 示例仓库。"},
                {"full_name": "pallets/flask", "about": "轻量级 Python Web 框架。"},
            ]
        }
    )
    service = makeService(summary)
    items = [
        {
            "full_name": "octocat/Hello-World",
            "language": "Python",
            "topics": [],
            "stars": 1,
            "description": "My first repository on GitHub",
        },
        {
            "full_name": "pallets/flask",
            "language": "Python",
            "topics": [],
            "stars": 2,
            "description": "The Python micro framework",
        },
    ]

    out = asyncio.run(service.attachAbouts(items))
    assert [entry["description"] for entry in out] == [
        "面向初学者的 GitHub 示例仓库。",
        "轻量级 Python Web 框架。",
    ]
    assert all(entry["description_source"] == "llm" for entry in out)
    assert summary.calls == 1

    # 再次调用命中 24h 缓存，不再请求模型
    again = asyncio.run(service.attachAbouts(items))
    assert summary.calls == 1
    assert again[0]["description"] == out[0]["description"]


def test_attach_abouts_reuses_chinese_about_and_falls_back(monkeypatch):
    import asyncio

    calls: list[str] = []
    installGithub(monkeypatch, calls)
    service = makeService(FakeSummary({"items": []}))
    items = [
        {
            "full_name": "owner/cn",
            "language": "Python",
            "topics": [],
            "stars": 10,
            "description": "一个中文的仓库简介",
        },
        {
            "full_name": "owner/en",
            "language": "Python",
            "topics": ["demo"],
            "stars": 20,
            "description": "An English about",
        },
    ]

    out = asyncio.run(service.attachAbouts(items))
    assert out[0]["description"] == "一个中文的仓库简介"
    assert out[0]["description_source"] == "github"
    assert out[1]["description_source"] == "metadata"
    assert "Python 语言开源仓库" in out[1]["description"]
