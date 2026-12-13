"""项目推荐：把历史任务与历史项目总结聚合成技术画像，再检索 GitHub 公开项目并打分。

数据来源：
- 工作台：`tasks` 表中的仓库、语言与需求文本；
- 项目展示：`project_summaries` 表中的仓库、主语言与 topics。

匹配维度：主语言、GitHub topics、需求关键词。检索走
`GET /search/repositories`（`q`/`sort`/`order`/`per_page`），结果按匹配度排序后最多返回 6 条。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
from collections import Counter
from typing import Any, Callable

from app.core.utils import utcNowIso
from app.services.repo_overview import (
    API_ROOT,
    GithubHttpError,
    _isRateLimited,
    _requestJson,
    githubRateLimited,
    githubUnavailable,
    parseRepoInput,
)

logger = logging.getLogger(__name__)

SEARCH_PATH = "/search/repositories"
MAX_ITEMS = 6
MIN_SCORE = 30
PER_QUERY_PAGE_SIZE = 10
TOPIC_TAG_LIMIT = 4
# 单一主语言最多占几条：避免历史里某一种语言占绝对多数时推荐结果全是同栈项目
MAX_PER_LANGUAGE = 3

# 任务检测到的语言标识 → GitHub 主语言名称
LANGUAGE_LABELS = {
    "python": "Python",
    "node": "JavaScript",
    "javascript": "JavaScript",
    "typescript": "TypeScript",
    "go": "Go",
    "java": "Java",
    "java-maven": "Java",
    "java-gradle": "Java",
}

# GitHub 主语言的规范写法；用于把历史里的大小写差异收敛成可检索的 language: 值
GITHUB_LANGUAGE_CANONICAL = {
    "python": "Python",
    "javascript": "JavaScript",
    "typescript": "TypeScript",
    "go": "Go",
    "java": "Java",
    "c": "C",
    "c++": "C++",
    "c#": "C#",
    "rust": "Rust",
    "ruby": "Ruby",
    "php": "PHP",
    "shell": "Shell",
    "html": "HTML",
    "css": "CSS",
    "vue": "Vue",
    "svelte": "Svelte",
    "kotlin": "Kotlin",
    "swift": "Swift",
    "scala": "Scala",
    "dart": "Dart",
    "elixir": "Elixir",
    "haskell": "Haskell",
    "lua": "Lua",
    "perl": "Perl",
    "r": "R",
    "sql": "SQL",
    "zig": "Zig",
    "jupyter notebook": "Jupyter Notebook",
    "objective-c": "Objective-C",
}

# 中文需求文本没有分词器，用常见技术领域词表做命中判断
TECH_TERMS = (
    "推荐",
    "搜索",
    "检索",
    "缓存",
    "并发",
    "异步",
    "日志",
    "鉴权",
    "权限",
    "分页",
    "排序",
    "导出",
    "导入",
    "定时任务",
    "消息队列",
    "爬虫",
    "可视化",
    "监控",
    "告警",
    "配置",
    "插件",
    "工作流",
    "智能体",
    "大模型",
    "向量检索",
    "知识库",
    "代码生成",
    "代码审查",
    "测试",
    "重构",
    "性能",
    "接口",
    "前端",
    "后端",
    "数据库",
    "部署",
    "容器",
    "文档",
    "表格",
    "图片",
    "问答",
    "对话",
    "翻译",
    "分类",
    "聚类",
    "指标",
    "报表",
)

ASCII_TOKEN_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9+#._-]{1,20}")
CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]")

ASCII_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "this",
    "that",
    "into",
    "add",
    "fix",
    "fixes",
    "update",
    "support",
    "test",
    "tests",
    "code",
    "file",
    "files",
    "make",
    "new",
    "use",
    "using",
    "run",
    "more",
    "should",
    "when",
    "then",
    "than",
    "must",
    "not",
    "all",
    "any",
    "can",
    "will",
    "com",
    "www",
    "github",
    "https",
    "http",
    # 语言名与技术标识：语言维度已单独计分，避免重复命中
    "python",
    "javascript",
    "typescript",
    "java",
    "node",
    "golang",
    # 过短或过于通用的标识
    "int",
    "str",
    "bool",
    "var",
    "let",
    "def",
    "func",
    "self",
    "none",
    "null",
    "true",
    "false",
    "return",
    "class",
}


def _taskLanguage(raw: str | None) -> str | None:
    value = str(raw or "").strip()
    if not value:
        return None
    key = value.lower()
    if key in LANGUAGE_LABELS:
        return LANGUAGE_LABELS[key]
    if key in GITHUB_LANGUAGE_CANONICAL:
        return GITHUB_LANGUAGE_CANONICAL[key]
    return value[:1].upper() + value[1:]


def _searchableLanguages(profile: dict[str, Any], limit: int = 2) -> list[str]:
    """只把 GitHub 认得的主语言用于 language: 检索式，避免无效查询。"""
    known = set(GITHUB_LANGUAGE_CANONICAL.values())
    return [
        item["name"]
        for item in profile.get("languages") or []
        if item["name"] in known
    ][:limit]


def _repoNameOf(repoUrl: str) -> str | None:
    parsed = parseRepoInput(repoUrl)
    if parsed is None:
        return None
    return f"{parsed[0]}/{parsed[1]}".lower()


def buildProfile(signals: dict[str, Any]) -> dict[str, Any]:
    """把历史信号聚合成技术画像；纯函数，便于单测。"""
    languages: Counter[str] = Counter()
    topics: Counter[str] = Counter()
    keywords: Counter[str] = Counter()
    repos: set[str] = set()

    for task in signals.get("tasks") or []:
        repoName = _repoNameOf(str(task.get("repo_url") or ""))
        if repoName:
            repos.add(repoName)
        language = _taskLanguage(task.get("language"))
        if language:
            languages[language] += 1
        text = str(task.get("requirement") or "")
        for term in TECH_TERMS:
            if term in text:
                keywords[term] += 1
        lowered = text.lower()
        for token in ASCII_TOKEN_PATTERN.findall(lowered):
            candidate = token.strip("._-")
            if len(candidate) < 3 or candidate in ASCII_STOPWORDS:
                continue
            if candidate.isdigit():
                continue
            keywords[candidate] += 1

    for summary in signals.get("summaries") or []:
        fullName = str(summary.get("full_name") or "").lower()
        if fullName:
            repos.add(fullName)
        language = _taskLanguage(summary.get("language"))
        if language:
            languages[language] += 2
        for topic in summary.get("topics") or []:
            value = str(topic or "").strip().lower()
            if 2 <= len(value) <= 30:
                topics[value] += 1

    return {
        "languages": [
            {"name": name, "count": count} for name, count in languages.most_common(5)
        ],
        "topics": [name for name, _ in topics.most_common(6)],
        "keywords": [name for name, _ in keywords.most_common(8)],
        "repos": sorted(repos),
    }


def buildQueries(profile: dict[str, Any], limit: int) -> list[str]:
    """按主语言 + topics/关键词组合出检索式，多语言轮转，最多 limit 条。"""
    languages = _searchableLanguages(profile)
    topics = list(profile.get("topics") or [])[:2]
    keywords = [
        item
        for item in (profile.get("keywords") or [])
        if item not in topics and item.isascii()
    ][:2]

    # 每种语言一组候选检索式，再按轮次交错，保证不同技术栈都能被检索到
    perLanguage: list[list[str]] = []
    for language in languages:
        combos = [f"language:{language} topic:{topic}" for topic in topics]
        combos += [f"language:{language} {keyword}" for keyword in keywords]
        perLanguage.append(combos)

    queries: list[str] = []
    index = 0
    while len(queries) < limit and perLanguage:
        added = False
        for combos in perLanguage:
            if index < len(combos) and len(queries) < limit:
                queries.append(f"{combos[index]} archived:false")
                added = True
        if not added:
            break
        index += 1

    if not queries:
        for topic in topics:
            queries.append(f"topic:{topic} archived:false")
        for keyword in keywords:
            queries.append(f"{keyword} archived:false")
    return queries[:limit]


def scoreCandidate(repo: dict[str, Any], profile: dict[str, Any]) -> tuple[int, str]:
    """主语言 + topics + 关键词三维打分，返回 (分数, 匹配说明)。"""
    score = 0
    reasons: list[str] = []

    counts = {item["name"]: item["count"] for item in profile.get("languages") or []}
    language = str(repo.get("language") or "").strip()
    if language and language in counts:
        score += 45 if counts[language] >= max(counts.values()) else 35
        reasons.append(f"主语言 {language} 与历史项目一致（{counts[language]} 次）")

    profileTopics = {str(item).lower() for item in profile.get("topics") or []}
    repoTags = [str(item).lower() for item in repo.get("topics") or []]
    shared = [tag for tag in repoTags if tag in profileTopics]
    if shared:
        score += min(24, 12 * len(shared))
        reasons.append("共同主题：" + "、".join(shared[:3]))

    text = f"{repo.get('full_name') or ''} {repo.get('description') or ''}".lower()
    hits: list[str] = []
    for keyword in profile.get("keywords") or []:
        if keyword.isascii():
            # 英文标识按词边界匹配，避免 int 命中 integration 这类误判
            if re.search(rf"(?<![a-z0-9]){re.escape(keyword)}(?![a-z0-9])", text):
                hits.append(keyword)
        elif keyword in text:
            hits.append(keyword)
    if hits:
        score += min(16, 8 * len(hits))
        reasons.append("需求关键词命中：" + "、".join(hits[:3]))

    if int(repo.get("stargazers_count") or 0) >= 1000:
        score += 4
        reasons.append("社区关注度较高")

    return min(99, score), "；".join(reasons)


def _searchUrl(query: str) -> str:
    params = urllib.parse.urlencode(
        {
            "q": query,
            "sort": "stars",
            "order": "desc",
            "per_page": PER_QUERY_PAGE_SIZE,
        }
    )
    return f"{API_ROOT}{SEARCH_PATH}?{params}"


def chineseIntro(repo: dict[str, Any]) -> str:
    """卡片上的简体中文简述：GitHub About 已是中文时直接使用，否则用元数据拼一句中文说明。"""
    description = str(repo.get("description") or "").strip()
    if description and CJK_PATTERN.search(description):
        return description
    language = str(repo.get("language") or "").strip()
    topics = [str(tag) for tag in (repo.get("topics") or []) if str(tag).strip()][:3]
    stars = int(repo.get("stargazers_count") or 0)
    parts = [f"{language} 开源项目" if language else "开源项目"]
    if topics:
        parts.append("方向：" + "、".join(topics))
    if stars >= 1000:
        parts.append(f"GitHub 星标 {stars:,}")
    return "，".join(parts) + "。"


class RecommendationService:
    """按用户历史画像检索并打分推荐 GitHub 公开项目，结果按画像签名缓存。"""

    def __init__(
        self,
        store: Any,
        *,
        token: str,
        timeoutSec: int,
        cacheTtlSec: int = 600,
        queryLimit: int = 3,
        fetchJson: Callable[[str, str, int], tuple[object, dict[str, str]]] | None = None,
    ) -> None:
        self._store = store
        self._token = token
        self._timeoutSec = timeoutSec
        self._cacheTtlSec = cacheTtlSec
        self._queryLimit = max(1, queryLimit)
        self._fetchJson = fetchJson or _requestJson
        self._lock = threading.RLock()
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    # ---------- 对外入口 ----------

    def recommend(self, limit: int = MAX_ITEMS, refresh: bool = False) -> dict[str, Any]:
        limit = max(1, min(MAX_ITEMS, int(limit)))
        profile = buildProfile(self._store.listHistorySignals())
        if not profile["languages"] and not profile["topics"] and not profile["repos"]:
            return {
                "items": [],
                "profile": self._publicProfile(profile),
                "reason": "NO_HISTORY",
                "cached": False,
                "generated_at": utcNowIso(),
            }

        cacheKey = self._cacheKey(profile, limit)
        if not refresh:
            cached = self._readCache(cacheKey)
            if cached is not None:
                return {**cached, "cached": True}

        candidates = self._fetchCandidates(buildQueries(profile, self._queryLimit))
        items = self._rank(candidates, profile, limit)
        result = {
            "items": items,
            "profile": self._publicProfile(profile),
            "reason": None if items else "NO_MATCH",
            "cached": False,
            "generated_at": utcNowIso(),
        }
        self._writeCache(cacheKey, result)
        return result

    # ---------- 内部实现 ----------

    def _fetchCandidates(self, queries: list[str]) -> list[dict[str, Any]]:
        if not queries:
            return []
        merged: dict[str, dict[str, Any]] = {}
        for query in queries:
            for repo in self._search(query):
                fullName = str(repo.get("full_name") or "").strip()
                if not fullName or repo.get("fork") or repo.get("archived"):
                    continue
                merged.setdefault(fullName.lower(), repo)
        return list(merged.values())

    def _search(self, query: str) -> list[dict[str, Any]]:
        try:
            payload, headers = self._fetchJson(
                _searchUrl(query), self._token, self._timeoutSec
            )
        except GithubHttpError as error:
            if error.statusCode == 422:
                # 检索式含 GitHub 不认得的限定词：跳过该查询，其余查询继续
                logger.warning("项目推荐跳过无效检索式：%s", query)
                return []
            if _isRateLimited(error):
                raise githubRateLimited("search", error.headers.get("x-ratelimit-reset")) from error
            raise githubUnavailable("search") from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            logger.warning("项目推荐检索失败：%s", error)
            raise githubUnavailable("search") from error
        if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
            logger.warning("项目推荐检索返回结构不合法")
            raise githubUnavailable("search")
        return [item for item in payload["items"] if isinstance(item, dict)]

    def _rank(
        self, candidates: list[dict[str, Any]], profile: dict[str, Any], limit: int
    ) -> list[dict[str, Any]]:
        owned = set(profile.get("repos") or [])
        scored: list[tuple[int, int, str, dict[str, Any]]] = []
        for repo in candidates:
            fullName = str(repo.get("full_name") or "").strip()
            if not fullName or fullName.lower() in owned:
                continue
            score, reason = scoreCandidate(repo, profile)
            if score < MIN_SCORE:
                continue
            stars = int(repo.get("stargazers_count") or 0)
            scored.append((score, stars, fullName.lower(), {"repo": repo, "reason": reason}))

        scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
        items: list[dict[str, Any]] = []
        picked: set[str] = set()
        perLanguage: Counter[str] = Counter()

        def take(entry: tuple[int, int, str, dict[str, Any]]) -> None:
            score, stars, fullName, payload = entry
            repo = payload["repo"]
            picked.add(fullName)
            items.append(
                {
                    "id": fullName,
                    "full_name": str(repo.get("full_name") or fullName),
                    "repo_url": str(repo.get("html_url") or f"https://github.com/{fullName}"),
                    "description": (str(repo.get("description") or "").strip() or None),
                    "intro": chineseIntro(repo),
                    "language": repo.get("language") or None,
                    "stars": stars,
                    "topics": [str(tag) for tag in (repo.get("topics") or [])][:TOPIC_TAG_LIMIT],
                    "match_score": score,
                    "match_reason": payload["reason"] or "技术方向与历史项目相近",
                }
            )

        # 第一轮：每种主语言最多 MAX_PER_LANGUAGE 条，保证技术栈多样性
        for entry in scored:
            if len(items) >= limit:
                break
            language = str(entry[3]["repo"].get("language") or "")
            if perLanguage[language] >= MAX_PER_LANGUAGE:
                continue
            perLanguage[language] += 1
            take(entry)

        # 第二轮：仍有空位时按分数补齐，不再限制语言分布
        for entry in scored:
            if len(items) >= limit:
                break
            if entry[2] in picked:
                continue
            take(entry)
        return items

    @staticmethod
    def _publicProfile(profile: dict[str, Any]) -> dict[str, Any]:
        return {
            "languages": profile.get("languages") or [],
            "topics": profile.get("topics") or [],
            "keywords": (profile.get("keywords") or [])[:5],
        }

    @staticmethod
    def _cacheKey(profile: dict[str, Any], limit: int) -> str:
        signature = json.dumps(
            {
                "languages": profile.get("languages"),
                "topics": profile.get("topics"),
                "keywords": profile.get("keywords"),
                "repos": profile.get("repos"),
                "limit": limit,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha1(signature.encode("utf-8")).hexdigest()

    def _readCache(self, key: str) -> dict[str, Any] | None:
        if self._cacheTtlSec <= 0:
            return None
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                return None
            createdAt, payload = entry
            if time.monotonic() - createdAt > self._cacheTtlSec:
                self._cache.pop(key, None)
                return None
            return payload

    def _writeCache(self, key: str, payload: dict[str, Any]) -> None:
        if self._cacheTtlSec <= 0:
            return
        with self._lock:
            self._cache[key] = (time.monotonic(), payload)
