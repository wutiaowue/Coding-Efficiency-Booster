"""附件上传与文档解析编排：类型校验、大小阈值、pandas 预处理、MinerU 解析、状态流转。

状态机：uploading（上传中）→ parsing（解析中）→ done（解析成功）/ failed（解析失败）。
解析在后台任务中执行，接口立即返回 attachment_id，前端通过轮询获取实时状态。

Excel 先用 pandas 清洗（去空行空列、保留多 sheet、大表截断）并写回规范化 xlsx，
再与其他文档一样交给云端 MinerU 解析，保证三类文档输出结构一致。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.config import AppSettings
from app.core.errors import ApiError, badRequest, notFound
from app.core.utils import newId
from app.services.mineru import MinerUClient, MinerUError
from app.services.spreadsheet import SpreadsheetError, prepareWorkbook

logger = logging.getLogger(__name__)

# 支持的文档类型 → 内部 kind
DOCUMENT_EXTENSIONS = {
    "doc": "word",
    "docx": "word",
    "pdf": "pdf",
    "xls": "excel",
    "xlsx": "excel",
}
EXCEL_EXTENSIONS = {"xls", "xlsx"}
WORD_EXTENSIONS = {"doc", "docx"}

STATUS_UPLOADING = "uploading"
STATUS_PARSING = "parsing"
STATUS_DONE = "done"
STATUS_FAILED = "failed"


def fileExtension(name: str) -> str:
    parts = str(name or "").lower().rsplit(".", 1)
    return parts[1].strip() if len(parts) == 2 else ""


class AttachmentService:
    """文档附件：校验 → 入库（uploading）→ 后台解析 → done / failed。"""

    def __init__(self, store: Any, settings: AppSettings) -> None:
        self._store = store
        self._settings = settings
        self._mineru = MinerUClient(settings)
        # 持有后台任务引用，避免任务被 GC 提前回收
        self._tasks: set[asyncio.Task[Any]] = set()

    @property
    def mineruConfigured(self) -> bool:
        return self._mineru.configured

    def maxBytesFor(self, ext: str) -> int:
        if ext in EXCEL_EXTENSIONS:
            return self._settings.attachment_max_sheet_bytes
        return self._settings.attachment_max_doc_bytes

    def validate(self, fileName: str, size: int) -> tuple[str, str]:
        """返回 (kind, ext)；类型或大小不合法时抛 400。"""
        ext = fileExtension(fileName)
        kind = DOCUMENT_EXTENSIONS.get(ext)
        if kind is None:
            raise badRequest(
                "文件类型不支持，仅支持 .doc、.docx、.pdf、.xls、.xlsx",
                {"field": "file", "name": fileName},
            )
        if size <= 0:
            raise badRequest("文件内容为空，请重新选择", {"field": "file", "name": fileName})
        limit = self.maxBytesFor(ext)
        if size > limit:
            raise badRequest(
                f"「{fileName}」超过 {limit // (1024 * 1024)}MB 上限，请压缩后重试",
                {"field": "file", "name": fileName, "limit_bytes": limit, "size": size},
            )
        return kind, ext

    async def create(
        self, fileName: str, data: bytes, sessionId: str | None
    ) -> dict[str, Any]:
        """校验通过后立即落库并返回 uploading 状态，解析在后台进行。"""
        kind, ext = self.validate(fileName, len(data))
        if kind == "word" and ext == "doc":
            raise badRequest(
                "暂不支持旧版 .doc 二进制格式，请在 Word 中另存为 .docx 后重新上传",
                {"field": "file", "name": fileName},
            )
        provider = "mineru"
        if not self.mineruConfigured:
            raise ApiError(
                503,
                "MINERU_NOT_CONFIGURED",
                "文档解析服务未配置，请在 backend/.env 中填写 MINERU_TOKEN",
                {"provider": "mineru"},
            )
        if sessionId:
            self._store.requireSession(sessionId)
        attachment = self._store.createAttachment(
            attachmentId=newId("att"),
            sessionId=sessionId,
            name=fileName,
            kind=kind,
            size=len(data),
            status=STATUS_UPLOADING,
            provider=provider,
        )
        self._store.updateAttachment(attachment["id"], progress=10)
        self._spawn(self._parse(attachment["id"], fileName, ext, kind, data))
        return self._store.getAttachment(attachment["id"]) or attachment

    def get(self, attachmentId: str) -> dict[str, Any]:
        attachment = self._store.getAttachment(attachmentId)
        if attachment is None:
            raise notFound("attachment", attachmentId)
        return attachment

    def _spawn(self, coroutine: Any) -> None:
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _parse(
        self, attachmentId: str, fileName: str, ext: str, kind: str, data: bytes
    ) -> None:
        """后台解析：Excel 先做 pandas 预处理，再统一交 MinerU；失败写入可读原因。"""
        try:
            self._store.updateAttachment(attachmentId, status=STATUS_PARSING, progress=35)
            payload = data
            uploadName = fileName
            if ext in EXCEL_EXTENSIONS:
                # pandas 清洗与规范化写回：同步 CPU 操作放线程池，避免阻塞事件循环
                prepared = await asyncio.to_thread(prepareWorkbook, data, ext)
                payload = prepared.data
                # 预处理产物统一为 xlsx，扩展名需同步，MinerU 据此判定解析方式
                uploadName = f"{fileName.rsplit('.', 1)[0]}.xlsx"
                logger.info(
                    "Excel 预处理完成 attachment=%s sheets=%s truncated=%s bytes=%s",
                    attachmentId,
                    [item["name"] for item in prepared.sheets],
                    prepared.truncated,
                    len(payload),
                )
            parsed = await self._mineru.parse(uploadName, payload, attachmentId)
            text = parsed.text[: self._settings.attachment_max_text_chars]
            self._store.updateAttachment(
                attachmentId,
                status=STATUS_DONE,
                progress=100,
                text=text,
                blocks=parsed.blocks,
                error="",
            )
        except SpreadsheetError as exc:
            self._markFailed(attachmentId, exc.message)
        except ApiError as exc:
            self._markFailed(attachmentId, exc.message)
        except MinerUError as exc:
            self._markFailed(attachmentId, exc.message)
        except asyncio.CancelledError:
            self._markFailed(attachmentId, "解析已取消，请重新上传")
            raise
        except Exception:
            logger.exception("附件解析未预期异常 attachment=%s", attachmentId)
            self._markFailed(attachmentId, "文档解析失败，请稍后重试")

    def _markFailed(self, attachmentId: str, message: str) -> None:
        try:
            self._store.updateAttachment(
                attachmentId, status=STATUS_FAILED, progress=100, error=message
            )
        except ApiError:
            logger.warning("附件记录已不存在，跳过失败标记 attachment=%s", attachmentId)
