"""云端 MinerU 解析客户端：Word / PDF 文档内容提取与结构化适配。

MinerU 精准解析 v4 是异步接口，完整链路为：
1. `POST /api/v4/file-urls/batch` 申请带签名的上传链接（同时创建解析任务）；
2. 用 `PUT` 把文件原始字节上传到签名链接（不能带 Content-Type，否则 OSS 签名校验失败）；
3. 轮询 `GET /api/v4/extract-results/batch/{batch_id}`，或等待回调通知；
4. 任务 `done` 后下载 `full_zip_url`，从 zip 中取出 `full.md` 与 `*_content_list.json`。

解析结果统一转换为系统内部结构：`markdown` 原文、`text` 纯文本、`blocks` 结构化块列表，
供消息附件存储与后续检索使用。
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import zipfile
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import AppSettings
from app.core.errors import ApiError

logger = logging.getLogger(__name__)

SUBMIT_PATH = "/api/v4/file-urls/batch"
BATCH_RESULT_PATH = "/api/v4/extract-results/batch/{batch_id}"

# 任务仍在处理中的状态；waiting-file 表示文件刚上传、尚未进入解析队列
PENDING_STATES = {"waiting-file", "pending", "running", "converting", "uploading"}
TERMINAL_STATES = {"done", "failed"}

# content_list 类型到内部标准块的映射
BLOCK_TYPE_MAP = {
    "header": "heading",
    "title": "heading",
    "text": "paragraph",
    "paragraph": "paragraph",
    "list": "list",
    "table": "table",
    "image": "image",
    "figure": "image",
    "equation": "formula",
    "formula": "formula",
    "interline_equation": "formula",
    "page_footer": "footer",
    "page_number": "footer",
}


class MinerUError(Exception):
    """MinerU 调用失败；retryable 表示可重试（网络抖动、上游 5xx、限流）。"""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable

    def toApiError(self) -> ApiError:
        if self.code == "MINERU_NOT_CONFIGURED":
            status = 503
        elif self.code == "MINERU_TIMEOUT":
            status = 504
        else:
            status = 502
        return ApiError(status, self.code, self.message, None)


@dataclass
class ParsedDocument:
    """解析结果：结构化块 + 纯文本 + Markdown 原文。"""

    provider: str
    text: str
    blocks: list[dict[str, Any]] = field(default_factory=list)
    markdown: str = ""
    pages: int | None = None

    def toDict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "text": self.text,
            "blocks": self.blocks,
            "markdown": self.markdown,
            "pages": self.pages,
        }


def adaptContentList(items: Any) -> list[dict[str, Any]]:
    """把 MinerU content_list.json 转换为系统内部标准块。

    只保留可稳定消费的字段，未知类型归为 other，避免上游结构变化直接击穿存储层。
    """
    if not isinstance(items, list):
        return []
    blocks: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        rawType = str(item.get("type") or "").strip().lower()
        blockType = BLOCK_TYPE_MAP.get(rawType, "other")
        text = str(item.get("text") or "").strip()
        # 表格正文在 table_body（HTML）里，文本为空时回退到它，保证内容不丢
        if not text and blockType == "table":
            text = str(item.get("table_body") or "").strip()
        if not text and blockType == "image":
            text = str(item.get("img_caption") or item.get("image_caption") or "").strip()
        block: dict[str, Any] = {"type": blockType, "text": text}
        page = item.get("page_idx")
        if isinstance(page, int):
            block["page"] = page
        level = item.get("text_level")
        if isinstance(level, int) and level > 0:
            block["level"] = level
        caption = item.get("img_caption") or item.get("table_caption")
        if isinstance(caption, list) and caption:
            block["caption"] = " ".join(str(part) for part in caption if str(part).strip())
        elif isinstance(caption, str) and caption.strip():
            block["caption"] = caption.strip()
        blocks.append(block)
    return blocks


def blocksToText(blocks: list[dict[str, Any]], markdown: str = "") -> str:
    """优先用 Markdown 原文作为纯文本；缺失时按块拼接，避免丢内容。"""
    if markdown.strip():
        return markdown.strip()
    lines = [block["text"] for block in blocks if block.get("text")]
    return "\n\n".join(lines)


def extractFromZip(data: bytes) -> tuple[str, list[dict[str, Any]]]:
    """从结果 zip 中取出 Markdown 与 content_list；缺失时抛出可读错误。"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            markdownName = next(
                (name for name in names if name.lower().endswith("full.md")), None
            )
            contentName = next(
                (
                    name
                    for name in names
                    if name.lower().endswith("_content_list.json")
                    and "v2" not in name.lower()
                ),
                None,
            )
            markdown = ""
            if markdownName is not None:
                markdown = archive.read(markdownName).decode("utf-8", errors="replace")
            blocks: list[dict[str, Any]] = []
            if contentName is not None:
                raw = archive.read(contentName).decode("utf-8", errors="replace")
                try:
                    blocks = adaptContentList(json.loads(raw))
                except json.JSONDecodeError:
                    blocks = []
    except zipfile.BadZipFile as exc:
        raise MinerUError("MINERU_BAD_RESULT", "解析结果压缩包损坏，请重新上传文件") from exc
    if not markdown.strip() and not blocks:
        raise MinerUError("MINERU_EMPTY_RESULT", "文档未解析出可读内容，请更换文件后重试")
    return markdown, blocks


