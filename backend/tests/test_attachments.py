"""附件上传与解析接口测试：类型校验、大小阈值、状态流转、消息关联。"""

from __future__ import annotations

import base64
import time

import pytest

from app.services.mineru import ParsedDocument

# 与 test_spreadsheet 中的最小 .xlsx 保持一致，供接口层复用
from tests.test_spreadsheet import buildXlsx


def buildLegacyXls() -> bytes:
    """用 xlwt 生成真实 BIFF8 格式的 .xls，验证旧格式读取链路。"""
    import io

    import xlwt

    buffer = io.BytesIO()
    workbook = xlwt.Workbook()
    sheet = workbook.add_sheet("旧表")
    for rowIndex, row in enumerate([["模块", "负责人"], ["附件解析", "曾浩"]]):
        for colIndex, value in enumerate(row):
            sheet.write(rowIndex, colIndex, value)
    workbook.save(buffer)
    return buffer.getvalue()


def upload(client, keyFactory, name: str, data: bytes, sessionId: str | None = None):
    body = {"name": name, "content_base64": base64.b64encode(data).decode("ascii")}
    if sessionId:
        body["session_id"] = sessionId
    return client.post(
        "/api/v1/attachments",
        json=body,
        headers={"Idempotency-Key": keyFactory()},
    )


def waitAttachment(client, attachmentId: str, timeoutSec: float = 5.0) -> dict:
    deadline = time.time() + timeoutSec
    payload: dict = {}
    while time.time() < deadline:
        payload = client.get(f"/api/v1/attachments/{attachmentId}").json()["data"]
        if payload["status"] in ("done", "failed"):
            return payload
        time.sleep(0.05)
    return payload


def test_upload_xlsx_goes_through_pandas_then_mineru(client, keyFactory, monkeypatch):
    """Excel 先用 pandas 清洗写回 xlsx，再交 MinerU 解析。"""
    runtime = client.app.state.runtime
    monkeypatch.setattr(runtime.settings, "mineru_token", "test-token")
    captured: dict = {}

    async def fakeParse(fileName: str, data: bytes, dataId: str) -> ParsedDocument:
        captured["name"] = fileName
        captured["data"] = data
        return ParsedDocument(
            provider="mineru",
            text="# 需求清单\n\n<table><tr><td>模块</td></tr></table>",
            blocks=[{"type": "heading", "text": "需求清单", "level": 1}],
            markdown="# 需求清单",
        )

    monkeypatch.setattr(runtime.attachments._mineru, "parse", fakeParse)
    response = upload(client, keyFactory, "需求清单.xlsx", buildXlsx())
    assert response.status_code == 202
    data = response.json()["data"]
    assert data["kind"] == "excel"
    assert data["provider"] == "mineru"

    final = waitAttachment(client, data["id"])
    assert final["status"] == "done"
    assert final["progress"] == 100
    assert "需求清单" in final["text"]
    assert final["error"] is None
    # 上传给 MinerU 的是预处理后的 xlsx，且扩展名保持 .xlsx
    assert captured["name"] == "需求清单.xlsx"
    assert captured["data"].startswith(b"PK\x03\x04")
    assert captured["data"] != buildXlsx()


def test_xls_is_converted_before_mineru(client, keyFactory, monkeypatch):
    """旧版 .xls 由 pandas 读取后统一写回 .xlsx 再上传。"""
    runtime = client.app.state.runtime
    monkeypatch.setattr(runtime.settings, "mineru_token", "test-token")
    captured: dict = {}

    async def fakeParse(fileName: str, data: bytes, dataId: str) -> ParsedDocument:
        captured["name"] = fileName
        captured["data"] = data
        return ParsedDocument(provider="mineru", text="表格内容", blocks=[])

    monkeypatch.setattr(runtime.attachments._mineru, "parse", fakeParse)
    response = upload(client, keyFactory, "旧表.xls", buildLegacyXls())
    assert response.status_code == 202
    data = response.json()["data"]
    final = waitAttachment(client, data["id"])
    assert final["status"] == "done"
    assert captured["name"] == "旧表.xlsx"
    assert captured["data"].startswith(b"PK\x03\x04")


