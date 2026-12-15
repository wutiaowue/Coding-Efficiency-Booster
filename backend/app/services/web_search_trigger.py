"""联网搜索触发判定：关键词前置快速命中 + LLM 语义判定兜底。

触发场景：实时数据（股价/天气/汇率）、最新资讯、版本发布、价格、动态变化内容，
以及模型知识截止之后产生的事件。纯代码库内问答、任务解释类问题不应触发。
"""

from __future__ import annotations

import logging
import re
from typing import Any

from app.services.llm import LlmClient, LlmError

logger = logging.getLogger(__name__)

# 时效性关键词：命中即倾向联网，覆盖中英文常见表述
FRESH_KEYWORDS = (
    "最新", "最近", "现在", "当前", "今天", "今日", "昨天", "本周", "这周", "本月",
    "今年", "实时", "即时", "刚刚", "刚才", "新闻", "资讯", "动态", "进展",
    "发布", "上线", "更新", "版本", "价格", "股价", "汇率", "天气", "比分",
    "赛况", "排名", "榜单", "政策", "发布", "截至", "截至到", "截止",
    "latest", "newest", "current", "today", "yesterday", "tonight", "now",
    "recent", "recently", "news", "release", "released", "version", "price",
    "stock", "weather", "score", "ranking", "trending", "update", "updated",
    "as of", "this week", "this month", "this year", "breaking",
)
# 明确的时效年份：2026 及以后（模型知识通常滞后）
YEAR_PATTERN = re.compile(r"\b(20[2-9]\d)\b")
# 需要联网的外部事实类问题，与本地任务上下文无关
EXTERNAL_QUESTION_PATTERN = re.compile(
    r"(是什么|有哪些|怎么样|如何评价|谁|哪家|多少钱|什么时候|为什么|区别|对比|"
    r"what is|how much|who is|when did|compare|difference between)",
    re.IGNORECASE,
)
# 明确的本地上下文问题：不应触发联网
LOCAL_CONTEXT_HINTS = (
    "这个任务", "该任务", "本次任务", "刚才的任务", "上面的任务", "当前任务",
    "这个仓库", "该仓库", "当前仓库", "这个项目", "该项目", "当前项目",
    "审查结论", "补丁", "diff", "验证结果", "日志", "失败原因", "阶段",
    "this task", "the task", "this repo", "this project", "the diff", "the patch",
)

SEARCH_DECISION_PROMPT = (
    "你是联网搜索判定器。判断用户问题是否必须依赖实时或最新的外部信息才能准确回答。\n"
    "需要联网：实时数据（股价、天气、汇率、比分）、最新资讯与新闻、软件最新版本、"
    "产品价格、政策变化、模型知识截止之后发生的事件、需要最新事实佐证的问题。\n"
    "不需要联网：解释代码或任务结论、基于给定上下文的追问、常识与稳定的技术概念、"
    "纯创作或改写、与当前仓库/任务相关的分析。\n"
    '只输出 JSON：{"need_search": true/false, "query": "用于检索的简短查询词",'
    ' "reason": "一句话依据"}。不需要联网时 query 输出空字符串。'
)

MAX_QUERY_LEN = 120


def _matchKeywords(text: str) -> str:
    lowered = text.lower()
    for keyword in FRESH_KEYWORDS:
        if keyword in lowered:
            return keyword
    return ""


def _matchFutureYear(text: str) -> str:
    for match in YEAR_PATTERN.finditer(text):
        return match.group(1)
    return ""


def quickTrigger(text: str) -> tuple[bool, str]:
    """关键词前置判定：返回 (是否命中, 依据)。命中即可跳过 LLM 判定。"""
    message = str(text or "").strip()
    if not message:
        return False, ""
    lowered = message.lower()
    for hint in LOCAL_CONTEXT_HINTS:
        if hint.lower() in lowered:
            return False, ""
    keyword = _matchKeywords(message)
    if keyword:
        return True, f"命中时效关键词「{keyword}」"
    year = _matchFutureYear(message)
    if year and EXTERNAL_QUESTION_PATTERN.search(message):
        return True, f"涉及时效年份 {year}"
    return False, ""


def buildSearchQuery(text: str) -> str:
    """构造检索词：去掉对话噪声与句末标点，保留实体与诉求，限制长度。"""
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    cleaned = re.sub(r"^(请问|请|帮我|帮忙|麻烦|能否|可以)?\s*", "", cleaned)
    cleaned = re.sub(r"[吗呢吧呀啊]?\s*[?？。.!！]*\s*$", "", cleaned)
    return cleaned[:MAX_QUERY_LEN].strip()


async def shouldSearch(
    llm: LlmClient | None, text: str, *, enabled: bool = True
) -> tuple[bool, str, str]:
    """判定是否需要联网：关键词优先，未命中时交 LLM 判定。

    返回 (是否搜索, 检索词, 依据)。任何异常都返回不搜索，避免阻断主流程。
    """
    if not enabled:
        return False, "", "联网搜索未启用"
    message = str(text or "").strip()
    if not message:
        return False, "", "消息为空"
    hit, reason = quickTrigger(message)
    if hit:
        return True, buildSearchQuery(message), reason
    if llm is None:
        return False, "", reason or "未命中时效关键词"
    prompt = f"用户问题：{message}"
    try:
        payload: dict[str, Any] = await llm.completeJson(
            SEARCH_DECISION_PROMPT, prompt, maxTokens=200, temperature=0.0
        )
    except LlmError:
        logger.info("联网搜索判定失败，按不搜索处理")
        return False, "", "判定模型调用失败，按不搜索处理"
    need = bool(payload.get("need_search"))
    query = str(payload.get("query") or "").strip()[:MAX_QUERY_LEN]
    if not need:
        return False, "", str(payload.get("reason") or "模型判定无需联网")[:120]
    return True, query or buildSearchQuery(message), str(payload.get("reason") or "")[:120]
