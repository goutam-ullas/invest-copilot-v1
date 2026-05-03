"""Congressional Budget Office (CBO) Budget & Economic Outlook parser.

CBO publishes the Budget & Economic Outlook two-three times per year
(plus supplemental tables). The headline projection table covers
real GDP growth, CPI / PCE inflation, the unemployment rate, the
3-month T-bill, and the 10Y T-note out 10 years.

This module is best-effort: the CBO XLSX/PDF asset URL is not
stable across releases, so the caller passes either:
  - a URL pointing at a known CBO release artifact, or
  - parsed CSV-like rows directly (for tests or curated backfills).

Returns canonical macro_outlook rows. Never raises.
"""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)

CBO_REQUEST_TIMEOUT = float(os.getenv("CBO_REQUEST_TIMEOUT", "30.0"))

CBO_DEFERRED_NOTE = (
    "CBO parser deferred: annual cadence + per-release PDF/XLSX URL "
    "drift make a generic auto-fetch unreliable. FRED + FOMC SEP cover "
    "the equivalent forecast horizon. Supply curated rows via "
    "parse_cbo_rows() or pass an explicit URL to fetch_cbo_outlook() "
    "to opt in."
)


def fetch_cbo_outlook_default() -> dict[str, Any]:
    """Return a clean deferred no-op for the orchestrator's default path.

    The CBO Budget & Economic Outlook publishes once or twice a year as
    PDFs plus accompanying XLSX supplements. Both the URL and the inner
    table layout drift between releases, so a generic auto-fetch is
    brittle; FRED + FOMC SEP already cover the equivalent forecast
    horizon. This function lets the orchestrator surface the deferral
    explicitly instead of silently emitting 0 rows.
    """
    return {"ok": True, "rows": [], "note": CBO_DEFERRED_NOTE}

_INDICATOR_ALIASES = {
    "real gdp": "real_gdp_yoy",
    "real gross domestic product": "real_gdp_yoy",
    "gdp": "real_gdp_yoy",
    "consumer price index": "cpi_yoy",
    "cpi-u": "cpi_yoy",
    "pce price index": "pce_yoy",
    "unemployment rate": "unemployment",
    "fed funds": "fed_funds",
    "federal funds rate": "fed_funds",
    "10-year treasury": "ust_10y",
    "10-year note": "ust_10y",
    "3-month": "ust_3m",
}


def fetch_cbo_outlook(*, url: str | None = None) -> dict[str, Any]:
    """Fetch the CBO Budget & Economic Outlook artifact.

    The release URL changes per publication so the caller must
    supply it (or rely on `parse_cbo_rows` directly with curated
    data). Returns `{"ok": bool, "rows": [...], "url": str}`.
    """
    if not url:
        return {
            "ok": False,
            "rows": [],
            "url": None,
            "reason": "url_required",
        }

    try:
        import requests
        resp = requests.get(url, timeout=CBO_REQUEST_TIMEOUT)
    except Exception as e:
        log.warning("cbo fetch %s failed: %s", url, e)
        return {"ok": False, "rows": [], "url": url, "reason": f"request_error:{e}"}

    if resp.status_code != 200:
        return {
            "ok": False,
            "rows": [],
            "url": url,
            "reason": f"http_{resp.status_code}",
        }

    # Many CBO releases publish XLSX; fall back to "supplemental_data"
    # files we cannot generically parse.
    content_type = (resp.headers.get("content-type") or "").lower()
    if "spreadsheet" in content_type or url.lower().endswith(".xlsx"):
        return _parse_xlsx(resp.content, url=url)

    if "pdf" in content_type or url.lower().endswith(".pdf"):
        return _parse_pdf(resp.content, url=url)

    return {
        "ok": False,
        "rows": [],
        "url": url,
        "reason": f"unsupported_content_type:{content_type}",
    }


def parse_cbo_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Normalize a list of curated CBO rows into the canonical shape.

    Each input row should look like:
        {"indicator": "Real GDP", "horizon": "fy1", "value": 2.1,
         "year_label": "2026"}

    Output:
        {"ok": True, "rows": [{"indicator": canonical, "horizon": ..., "value": ..., ...}]}
    """
    out: list[dict[str, Any]] = []
    for r in rows or []:
        raw_ind = (r.get("indicator") or "").strip().lower()
        canonical = _resolve_indicator(raw_ind)
        if not canonical:
            continue
        try:
            v = float(r.get("value"))
        except (TypeError, ValueError):
            continue
        out.append({
            "indicator": canonical,
            "horizon": (r.get("horizon") or "fy1").strip().lower(),
            "value": v,
            "year_label": str(r.get("year_label") or "").strip() or None,
        })
    return {"ok": True, "rows": out}


def _resolve_indicator(name: str) -> str | None:
    for alias, canonical in _INDICATOR_ALIASES.items():
        if alias in name:
            return canonical
    return None


def _parse_xlsx(content: bytes, *, url: str) -> dict[str, Any]:
    """Best-effort XLSX parse.

    The CBO supplemental tables follow conventions but column layout
    drifts release-to-release; we only try the simplest case: a
    sheet whose first column is the indicator name and remaining
    columns are year horizons. Anything we can't make sense of
    returns ok=False rather than crashing.
    """
    try:
        from openpyxl import load_workbook
        import io
    except Exception as e:  # pragma: no cover
        return {"ok": False, "rows": [], "url": url, "reason": f"openpyxl_unavailable:{e}"}

    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as e:
        return {"ok": False, "rows": [], "url": url, "reason": f"xlsx_open_error:{e}"}

    rows: list[dict[str, Any]] = []
    for ws in wb.worksheets:
        try:
            iterator = ws.iter_rows(values_only=True)
            header = next(iterator, None)
            if not header:
                continue
            year_cols: list[tuple[int, str]] = []
            for idx, cell in enumerate(header):
                cell_str = str(cell or "").strip()
                if cell_str.isdigit() and len(cell_str) == 4:
                    year_cols.append((idx, cell_str))
            if not year_cols:
                continue
            for row in iterator:
                if not row:
                    continue
                label = str(row[0] or "").strip().lower()
                canonical = _resolve_indicator(label)
                if not canonical:
                    continue
                for offset, (col_idx, year) in enumerate(year_cols):
                    if col_idx >= len(row):
                        break
                    raw = row[col_idx]
                    try:
                        v = float(raw)
                    except (TypeError, ValueError):
                        continue
                    horizon = f"fy{offset + 1}" if offset < 5 else f"fy{offset + 1}"
                    rows.append({
                        "indicator": canonical,
                        "horizon": horizon,
                        "value": v,
                        "year_label": year,
                    })
        except Exception as e:
            log.warning("cbo xlsx sheet parse failed: %s", e)
            continue
    return {"ok": True, "rows": rows, "url": url}


def _parse_pdf(content: bytes, *, url: str) -> dict[str, Any]:
    """PDF parse stub. CBO PDFs don't tabulate cleanly via pdfplumber."""
    return {
        "ok": False,
        "rows": [],
        "url": url,
        "reason": "pdf_not_supported_use_xlsx_or_curated_rows",
    }
