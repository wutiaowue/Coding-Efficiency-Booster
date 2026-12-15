"""Excel 预处理测试：pandas 清洗、多 sheet 保留、大表截断与异常场景。"""

from __future__ import annotations

import io
import zipfile

import pandas as pd
import pytest

from app.services.spreadsheet import (
    MAX_SHEET_COLS,
    MAX_SHEET_ROWS,
    TRUNCATE_MARK,
    SpreadsheetError,
    _normalizeSheetName,
    prepareWorkbook,
)

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>
</Types>"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

WORKBOOK = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
  xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets><sheet name="需求清单" sheetId="1" r:id="rId1"/></sheets>
</workbook>"""

WORKBOOK_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>"""

SHARED_STRINGS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="4" uniqueCount="4">
<si><t>模块</t></si><si><t>负责人</t></si><si><t>附件解析</t></si><si><t>曾浩</t></si>
</sst>"""

SHEET = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    <row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>
    <row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2" t="s"><v>3</v></c><c r="C2"><v>12</v></c></row>
  </sheetData>
</worksheet>"""


def buildXlsx(**overrides: str) -> bytes:
    parts = {
        "[Content_Types].xml": CONTENT_TYPES,
        "_rels/.rels": ROOT_RELS,
        "xl/workbook.xml": WORKBOOK,
        "xl/_rels/workbook.xml.rels": WORKBOOK_RELS,
        "xl/sharedStrings.xml": SHARED_STRINGS,
        "xl/worksheets/sheet1.xml": SHEET,
    }
    parts.update(overrides)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in parts.items():
            if content is None:
                continue
            archive.writestr(name, content)
    return buffer.getvalue()


def buildWithPandas(sheets: dict[str, list[list[str]]]) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, rows in sheets.items():
            pd.DataFrame(rows).to_excel(writer, sheet_name=name, index=False, header=False)
    return buffer.getvalue()


def readPrepared(data: bytes) -> dict[str, pd.DataFrame]:
    return pd.read_excel(
        io.BytesIO(data), sheet_name=None, header=None, dtype=str, engine="openpyxl"
    )


def test_prepare_keeps_values_and_cleans_whitespace():
    prepared = prepareWorkbook(buildXlsx(), "xlsx")
    assert prepared.sheetNames == ["需求清单"]
    assert prepared.truncated is False
    frame = readPrepared(prepared.data)["需求清单"]
    # 空单元格写回后重新读取会变成 NaN，这里只校验有效值被完整保留
    assert frame.iloc[0, 0] == "模块"
    assert frame.iloc[0, 1] == "负责人"
    assert frame.iloc[1, 0] == "附件解析"
    assert frame.iloc[1, 2] == "12"


def test_prepare_preserves_multiple_sheets_and_order():
    data = buildWithPandas(
        {"需求": [["模块", "负责人"], ["附件解析", "曾浩"]], "排期": [["阶段"], ["联调"]]}
    )
    prepared = prepareWorkbook(data, "xlsx")
    assert prepared.sheetNames == ["需求", "排期"]
    assert [item["rows"] for item in prepared.sheets] == [2, 2]
    frames = readPrepared(prepared.data)
    assert list(frames.keys()) == ["需求", "排期"]


def test_prepare_drops_empty_rows_and_columns():
    data = buildWithPandas({"表": [["A", "", "B"], ["", "", ""], ["1", "", "2"]]})
    prepared = prepareWorkbook(data, "xlsx")
    frame = readPrepared(prepared.data)["表"]
    assert frame.shape == (2, 2)
    assert frame.iloc[0].tolist() == ["A", "B"]
    assert frame.iloc[1].tolist() == ["1", "2"]


def test_prepare_skips_fully_empty_sheets():
    data = buildWithPandas({"有数据": [["A"]], "空表": [["", ""]]})
    prepared = prepareWorkbook(data, "xlsx")
    assert prepared.sheetNames == ["有数据"]


def test_prepare_truncates_large_sheet():
    rows = [[f"第{index}行", "值"] for index in range(MAX_SHEET_ROWS + 20)]
    prepared = prepareWorkbook(buildWithPandas({"大表": rows}), "xlsx")
    assert prepared.truncated is True
    assert prepared.sheets[0]["truncated"] is True
    frame = readPrepared(prepared.data)["大表"]
    # 截断后追加一行省略标记
    assert frame.shape[0] == MAX_SHEET_ROWS + 1
    assert TRUNCATE_MARK in frame.iloc[-1, 0]


def test_prepare_truncates_wide_sheet():
    header = [f"列{index}" for index in range(MAX_SHEET_COLS + 5)]
    prepared = prepareWorkbook(buildWithPandas({"宽表": [header]}), "xlsx")
    assert prepared.truncated is True
    frame = readPrepared(prepared.data)["宽表"]
    assert frame.shape[1] == MAX_SHEET_COLS


def test_prepare_normalizes_illegal_sheet_name():
    # openpyxl 拒绝写入含非法字符的 sheet 名，因此直接校验清洗函数
    assert "/" not in _normalizeSheetName("a/b:c", 0)
    assert ":" not in _normalizeSheetName("a/b:c", 0)
    assert _normalizeSheetName("", 2) == "Sheet3"
    assert len(_normalizeSheetName("x" * 50, 0)) == 31


def test_prepare_rejects_non_zip():
    with pytest.raises(SpreadsheetError) as excinfo:
        prepareWorkbook(b"not a zip", "xlsx")
    assert excinfo.value.code == "SHEET_INVALID"


def test_prepare_rejects_missing_workbook():
    with pytest.raises(SpreadsheetError) as excinfo:
        prepareWorkbook(buildXlsx(**{"xl/workbook.xml": None}), "xlsx")
    assert excinfo.value.code == "SHEET_INVALID"


def test_prepare_reports_empty_workbook():
    empty = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>"""
    with pytest.raises(SpreadsheetError) as excinfo:
        prepareWorkbook(buildXlsx(**{"xl/worksheets/sheet1.xml": empty}), "xlsx")
    assert excinfo.value.code == "SHEET_EMPTY"


def test_prepare_output_is_valid_xlsx():
    prepared = prepareWorkbook(buildXlsx(), "xlsx")
    with zipfile.ZipFile(io.BytesIO(prepared.data)) as archive:
        assert "xl/workbook.xml" in archive.namelist()