def test_excel_preprocess_failure_marks_failed(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime
    monkeypatch.setattr(runtime.settings, "mineru_token", "test-token")
    response = upload(client, keyFactory, "坏表.xlsx", b"not-a-zip")
    data = response.json()["data"]
    final = waitAttachment(client, data["id"])
    assert final["status"] == "failed"
    assert "Excel" in final["error"] or "损坏" in final["error"]


def test_upload_rejects_unsupported_type(client, keyFactory):
    response = upload(client, keyFactory, "script.exe", b"MZ")
    assert response.status_code == 400
    assert response.json()["code"] == "BAD_REQUEST"


def test_upload_rejects_legacy_doc(client, keyFactory):
    response = upload(client, keyFactory, "旧文档.doc", b"\xd0\xcf\x11\xe0")
    assert response.status_code == 400
    assert ".docx" in response.json()["message"]


def test_upload_rejects_empty_file(client, keyFactory):
    response = upload(client, keyFactory, "空.pdf", b"")
    assert response.status_code == 400
    assert "为空" in response.json()["message"]


def test_upload_rejects_oversize_sheet(client, keyFactory, monkeypatch):
    from app.config import AppSettings

    runtime = client.app.state.runtime
    # 把阈值降到 1KB，避免构造超大文件
    monkeypatch.setattr(runtime.settings, "attachment_max_sheet_bytes", 1024)
    response = upload(client, keyFactory, "big.xlsx", b"0" * 2048)
    assert response.status_code == 400
    assert "上限" in response.json()["message"]
    assert AppSettings is not None


def test_word_upload_requires_mineru_token(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime
    monkeypatch.setattr(runtime.settings, "mineru_token", "")
    response = upload(client, keyFactory, "方案.docx", b"PK\x03\x04")
    assert response.status_code == 503
    assert response.json()["code"] == "MINERU_NOT_CONFIGURED"


def test_word_upload_uses_mineru(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime
    monkeypatch.setattr(runtime.settings, "mineru_token", "test-token")

    async def fakeParse(fileName: str, data: bytes, dataId: str) -> ParsedDocument:
        return ParsedDocument(
            provider="mineru",
            text="解析后的文档正文",
            blocks=[{"type": "paragraph", "text": "解析后的文档正文"}],
            markdown="解析后的文档正文",
        )

    monkeypatch.setattr(runtime.attachments._mineru, "parse", fakeParse)
    response = upload(client, keyFactory, "方案.docx", b"PK\x03\x04docx")
    assert response.status_code == 202
    data = response.json()["data"]
    assert data["kind"] == "word"
    assert data["provider"] == "mineru"

    final = waitAttachment(client, data["id"])
    assert final["status"] == "done"
    assert final["text"] == "解析后的文档正文"


def test_word_upload_marks_failed_on_mineru_error(client, keyFactory, monkeypatch):
    from app.core.errors import ApiError

    runtime = client.app.state.runtime
    monkeypatch.setattr(runtime.settings, "mineru_token", "test-token")

    async def failingParse(fileName: str, data: bytes, dataId: str) -> ParsedDocument:
        raise ApiError(502, "MINERU_TASK_FAILED", "「方案.pdf」解析失败：文件格式不支持")

    monkeypatch.setattr(runtime.attachments._mineru, "parse", failingParse)
    response = upload(client, keyFactory, "方案.pdf", b"%PDF-1.4")
    data = response.json()["data"]

    final = waitAttachment(client, data["id"])
    assert final["status"] == "failed"
    assert "文件格式不支持" in final["error"]


def test_upload_bad_base64(client, keyFactory):
    response = client.post(
        "/api/v1/attachments",
        json={"name": "a.pdf", "content_base64": "!!!not-base64!!!"},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 400


def test_get_attachment_not_found(client):
    response = client.get("/api/v1/attachments/att_missing")
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_message_with_attachment_id_uses_parsed_text(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime
    monkeypatch.setattr(runtime.settings, "mineru_token", "test-token")

    async def fakeParse(fileName: str, data: bytes, dataId: str) -> ParsedDocument:
        return ParsedDocument(provider="mineru", text="附件正文内容", blocks=[], markdown="附件正文内容")

    monkeypatch.setattr(runtime.attachments._mineru, "parse", fakeParse)

    sessionId = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    ).json()["data"]["id"]
    uploaded = upload(client, keyFactory, "需求.docx", b"PK\x03\x04", sessionId).json()["data"]
    final = waitAttachment(client, uploaded["id"])
    assert final["status"] == "done"

    class FakeTaskManager:
        def __init__(self) -> None:
            self.created: list[dict] = []

        async def createTask(self, sessionId: str, repoUrl: str, requirement: str):
            self.created.append(
                {"session": sessionId, "repo": repoUrl, "requirement": requirement}
            )

            class Task:
                id = "task_fake"
                current_stage = "cloning"

            return Task()

    runtime.workbenchChat._taskManager = FakeTaskManager()

    response = client.post(
        f"/api/v1/sessions/{sessionId}/messages",
        json={
            "content": "按附件实现 https://github.com/pallets/click 的需求",
            "attachment_ids": [uploaded["id"]],
        },
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 200, response.text
    userMessage = response.json()["data"]["user_message"]
    assert userMessage["attachments"][0]["name"] == "需求.docx"
    assert userMessage["attachments"][0]["kind"] == "document"
    # 历史接口不回传正文，避免响应过大
    assert "text" not in userMessage["attachments"][0]


def test_message_rejects_pending_attachment(client, keyFactory, monkeypatch):
    runtime = client.app.state.runtime
    monkeypatch.setattr(runtime.settings, "mineru_token", "test-token")

    import asyncio

    async def neverDone(fileName: str, data: bytes, dataId: str) -> ParsedDocument:
        await asyncio.sleep(30)
        return ParsedDocument(provider="mineru", text="", blocks=[])

    monkeypatch.setattr(runtime.attachments._mineru, "parse", neverDone)
    sessionId = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    ).json()["data"]["id"]
    uploaded = upload(client, keyFactory, "慢.docx", b"PK\x03\x04", sessionId).json()["data"]

    response = client.post(
        f"/api/v1/sessions/{sessionId}/messages",
        json={"content": "先发", "attachment_ids": [uploaded["id"]]},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 400
    assert "尚不可用" in response.json()["message"]


def test_message_rejects_unknown_attachment_id(client, keyFactory):
    sessionId = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    ).json()["data"]["id"]
    response = client.post(
        f"/api/v1/sessions/{sessionId}/messages",
        json={"content": "hi", "attachment_ids": ["att_missing"]},
        headers={"Idempotency-Key": keyFactory()},
    )
    assert response.status_code == 400
    assert "不存在" in response.json()["message"]


def test_delete_session_removes_attachments(client, keyFactory):
    sessionId = client.post(
        "/api/v1/sessions", json={}, headers={"Idempotency-Key": keyFactory()}
    ).json()["data"]["id"]
    uploaded = upload(client, keyFactory, "表.xlsx", buildXlsx(), sessionId).json()["data"]
    waitAttachment(client, uploaded["id"])

    client.delete(
        f"/api/v1/sessions/{sessionId}", headers={"Idempotency-Key": keyFactory()}
    )
    assert client.get(f"/api/v1/attachments/{uploaded['id']}").status_code == 404


@pytest.mark.parametrize("fileName", ["a.doc", "a.docx", "a.pdf", "a.xls", "a.xlsx"])
def test_supported_extensions_pass_validation(client, fileName):
    service = client.app.state.runtime.attachments
    kind, ext = service.validate(fileName, 10)
    assert ext in {"doc", "docx", "pdf", "xls", "xlsx"}
    assert kind in {"word", "pdf", "excel"}
