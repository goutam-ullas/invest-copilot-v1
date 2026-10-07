import io
import zipfile

import pytest

from app.engines import doc_context
from app.engines.doc_context import extract_document_context


def test_csv_parse_is_table_with_values():
    csv = b"symbol,thesis\nNVDA,AI leader\nAMD,challenger"
    r = extract_document_context(csv, "holdings.csv")
    assert r["ok"] is True
    assert r["format"] == "csv"
    assert r["kind"] == "table"
    assert "NVDA" in r["text"] and "challenger" in r["text"]
    assert r["truncated"] is False


def test_markdown_passthrough_is_prose():
    md = b"# NVDA notes\n- datacenter demand strong\n- watch China export rules"
    r = extract_document_context(md, "notes.md")
    assert r["ok"] is True
    assert r["format"] == "md"
    assert r["kind"] == "prose"
    assert "datacenter" in r["text"]


def test_txt_passthrough():
    r = extract_document_context(b"my private valuation memo", "memo.txt")
    assert r["ok"] is True
    assert r["format"] == "txt"
    assert "valuation memo" in r["text"]


def test_xlsx_parse_flattens_sheets():
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "DCF"
    ws.append(["assumption", "value"])
    ws.append(["wacc", 0.09])
    ws.append(["terminal_growth", 0.025])
    buf = io.BytesIO()
    wb.save(buf)
    r = extract_document_context(buf.getvalue(), "model.xlsx")
    assert r["ok"] is True
    assert r["format"] == "xlsx"
    assert r["kind"] == "table"
    assert "wacc" in r["text"] and "DCF" in r["text"]


def test_docx_parse_extracts_wordprocessingml_text():
    document = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body>
        <w:p><w:r><w:t>Adviser proposal</w:t></w:r></w:p>
        <w:p><w:r><w:t>Reduce concentrated growth exposure.</w:t></w:r></w:p>
      </w:body>
    </w:document>'''
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("word/document.xml", document)

    r = extract_document_context(
        buf.getvalue(),
        "proposal.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    assert r["ok"] is True
    assert r["format"] == "docx"
    assert "Adviser proposal" in r["text"]
    assert "concentrated growth" in r["text"]


def test_unsupported_format():
    r = extract_document_context(b"x", "deck.pptx")
    assert r["ok"] is False
    assert r["error"] == "unsupported_format"


def test_empty_upload():
    r = extract_document_context(b"", "empty.txt")
    assert r["ok"] is False
    assert r["error"] == "empty_upload"


def test_whitespace_only_is_empty_document():
    r = extract_document_context(b"   \n  \t ", "blank.txt")
    assert r["ok"] is False
    assert r["error"] == "empty_document"


def test_truncation_caps_output(monkeypatch):
    monkeypatch.setattr(doc_context, "DOC_MAX_CHARS", 50)
    big = ("x" * 500).encode()
    r = extract_document_context(big, "big.txt")
    assert r["ok"] is True
    assert r["truncated"] is True
    assert "truncated" in r["text"]
    # capped near the limit (plus the short marker), not the full 500 chars
    assert r["char_count"] < 200


def test_feature_disabled(monkeypatch):
    monkeypatch.setattr(doc_context, "DOC_IMPORT_ENABLED", False)
    r = extract_document_context(b"symbol,qty\nNVDA,10", "h.csv")
    assert r["ok"] is False
    assert r["error"] == "feature_disabled"


def test_corrupt_pdf_never_raises():
    # Not a real PDF — must degrade gracefully, never raise.
    r = extract_document_context(b"%PDF-1.4 not really a pdf", "broken.pdf")
    assert isinstance(r, dict)
    assert r["ok"] is False


def test_content_type_fallback_when_no_extension():
    r = extract_document_context(b"plain text body", "noext", content_type="text/plain")
    assert r["ok"] is True
    assert r["kind"] == "prose"
