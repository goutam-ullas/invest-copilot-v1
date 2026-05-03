"""Survey of Professional Forecasters (SPF) parser.

The Philadelphia Fed publishes the SPF quarterly with median + IQR
forecasts for headline macro variables (real GDP, CPI, unemployment,
T-bill, etc.) at quarterly + annual horizons.

The Phila Fed's "Median Forecasts" page links two canonical XLSX
archives that span the full SPF history and are kept fresh after each
quarterly release:

    medianGrowth.xlsx   — quarterly median %-change forecasts
    medianLevel.xlsx    — quarterly median level forecasts

Both URLs live under
    /-/media/FRBP/Assets/Surveys-And-Data/survey-of-professional-forecasters/historical-data/

…and are stable (the Phila Fed updates the file in place each cycle
rather than minting per-quarter URLs). This module:

1. Discovers the current XLSX URLs from the median-forecasts index.
2. Pulls the latest survey row's annual aggregates (`*A`/`*B`) for
   `unemployment` and `cpi_yoy`, and the 4-quarter-forward growth
   (`drgdp4`) for `real_gdp_yoy`.
3. Returns canonical macro_outlook rows ready for the orchestrator.

Functions are wrapped — failures return `{"ok": False, ...}` rather
than raising. No paid feeds, no LLM calls.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any

log = logging.getLogger(__name__)

SPF_REQUEST_TIMEOUT = float(os.getenv("SPF_REQUEST_TIMEOUT", "30.0"))

SPF_MEDIAN_INDEX_URL = (
    "https://www.philadelphiafed.org/surveys-and-data/"
    "real-time-data-research/median-forecasts"
)

# Stable filename stems we look for in the index page.
_INDEX_FILENAME_TARGETS = ("mediangrowth.xlsx", "medianlevel.xlsx")

# Static fallback URLs — used when index discovery fails. The Phila Fed
# has kept these under the same `/historical-data/` prefix since the
# rebrand around 2020.
_FALLBACK_GROWTH_URL = (
    "https://www.philadelphiafed.org/-/media/FRBP/Assets/"
    "Surveys-And-Data/survey-of-professional-forecasters/"
    "historical-data/medianGrowth.xlsx"
)
_FALLBACK_LEVEL_URL = (
    "https://www.philadelphiafed.org/-/media/FRBP/Assets/"
    "Surveys-And-Data/survey-of-professional-forecasters/"
    "historical-data/medianLevel.xlsx"
)

_SERIES_INDICATOR_MAP = {
    "rgdp": "real_gdp_yoy",
    "real_gdp": "real_gdp_yoy",
    "cpi": "cpi_yoy",
    "pce": "pce_yoy",
    "unemp": "unemployment",
    "tbill": "ust_3m",
    "tbond": "ust_10y",
}


# ---------------------------------------------------------------------------
# Index discovery
# ---------------------------------------------------------------------------

def discover_spf_xlsx_urls(
    *,
    index_html: str | None = None,
    index_url: str | None = None,
) -> dict[str, Any]:
    """Return `{growth_url, level_url}` discovered from the SPF index.

    Falls back to the known `/historical-data/medianGrowth.xlsx` /
    `medianLevel.xlsx` URLs when the index page can't be reached or
    doesn't contain the expected hrefs. The fallback path is the
    common case in production today since both URLs have been stable
    for years.

    Returns:
        {"ok": True, "growth_url": str | None, "level_url": str | None,
         "source": "discovered" | "fallback"}
    """
    if index_html is None:
        url = index_url or SPF_MEDIAN_INDEX_URL
        try:
            import requests
            resp = requests.get(url, timeout=SPF_REQUEST_TIMEOUT)
        except Exception as e:
            log.warning("spf index fetch %s failed: %s", url, e)
            return _fallback_url_result()
        if resp.status_code != 200:
            log.warning("spf index http_%d at %s", resp.status_code, url)
            return _fallback_url_result()
        index_html = resp.text

    growth = _extract_xlsx_url(index_html, "mediangrowth.xlsx")
    level = _extract_xlsx_url(index_html, "medianlevel.xlsx")

    if not growth and not level:
        return _fallback_url_result()

    return {
        "ok": True,
        "growth_url": growth or _FALLBACK_GROWTH_URL,
        "level_url": level or _FALLBACK_LEVEL_URL,
        "source": "discovered",
    }


def _extract_xlsx_url(html: str, filename: str) -> str | None:
    """Pull the first href that ends with `<filename>` from the page."""
    pattern = re.compile(
        rf'href="(?P<u>[^"]*?{re.escape(filename)}[^"]*)"',
        re.IGNORECASE,
    )
    m = pattern.search(html or "")
    if not m:
        return None
    import html as _html
    href = _html.unescape(m.group("u"))
    if href.startswith("//"):
        return "https:" + href
    if href.startswith("/"):
        return "https://www.philadelphiafed.org" + href
    return href


def _fallback_url_result() -> dict[str, Any]:
    return {
        "ok": True,
        "growth_url": _FALLBACK_GROWTH_URL,
        "level_url": _FALLBACK_LEVEL_URL,
        "source": "fallback",
    }


# ---------------------------------------------------------------------------
# Aggregate fetch path used by the orchestrator
# ---------------------------------------------------------------------------

def fetch_spf_latest_medians(
    *,
    growth_url: str | None = None,
    level_url: str | None = None,
    index_url: str | None = None,
) -> dict[str, Any]:
    """Download both XLSX archives and emit the latest survey's medians.

    Returns rows for the three indicators we surface today:

    - real_gdp_yoy    — `medianGrowth.xlsx` sheet RGDP, column drgdp4
                        (4-quarter-forward median growth ≈ next-year
                        annual growth).
    - cpi_yoy         — `medianLevel.xlsx`  sheet CPI, columns CPIA / CPIB
                        (annual median % change for the current and
                        following calendar years).
    - unemployment    — `medianLevel.xlsx`  sheet UNEMP, columns
                        UNEMPA / UNEMPB (annual rate).

    Any sheet that fails to parse is skipped silently — partial returns
    are preferred over full failure. Returns
    `{"ok": True, "rows": [...], "growth_url": ..., "level_url": ...,
      "as_of_date": "YYYY-MM-DD" or None}`.
    """
    urls = discover_spf_xlsx_urls(index_url=index_url)
    growth_url = growth_url or urls.get("growth_url")
    level_url = level_url or urls.get("level_url")

    rows: list[dict[str, Any]] = []
    as_of: str | None = None

    if growth_url:
        gres = _fetch_workbook(growth_url)
        if gres.get("ok") and gres.get("workbook") is not None:
            for r in _extract_growth_rows(gres["workbook"]):
                rows.append(r)
                as_of = as_of or r.get("as_of_date")

    if level_url:
        lres = _fetch_workbook(level_url)
        if lres.get("ok") and lres.get("workbook") is not None:
            for r in _extract_level_rows(lres["workbook"]):
                rows.append(r)
                as_of = as_of or r.get("as_of_date")

    return {
        "ok": True,
        "rows": rows,
        "growth_url": growth_url,
        "level_url": level_url,
        "as_of_date": as_of,
    }


def _fetch_workbook(url: str) -> dict[str, Any]:
    """Download an XLSX URL and return an in-memory openpyxl workbook."""
    try:
        import requests
        resp = requests.get(url, timeout=SPF_REQUEST_TIMEOUT)
    except Exception as e:
        log.warning("spf workbook fetch %s failed: %s", url, e)
        return {"ok": False, "url": url, "reason": f"request_error:{e}"}
    if resp.status_code != 200:
        return {"ok": False, "url": url, "reason": f"http_{resp.status_code}"}

    try:
        from openpyxl import load_workbook
        import io
        wb = load_workbook(io.BytesIO(resp.content), read_only=True, data_only=True)
    except Exception as e:
        return {"ok": False, "url": url, "reason": f"xlsx_open_error:{e}"}

    return {"ok": True, "url": url, "workbook": wb}


def _extract_growth_rows(wb) -> list[dict[str, Any]]:
    """Pull the 4-quarter-forward real-GDP growth median from the latest survey."""
    out: list[dict[str, Any]] = []
    if "RGDP" not in wb.sheetnames:
        return out
    last = _last_value_row(wb["RGDP"], required_columns=("drgdp4",))
    if last is None:
        return out
    year, quarter, values = last
    val = values.get("drgdp4")
    if val is None:
        return out
    out.append({
        "indicator": "real_gdp_yoy",
        "horizon": "fy1",
        "value": val,
        "as_of_date": _survey_quarter_date(year, quarter),
    })
    return out


def _extract_level_rows(wb) -> list[dict[str, Any]]:
    """Pull annual medians from sheets that publish A/B columns."""
    out: list[dict[str, Any]] = []
    sheets = (
        ("CPI", "cpi_yoy", ("CPIA", "CPIB")),
        ("UNEMP", "unemployment", ("UNEMPA", "UNEMPB")),
    )
    for sheet_name, indicator, (col_a, col_b) in sheets:
        if sheet_name not in wb.sheetnames:
            continue
        last = _last_value_row(wb[sheet_name], required_columns=(col_a, col_b))
        if last is None:
            continue
        year, quarter, values = last
        as_of = _survey_quarter_date(year, quarter)
        a_val = values.get(col_a)
        b_val = values.get(col_b)
        if a_val is not None:
            out.append({
                "indicator": indicator,
                "horizon": "fy1",
                "value": a_val,
                "as_of_date": as_of,
            })
        if b_val is not None:
            out.append({
                "indicator": indicator,
                "horizon": "fy2",
                "value": b_val,
                "as_of_date": as_of,
            })
    return out


def _last_value_row(
    ws,
    *,
    required_columns: tuple[str, ...],
) -> tuple[int, int, dict[str, float]] | None:
    """Walk the sheet and return `(year, quarter, {col: float})` for the
    last row that has at least one numeric value in the required columns.
    Returns None when no usable row is found.
    """
    rows_iter = ws.iter_rows(values_only=True)
    header = next(rows_iter, None)
    if not header:
        return None
    header_norm = [str(h or "").strip().upper() for h in header]
    try:
        year_idx = header_norm.index("YEAR")
        quarter_idx = header_norm.index("QUARTER")
    except ValueError:
        return None

    target_cols: list[tuple[int, str]] = []
    for col in required_columns:
        try:
            target_cols.append((header_norm.index(col.upper()), col))
        except ValueError:
            continue
    if not target_cols:
        return None

    last_hit: tuple[int, int, dict[str, float]] | None = None
    for raw in rows_iter:
        if not raw:
            continue
        try:
            year = int(raw[year_idx])
            quarter = int(raw[quarter_idx]) if raw[quarter_idx] is not None else 0
        except (TypeError, ValueError):
            continue
        values: dict[str, float] = {}
        for idx, col_name in target_cols:
            if idx >= len(raw):
                continue
            cell = raw[idx]
            f = _opt_float(cell)
            if f is not None:
                values[col_name] = f
        if values:
            last_hit = (year, quarter, values)
    return last_hit


def _survey_quarter_date(year: int, quarter: int) -> str | None:
    """Best-effort survey-date stamp: middle month of the survey quarter."""
    if not year or quarter not in (1, 2, 3, 4):
        return None
    month = (quarter - 1) * 3 + 2  # 2/5/8/11 — mid-quarter month
    return f"{year:04d}-{month:02d}-15"


# ---------------------------------------------------------------------------
# Single-series fetch (kept for backfills / explicit URLs)
# ---------------------------------------------------------------------------

def fetch_spf_series(
    *,
    url: str,
    indicator: str,
) -> dict[str, Any]:
    """Fetch + parse a single SPF median XLSX series from an explicit URL.

    Used by manual backfill scripts that already know the target file.
    For routine refreshes, callers should use `fetch_spf_latest_medians()`.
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
        f = float(v)
    except (TypeError, ValueError):
        return None
    # Guard against the SPF "#N/A" sentinel that openpyxl surfaces as
    # the string "#N/A" — never a number.
    if f != f:  # NaN check
        return None
    return f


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
