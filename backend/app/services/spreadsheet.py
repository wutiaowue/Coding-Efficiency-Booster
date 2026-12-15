"""Excel 附件预处理：pandas 清洗表格后写回规范化 xlsx，再交云端 MinerU 解析。

MinerU 精准解析 v4 本身支持 xls/xlsx，但原始表格常带大量空行空列、全空 sheet、
超大表与格式噪声，既浪费解析额度也影响结果质量。因此先用 pandas 做三步预处理：

1. 清洗：去全空行/全空列、修剪单元格首尾空白、空值统一为空字符串；
2. 保留多 sheet：逐个 sheet 清洗后按原名写回，MinerU 会输出 `# sheet名` + 表格的结构；
3. 截断：单 sheet 行数/列数超过阈值时截断并追加省略说明，控制解析体积。

旧版二进制 .xls 由 xlrd 读取后同样写回为 .xlsx，从而复用同一条 MinerU 链路。
"""

from __future__ import annotations

import io
import logging
import zipfile
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)

# 各引擎在文件损坏时抛出的异常类型；统一转为可读错误，避免 500
READ_ERRORS: tuple[type[BaseException], ...] = (ValueError, OSError, KeyError, zipfile.BadZipFile)
try:  # calamine 为读取引擎，缺失时退化为可读错误提示
    from python_calamine import CalamineError

    READ_ERRORS = READ_ERRORS + (CalamineError,)
except ImportError:  # pragma: no cover - 依赖缺失时降级
    logger.info("未安装 python-calamine，Excel 解析将不可用")

# 单个 sheet 保留的最大行数与列数；超出后截断并标注，避免解析体积失控
MAX_SHEET_ROWS = 500
MAX_SHEET_COLS = 50
# Excel 单表名上限 31 字符，超出会被 openpyxl 拒绝
MAX_SHEET_NAME = 31
TRUNCATE_MARK = "…（已截断，原始表格更大）"


class SpreadsheetError(Exception):
    """表格预处理失败，消息可直接展示给用户。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class PreparedWorkbook:
    """预处理结果：规范化后的 xlsx 字节与各 sheet 概况。"""

    data: bytes
    sheets: list[dict[str, Any]] = field(default_factory=list)
    truncated: bool = False

    @property
    def sheetNames(self) -> list[str]:
        return [item["name"] for item in self.sheets]


def _normalizeSheetName(name: Any, index: int) -> str:
    """sheet 名去掉非法字符并限制长度；空名回退为 Sheet{序号}。"""
    text = str(name or "").strip() or f"Sheet{index + 1}"
    for char in r"[]:*?/\\":
        text = text.replace(char, "_")
    return text[:MAX_SHEET_NAME]


def _cleanFrame(frame: pd.DataFrame) -> pd.DataFrame:
    """去全空行列、修剪单元格空白，并把空值统一为空字符串。"""
    if frame.empty:
        return frame
    cleaned = frame.map(lambda value: value.strip() if isinstance(value, str) else value)
    cleaned = cleaned.replace({"": pd.NA})
    cleaned = cleaned.dropna(how="all").dropna(axis=1, how="all")
    return cleaned.fillna("")


def _truncateFrame(frame: pd.DataFrame) -> tuple[pd.DataFrame, bool]:
    """行列超限时截断，并在末尾追加省略标记行。"""
    truncated = False
    if frame.shape[1] > MAX_SHEET_COLS:
        frame = frame.iloc[:, :MAX_SHEET_COLS]
        truncated = True
    if frame.shape[0] > MAX_SHEET_ROWS:
        frame = frame.iloc[:MAX_SHEET_ROWS, :]
        truncated = True
    if truncated:
        mark = pd.DataFrame([[TRUNCATE_MARK] + [""] * (frame.shape[1] - 1)])
        frame = pd.concat([frame, mark], ignore_index=True)
    return frame, truncated


def _readWorkbook(data: bytes, ext: str) -> dict[str, pd.DataFrame]:
    """读取全部 sheet；calamine 引擎同时支持 .xlsx 与旧版 .xls。"""
    try:
        sheets = pd.read_excel(
            io.BytesIO(data), sheet_name=None, header=None, dtype=str, engine="calamine"
        )
    except ImportError as exc:
        raise SpreadsheetError(
            "SHEET_ENGINE_MISSING", "缺少 Excel 解析引擎，请确认后端依赖已安装"
        ) from exc
    except READ_ERRORS as exc:
        logger.info("Excel 读取失败 ext=%s: %s", ext, type(exc).__name__)
        raise SpreadsheetError(
            "SHEET_INVALID", "文件已损坏或不是有效的 Excel 文件，请另存后重试"
        ) from exc
    if not isinstance(sheets, dict) or not sheets:
        raise SpreadsheetError("SHEET_EMPTY", "工作簿中未找到可读取的工作表")
    return sheets


def prepareWorkbook(data: bytes, ext: str) -> PreparedWorkbook:
    """清洗并写回规范化 xlsx，返回字节与 sheet 概况。"""
    sheets = _readWorkbook(data, ext)
    prepared: list[tuple[str, pd.DataFrame]] = []
    summaries: list[dict[str, Any]] = []
    anyTruncated = False
    for index, (rawName, frame) in enumerate(sheets.items()):
        cleaned = _cleanFrame(frame)
        if cleaned.empty:
            # 全空 sheet 直接跳过，避免占用解析额度
            continue
        limited, truncated = _truncateFrame(cleaned)
        anyTruncated = anyTruncated or truncated
        name = _normalizeSheetName(rawName, index)
        prepared.append((name, limited))
        summaries.append(
            {
                "name": name,
                "rows": int(limited.shape[0]),
                "cols": int(limited.shape[1]),
                "truncated": truncated,
            }
        )
    if not prepared:
        raise SpreadsheetError("SHEET_EMPTY", "表格中没有可读取的内容")

    buffer = io.BytesIO()
    try:
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            for name, frame in prepared:
                frame.to_excel(writer, sheet_name=name, index=False, header=False)
    except (ValueError, OSError) as exc:
        raise SpreadsheetError(
            "SHEET_WRITE_FAILED", "表格预处理失败，请确认文件未损坏后重试"
        ) from exc
    return PreparedWorkbook(data=buffer.getvalue(), sheets=summaries, truncated=anyTruncated)
