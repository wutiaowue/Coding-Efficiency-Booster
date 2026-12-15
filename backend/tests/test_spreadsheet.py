"""Excel 本地解析测试：用标准库现场生成 .xlsx，不依赖第三方库。"""

from __future__ import annotations

import io
import zipfile

import pytest

from app.services.spreadsheet import SpreadsheetError, columnIndex, parseXlsx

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


def test_column_index_handles_multi_letters():
    assert columnIndex("A") == 0
    assert columnIndex("B") == 1
    assert columnIndex("Z") == 25
    assert columnIndex("AA") == 26
    assert columnIndex("AB") == 27


def test_parse_xlsx_reads_sheets_and_cells():
    result = parseXlsx(buildXlsx())
    assert "## 需求清单" in result["text"]
    assert "模块\t负责人" in result["text"]
    assert "附件解析\t曾浩\t12" in result["text"]
    assert result["sheets"] == 1
    assert result["blocks"][0] == {"type": "heading", "text": "需求清单", "level": 1}
    table = result["blocks"][1]
    assert table["type"] == "table"
    assert table["rows"] == 2
    assert table["cols"] == 3


def test_parse_xlsx_handles_inline_and_boolean_cells():
    sheet = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    <row r="1"><c r="A1" t="inlineStr"><is><t>内联文本</t></is></c><c r="B1" t="b"><v>1</v></c></row>
  </sheetData>
</worksheet>"""
    result = parseXlsx(buildXlsx(**{"xl/worksheets/sheet1.xml": sheet}))
    assert "内联文本\tTRUE" in result["text"]


def test_parse_xlsx_rejects_non_zip():
    with pytest.raises(SpreadsheetError) as excinfo:
        parseXlsx(b"not a zip")
    assert excinfo.value.code == "SHEET_INVALID"


def test_parse_xlsx_rejects_missing_workbook():
    with pytest.raises(SpreadsheetError) as excinfo:
        parseXlsx(buildXlsx(**{"xl/workbook.xml": None}))
    assert excinfo.value.code == "SHEET_INVALID"


def test_parse_xlsx_reports_empty_sheet():
    empty = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>"""
    with pytest.raises(SpreadsheetError) as excinfo:
        parseXlsx(buildXlsx(**{"xl/worksheets/sheet1.xml": empty}))
    assert excinfo.value.code == "SHEET_EMPTY"


def test_parse_xlsx_reports_no_sheets():
    workbook = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
  xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets/>
</workbook>"""
    with pytest.raises(SpreadsheetError) as excinfo:
        parseXlsx(buildXlsx(**{"xl/workbook.xml": workbook}))
    assert excinfo.value.code == "SHEET_EMPTY"
