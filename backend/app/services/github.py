"""GitHub Issue/PR 关联读取：只读抓取标题、正文与评论，失败降级。"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from app.core.utils import utcNowIso

API_ROOT = "https://api.github.com"
LINK_PATTERN = re.compile(
    r"https?://(?:www\.)?github\.com/(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+)/"
    r"(?P<kind>issues|pull)/(?P<number>\d+)",
    re.IGNORECASE,
)
REPO_URL_PATTERN = re.compile(
    r"https?://(?:www\.)?github\.com/(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)"
    r"(?:\.git)?/?$",
    re.IGNORECASE,
)

MAX_LINKED_ITEMS = 3
SUMMARY_LIMIT = 300
COMMENT_LIMIT = 300
MAX_COMMENTS = 5
USER_AGENT = "coding-assistant"


@dataclass(frozen=True)
class LinkedRef:
    kind: str  # issue | pull
    number: int
    owner: str
    repo: str
    url: str


def repoSlug(repoUrl: str) -> tuple[str, str] | None:
    match = REPO_URL_PATTERN.match((repoUrl or "").strip())
    if match is None:
        return None
    return match.group("owner"), match.group("repo")


def extractLinks(requirement: str, repoUrl: str) -> tuple[list[LinkedRef], list[str]]:
    """抽取需求文本中的同仓 Issue/PR 链接；返回 (可读取链接, 降级说明)。"""
    slug = repoSlug(repoUrl)
    accepted: list[LinkedRef] = []
    notes: list[str] = []
    seen: set[tuple[str, int]] = set()
    for match in LINK_PATTERN.finditer(requirement or ""):
        kind = "pull" if match.group("kind").lower() == "pull" else "issue"
        owner, repo = match.group("owner"), match.group("repo")
        number = int(match.group("number"))
        url = f"https://github.com/{owner}/{repo}/{'pull' if kind == 'pull' else 'issues'}/{number}"
        if slug is None or (owner.lower(), repo.lower()) != (slug[0].lower(), slug[1].lower()):
            notes.append(f"忽略跨仓链接 {url}（仅读取与任务仓库一致的 Issue/PR）")
            continue
        if (kind, number) in seen:
            continue
        if len(accepted) >= MAX_LINKED_ITEMS:
            notes.append(f"忽略 {url}（单任务最多读取 {MAX_LINKED_ITEMS} 条 Issue/PR）")
            continue
        seen.add((kind, number))
        accepted.append(LinkedRef(kind=kind, number=number, owner=owner, repo=repo, url=url))
    return accepted, notes


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\r", " ")).strip()


def summarize(text: str, limit: int = SUMMARY_LIMIT) -> str:
    collapsed = _collapse(text)
    return collapsed if len(collapsed) <= limit else collapsed[:limit] + "…"


def formatBackground(items: list[dict]) -> str:
    """把已读取的 Issue/PR 组织成可注入提示词的背景文本；无内容返回空串。"""
    lines: list[str] = []
    for item in items or []:
        kind = "PR" if item.get("kind") == "pull" else "Issue"
        lines.append(f"- {kind} #{item.get('number')}（{item.get('state')}）{item.get('title')}")
        if item.get("summary"):
            lines.append(f"  正文摘要：{item['summary']}")
        if item.get("comments_summary"):
            lines.append(f"  评论摘要：{item['comments_summary']}")
    return "\n".join(lines)


def _requestJson(url: str, token: str, timeoutSec: int) -> object:
    request = urllib.request.Request(url)
    request.add_header("Accept", "application/vnd.github+json")
    request.add_header("User-Agent", USER_AGENT)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=timeoutSec) as response:
        return json.loads(response.read().decode("utf-8"))


def _stateOf(kind: str, payload: dict) -> str:
    if kind == "pull" and payload.get("merged_at"):
        return "merged"
    return str(payload.get("state") or "unknown")


def fetchLinkedItems(
    links: list[LinkedRef], token: str, timeoutSec: int
) -> tuple[list[dict], list[str]]:
    """逐条读取 Issue/PR；单条失败只记降级说明，不影响其他条目。"""
    items: list[dict] = []
    notes: list[str] = []
    for link in links:
        resource = "pulls" if link.kind == "pull" else "issues"
        try:
            payload = _requestJson(
                f"{API_ROOT}/repos/{link.owner}/{link.repo}/{resource}/{link.number}",
                token,
                timeoutSec,
            )
            rawComments = _requestJson(
                f"{API_ROOT}/repos/{link.owner}/{link.repo}/issues/{link.number}"
                f"/comments?per_page={MAX_COMMENTS}",
                token,
                timeoutSec,
            )
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as exc:
            notes.append(f"Issue/PR {link.url} 读取失败：{exc}")
            continue
        if not isinstance(payload, dict):
            notes.append(f"Issue/PR {link.url} 返回格式不合法")
            continue
        comments = rawComments if isinstance(rawComments, list) else []
        commentText = " | ".join(
            summarize(str(item.get("body") or ""), COMMENT_LIMIT)
            for item in comments[:MAX_COMMENTS]
            if isinstance(item, dict) and item.get("body")
        )
        items.append(
            {
                "kind": link.kind,
                "number": link.number,
                "url": link.url,
                "title": summarize(str(payload.get("title") or f"#{link.number}")),
                "state": _stateOf(link.kind, payload),
                "summary": summarize(str(payload.get("body") or "")),
                "comments_summary": summarize(commentText, SUMMARY_LIMIT * 2),
                "comment_count": len(comments),
                "fetched_at": utcNowIso(),
            }
        )
    return items, notes
