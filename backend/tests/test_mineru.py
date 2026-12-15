"""MinerU 客户端与解析结果结构化适配测试：全部用 MockTransport，不访问真实服务。"""

from __future__ import annotations

import io
import json
import zipfile

import httpx
import pytest

from app.config import AppSettings
from app.core.errors import ApiError
from app.services.mineru import (
    MinerUClient,
    MinerUError,
    adaptContentList,
    blocksToText,
    extractFromZip,
)


def buildZip(markdown: str, contentList: list | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("full.md", markdown)
        if contentList is not None:
            archive.writestr("abc_content_list.json", json.dumps(contentList, ensure_ascii=False))
    return buffer.getvalue()


def patchTransport(monkeypatch, handler) -> None:
    originalClient = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return originalClient(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)


@pytest.fixture()
def settings() -> AppSettings:
    return AppSettings(
        mineru_token="test-mineru-token",
        mineru_poll_interval_sec=0.01,
        mineru_task_timeout_sec=5,
        mineru_max_retries=1,
    )


def test_adapt_content_list_maps_known_types():
    blocks = adaptContentList(
        [
            {"type": "header", "text": "标题", "page_idx": 0, "text_level": 1},
            {"type": "text", "text": "正文段落", "page_idx": 1},
            {"type": "table", "table_body": "<table><tr><td>1</td></tr></table>"},
            {"type": "image", "img_caption": ["图 1 架构"]},
            {"type": "interline_equation", "text": "E=mc^2"},
            {"type": "unknown_type", "text": "未知"},
        ]
    )
    assert [block["type"] for block in blocks] == [
        "heading",
        "paragraph",
        "table",
        "image",
        "formula",
        "other",
    ]
    assert blocks[0]["level"] == 1
    assert blocks[0]["page"] == 0
    assert blocks[2]["text"].startswith("<table>")
    assert blocks[3]["caption"] == "图 1 架构"


def test_adapt_content_list_tolerates_bad_input():
    assert adaptContentList(None) == []
    assert adaptContentList("not-a-list") == []
    assert adaptContentList([1, "x", {}]) == [{"type": "other", "text": ""}]


def test_blocks_to_text_prefers_markdown():
    blocks = [{"type": "paragraph", "text": "块文本"}]
    assert blocksToText(blocks, "# 标题\n正文") == "# 标题\n正文"
    assert blocksToText(blocks, "") == "块文本"


def test_extract_from_zip_reads_markdown_and_content_list():
    payload = buildZip("# 标题\n\n正文", [{"type": "text", "text": "正文"}])
    markdown, blocks = extractFromZip(payload)
    assert markdown.startswith("# 标题")
    assert blocks[0]["text"] == "正文"


def test_extract_from_zip_rejects_broken_archive():
    with pytest.raises(MinerUError) as excinfo:
        extractFromZip(b"not-a-zip")
    assert excinfo.value.code == "MINERU_BAD_RESULT"


def test_extract_from_zip_rejects_empty_result():
    with pytest.raises(MinerUError) as excinfo:
        extractFromZip(buildZip("   ", []))
    assert excinfo.value.code == "MINERU_EMPTY_RESULT"


def test_parse_success_flow(settings, monkeypatch):
    zipBytes = buildZip("# 需求\n\n完成附件解析", [{"type": "text", "text": "完成附件解析"}])
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        if request.url.path.endswith("/api/v4/file-urls/batch"):
            assert request.headers["authorization"] == "Bearer test-mineru-token"
            body = json.loads(request.content)
            assert body["files"][0]["name"] == "spec.pdf"
            assert body["model_version"] == "vlm"
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "msg": "ok",
                    "data": {
                        "batch_id": "batch-1",
                        "file_urls": ["https://oss.example.com/upload/spec.pdf"],
                    },
                },
            )
        if request.url.path.endswith("/api/v4/extract-results/batch/batch-1"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "extract_result": [
                            {
                                "file_name": "spec.pdf",
                                "state": "done",
                                "full_zip_url": "https://cdn.example.com/result.zip",
                            }
                        ]
                    },
                },
            )
        if request.url.host == "oss.example.com":
            # 上传必须留空 Content-Type，否则 OSS 签名校验会失败
            assert request.headers.get("content-type", "") == ""
            return httpx.Response(200)
        if request.url.host == "cdn.example.com":
            return httpx.Response(200, content=zipBytes)
        raise AssertionError(f"未预期的请求：{request.url}")

    patchTransport(monkeypatch, handler)
    import asyncio

    parsed = asyncio.run(MinerUClient(settings).parse("spec.pdf", b"%PDF-1.4", "att_1"))
    assert parsed.provider == "mineru"
    assert "完成附件解析" in parsed.text
    assert parsed.blocks[0]["type"] == "paragraph"
    assert calls[0].startswith("POST /api/v4/file-urls/batch")
    assert any(call.startswith("PUT") for call in calls)


