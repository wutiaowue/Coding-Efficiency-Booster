"""公开仓库概况：只读抓取仓库元数据与分支数，进程内 TTL 缓存，失败按语义分类。

数据源为 GitHub REST API：
- `GET /repos/{owner}/{repo}` 取仓库元数据；
- `GET /repos/{owner}/{repo}/branches?per_page=1` 取分支总数（读 Link 头末页页码，单次请求即可精确计数）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request

from app.core.errors import ApiError
from app.core.utils import utcNowIso

logger = logging.getLogger(__name__)

API_ROOT = "https://api.github.com"
USER_AGENT = "coding-assistant"

# 分支数上限：超过后只标注近似值，避免展示无意义的大数字
MAX_BRANCH_COUNT = 5000
TOPICS_LIMIT = 8
DESCRIPTION_LIMIT = 500
DESCRIPTION_ZH_LIMIT = 160

DESCRIBE_SYSTEM_PROMPT = (
    "你是开源仓库信息编辑。根据给定的仓库元数据，用简体中文写 1–2 句项目简介，"
    "说明这个项目解决什么问题、面向什么用户。要求：不要逐字翻译或照抄英文 About，"
    "不要营销话术与夸张形容，不要表情符号，不要引号或前缀。"
    "只输出 JSON：{\"description_zh\": \"...\"}"
)

# 支持 `https://github.com/owner/repo`、`github.com/owner/repo`、`owner/repo`，允许 `.git` 与结尾斜杠
URL_PATTERN = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com/(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)
SLUG_PATTERN = re.compile(
    r"^(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)
LINK_LAST_PATTERN = re.compile(r'<(?P<url>[^>]+)>;\s*rel="last"')


class GithubHttpError(Exception):
    """GitHub 返回非 2xx；保留状态码与关键响应头用于错误分类。"""

    def __init__(self, statusCode: int, headers: dict[str, str]) -> None:
        super().__init__(f"GitHub HTTP {statusCode}")
        self.statusCode = statusCode
        self.headers = headers


def parseRepoInput(value: str) -> tuple[str, str] | None:
    """把用户输入的仓库地址或标识解析为 (owner, repo)；不合法返回 None。"""
    raw = (value or "").strip()
    if not raw:
        return None
    raw = raw.split("?", 1)[0].split("#", 1)[0].strip()
    match = SLUG_PATTERN.match(raw)
    if match is None:
        match = URL_PATTERN.match(raw)
    if match is None:
        return None
    owner, repo = match.group("owner"), match.group("repo")
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if not owner or not repo:
        return None
    return owner, repo


def invalidRepoUrl(value: str) -> ApiError:
    return ApiError(
        400,
        "INVALID_REPO_URL",
        "仓库地址不合法，请填写 https://github.com/owner/repo",
        {"repo_url": (value or "")[:200]},
    )


def repoNotFound(fullName: str) -> ApiError:
    return ApiError(
        404,
        "REPO_NOT_FOUND",
        "仓库不存在或不是公开仓库",
        {"repo": fullName},
    )


def githubRateLimited(fullName: str, resetAt: str | None = None) -> ApiError:
    details = {"repo": fullName}
    if resetAt:
        details["reset_at"] = resetAt
    return ApiError(
        429,
        "GITHUB_RATE_LIMITED",
        "GitHub 接口触发限流，请稍后重试（配置 GITHUB_TOKEN 可提升限额）",
        details,
    )


def githubUnavailable(fullName: str) -> ApiError:
    return ApiError(
        503,
        "GITHUB_UNAVAILABLE",
        "GitHub 接口暂不可用，请稍后重试",
        {"repo": fullName},
    )


def _requestJson(
    url: str, token: str, timeoutSec: int
) -> tuple[object, dict[str, str]]:
    """请求 GitHub 并返回 (JSON, 响应头小写化字典)。"""
    request = urllib.request.Request(url)
    request.add_header("Accept", "application/vnd.github+json")
    request.add_header("User-Agent", USER_AGENT)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=timeoutSec) as response:
            payload = json.loads(response.read().decode("utf-8"))
            headers = {key.lower(): value for key, value in response.headers.items()}
            return payload, headers
    except urllib.error.HTTPError as exc:
        headers = {
            key.lower(): value for key, value in (exc.headers.items() if exc.headers else [])
        }
        raise GithubHttpError(exc.code, headers) from exc


def _isRateLimited(error: GithubHttpError) -> bool:
    if error.statusCode == 429:
        return True
    if error.statusCode != 403:
        return False
    return error.headers.get("x-ratelimit-remaining", "").strip() == "0"


def _lastPage(headers: dict[str, str]) -> int | None:
    link = headers.get("link") or ""
    match = LINK_LAST_PATTERN.search(link)
    if match is None:
        return None
    pageMatch = re.search(r"[?&]page=(\d+)", match.group("url"))
    if pageMatch is None:
        return None
    return int(pageMatch.group(1))


def _text(value: object, limit: int) -> str:
    text = str(value or "").strip()
    return text if len(text) <= limit else text[:limit] + "…"


def _cleanDescription(text: str) -> str:
    """去掉模型可能附带的引号、前缀与换行，并限制长度。"""
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    cleaned = cleaned.strip("“”\"'` ")
    for prefix in ("中文简介：", "简介：", "描述：", "项目简介："):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()
    return cleaned if len(cleaned) <= DESCRIPTION_ZH_LIMIT else cleaned[:DESCRIPTION_ZH_LIMIT] + "…"


class RepoOverviewService:
    """仓库概况读取与缓存；元数据与中文简介分别缓存，键均为 owner/repo（小写）。"""

    def __init__(
        self,
        token: str,
        timeoutSec: int,
        cacheTtlSec: int,
        descriptionTtlSec: int = 86400,
        describeTimeoutSec: int = 20,
    ) -> None:
        self._token = token
        self._timeoutSec = timeoutSec
        self._cacheTtlSec = cacheTtlSec
        self._descriptionTtlSec = descriptionTtlSec
        self._describeTimeoutSec = describeTimeoutSec
        self._cache: dict[str, dict] = {}
        self._descriptionCache: dict[str, dict] = {}
        self._lock = threading.Lock()

    def getOverview(self, repoInput: str, forceRefresh: bool = False) -> dict:
        slug = parseRepoInput(repoInput)
        if slug is None:
            raise invalidRepoUrl(repoInput)
        cacheKey = f"{slug[0].lower()}/{slug[1].lower()}"
        if not forceRefresh:
            cached = self._getCached(cacheKey)
            if cached is not None:
                return {**cached, "cached": True}
        payload = self._fetch(slug[0], slug[1])
        self._store(cacheKey, payload)
        return {**payload, "cached": False}

    async def attachDescription(self, overview: dict, llm) -> dict:
        """为概况补充中文简介；简介单独缓存，模型不可用时按元数据生成中文摘要并标注来源。"""
        cacheKey = str(overview.get("full_name") or "").lower()
        cached = self._getCachedDescription(cacheKey)
        if cached is not None:
            return {**overview, **cached}
        description, source, note = await self._describe(overview, llm)
        entry = {
            "description": description,
            "description_source": source,
            "description_note": note,
        }
        self._storeDescription(cacheKey, entry)
        return {**overview, **entry}

    def _getCachedDescription(self, cacheKey: str) -> dict | None:
        with self._lock:
            entry = self._descriptionCache.get(cacheKey)
        if entry is None:
            return None
        if time.monotonic() - entry["at"] >= self._descriptionTtlSec:
            return None
        return entry["payload"]

    def _storeDescription(self, cacheKey: str, payload: dict) -> None:
        now = time.monotonic()
        with self._lock:
            expired = [
                key
                for key, entry in self._descriptionCache.items()
                if now - entry["at"] >= self._descriptionTtlSec
            ]
            for key in expired:
                self._descriptionCache.pop(key, None)
            self._descriptionCache[cacheKey] = {"at": now, "payload": payload}

    async def _describe(self, overview: dict, llm) -> tuple[str, str, str | None]:
        userPrompt = json.dumps(
            {
                "full_name": overview.get("full_name"),
                "language": overview.get("language"),
                "topics": overview.get("topics") or [],
                "stars": overview.get("stars"),
                "about": overview.get("description"),
            },
            ensure_ascii=False,
        )
        try:
            payload = await asyncio.wait_for(
                llm.completeJson(
                    DESCRIBE_SYSTEM_PROMPT, userPrompt, maxTokens=300, temperature=0.3
                ),
                timeout=self._describeTimeoutSec,
            )
            text = _cleanDescription(str((payload or {}).get("description_zh") or ""))
            if not text:
                raise ValueError("模型未返回中文简介")
            return text, "llm", None
        except Exception as exc:  # noqa: BLE001 - 统一降级为中文元数据摘要
            # TODO:DEGRADED: 模型调用失败/超时/返回空时，按仓库元数据拼中文摘要，并在响应中标注来源
            logger.warning(
                "仓库中文简介生成失败 repo=%s reason=%s",
                overview.get("full_name"),
                type(exc).__name__,
            )
            return self._metadataSummary(overview), "metadata", "模型生成中文简介失败，已按仓库元数据生成摘要"

    @staticmethod
    def _metadataSummary(overview: dict) -> str:
        language = overview.get("language") or "开源"
        parts = [f"{language} 语言开源仓库"]
        stars = overview.get("stars")
        if isinstance(stars, int):
            parts.append(f"星标 {stars:,}")
        topics = [str(item) for item in (overview.get("topics") or [])][:3]
        if topics:
            parts.append("主要话题：" + "、".join(topics))
        return "，".join(parts) + "。"

    def _getCached(self, cacheKey: str) -> dict | None:
        with self._lock:
            entry = self._cache.get(cacheKey)
        if entry is None:
            return None
        if time.monotonic() - entry["at"] >= self._cacheTtlSec:
            return None
        return entry["payload"]

    def _store(self, cacheKey: str, payload: dict) -> None:
        now = time.monotonic()
        with self._lock:
            expired = [
                key
                for key, entry in self._cache.items()
                if now - entry["at"] >= self._cacheTtlSec
            ]
            for key in expired:
                self._cache.pop(key, None)
            self._cache[cacheKey] = {"at": now, "payload": payload}

    def _fetch(self, owner: str, repo: str) -> dict:
        fullName = f"{owner}/{repo}"
        try:
            data, _ = _requestJson(
                f"{API_ROOT}/repos/{owner}/{repo}", self._token, self._timeoutSec
            )
        except GithubHttpError as exc:
            raise self._mapHttpError(fullName, exc) from exc
        except (urllib.error.URLError, OSError, ValueError):
            raise githubUnavailable(fullName) from None
        if not isinstance(data, dict):
            raise githubUnavailable(fullName)

        resolvedName = str(data.get("full_name") or fullName)
        defaultBranch = str(data.get("default_branch") or "") or None
        return {
            "repo_url": f"https://github.com/{resolvedName}",
            "full_name": resolvedName,
            "name": str(data.get("name") or repo),
            "owner": str((data.get("owner") or {}).get("login") or owner),
            "description": _text(data.get("description"), DESCRIPTION_LIMIT) or None,
            "stars": int(data.get("stargazers_count") or 0),
            "forks": int(data.get("forks_count") or 0),
            "watchers": int(data.get("subscribers_count") or 0),
            "open_issues": int(data.get("open_issues_count") or 0),
            "branches": self._branchInfo(resolvedName, defaultBranch),
            "language": str(data.get("language") or "") or None,
            "license": self._licenseInfo(data.get("license")),
            "topics": [
                str(topic)
                for topic in (data.get("topics") or [])
                if isinstance(topic, str)
            ][:TOPICS_LIMIT],
            "updated_at": str(data.get("updated_at") or "") or None,
            "pushed_at": str(data.get("pushed_at") or "") or None,
            "created_at": str(data.get("created_at") or "") or None,
            "archived": bool(data.get("archived")),
            "html_url": str(data.get("html_url") or f"https://github.com/{resolvedName}"),
            "fetched_at": utcNowIso(),
            "cached": False,
        }

    def _branchInfo(self, fullName: str, defaultBranch: str | None) -> dict:
        try:
            payload, headers = _requestJson(
                f"{API_ROOT}/repos/{fullName}/branches?per_page=1",
                self._token,
                self._timeoutSec,
            )
        except (GithubHttpError, urllib.error.URLError, OSError, ValueError) as exc:
            # TODO:DEGRADED: 分支数接口失败（限流/异常/返回不合法）时保留仓库主信息，仅标注分支数不可用
            return {
                "count": None,
                "approximate": False,
                "default_branch": defaultBranch,
                "note": f"分支数读取失败：{self._branchFailureReason(exc)}",
            }
        if not isinstance(payload, list):
            return {
                "count": None,
                "approximate": False,
                "default_branch": defaultBranch,
                "note": "分支数读取失败：GitHub 返回格式不合法",
            }
        if not payload:
            return {"count": 0, "approximate": False, "default_branch": defaultBranch}
        total = _lastPage(headers)
        if total is None:
            # 只有一个分支时 GitHub 不下发 Link 头
            return {"count": 1, "approximate": False, "default_branch": defaultBranch}
        return {
            "count": min(total, MAX_BRANCH_COUNT),
            "approximate": total > MAX_BRANCH_COUNT,
            "default_branch": defaultBranch,
        }

    @staticmethod
    def _branchFailureReason(exc: Exception) -> str:
        if isinstance(exc, GithubHttpError):
            if _isRateLimited(exc):
                return "GitHub 接口限流"
            return f"GitHub 接口返回 {exc.statusCode}"
        if isinstance(exc, ValueError):
            return "响应解析失败"
        return "网络请求失败"

    @staticmethod
    def _licenseInfo(raw: object) -> dict | None:
        if not isinstance(raw, dict):
            return None
        spdx = str(raw.get("spdx_id") or "").strip()
        name = str(raw.get("name") or "").strip()
        if spdx in ("", "NOASSERTION") and not name:
            return None
        return {
            "spdx_id": spdx or None,
            "name": name or None,
        }

    @staticmethod
    def _mapHttpError(fullName: str, error: GithubHttpError) -> ApiError:
        if error.statusCode == 404:
            return repoNotFound(fullName)
        if _isRateLimited(error):
            return githubRateLimited(fullName, error.headers.get("x-ratelimit-reset"))
        if error.statusCode == 403:
            # 403 且未命中限流：通常是私有仓库或无权限访问
            return repoNotFound(fullName)
        return githubUnavailable(fullName)
