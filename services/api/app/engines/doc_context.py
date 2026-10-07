# app/engines/doc_context.py
"""Parse a user-uploaded file into plain text for use as advisor chat context.

The IMPORT half of the "save to your world" bridge (the EXPORT half — memo →
PDF/Markdown — shipped in M1c). A user drags a model / notes / filing into the
copilot chat; this extracts readable text (tables flattened) which the frontend
threads back as `document_context` on the next message, where the advisor reads
it as primary, user-supplied context.

Pure extraction — no persistence, no DB, no LLM. Always returns a dict, never
raises. Output is hard-capped (DOC_IMPORT_MAX_CHARS) so it can never blow the
system-prompt token budget regardless of source size.
"""
from __future__ import annotations

import io
import logging
import os
import zipfile
from xml.etree import ElementTree

log = logging.getLogger(__name__)

DOC_IMPORT_ENABLED = os.getenv("DOC_IMPORT_ENABLED", "1").lower() in ("1", "true", "yes")
DOC_MAX_CHARS = int(os.getenv("DOC_IMPORT_MAX_CHARS", "24000"))      # ~6k tokens
DOC_MAX_PDF_PAGES = int(os.getenv("DOC_IMPORT_MAX_PDF_PAGES", "30"))


def _finalize(text: str, fmt: str, kind: str) -> dict:
    text = (text or "").replace("\x00", "").strip()
    if not text:
        return {"ok": False, "format": fmt, "error": "empty_document"}
    truncated = False
    if len(text) > DOC_MAX_CHARS:
        text = text[:DOC_MAX_CHARS].rstrip() + f"\n\n[… truncated — document exceeded {DOC_MAX_CHARS} characters]"
        truncated = True
    return {
        "ok": True,
        "format": fmt,
        "kind": kind,               # "table" | "prose"
        "char_count": len(text),
        "truncated": truncated,
        "text": text,
        "preview": text[:280],
    }


def extract_document_context(content: bytes, filename: str, content_type: str | None = None) -> dict:
    """Extract readable text from an uploaded file. Dispatch by extension, then
    content-type. Never raises — returns {ok: False, error} on any failure."""
    if not DOC_IMPORT_ENABLED:
        return {"ok": False, "error": "feature_disabled"}
    if not content:
        return {"ok": False, "error": "empty_upload"}

    name = (filename or "").lower()
    ct = (content_type or "").lower()
    try:
        if name.endswith(".csv"):
            return _parse_csv(content)
        if name.endswith(".xlsx"):
            return _parse_xlsx(content)
        if name.endswith(".docx"):
            return _parse_docx(content)
        if name.endswith(".pdf"):
            return _parse_pdf(content)
        if name.endswith((".md", ".markdown")):
            return _finalize(content.decode("utf-8", errors="replace"), "md", "prose")
        if name.endswith((".txt", ".text")):
            return _finalize(content.decode("utf-8", errors="replace"), "txt", "prose")
        # Extension unknown → fall back to content-type.
        if "pdf" in ct:
            return _parse_pdf(content)
        if "csv" in ct:
            return _parse_csv(content)
        if "sheet" in ct or "excel" in ct or "spreadsheetml" in ct:
            return _parse_xlsx(content)
        if "wordprocessingml" in ct:
            return _parse_docx(content)
        if ct.startswith("text/"):
            return _finalize(content.decode("utf-8", errors="replace"), "txt", "prose")
        ext = name.rsplit(".", 1)[-1] if "." in name else "unknown"
        return {"ok": False, "format": ext, "error": "unsupported_format"}
    except Exception as e:
        log.warning("doc_context: extract failed for %s: %s", filename, e)
        return {"ok": False, "error": "parse_failed"}


def _parse_csv(content: bytes) -> dict:
    import pandas as pd
    df = pd.read_csv(io.BytesIO(content), dtype=str, keep_default_na=False)
    if df.empty:
        return {"ok": False, "format": "csv", "error": "empty_document"}
    try:
        text = df.to_markdown(index=False)
    except Exception:
        # tabulate missing → fall back to TSV
        text = "\t".join(map(str, df.columns)) + "\n" + "\n".join(
            "\t".join(map(str, row)) for row in df.itertuples(index=False, name=None)
        )
    return _finalize(text, "csv", "table")


def _parse_xlsx(content: bytes) -> dict:
    try:
        from openpyxl import load_workbook
    except Exception:
        return {"ok": False, "format": "xlsx", "error": "openpyxl_unavailable"}
    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    try:
        parts: list[str] = []
        for ws in wb.worksheets:
            rows: list[str] = []
            for row in ws.iter_rows(values_only=True):
                if row is None:
                    continue
                cells = ["" if c is None else str(c) for c in row]
                if any(c.strip() for c in cells):
                    rows.append("\t".join(cells))
                if sum(len(r) for r in rows) > DOC_MAX_CHARS:
                    break
            if rows:
                parts.append(f"### {ws.title}\n" + "\n".join(rows))
            if sum(len(p) for p in parts) > DOC_MAX_CHARS:
                break
    finally:
        wb.close()
    return _finalize("\n\n".join(parts), "xlsx", "table")


def _parse_docx(content: bytes) -> dict:
    """Extract paragraphs and table cells from the WordprocessingML body."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        document = archive.read("word/document.xml")
    root = ElementTree.fromstring(document)
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    parts: list[str] = []
    for paragraph in root.iter(f"{namespace}p"):
        text_value = "".join(
            node.text or "" for node in paragraph.iter(f"{namespace}t")
        ).strip()
        if text_value:
            parts.append(text_value)
        if sum(len(part) for part in parts) > DOC_MAX_CHARS:
            break
    return _finalize("\n".join(parts), "docx", "prose")


def _parse_pdf(content: bytes) -> dict:
    try:
        import pdfplumber
    except Exception:
        return {"ok": False, "format": "pdf", "error": "pdfplumber_unavailable"}
    parts: list[str] = []
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        for i, page in enumerate(pdf.pages):
            if i >= DOC_MAX_PDF_PAGES:
                break
            t = page.extract_text() or ""
            if t.strip():
                parts.append(t)
            if sum(len(p) for p in parts) > DOC_MAX_CHARS:
                break
    return _finalize("\n\n".join(parts), "pdf", "prose")
