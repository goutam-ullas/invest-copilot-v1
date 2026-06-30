"""Informational segment-disclosure extractor (Phase H4 follow-up, 2026-05-17).

Some companies don't report multiple reportable segments under ASC 280
(or IFRS 8) but DO disclose meaningful revenue breakdowns elsewhere in
their filings — TSM publishes a technology-node mix in Item 5 MD&A
(3nm / 5nm / 7nm / Advanced / Mature) of its 20-F, AAPL discloses
product-line revenue (iPhone / Mac / iPad / Wearables / Services)
even though it reports as a single segment for operating income.

This engine reads Item 7 MD&A (10-K) or Item 5 MD&A (20-F, stored as
ITEM_7_MDA after Phase H3) and asks Haiku for an informational
revenue breakdown by an alternate axis. Rows are persisted into the
same `company_segments` table with:

- `segment_name = 'info:<axis>:<name>'`  e.g. `info:technology:3-nanometer`
- `source = 'informational_<axis>'`      e.g. `informational_technology`

The `info:` prefix (mirroring the existing `geo:` prefix) keeps these
rows out of the reportable-segment view (`get_segment_historicals(axis="product")`
filters `NOT LIKE 'geo:%' AND NOT LIKE 'info:%'`) and out of the
LA's segment_model auto-seed.

Key design choices:
- Operating income / margin is NULL — these are revenue-only views,
  not segment financials. The frontend renders them as a separate
  "Additional disclosure" panel with no margin chart.
- Percentages disclosed in MD&A are converted to absolute USD using
  the period's total revenue from `company_facts_canonical` when
  Haiku can't find an absolute USD value directly in the filing.
- Only ships rows when the breakdown ADDS information beyond what FMP
  already provides — i.e. when company_segments doesn't already have
  ≥2 reportable rows from `source='fmp'`. Single-segment FMP companies
  (or all-`geo:` companies) are the target audience.

Behaviour is gated by `INFORMATIONAL_SEGMENTS_ENABLED` (default on).
Idempotent: re-running upserts on the `(symbol, period_end, segment_name)`
unique key.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import text

log = logging.getLogger(__name__)

INFORMATIONAL_SEGMENTS_ENABLED = os.getenv(
    "INFORMATIONAL_SEGMENTS_ENABLED", "1"
).lower() in ("1", "true", "yes")
INFORMATIONAL_SEGMENTS_MODEL = os.getenv(
    "INFORMATIONAL_SEGMENTS_MODEL", "claude-haiku-4-5"
)
INFORMATIONAL_SEGMENTS_MAX_INPUT_CHARS = int(
    os.getenv("INFORMATIONAL_SEGMENTS_MAX_INPUT_CHARS", "60000")
)
INFORMATIONAL_SEGMENTS_VERSION = "informational_segments:v1"

# Permitted axis values. The frontend "Additional disclosure" section
# groups rows by axis; each axis renders as its own panel.
_ALLOWED_AXES = {
    "technology",     # TSM 3nm/5nm/7nm; semiconductor process nodes
    "platform",       # TSM HPC/Smartphone/Auto/IoT; usage-context cuts
    "product_line",   # AAPL iPhone/Mac; AVGO Semiconductor/Software
    "customer_type",  # B2B/B2C/Enterprise/SMB cuts
    "channel",        # Direct/Reseller/Online cuts
}


_SYSTEM_PROMPT = """You extract REVENUE BREAKDOWNS BY AN ALTERNATE AXIS from
SEC filings. These are informational disclosures — they sit OUTSIDE the
formal reportable-segment table (ASC 280) and typically appear in
Item 7 MD&A (10-K) or Item 5 MD&A (20-F).

WHEN TO EXTRACT
Look for a structured revenue breakdown that uses one of these axes:
  • technology  — process nodes (3nm/5nm/7nm), product families
                  ("Advanced", "Mature"), wafer technology generations
  • platform    — end-market application (HPC, Smartphone, Automotive,
                  IoT, DCE, Industrial, Consumer)
  • product_line — distinct product families (iPhone, Mac, iPad, Wearables;
                  Semiconductor Solutions, Infrastructure Software)
  • customer_type — B2B vs B2C, Enterprise vs SMB, Government cuts
  • channel     — Direct vs Reseller vs Online

