"""公开仓库概况：只读抓取仓库元数据与分支数，进程内 TTL 缓存，失败按语义分类。

数据源为 GitHub REST API：
- `GET /repos/{owner}/{repo}` 取仓库元数据；
- `GET /repos/{owner}/{repo}/readme` 取 README 摘要，作为项目总结的依据；
- `GET /repos/{owner}/{repo}/branches?per_page=1` 取分支总数（读 Link 头末页页码，单次请求即可精确计数）。
项目总结（一句话定位 + 多段总结）由阿里云百炼模型生成，未配置或失败时降级为元数据摘要。
"""

from __future__ import annotations

import base64
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request

from app.core.errors import ApiError
from app.core.utils import utcNowIso
from app.services.summary_llm import SummaryClient, SummaryLlmError

logger = logging.getLogger(__name__)

API_ROOT = "https://api.github.com"
USER_AGENT = "coding-assistant"

# 分支数上限：超过后只标注近似值，避免展示无意义的大数字
MAX_BRANCH_COUNT = 5000
TOPICS_LIMIT = 8
DESCRIPTION_LIMIT = 500
TAGLINE_LIMIT = 80
SUMMARY_LIMIT = 2400
SECTION_LIMIT = 400
README_LIMIT = 3000

# 项目总结固定模板：标题由服务端统一生成，模型只填内容
SECTION_KEYS = ("overview", "workflow", "features", "tech", "limits")
SECTION_TITLES = {
    "overview": "项目概况",
    "workflow": "工作流程",
    "features": "主要功能",
    "tech": "技术与运行方式",
    "limits": "主要限制与注意事项",
}

SUMMARY_SYSTEM_PROMPT = (
    "你是开源项目分析编辑。根据给定的仓库元数据与 README 摘录，用简体中文输出一个 JSON 对象："
    '{"tagline": "一句话定位（不超过 40 字）", '
    '"sections": {'
    '"overview": "项目概况：项目是什么、解决什么问题（3–5 句）", '
    '"workflow": "工作流程：从安装/接入到产出结果的主要步骤或典型调用流程（3–4 句）", '
    '"features": "主要功能：核心能力与主要模块，逐项说明（3–5 句）", '
    '"tech": "技术与运行方式：技术栈、依赖、运行环境、安装与启动方式（3–4 句）", '
    '"limits": "主要限制与注意事项：使用限制、已知约束、版本与依赖要求（2–4 句；'
    'README 未说明时写\"README 未明确说明\"，不要编造）"'
    "}}。"
    "要求：只依据给定信息，不编造未提供的功能；不要逐字翻译或照抄英文 About 与 README；"
    "每个章节至少 3 句、写足具体信息（模块名、命令、依赖名、版本要求、适用场景等）；"
    "章节标题由服务端生成，正文中不要输出 Markdown 标题；"
    "忽略 README 中的徽章、贡献指南、捐赠、致谢与社区活动；不要营销话术、表情符号或 Markdown 标记。"
)

# 推荐卡片弹窗只需要一句中文 About：单独用短提示词，不再生成 5 章节总结
ABOUT_SYSTEM_PROMPT = (
    "你是开源项目编辑。把给定仓库的英文 About 改写为一句简体中文介绍，要求："
    "不超过 60 字；说明项目是什么、解决什么问题或适用场景；"
    "保留仓库名与关键专有名词；不要营销话术、不要表情符号、不要 Markdown。"
    '只输出 JSON：{"about": "简体中文介绍"}。'
)

# 推荐列表一次生成 6 条中文 About：一次批量调用，避免逐卡请求模型
ABOUT_BATCH_SYSTEM_PROMPT = (
    "你是开源项目编辑。为给定的多个仓库各写一句简体中文介绍，要求："
    "每句不超过 60 字；说明项目是什么、解决什么问题或适用场景；"
    "保留仓库名与关键专有名词；不要营销话术、不要表情符号、不要 Markdown；"
    "逐条输出，不要合并或遗漏。"
    '只输出 JSON：{"items": [{"full_name": "owner/repo", "about": "简体中文介绍"}]}。'
)

CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]")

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


