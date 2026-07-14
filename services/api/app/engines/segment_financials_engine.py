# app/engines/segment_financials_engine.py
"""Reportable-segment financials from SEC EDGAR "Financial Report" R-files.

The FMP-fed `company_segments` table stores segment REVENUE only and conflates
XBRL axes (reportable-segment rows mixed with product-revenue disaggregation,
sometimes double-counted). That is unusable for sum-of-parts valuation.

This engine reads the authoritative source: each 10-K's "Segment Information -
Reportable Segments (Details)" XBRL fact table (an R-file listed in the filing's
FilingSummary.xml), which carries per-reportable-segment REVENUE **and**
OPERATING INCOME for the fiscal years in the filing. Extraction is a small
structured LLM call over the R-file text (layouts vary too much for a brittle
parser). Rows land in `company_segment_financials` with the filing accession +
filed date so reads stay point-in-time / leak-proof.

Env-gated. Returns `{"ok": bool, ...}` from batch entry points and never raises;
per-symbol fetches return `dict | None`.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from typing import Any

import requests
from sqlalchemy import text

from ..db import get_engine
from ..integrations import sec_gov

log = logging.getLogger(__name__)

SEGMENT_FINANCIALS_ENABLED = os.getenv(
    "SEGMENT_FINANCIALS_ENABLED", "1").lower() in ("1", "true", "yes")
# Cheap, capable model for numeric-table extraction.
SEGMENT_FINANCIALS_MODEL = os.getenv(
    "SEGMENT_FINANCIALS_MODEL", "claude-haiku-4-5-20251001")
_REQUEST_TIMEOUT = int(os.getenv("SEGMENT_FINANCIALS_HTTP_TIMEOUT", "30"))


_SCHEMA_HINT: dict[str, Any] = {
    "unit_scale": (
        "integer the table amounts are stated in — 1000000 for '$ in Millions', "
        "1000 for '$ in Thousands', 1 for raw dollars"
    ),
    "period_ends": (
        "list of fiscal-period end dates as ISO strings (YYYY-MM-DD), one per "
        "amount column, in the same left-to-right order the columns appear"
    ),
    "segments": (
        "list of {name, revenue, operating_income} for the REPORTABLE OPERATING "
        "SEGMENTS ONLY. revenue and operating_income are each a list of numbers "
        "aligned to period_ends (use the raw table numbers, not scaled). EXCLUDE "
        "the consolidated total, 'Operating Segments' subtotal, reconciling "
        "items, corporate/eliminations, and any product- or geographic-revenue "
        "disaggregation that is not itself a reportable segment."
    ),
}

_SYSTEM_PROMPT = (
    "You extract reportable business-segment financials from a single SEC 10-K "
    "XBRL 'Reportable Segments (Details)' table rendered as text. Return only "
    "the reportable operating segments a company discloses under ASC 280 — the "
    "ones with their own operating income — not consolidated totals, reconciling "
    "items, or revenue-by-product/-geography disaggregation. Map each segment's "
    "revenue and operating income to the fiscal-period columns. Return JSON only."
)


def _now_utc() -> datetime:
    return datetime.now(tz=timezone.utc)


def _strip_html(html: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", html or "")
    txt = txt.replace("&#160;", " ").replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", txt).strip()


def _to_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        if isinstance(value, str):
            value = value.replace(",", "").replace("$", "").strip()
            if value in ("", "-", "—"):
                return None
            # parenthesised negatives
            if value.startswith("(") and value.endswith(")"):
                value = "-" + value[1:-1]
        out = float(value)
        return out
    except (TypeError, ValueError):
        return None


def _iso_period(value: Any) -> str | None:
    if not value:
        return None
    s = str(value).strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return m.group(0)
    # tolerate "Jan. 25, 2026" style just in case the model echoes the header
    for fmt in ("%b. %d, %Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _find_pit_10k(ticker: str, *, before_date: str | None) -> dict | None:
    """Most recent 10-K filed on/before ``before_date`` (or the latest 10-K)."""
    try:
        cik = sec_gov.ticker_to_cik(ticker)
        if not cik:
            return None
        data = sec_gov.fetch_company_submissions(cik)
        recent = (data.get("filings") or {}).get("recent") or {}
        forms = recent.get("form") or []
        accns = recent.get("accessionNumber") or []
        filed_dates = recent.get("filingDate") or []
        for form, accn, filed in zip(forms, accns, filed_dates):
            if form != "10-K":
                continue
            if before_date and str(filed) > str(before_date):
                continue
            return {
                "cik": int(cik),
                "accession_no": accn,
                "accession_clean": accn.replace("-", ""),
                "filed": str(filed),
            }
        return None
    except Exception as e:
        log.warning("segment_financials: _find_pit_10k(%s) failed: %s", ticker, e)
        return None


def _reportable_rfile_text(cik: int, accession_clean: str) -> str | None:
    """Locate + fetch the 'Reportable Segments (Details)' R-file as plain text."""
    base = f"{sec_gov.ARCHIVES_BASE}/{int(cik)}/{accession_clean}"
    try:
        fs = requests.get(
            base + "/FilingSummary.xml",
            headers=sec_gov.SEC_HEADERS,
            timeout=_REQUEST_TIMEOUT,
        )
        fs.raise_for_status()
        blocks = re.findall(r"<Report\b.*?</Report>", fs.text, re.S)
        pairs: list[tuple[str, str]] = []
        for b in blocks:
            sn = re.search(r"<ShortName>(.*?)</ShortName>", b, re.S)
            hf = re.search(r"<HtmlFileName>(.*?)</HtmlFileName>", b, re.S)
            if sn and hf:
                pairs.append((sn.group(1).strip(), hf.group(1).strip()))
    except Exception as e:
        log.warning("segment_financials: FilingSummary fetch failed (%s): %s", base, e)
        return None

    def _score(name: str) -> int:
        n = name.lower()
        if "segment" not in n or "details" not in n:
            return -1
        s = 0
        if "reportable" in n:
            s += 2
        if "reconcil" in n:
            s += 1
        if "geographic" in n or "region" in n or "revenue" in n:
            s -= 2  # avoid the disaggregation-of-revenue detail
        return s

    ranked = sorted(
        ((f, _score(n)) for n, f in pairs), key=lambda x: x[1], reverse=True)
    if not ranked or ranked[0][1] < 0:
        return None
    try:
        r = requests.get(
            base + "/" + ranked[0][0],
            headers=sec_gov.SEC_HEADERS,
            timeout=_REQUEST_TIMEOUT,
        )
        r.raise_for_status()
        return _strip_html(r.text)[:24000]
    except Exception as e:
        log.warning("segment_financials: R-file fetch failed: %s", e)
        return None


def _extract_llm(rfile_text: str) -> dict | None:
    try:
        from ..integrations.openai_llm import _call_claude

        user = (
            "Extract reportable-segment revenue and operating income from this "
            "SEC 10-K segment details table:\n\n" + rfile_text
        )
        raw = _call_claude(
            _SYSTEM_PROMPT, user, _SCHEMA_HINT, SEGMENT_FINANCIALS_MODEL)
        return raw if isinstance(raw, dict) else None
    except Exception as e:
        log.warning("segment_financials: LLM extraction failed: %s", e)
        return None


def _normalize_rows(raw: dict, *, filing: dict) -> list[dict[str, Any]]:
    """Turn the LLM payload into per-(segment, period) rows in raw dollars."""
    if not isinstance(raw, dict):
        return []
    scale = _to_float(raw.get("unit_scale")) or 1.0
    if scale <= 0:
        scale = 1.0
    periods = [_iso_period(p) for p in (raw.get("period_ends") or [])]
    segments = raw.get("segments") or []
    rows: list[dict[str, Any]] = []
    for seg in segments:
        if not isinstance(seg, dict):
            continue
        name = str(seg.get("name") or "").strip()
        if not name or name.lower() in {
            "total", "consolidated", "operating segments", "corporate",
            "reconciling items", "eliminations", "other",
        }:
            continue
        revs = seg.get("revenue") or []
        ois = seg.get("operating_income") or []
        if not isinstance(revs, list):
            revs = [revs]
        if not isinstance(ois, list):
            ois = [ois]
        for i, period in enumerate(periods):
            if period is None:
                continue
            rev = _to_float(revs[i]) if i < len(revs) else None
            oi = _to_float(ois[i]) if i < len(ois) else None
            if rev is None and oi is None:
                continue
            rows.append({
                "segment_name": name[:120],
                "period_end": period,
                "revenue": rev * scale if rev is not None else None,
                "operating_income": oi * scale if oi is not None else None,
                "fy": int(period[:4]),
                "accession_no": filing["accession_no"],
                "filed": filing["filed"],
            })
    return rows


def _persist(conn, *, symbol: str, region: str, rows: list[dict[str, Any]]) -> int:
    written = 0
    for r in rows:
        try:
            with conn.begin_nested():
                conn.execute(text("""
                    INSERT INTO company_segment_financials
                      (symbol, region, period_end, segment_name, revenue,
                       operating_income, fy, fp, accession_no, filed, source)
                    VALUES
                      (:symbol, :region, :period_end, :segment_name, :revenue,
                       :operating_income, :fy, 'FY', :accession_no, :filed, 'sec_rfile')
                    ON CONFLICT (symbol, region, period_end, segment_name, accession_no)
                    DO NOTHING
                """), {"symbol": symbol.upper(), "region": region, **r})
                written += 1
        except Exception as e:
            log.debug("segment_financials persist skip %s/%s: %s",
                      symbol, r.get("segment_name"), e)
    return written


def extract_segment_financials(
    symbol: str,
    *,
    region: str = "us",
    before_date: str | None = None,
    persist: bool = True,
) -> dict | None:
    """Fetch + extract reportable-segment financials for one symbol's PIT 10-K.

    Returns a dict with the parsed rows (and persists them) or None on failure.
    """
    if not SEGMENT_FINANCIALS_ENABLED:
        return None
    filing = _find_pit_10k(symbol, before_date=before_date)
    if not filing:
        return None
    rtext = _reportable_rfile_text(filing["cik"], filing["accession_clean"])
    if not rtext:
        return None
    raw = _extract_llm(rtext)
    if not raw:
        return None
    rows = _normalize_rows(raw, filing=filing)
    if not rows:
        return None
    written = 0
    if persist:
        eng = get_engine()
        with eng.connect() as conn:
            written = _persist(conn, symbol=symbol, region=region, rows=rows)
            conn.commit()
    return {
        "ok": True,
        "symbol": symbol.upper(),
        "accession_no": filing["accession_no"],
        "filed": filing["filed"],
        "rows": rows,
        "written": written,
        "n_segments": len({r["segment_name"] for r in rows}),
    }


def refresh_segment_financials(
    symbols: list[str],
    *,
    region: str = "us",
    before_date: str | None = None,
) -> dict:
    """Batch entry point. Never raises; returns {'ok': bool, ...}."""
    if not SEGMENT_FINANCIALS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    out = {"ok": True, "count": 0, "no_data": 0, "written": 0, "symbols": {}}
    for sym in symbols:
        try:
            res = extract_segment_financials(
                sym, region=region, before_date=before_date, persist=True)
            if res and res.get("ok"):
                out["count"] += 1
                out["written"] += int(res.get("written") or 0)
                out["symbols"][sym.upper()] = {
                    "segments": res.get("n_segments"),
                    "filed": res.get("filed"),
                    "written": res.get("written"),
                }
            else:
                out["no_data"] += 1
                out["symbols"][sym.upper()] = {"segments": 0}
        except Exception as e:  # never raise
            log.warning("segment_financials refresh(%s) failed: %s", sym, e)
            out["no_data"] += 1
    return out


def get_segment_financials_asof(
    conn,
    *,
    symbol: str,
    anchor: str,
    region: str = "us",
) -> list[dict[str, Any]]:
    """Leak-proof PIT reportable segments as of ``anchor``.

    Uses the latest filing FILED on/before the anchor, then that filing's most
    recent fiscal period. Returns [{name, revenue, operating_income,
    operating_margin, fraction}] (>=2 segments) or []. Never raises.
    """
    try:
        rows = conn.execute(text("""
            SELECT segment_name, revenue, operating_income, period_end,
                   filed, accession_no
              FROM company_segment_financials
             WHERE symbol = :s AND region = :r
               AND filed <= :anchor
             ORDER BY filed DESC, period_end DESC
        """), {"s": symbol.upper(), "r": region, "anchor": str(anchor)[:10]}).fetchall()
    except Exception:
        return []
    if not rows:
        return []
    # Target = the most recent (filing, fiscal period) available at the anchor.
    target_accn = rows[0][5]
    target_period = rows[0][3]
    seg_rows = [
        r for r in rows
        if r[5] == target_accn and r[3] == target_period
    ]
    entries = []
    for name, rev, oi, _pe, _filed, _accn in seg_rows:
        r = _to_float(rev)
        if r is None or r <= 0:
            continue
        entry = {"name": str(name), "revenue": r}
        m = _to_float(oi)
        if m is not None:
            entry["operating_income"] = m
            entry["operating_margin"] = max(-0.60, min(0.90, m / r))
        entries.append(entry)
    if len(entries) < 2:
        return []
    total = sum(e["revenue"] for e in entries)
    if total <= 0:
        return []
    for e in entries:
        e["fraction"] = e["revenue"] / total
    return entries