def test_parse_polls_until_done(settings, monkeypatch):
    zipBytes = buildZip("最终内容", [])
    states = iter(["pending", "running", "done"])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/v4/file-urls/batch"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {"batch_id": "b1", "file_urls": ["https://oss.example.com/u"]},
                },
            )
        if request.url.path.endswith("/api/v4/extract-results/batch/b1"):
            state = next(states)
            item = {"file_name": "a.pdf", "state": state}
            if state == "done":
                item["full_zip_url"] = "https://cdn.example.com/r.zip"
            return httpx.Response(200, json={"code": 0, "data": {"extract_result": [item]}})
        if request.url.host == "oss.example.com":
            return httpx.Response(200)
        return httpx.Response(200, content=zipBytes)

    patchTransport(monkeypatch, handler)
    import asyncio

    parsed = asyncio.run(MinerUClient(settings).parse("a.pdf", b"data", "att_2"))
    assert parsed.text == "最终内容"


def test_parse_reports_task_failed(settings, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/v4/file-urls/batch"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {"batch_id": "b2", "file_urls": ["https://oss.example.com/u"]},
                },
            )
        if request.url.path.endswith("/api/v4/extract-results/batch/b2"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "extract_result": [
                            {"file_name": "bad.pdf", "state": "failed", "err_msg": "文件格式不支持"}
                        ]
                    },
                },
            )
        return httpx.Response(200)

    patchTransport(monkeypatch, handler)
    import asyncio

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(MinerUClient(settings).parse("bad.pdf", b"data", "att_3"))
    assert excinfo.value.code == "MINERU_TASK_FAILED"
    assert "文件格式不支持" in excinfo.value.message


def test_parse_times_out(settings, monkeypatch):
    settings.mineru_task_timeout_sec = 0.05
    settings.mineru_poll_interval_sec = 0.02

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/v4/file-urls/batch"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {"batch_id": "b3", "file_urls": ["https://oss.example.com/u"]},
                },
            )
        if request.url.path.endswith("/api/v4/extract-results/batch/b3"):
            return httpx.Response(
                200,
                json={"code": 0, "data": {"extract_result": [{"state": "running"}]}},
            )
        return httpx.Response(200)

    patchTransport(monkeypatch, handler)
    import asyncio

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(MinerUClient(settings).parse("slow.pdf", b"data", "att_4"))
    assert excinfo.value.code == "MINERU_TIMEOUT"


def test_parse_maps_unauthorized(settings, monkeypatch):
    patchTransport(monkeypatch, lambda request: httpx.Response(401, json={"code": 401}))
    import asyncio

    with pytest.raises(MinerUError) as excinfo:
        asyncio.run(MinerUClient(settings).parse("a.pdf", b"data", "att_5"))
    assert excinfo.value.code == "MINERU_UNAUTHORIZED"


def test_retryable_error_is_retried(settings, monkeypatch):
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/v4/file-urls/batch"):
            attempts["count"] += 1
            if attempts["count"] == 1:
                return httpx.Response(503, json={"code": 503})
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {"batch_id": "b4", "file_urls": ["https://oss.example.com/u"]},
                },
            )
        if request.url.path.endswith("/api/v4/extract-results/batch/b4"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "extract_result": [
                            {
                                "file_name": "r.pdf",
                                "state": "done",
                                "full_zip_url": "https://cdn.example.com/r.zip",
                            }
                        ]
                    },
                },
            )
        if request.url.host == "oss.example.com":
            return httpx.Response(200)
        return httpx.Response(200, content=buildZip("重试后成功", []))

    patchTransport(monkeypatch, handler)
    import asyncio

    parsed = asyncio.run(MinerUClient(settings).parse("r.pdf", b"data", "att_6"))
    assert attempts["count"] == 2
    assert parsed.text == "重试后成功"


def test_not_configured_returns_503(monkeypatch):
    client = MinerUClient(AppSettings(mineru_token=""))
    import asyncio

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(client.parse("a.pdf", b"data", "att_7"))
    assert excinfo.value.statusCode == 503
    assert excinfo.value.code == "MINERU_NOT_CONFIGURED"