def _cleanTagline(text: str) -> str:
    """去掉模型可能附带的引号、前缀与换行，并限制长度。"""
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    cleaned = cleaned.strip("“”\"'` ")
    for prefix in ("项目定位：", "定位：", "简介：", "一句话：", "tagline："):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()
    return cleaned if len(cleaned) <= TAGLINE_LIMIT else cleaned[:TAGLINE_LIMIT] + "…"


def _cleanSection(text: str) -> str:
    """单章节内容：去掉模型自带的标题/列表符号与多余空行，限制长度。"""
    lines = []
    for raw in (text or "").replace("\r", "").split("\n"):
        line = re.sub(r"^[#>*\-\s]+", "", raw).strip()
        if line:
            lines.append(line)
    cleaned = "\n".join(lines)
    return cleaned if len(cleaned) <= SECTION_LIMIT else cleaned[:SECTION_LIMIT] + "…"


def _stripReadme(text: str) -> str:
    """README 去噪：移除图片/徽章/HTML 与代码块，压缩空行。"""
    cleaned = re.sub(r"```.*?```", " ", text or "", flags=re.DOTALL)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", cleaned)
    cleaned = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


class RepoOverviewService:
    """仓库概况读取与缓存；元数据与项目总结分别缓存，键均为 owner/repo（小写）。"""

    def __init__(
        self,
        token: str,
        timeoutSec: int,
        cacheTtlSec: int,
        summaryClient: SummaryClient,
        summaryTtlSec: int = 86400,
    ) -> None:
        self._token = token
        self._timeoutSec = timeoutSec
        self._cacheTtlSec = cacheTtlSec
        self._summaryClient = summaryClient
        self._summaryTtlSec = summaryTtlSec
        self._cache: dict[str, dict] = {}
        self._summaryCache: dict[str, dict] = {}
        self._aboutCache: dict[str, dict] = {}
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

    async def attachSummary(self, overview: dict) -> dict:
        """为概况补充一句话定位与项目总结；总结单独缓存，模型不可用时降级并标注来源。"""
        cacheKey = str(overview.get("full_name") or "").lower()
        cached = self._getCachedSummary(cacheKey)
        if cached is not None:
            return {**overview, **cached}
        tagline, summary, source, note = await self._summarize(overview)
        entry = {
            "description": tagline,
            "description_source": source,
            "summary": summary,
            "summary_source": source,
            "note": note,
        }
        self._storeSummary(cacheKey, entry)
        return {**overview, **entry}

    async def attachAbout(self, overview: dict) -> dict:
        """为推荐卡片补充一句简体中文 About；不生成 5 章节总结，也不写入历史。"""
        cacheKey = str(overview.get("full_name") or "").lower()
        cached = self._getCachedAbout(cacheKey)
        if cached is not None:
            return {**overview, **cached}
        try:
            payload = await self._summaryClient.completeJson(
                ABOUT_SYSTEM_PROMPT,
                json.dumps(
                    {
                        "full_name": overview.get("full_name"),
                        "language": overview.get("language"),
                        "topics": overview.get("topics") or [],
                        "stars": overview.get("stars"),
                        "about": overview.get("description"),
                    },
                    ensure_ascii=False,
                ),
                maxTokens=220,
                temperature=0.3,
            )
            about = _cleanTagline(str((payload or {}).get("about") or ""))
            if not about:
                raise SummaryLlmError("模型未返回简体中文简介")
            entry = {
                "description": about,
                "description_source": "llm",
                "summary": None,
                "summary_source": None,
                "note": None,
            }
        except Exception as exc:  # noqa: BLE001 - 统一降级为元数据简介
            # TODO:DEGRADED: 模型未配置/调用失败时按元数据拼一句中文简介并标注来源
            logger.warning(
                "简体中文简介生成失败 repo=%s reason=%s",
                overview.get("full_name"),
                type(exc).__name__,
            )
            tagline, _ = self._metadataSummary(overview)
            entry = {
                "description": tagline,
                "description_source": "metadata",
                "summary": None,
                "summary_source": None,
                "note": "简体中文简介生成失败，已按仓库元数据展示",
            }
        self._storeAbout(cacheKey, entry)
        return {**overview, **entry}

    async def attachAbouts(self, items: list[dict]) -> list[dict]:
        """批量补充推荐卡片的简体中文 About：命中缓存或已是中文时直接复用，其余一次批量改写。

        返回与入参同序的 [{description, description_source, note}]；模型失败时按元数据降级。
        """
        results: list[dict | None] = [None] * len(items)
        pending: list[tuple[int, dict]] = []
        for index, item in enumerate(items):
            cacheKey = str(item.get("full_name") or "").lower()
            cached = self._getCachedAbout(cacheKey)
            if cached is not None:
                results[index] = cached
                continue
            about = str(item.get("description") or "").strip()
            if about and CJK_PATTERN.search(about):
                # GitHub About 已经是中文：直接作为简体中文简介使用
                entry = {"description": about, "description_source": "github", "note": None}
                self._storeAbout(cacheKey, entry)
                results[index] = entry
                continue
            pending.append((index, item))

        if pending:
            translated = await self._translateAbouts([item for _, item in pending])
            for (index, item), entry in zip(pending, translated):
                self._storeAbout(str(item.get("full_name") or "").lower(), entry)
                results[index] = entry

        return [entry or self._fallbackAbout(item) for item, entry in zip(items, results)]

    async def _translateAbouts(self, items: list[dict]) -> list[dict]:
        try:
            payload = await self._summaryClient.completeJson(
                ABOUT_BATCH_SYSTEM_PROMPT,
                json.dumps(
                    [
                        {
                            "full_name": item.get("full_name"),
                            "language": item.get("language"),
                            "topics": item.get("topics") or [],
                            "stars": item.get("stars"),
                            "about": item.get("description"),
                        }
                        for item in items
                    ],
                    ensure_ascii=False,
                ),
                maxTokens=200 + 120 * len(items),
                temperature=0.3,
            )
            mapped: dict[str, str] = {}
            entries = (payload or {}).get("items")
            if isinstance(entries, list):
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    name = str(entry.get("full_name") or "").strip().lower()
                    text = _cleanTagline(str(entry.get("about") or ""))
                    if name and text:
                        mapped[name] = text
            results: list[dict] = []
            for item in items:
                text = mapped.get(str(item.get("full_name") or "").lower())
                if text:
                    results.append(
                        {"description": text, "description_source": "llm", "note": None}
                    )
                else:
                    results.append(self._fallbackAbout(item))
            return results
        except Exception as exc:  # noqa: BLE001 - 统一降级为元数据简介
            # TODO:DEGRADED: 模型未配置/调用失败时按元数据拼中文简介并标注来源
            logger.warning("推荐中文简介批量生成失败 reason=%s", type(exc).__name__)
            return [self._fallbackAbout(item) for item in items]

    def _fallbackAbout(self, item: dict) -> dict:
        tagline, _ = self._metadataSummary(item)
        return {
            "description": tagline,
            "description_source": "metadata",
            "note": "简体中文简介生成失败，已按仓库元数据展示",
        }

    def _getCachedSummary(self, cacheKey: str) -> dict | None:
        with self._lock:
            entry = self._summaryCache.get(cacheKey)
        if entry is None:
            return None
        if time.monotonic() - entry["at"] >= self._summaryTtlSec:
            return None
        return entry["payload"]

    def _storeSummary(self, cacheKey: str, payload: dict) -> None:
        now = time.monotonic()
        with self._lock:
            expired = [
                key
                for key, entry in self._summaryCache.items()
                if now - entry["at"] >= self._summaryTtlSec
            ]
            for key in expired:
                self._summaryCache.pop(key, None)
            self._summaryCache[cacheKey] = {"at": now, "payload": payload}

    def _getCachedAbout(self, cacheKey: str) -> dict | None:
        with self._lock:
            entry = self._aboutCache.get(cacheKey)
        if entry is None:
            return None
        if time.monotonic() - entry["at"] >= self._summaryTtlSec:
            return None
        return entry["payload"]

    def _storeAbout(self, cacheKey: str, payload: dict) -> None:
        now = time.monotonic()
        with self._lock:
            expired = [
                key
                for key, entry in self._aboutCache.items()
                if now - entry["at"] >= self._summaryTtlSec
            ]
            for key in expired:
                self._aboutCache.pop(key, None)
            self._aboutCache[cacheKey] = {"at": now, "payload": payload}

    async def _summarize(self, overview: dict) -> tuple[str, str, str, str | None]:
        userPrompt = json.dumps(
            {
                "full_name": overview.get("full_name"),
                "language": overview.get("language"),
                "topics": overview.get("topics") or [],
                "stars": overview.get("stars"),
                "forks": overview.get("forks"),
                "watchers": overview.get("watchers"),
                "open_issues": overview.get("open_issues"),
                "license": (overview.get("license") or {}).get("spdx_id"),
                "default_branch": (overview.get("branches") or {}).get("default_branch"),
                "updated_at": overview.get("updated_at"),
                "about": overview.get("description"),
                "readme": overview.get("readme") or "",
            },
            ensure_ascii=False,
        )
        try:
            payload = await self._summaryClient.completeJson(
                SUMMARY_SYSTEM_PROMPT, userPrompt, maxTokens=1400, temperature=0.4
            )
            data = payload or {}
            tagline = _cleanTagline(str(data.get("tagline") or ""))
            rawSections = data.get("sections")
            sections: dict[str, str] = {}
            if isinstance(rawSections, dict):
                for key in SECTION_KEYS:
                    value = rawSections.get(key)
                    if isinstance(value, str):
                        cleaned = _cleanSection(value)
                        if cleaned:
                            sections[key] = cleaned
            if not tagline or not sections:
                raise SummaryLlmError("模型未返回完整的定位或章节内容")
            summary = self._renderTemplate(sections)
            return tagline, summary, "llm", None
        except Exception as exc:  # noqa: BLE001 - 统一降级为元数据摘要
            # TODO:DEGRADED: 模型未配置/调用失败/返回不完整时，按模板输出降级提示并标注来源
            logger.warning(
                "项目总结生成失败 repo=%s reason=%s",
                overview.get("full_name"),
                type(exc).__name__,
            )
            tagline, summary = self._metadataSummary(overview)
            note = "项目总结生成失败（模型不可用或未配置），仓库核心字段见卡片上方信息"
            return tagline, summary, "metadata", note

    @staticmethod
    def _renderTemplate(sections: dict[str, str]) -> str:
        """按固定模板渲染总结：章节标题由服务端生成，模型只填正文，不重复展示元数据。"""
        blocks: list[str] = []
        for key in SECTION_KEYS:
            body = (sections.get(key) or "").strip() or "未获取到该章节信息。"
            blocks.append(f"## {SECTION_TITLES[key]}\n{body}")
        summary = "\n\n".join(blocks)
        return summary if len(summary) <= SUMMARY_LIMIT else summary[:SUMMARY_LIMIT] + "…"

    @staticmethod
    def _metadataSummary(overview: dict) -> tuple[str, str]:
        language = overview.get("language") or "开源"
        stars = overview.get("stars")
        taglineParts = [f"{language} 语言开源仓库"]
        if isinstance(stars, int):
            taglineParts.append(f"星标 {stars:,}")
        tagline = "，".join(taglineParts) + "。"

        # 元数据已由卡片字段单独展示，降级文案不再重复罗列
        summary = RepoOverviewService._renderTemplate(
            {"overview": "项目总结暂不可用（模型未配置或调用失败），仓库核心字段见卡片上方信息。"}
        )
        return tagline, summary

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
            "readme": self._readmeExcerpt(resolvedName),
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

    def _readmeExcerpt(self, fullName: str) -> str:
        """读取 README 纯文本摘要；缺失或失败时返回空串，仅影响总结信息量。"""
        try:
            payload, _ = _requestJson(
                f"{API_ROOT}/repos/{fullName}/readme", self._token, self._timeoutSec
            )
        except (GithubHttpError, urllib.error.URLError, OSError, ValueError) as exc:
            # TODO:DEGRADED: README 读取失败时只用仓库元数据生成项目总结，深度会下降但不影响主链路
            logger.warning("README 读取失败 repo=%s reason=%s", fullName, type(exc).__name__)
            return ""
        if not isinstance(payload, dict):
            return ""
        content = payload.get("content")
        if not isinstance(content, str) or not content:
            return ""
        try:
            if str(payload.get("encoding") or "").lower() == "base64":
                text = base64.b64decode(content).decode("utf-8", "replace")
            else:
                text = content
        except (ValueError, TypeError):
            return ""
        return _stripReadme(text)[:README_LIMIT]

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