ONLY extract a single axis. If the filing discloses multiple axes
(e.g. both technology AND platform mixes), pick the one that carries
the most economic significance — typically the one with the largest
number of named buckets or the one referenced most prominently in the
"Net Revenue" or "Year-Over-Year" discussion.

WHAT TO REJECT
- The formal reportable-segment table — that's covered by a different
  extractor. If you see "Operating income (loss) by segment" or
  "Segment Results", IGNORE that table.
- Geographic breakdowns (US/Foreign, Americas/EMEA/APAC) — covered by
  a different feed.
- Time-series narratives without a structured table.
- Percentages without an underlying total. If you can compute the
  absolute USD from a percentage × total revenue disclosed nearby in
  the same filing, do so; otherwise leave revenue null.
- Single-bucket "breakdowns" (e.g. "100% from wafers") — no
  informational value.

NORMALIZATION
- bucket_name: preserve exact casing from the filing
  ("3-nanometer", not "3nm"; "iPhone", not "iphone").
- fiscal_year: 4-digit integer (e.g. 2024).
- period_end: ISO date "YYYY-MM-DD" if known, otherwise null.
- revenue: absolute USD (millions/billions converted to dollars).
- If only a percentage is disclosed AND total revenue is in the same
  filing nearby, return revenue=null and revenue_pct=<float fraction>
  (e.g. 0.24 for "24%"). ALSO populate `total_revenue_by_fy_usd`
  (top-level field, keyed by fiscal year) with the USD total revenue
  the percentages are applied to, taken from the same filing. The
  caller multiplies pct × total to derive absolute USD. Foreign
  filers (TSM, BABA, etc.) routinely disclose dual currency — pick
  the US$ figure when both NT$/RMB and US$ are shown.

EXAMPLES
- TSM 20-F: "the 3-nanometer, 5-nanometer and 7-nanometer revenues
  represented 24%, 36% and 14% of total wafer revenue" → axis=
  "technology", rows for each node with revenue_pct populated.
- AAPL 10-K: "Net sales by category: iPhone $200B, Mac $30B, ..." →
  axis="product_line", rows with revenue populated in absolute USD.
