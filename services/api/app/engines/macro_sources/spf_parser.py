"""Survey of Professional Forecasters (SPF) parser.

The Philadelphia Fed publishes the SPF quarterly with median + IQR
forecasts for headline macro variables (GDP, CPI, unemployment,
T-bill, etc.) at quarterly + annual horizons.

The historical CSV/XLSX series are available at
https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/survey-of-professional-forecasters
under file names like `Median_RGDP_Level.xlsx`, `Median_CPI.xlsx`,
`Median_UNEMP.xlsx`. Each is one indicator, one horizon family.

This module provides a generic XLSX parser plus a curated-row helper
for tests and selective backfills. The download URL must be passed
in by the caller because the Philly Fed moves files between
publication cycles. Returns canonical macro_outlook rows.

Never raises.
"""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)

SPF_REQUEST_TIMEOUT = float(os.getenv("SPF_REQUEST_TIMEOUT", "30.0"))

_SERIES_INDICATOR_MAP = {
    "rgdp": "real_gdp_yoy",
    "real_gdp": "real_gdp_yoy",
    "cpi": "cpi_yoy",
    "pce": "pce_yoy",
    "unemp": "unemployment",
    "tbill": "ust_3m",
    "tbond": "ust_10y",
}


def fetch_spf_series(
    *,
    url: str,
    indicator: str,
) -> dict[str, Any]:
    """Fetch + parse a single SPF median XLSX series.

    `indicator` is the canonical name to write into macro_outlook
    (resolved from the URL via `_SERIES_INDICATOR_MAP` if not given).
    """
    if not url:
        return {"ok": False, "rows": [], "reason": "url_required", "url": None}

    try:
        import requests
        resp = requests.get(url, timeout=SPF_REQUEST_TIMEOUT)
    except Exception as e:
        log.warning("spf fetch %s failed: %s", url, e)
        return {"ok": False, "rows": [], "url": url, "reason": f"request_error:{e}"}

    if resp.status_code != 200:
        return {
            "ok": False,
            "rows": [],
            "url": url,
            "reason": f"http_{resp.status_code}",
        }
    return _parse_spf_xlsx(resp.content, indicator=indicator, url=url)


def parse_spf_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Normalize curated SPF rows for tests / manual backfill.

    Each input row:
        {"indicator": "real_gdp_yoy", "horizon": "fy1",
         "value": 2.0, "low": 1.5, "high": 2.5,
         "as_of_date": "2026-05-15"}
    """
    out: list[dict[str, Any]] = []
    for r in rows or []:
        try:
            v = float(r.get("value"))
        except (TypeError, ValueError):
            continue
        out.append({
            "indicator": (r.get("indicator") or "").strip().lower() or None,
            "horizon": (r.get("horizon") or "fy1").strip().lower(),
            "value": v,
            "central_tendency_low": _opt_float(r.get("low")),
            "central_tendency_high": _opt_float(r.get("high")),
            "as_of_date": r.get("as_of_date"),
        })
    return {"ok": True, "rows": out}


def _opt_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _resolve_from_url(url: str) -> str | None:
    lower = url.lower()
    for token, canonical in _SERIES_INDICATOR_MAP.items():
        if token in lower:
            return canonical
    return None


def _parse_spf_xlsx(content: bytes, *, indicator: str | None, url: str) -> dict[str, Any]:
    if not indicator:
        indicator = _resolve_from_url(url)
    if not indicator:
        return {"ok": False, "rows": [], "url": url, "reason": "indicator_unknown"}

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
            it = ws.iter_rows(values_only=True)
            header = next(it, None)
            if not header:
                continue
            header_lower = [str(h or "").strip().lower() for h in header]
            try:
                year_idx = header_lower.index("year")
                qtr_idx = header_lower.index("quarter")
            except ValueError:
                continue

            horizon_cols: list[tuple[int, str]] = []
            for i, h in enumerate(header_lower):
                if h.startswith("rgdp") or h.startswith("cpi") or h.startswith("pce") \
                        or h.startswith("unemp") or h.startswith("tbill") or h.startswith("tbond"):
                    horizon_cols.append((i, h))

            for row in it:
                if not row or row[year_idx] is None:
                    continue
                try:
                    y = int(row[year_idx])
                    q = int(row[qtr_idx]) if row[qtr_idx] is not None else 0
                except (TypeError, ValueError):
                    continue
                as_of_date = f"{y}-{(q*3 if q else 1):02d}-01"
                for offset, (col_idx, label) in enumerate(horizon_cols):
                    if col_idx >= len(row):
                        break
                    raw = row[col_idx]
                    try:
                        v = float(raw)
                    except (TypeError, ValueError):
                        continue
                    horizon = f"fy{offset + 1}" if offset < 4 else "longer_run"
                    rows.append({
                        "indicator": indicator,
                        "horizon": horizon,
                        "value": v,
                        "central_tendency_low": None,
                        "central_tendency_high": None,
                        "as_of_date": as_of_date,
                    })
        except Exception as e:
            log.warning("spf xlsx sheet parse failed: %s", e)
            continue

    return {"ok": True, "rows": rows, "url": url}
