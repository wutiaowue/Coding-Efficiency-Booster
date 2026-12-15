"""Excel 附件本地解析：仅用标准库读取 .xlsx 内容。

MinerU 精准解析 v4 不支持 xls/xlsx，因此表格文件在本地解析，避免依赖外部服务。
.xlsx 本质是 OOXML 压缩包，读取 `xl/workbook.xml`、`xl/_rels/workbook.xml.rels`
与各工作表 XML 即可还原单元格文本；旧版二进制 .xls 标准库无法解析，返回明确提示。
"""

from __future__ import annotations

import io
import re
import zipfile
from typing import Any
from xml.etree import ElementTree

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"

# 单表最多解析的行数，避免超大表格拖垮请求
MAX_ROWS = 2000
# 单表最多解析的列数
MAX_COLS = 60

CELL_REF_PATTERN = re.compile(r"^([A-Z]+)(\d+)$")


class SpreadsheetError(Exception):
    """表格解析失败，消息可直接展示给用户。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def columnIndex(ref: str) -> int:
    """把 A1 形式的列名转成 0 基下标：A → 0，AA → 26。"""
    index = 0
    for char in ref:
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index - 1


def _sharedStrings(archive: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
    values: list[str] = []
    for item in root.findall(f"{{{NS_MAIN}}}si"):
        parts = [node.text or "" for node in item.iter(f"{{{NS_MAIN}}}t")]
        values.append("".join(parts))
    return values


def _sheetTargets(archive: zipfile.ZipFile) -> list[tuple[str, str]]:
    """返回 [(工作表名, 压缩包内路径)]，按工作簿中的顺序。"""
    workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    relations: dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in archive.namelist():
        relRoot = ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        for rel in relRoot.findall(f"{{{NS_PKG_REL}}}Relationship"):
            target = str(rel.get("Target") or "")
            if target.startswith("/"):
                target = target[1:]
            elif not target.startswith("xl/"):
                target = f"xl/{target}"
            relations[str(rel.get("Id") or "")] = target
    sheets: list[tuple[str, str]] = []
    container = workbook.find(f"{{{NS_MAIN}}}sheets")
    if container is None:
        return sheets
    for sheet in container.findall(f"{{{NS_MAIN}}}sheet"):
        name = str(sheet.get("name") or "Sheet")
        relId = str(sheet.get(f"{{{NS_REL}}}id") or "")
        path = relations.get(relId)
        if path and path in archive.namelist():
            sheets.append((name, path))
    return sheets


def _cellText(cell: ElementTree.Element, shared: list[str]) -> str:
    cellType = str(cell.get("t") or "")
    if cellType == "inlineStr":
        return "".join(node.text or "" for node in cell.iter(f"{{{NS_MAIN}}}t")).strip()
    valueNode = cell.find(f"{{{NS_MAIN}}}v")
    raw = (valueNode.text or "").strip() if valueNode is not None else ""
    if not raw:
        return ""
    if cellType == "s":
        try:
            return shared[int(raw)].strip()
        except (ValueError, IndexError):
            return ""
    if cellType == "b":
        return "TRUE" if raw == "1" else "FALSE"
    return raw


def _readSheet(
    archive: zipfile.ZipFile, path: str, shared: list[str]
) -> list[list[str]]:
    root = ElementTree.fromstring(archive.read(path))
    rows: list[list[str]] = []
    data = root.find(f"{{{NS_MAIN}}}sheetData")
    if data is None:
        return rows
    for row in data.findall(f"{{{NS_MAIN}}}row"):
        if len(rows) >= MAX_ROWS:
            break
        values: dict[int, str] = {}
        for position, cell in enumerate(row.findall(f"{{{NS_MAIN}}}c")):
            ref = str(cell.get("r") or "")
            match = CELL_REF_PATTERN.match(ref)
            column = columnIndex(match.group(1)) if match else position
            if column >= MAX_COLS:
                continue
            text = _cellText(cell, shared)
            if text:
                values[column] = text
        if not values:
            continue
        width = max(values) + 1
        rows.append([values.get(index, "") for index in range(width)])
    return rows


def parseXlsx(data: bytes) -> dict[str, Any]:
    """解析 .xlsx，返回 {text, blocks, sheets}；失败抛 SpreadsheetError。"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if "xl/workbook.xml" not in archive.namelist():
                raise SpreadsheetError("SHEET_INVALID", "文件不是有效的 Excel 工作簿")
            shared = _sharedStrings(archive)
            sheets = _sheetTargets(archive)
            if not sheets:
                raise SpreadsheetError("SHEET_EMPTY", "工作簿中未找到可读取的工作表")
            blocks: list[dict[str, Any]] = []
            textParts: list[str] = []
            for name, path in sheets:
                rows = _readSheet(archive, path, shared)
                if not rows:
                    continue
                lines = ["\t".join(cell for cell in row).rstrip() for row in rows]
                body = "\n".join(line for line in lines if line.strip())
                if not body:
                    continue
                blocks.append({"type": "heading", "text": name, "level": 1})
                blocks.append(
                    {
                        "type": "table",
                        "text": body,
                        "sheet": name,
                        "rows": len(rows),
                        "cols": max(len(row) for row in rows),
                    }
                )
                textParts.append(f"## {name}\n{body}")
    except zipfile.BadZipFile as exc:
        raise SpreadsheetError("SHEET_INVALID", "文件已损坏或不是有效的 .xlsx 文件") from exc
    except ElementTree.ParseError as exc:
        raise SpreadsheetError("SHEET_INVALID", "表格内容无法解析，请确认文件未损坏") from exc
    if not blocks:
        raise SpreadsheetError("SHEET_EMPTY", "表格中没有可读取的内容")
    return {"text": "\n\n".join(textParts), "blocks": blocks, "sheets": len(sheets)}