class MinerUClient:
    """MinerU 精准解析 v4 客户端：签名上传 + 任务提交 + 轮询 + 结果下载。"""

    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings

    @property
    def configured(self) -> bool:
        return bool(self._settings.mineru_token.strip())

    @property
    def baseUrl(self) -> str:
        return self._settings.mineru_base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._settings.mineru_token}",
            "Content-Type": "application/json",
            "Accept": "*/*",
        }

    async def parse(self, fileName: str, data: bytes, dataId: str) -> ParsedDocument:
        """提交解析并等待结果；内部完成重试、超时与状态轮询。"""
        if not self.configured:
            raise MinerUError(
                "MINERU_NOT_CONFIGURED",
                "文档解析服务未配置，请在 backend/.env 中填写 MINERU_TOKEN",
            ).toApiError()
        batchId, uploadUrl = await self._submit(fileName, dataId)
        await self._upload(uploadUrl, data)
        item = await self._waitResult(batchId, fileName)
        if str(item.get("state")) == "failed":
            reason = str(item.get("err_msg") or "").strip() or "解析服务返回失败"
            raise MinerUError("MINERU_TASK_FAILED", f"「{fileName}」解析失败：{reason}").toApiError()
        zipUrl = str(item.get("full_zip_url") or "").strip()
        if not zipUrl:
            raise MinerUError(
                "MINERU_NO_RESULT", f"「{fileName}」解析完成但未返回结果文件"
            ).toApiError()
        payload = await self._download(zipUrl)
        markdown, blocks = extractFromZip(payload)
        return ParsedDocument(
            provider="mineru",
            text=blocksToText(blocks, markdown),
            blocks=blocks,
            markdown=markdown,
            pages=item.get("extract_progress", {}).get("total_pages")
            if isinstance(item.get("extract_progress"), dict)
            else None,
        )

    async def _submit(self, fileName: str, dataId: str) -> tuple[str, str]:
        body = {
            "files": [{"name": fileName, "data_id": dataId}],
            "model_version": self._settings.mineru_model_version,
        }

        async def call() -> tuple[str, str]:
            payload = await self._requestJson("POST", SUBMIT_PATH, json=body)
            data = payload.get("data") or {}
            batchId = str(data.get("batch_id") or "").strip()
            urls = data.get("file_urls") or []
            uploadUrl = str(urls[0]).strip() if urls else ""
            if not batchId or not uploadUrl:
                raise MinerUError(
                    "MINERU_SUBMIT_FAILED", "解析任务提交失败：未返回上传链接"
                )
            return batchId, uploadUrl

        return await self._withRetry("提交解析任务", call)

    async def _upload(self, uploadUrl: str, data: bytes) -> None:
        """PUT 上传到 OSS 签名链接；必须留空 Content-Type，否则签名校验失败。"""

        async def call() -> None:
            async with httpx.AsyncClient(
                timeout=self._settings.mineru_timeout_sec * 2
            ) as client:
                response = await client.put(
                    uploadUrl, content=data, headers={"Content-Type": ""}
                )
            if response.status_code >= 400:
                raise MinerUError(
                    "MINERU_UPLOAD_FAILED",
                    f"文件上传失败（HTTP {response.status_code}），请稍后重试",
                    retryable=response.status_code >= 500,
                )

        await self._withRetry("上传文件", call)

    async def _waitResult(self, batchId: str, fileName: str) -> dict[str, Any]:
        """轮询批次结果；超时或任务失败时抛出可读错误。"""
        path = BATCH_RESULT_PATH.format(batch_id=batchId)
        deadline = asyncio.get_running_loop().time() + self._settings.mineru_task_timeout_sec
        while True:
            payload = await self._withRetry(
                "查询解析进度",
                lambda: self._requestJson("GET", path),
            )
            item = self._pickResult(payload, fileName)
            state = str(item.get("state") or "").strip()
            if state in TERMINAL_STATES:
                return item
            if state not in PENDING_STATES:
                logger.info("MinerU 返回未知状态 %s，按处理中继续轮询", state)
            if asyncio.get_running_loop().time() >= deadline:
                raise MinerUError(
                    "MINERU_TIMEOUT",
                    f"「{fileName}」解析超时（{self._settings.mineru_task_timeout_sec}s），请稍后重试",
                ).toApiError()
            await asyncio.sleep(self._settings.mineru_poll_interval_sec)

    def _pickResult(self, payload: dict[str, Any], fileName: str) -> dict[str, Any]:
        results = (payload.get("data") or {}).get("extract_result") or []
        if not isinstance(results, list) or not results:
            raise MinerUError("MINERU_BAD_RESPONSE", "解析服务返回结果为空", retryable=True)
        for item in results:
            if isinstance(item, dict) and str(item.get("file_name") or "") == fileName:
                return item
        first = results[0]
        return first if isinstance(first, dict) else {}

    async def _download(self, url: str) -> bytes:
        async def call() -> bytes:
            async with httpx.AsyncClient(timeout=self._settings.mineru_timeout_sec) as client:
                response = await client.get(url)
            if response.status_code >= 400:
                raise MinerUError(
                    "MINERU_DOWNLOAD_FAILED",
                    f"解析结果下载失败（HTTP {response.status_code}）",
                    retryable=response.status_code >= 500,
                )
            return response.content

        return await self._withRetry("下载解析结果", call)

    async def _requestJson(
        self, method: str, path: str, *, json: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        url = f"{self.baseUrl}{path}"
        try:
            async with httpx.AsyncClient(timeout=self._settings.mineru_timeout_sec) as client:
                response = await client.request(
                    method, url, headers=self._headers(), json=json
                )
        except httpx.TimeoutException as exc:
            raise MinerUError(
                "MINERU_TIMEOUT", "解析服务响应超时，请稍后重试", retryable=True
            ) from exc
        except httpx.HTTPError as exc:
            logger.warning("MinerU 网络异常: %s", type(exc).__name__)
            raise MinerUError(
                "MINERU_NETWORK", "无法连接解析服务，请检查网络后重试", retryable=True
            ) from exc

        if response.status_code in (401, 403):
            raise MinerUError(
                "MINERU_UNAUTHORIZED",
                "解析服务鉴权失败，请检查 backend/.env 中的 MINERU_TOKEN",
            )
        if response.status_code == 429:
            raise MinerUError(
                "MINERU_RATE_LIMITED", "解析服务限流，请稍后重试", retryable=True
            )
        if response.status_code >= 500:
            raise MinerUError(
                "MINERU_UPSTREAM_ERROR",
                f"解析服务异常（HTTP {response.status_code}）",
                retryable=True,
            )
        if response.status_code >= 400:
            raise MinerUError(
                "MINERU_BAD_REQUEST",
                f"解析服务拒绝了该文件（HTTP {response.status_code}）",
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise MinerUError(
                "MINERU_BAD_RESPONSE", "解析服务返回内容不合法", retryable=True
            ) from exc
        if not isinstance(payload, dict):
            raise MinerUError("MINERU_BAD_RESPONSE", "解析服务返回内容不合法", retryable=True)
        if int(payload.get("code") or 0) != 0:
            message = str(payload.get("msg") or "解析服务返回失败")
            raise MinerUError("MINERU_TASK_FAILED", f"解析失败：{message}")
        return payload

    async def _withRetry(self, action: str, call: Any) -> Any:
        """网络抖动、限流与上游 5xx 按配置重试；业务失败直接抛出。"""
        attempts = self._settings.mineru_max_retries + 1
        lastError: MinerUError | None = None
        for attempt in range(1, attempts + 1):
            try:
                return await call()
            except MinerUError as exc:
                if not exc.retryable or attempt >= attempts:
                    raise
                lastError = exc
                delay = min(2 ** (attempt - 1), 5)
                logger.info("%s失败（第 %s 次），%ss 后重试：%s", action, attempt, delay, exc.message)
                await asyncio.sleep(delay)
        if lastError is not None:
            raise lastError
        raise MinerUError("MINERU_UNKNOWN", f"{action}失败")