"""


_SCHEMA_HINT = {
    "has_breakdown": "boolean — true when a structured alternate-axis breakdown was found",
    "axis": "one of: technology, platform, product_line, customer_type, channel",
    "currency": "ISO currency code, default 'USD'",
    "total_revenue_by_fy_usd": (
        "object keyed by fiscal_year (string), value = USD total revenue "
        "as ABSOLUTE DOLLARS (NOT millions or billions). If the filing "
        "discloses 'US$121,423 (in millions)', the value here is "
        "121423000000 (one hundred twenty one billion). If the filing "
        "shows 'US$1.2 billion', the value is 1200000000. NEVER return "
        "the raw printed number when the filing labels it 'in millions' "
        "or 'in thousands' — always multiply through. Required when any "
        "row uses revenue_pct without revenue. For foreign filers, pick "
        "the US$ disclosure when both local and US$ are presented. "
        "Leave empty {} when all rows have absolute revenue."
    ),
    "rows": (
        "list of {bucket_name, fy, period_end, revenue, revenue_pct} — "
        "one row per (bucket, fiscal year). revenue is absolute USD (or null "
        "when only pct disclosed). revenue_pct is the fraction of total "
        "(0-1) when revenue is null. At least one of the two must be set."
    ),
}


def _get_latest_mda(conn, symbol: str) -> tuple[Optional[str], Optional[str], Optional[datetime]]:
    """Read the latest Item 7 (10-K) or Item 5 (20-F, stored under
    ITEM_7_MDA after Phase H3) MD&A text for the symbol. Returns
    (content, accession_no, filing_date) or (None, None, None)."""
    sym = (symbol or "").strip().upper()
    row = conn.execute(text("""
        SELECT content, metadata_json, published_at
        FROM company_docs
        WHERE symbol = :sym
          AND section = 'ITEM_7_MDA'
          AND content IS NOT NULL
          AND LENGTH(content) > 3000
        ORDER BY published_at DESC NULLS LAST, ingested_at DESC NULLS LAST
        LIMIT 1
    """), {"sym": sym}).fetchone()
    if not row:
        return None, None, None
    content = str(row[0])
    md_raw = row[1]
    try:
        md = md_raw if isinstance(md_raw, dict) else (json.loads(md_raw or "{}"))
    except Exception:
        md = {}
    accession = md.get("accession_no") if isinstance(md, dict) else None
    return content, accession, row[2]


def _get_fy_revenue(conn, symbol: str, fy: int) -> Optional[float]:
    """Pull total revenue for a fiscal year from company_facts_canonical
    so we can convert disclosed percentages → absolute USD."""
    try:
        row = conn.execute(text("""
            SELECT value FROM company_facts_canonical
            WHERE symbol = :sym
              AND fy = :fy
              AND fp = 'FY'
              AND concept IN (
                'RevenueFromContractWithCustomerExcludingAssessedTax',
                'RevenueFromContractWithCustomerIncludingAssessedTax',
                'Revenues',
                'SalesRevenueNet'
              )
              AND value IS NOT NULL
            ORDER BY filed DESC
            LIMIT 1
        """), {"sym": symbol.upper(), "fy": int(fy)}).fetchone()
        return float(row[0]) if row and row[0] is not None else None
    except Exception as e:
        log.debug("_get_fy_revenue(%s, %s) failed: %s", symbol, fy, e)
        return None


def _coerce_number(v: Any) -> Optional[float]:
    """Coerce Haiku-extracted value to a float. Accepts int, float, or
    string with $/,/B/M/K suffixes. Returns None on failure."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if not isinstance(v, str):
        return None
    s = v.strip().replace("$", "").replace(",", "")
    if not s or s.lower() in ("null", "none", "n/a", "-", "—"):
        return None
    mult = 1.0
    if s.endswith("B") or s.endswith("b"):
        mult, s = 1e9, s[:-1]
    elif s.endswith("M") or s.endswith("m"):
        mult, s = 1e6, s[:-1]
    elif s.endswith("K") or s.endswith("k"):
        mult, s = 1e3, s[:-1]
    try:
        return float(s) * mult
    except Exception:
        return None


