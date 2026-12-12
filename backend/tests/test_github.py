from app.services.github import (
    MAX_LINKED_ITEMS,
    extractLinks,
    formatBackground,
    repoSlug,
    summarize,
)

REPO = "https://github.com/jonschlinkert/is-number"


def test_repo_slug_parsing():
    assert repoSlug(REPO) == ("jonschlinkert", "is-number")
    assert repoSlug("https://github.com/a/b.git") == ("a", "b")
    assert repoSlug("https://gitlab.com/a/b") is None


def test_extract_same_repo_links_only():
    requirement = (
        "修复 https://github.com/jonschlinkert/is-number/issues/12 描述的问题，"
        "参考 https://github.com/other/repo/pull/3 。"
    )
    links, notes = extractLinks(requirement, REPO)
    assert [(item.kind, item.number) for item in links] == [("issue", 12)]
    assert any("跨仓" in note for note in notes)


def test_extract_detects_pull_kind():
    links, notes = extractLinks("见 https://github.com/jonschlinkert/is-number/pull/9", REPO)
    assert [(item.kind, item.number) for item in links] == [("pull", 9)]
    assert notes == []


def test_extract_limits_and_dedupes():
    requirement = " ".join(
        f"https://github.com/jonschlinkert/is-number/issues/{index}"
        for index in range(1, 6)
    )
    requirement += " https://github.com/jonschlinkert/is-number/issues/1"
    links, notes = extractLinks(requirement, REPO)
    assert len(links) == MAX_LINKED_ITEMS
    assert [item.number for item in links] == [1, 2, 3]
    assert any("最多" in note for note in notes)


def test_summarize_collapses_and_truncates():
    assert summarize("a\n\nb\t c") == "a b c"
    truncated = summarize("x" * 400)
    assert len(truncated) == 301
    assert truncated.endswith("…")


def test_format_background_includes_comments():
    text = formatBackground(
        [
            {
                "kind": "pull",
                "number": 7,
                "state": "merged",
                "title": "修复解析",
                "summary": "正文摘要",
                "comments_summary": "评论摘要",
            }
        ]
    )
    assert "PR #7" in text
    assert "正文摘要" in text and "评论摘要" in text
    assert formatBackground([]) == ""