def _coerce_pct(v: Any) -> Optional[float]:
    """Coerce a percentage to a fraction in [0,1]. Accepts 0.24, 24,
    "24%", "0.24". Returns None on failure or out-of-range."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        pct = float(v)
    else:
        if not isinstance(v, str):
            return None
        s = v.strip().rstrip("%").strip()
        try:
            pct = float(s)
        except Exception:
            return None
    if pct > 1.0:
        pct = pct / 100.0
    if pct < 0 or pct > 1.0:
        return None
    return pct


def _has_reportable_segments(conn, symbol: str) -> bool:
    """True when the symbol already has ≥3 useful reportable rows from
    FMP (excludes geo:, info:, and `[member]`-suffixed XBRL stub rows).

    The `[member]`-suffix filter matters for foreign filers like TSM:
    FMP emits "Wafer [member]" and "Other Products [member]" — these
    are raw XBRL dimension tags with no investor value. The MD&A
    discloses a richer technology-node mix which IS worth surfacing
    informationally."""
    try:
        row = conn.execute(text("""
            SELECT COUNT(DISTINCT segment_name)
            FROM company_segments
            WHERE symbol = :sym
              AND segment_name NOT LIKE 'geo:%'
              AND segment_name NOT LIKE 'info:%'
              AND segment_name NOT LIKE '%[member]'
              AND LOWER(segment_name) NOT IN
                  ('other', 'others', 'other products', 'other segment',
                   'all other', 'corporate', 'unallocated')
              AND source IN ('fmp', 'haiku_item8')
        """), {"sym": symbol.upper()}).fetchone()
        return bool(row and int(row[0] or 0) >= 2)
    except Exception:
        return False


def extract_informational_segments(symbol: str, region: str = "us") -> dict:
    """Run the Haiku informational-segment extractor for one symbol.

    Reads Item 7 MD&A, asks Haiku for a single alternate-axis revenue
    breakdown, converts percentages to absolute USD when possible
    (multiplying by FY revenue from XBRL), and INSERTs rows into
    `company_segments` keyed `info:<axis>:<bucket>`.

    Skips when:
      - INFORMATIONAL_SEGMENTS_ENABLED is off
      - No Item 7 MD&A available
      - The symbol already has ≥2 reportable segments from FMP
      - Haiku returns no breakdown or an unrecognized axis
    """
    from ..db import get_engine

    sym = (symbol or "").strip().upper()
    if not sym:
        return {"ok": False, "symbol": sym, "reason": "empty_symbol"}
    if not INFORMATIONAL_SEGMENTS_ENABLED:
        return {"ok": False, "symbol": sym, "reason": "flag_off"}

    eng = get_engine()
    with eng.connect() as conn:
        if _has_reportable_segments(conn, sym):
            return {"ok": False, "symbol": sym, "reason": "has_reportable_segments"}
        content, accession, filed_at = _get_latest_mda(conn, sym)

    if not content:
        return {"ok": False, "symbol": sym, "reason": "no_mda"}

    input_text = content[:INFORMATIONAL_SEGMENTS_MAX_INPUT_CHARS]
    prompt = (
        f"Extract an informational revenue breakdown from this MD&A for {sym}.\n"
        f"Filing date: {filed_at.isoformat() if filed_at else 'unknown'}\n\n"
        f"BEGIN MD&A:\n{input_text}\nEND MD&A."
    )

    try:
        from ..integrations.openai_llm import complete_json
        raw = complete_json(
            "informational_segments",
            system=_SYSTEM_PROMPT,
            user=prompt,
            schema_hint=_SCHEMA_HINT,
            model=INFORMATIONAL_SEGMENTS_MODEL,
        )
    except Exception as e:
        log.warning("informational_segments(%s) LLM error: %s", sym, e)
        return {"ok": False, "symbol": sym, "reason": f"llm_error:{e}"}

    if not isinstance(raw, dict) or not raw.get("has_breakdown"):
        return {"ok": False, "symbol": sym, "reason": "no_breakdown"}

    axis = str(raw.get("axis") or "").strip().lower()
    if axis not in _ALLOWED_AXES:
        return {"ok": False, "symbol": sym, "reason": f"bad_axis:{axis}"}

    rows = raw.get("rows") or []
    if not isinstance(rows, list) or len(rows) < 2:
        return {"ok": False, "symbol": sym, "reason": "too_few_rows"}

    # Parse Haiku's per-FY total revenue (used as the basis for pct →
    # absolute USD conversion). Foreign filers (TSM IFRS, BABA, JD) don't
    # tag US-GAAP revenue concepts in company_facts_canonical, so the
    # XBRL lookup returns None for them — Haiku's in-filing extraction
    # is the primary source. XBRL is the fallback for US filers that
    # don't disclose total revenue in the same MD&A block.
    haiku_totals_raw = raw.get("total_revenue_by_fy_usd") or {}
    haiku_totals: dict[int, float] = {}
    if isinstance(haiku_totals_raw, dict):
        for k, v in haiku_totals_raw.items():
            try:
                fy_key = int(str(k).strip())
            except Exception:
                continue
            n = _coerce_number(v)
            if n is not None and n > 0:
                # Sanity: if Haiku returned a raw "in millions" number
                # (sub-billion when a public filer always reports
                # multi-billion revenue), scale up. Threshold $100M is
                # safe — any real public company that's worth backfilling
                # has multi-billion revenue.
                if n < 1e8:
                    log.info(
                        "informational_segments(%s) scaling fy=%s total %.0f → %.0f "
                        "(suspected 'in millions' raw)",
                        sym, fy_key, n, n * 1e6,
                    )
                    n = n * 1e6
                haiku_totals[fy_key] = n

    # Build inserts. When revenue is null but revenue_pct is set, multiply
    # by total FY revenue (Haiku first, XBRL fallback).
    inserts: list[dict[str, Any]] = []
    pct_only_fy: dict[int, Optional[float]] = {}  # cache XBRL totals by fy
    with eng.connect() as conn:
        for r in rows:
            if not isinstance(r, dict):
                continue
            bucket = str(r.get("bucket_name") or "").strip()
            if not bucket:
                continue
            try:
                fy = int(r.get("fy")) if r.get("fy") is not None else None
            except Exception:
                fy = None
            if not fy:
                continue
            pe = r.get("period_end")
            if not isinstance(pe, str) or not re.match(r"^\d{4}-\d{2}-\d{2}$", pe):
                pe = f"{fy}-12-31"
            rev = _coerce_number(r.get("revenue"))
            if rev is None or rev <= 0:
                pct = _coerce_pct(r.get("revenue_pct"))
                if pct is None:
                    continue
                total = haiku_totals.get(fy)
                if total is None:
                    if fy not in pct_only_fy:
                        pct_only_fy[fy] = _get_fy_revenue(conn, sym, fy)
                    total = pct_only_fy.get(fy)
                if total is None or total <= 0:
                    continue
                rev = pct * total
            inserts.append({
                "symbol": sym,
                "period_end": pe,
                "segment_name": f"info:{axis}:{bucket}",
                "revenue": rev,
                "fy": fy,
                "axis": axis,
                "accession_no": accession,
            })

    if not inserts:
        return {"ok": False, "symbol": sym, "reason": "no_resolvable_rows"}

    persisted = False
    try:
        source_tag = f"informational_{axis}"
        with eng.begin() as conn:
            for ins in inserts:
                conn.execute(text("""
                    INSERT INTO company_segments
                        (symbol, period_end, segment_name, revenue,
                         source, accession_no, fy, fp, updated_at)
                    VALUES
                        (:sym, :pe, :seg, :rev, :src, :accn, :fy, 'FY',
                         CURRENT_TIMESTAMP)
                    ON CONFLICT (symbol, period_end, segment_name) DO UPDATE SET
                        revenue = EXCLUDED.revenue,
                        source = EXCLUDED.source,
                        accession_no = COALESCE(EXCLUDED.accession_no, company_segments.accession_no),
                        updated_at = CURRENT_TIMESTAMP
                """), {
                    "sym": ins["symbol"],
                    "pe": ins["period_end"],
                    "seg": ins["segment_name"],
                    "rev": ins["revenue"],
                    "src": source_tag,
                    "accn": ins["accession_no"],
                    "fy": ins["fy"],
                })
        persisted = True
    except Exception as e:
        log.warning("informational_segments(%s) persist failed: %s", sym, e)

    return {
        "ok": True,
        "symbol": sym,
        "persisted": persisted,
        "axis": axis,
        "inserted_count": len(inserts),
        "accession": accession,
        "filed_at": filed_at.isoformat() if filed_at else None,
        "model_version": INFORMATIONAL_SEGMENTS_VERSION,
    }


def run_informational_segments_batch(symbols: list[str], region: str = "us") -> dict:
    """Batch wrapper for the backfill script + scheduler. Always
    returns {"ok": True, "counts": {...}}, never raises."""
    counts = {
        "ok": 0,
        "has_reportable_segments": 0,
        "no_mda": 0,
        "no_breakdown": 0,
        "too_few_rows": 0,
        "no_resolvable_rows": 0,
        "other": 0,
    }
    for sym in symbols:
        try:
            r = extract_informational_segments(sym, region=region)
            if r.get("ok"):
                counts["ok"] += 1
            else:
                reason = r.get("reason", "other")
                if reason.startswith("bad_axis"):
                    counts["other"] += 1
                elif reason.startswith("llm_error"):
                    counts["other"] += 1
                elif reason in counts:
                    counts[reason] += 1
                else:
                    counts["other"] += 1
        except Exception as e:
            log.warning("run_informational_segments_batch %s failed: %s", sym, e)
            counts["other"] += 1
    return {"ok": True, "counts": counts, "total": len(symbols)}
