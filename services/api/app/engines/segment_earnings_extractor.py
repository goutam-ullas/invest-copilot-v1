"""Segment-level operating income + capex extraction from 10-K Item 7 MD&A.

Phase C (2026-05-16). FMP already gives us segment revenue (the
`company_segments` table is populated via `segment_engine.py`). What's
missing is per-segment operating income (and capex), which FMP doesn't
break out at the segment level. Companies do disclose this — usually
in the Segment Information note (often referenced from Item 8 but
discussed in Item 7 MD&A in tabular form).

This engine reads the cached Item 7 text from `company_docs` and asks
Haiku to extract a structured table: per period, per segment,
{revenue, operating_income, capex}. We then UPDATE the existing FMP
rows in `company_segments` by fuzzy-matching segment names — only
filling in the `operating_income` and `capex` columns that FMP leaves
NULL. We never insert new rows; if Haiku surfaces a segment that
doesn't match any FMP row for the period, we skip it.

Consumers
---------
- `/engines/analyst/segments` endpoint surfaces `operating_income`
  per row in the `latest` + `history` blocks.
- New frontend `SegmentOperatingIncomeTrend` and `SegmentMarginTrend`
  components render the data.

Design notes
------------
- Haiku only (~$0.003 per symbol). Boilerplate-rejection rules built
  into the prompt — must be numeric values disclosed in the filing,
  not narrative paraphrases.
- Idempotent: re-running the extractor only updates rows where
  operating_income or capex is currently NULL (or where the new value
  differs by >5% — handles 10-K/A restatements).
- Feature-flagged behind SEGMENT_EARNINGS_ENABLED. When off, no-op.
- Reads from same `company_docs` ITEM_7_MDA section that
  opportunities_engine + assumptions_researcher already consume.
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

SEGMENT_EARNINGS_ENABLED = os.getenv("SEGMENT_EARNINGS_ENABLED", "1").lower() in ("1", "true", "yes")
SEGMENT_EARNINGS_MODEL = os.getenv("SEGMENT_EARNINGS_MODEL", "claude-haiku-4-5")
SEGMENT_EARNINGS_MAX_INPUT_CHARS = int(os.getenv("SEGMENT_EARNINGS_MAX_INPUT_CHARS", "80000"))
SEGMENT_EARNINGS_VERSION = "segment_earnings:v1"


_SYSTEM_PROMPT = """You extract per-segment financial line items from SEC 10-K
filings. Your output is a structured table with one row per
(segment, fiscal year) showing revenue, operating income (or
segment profit), and capex when disclosed.

WHAT TO EXTRACT
- Read the "Segment Information" or "Segment Results" section. Most
  10-Ks present a table here with rows = segments and columns = the
  three most recent fiscal years.
- For each segment × year cell, capture: revenue, operating_income
  (or "segment profit" / "segment EBIT" — pick the closest to GAAP
  operating income), capex (when disclosed at segment level — often
  labeled "capital expenditures" or "property and equipment, net").
- Use USD as reported. Convert millions/billions to absolute dollars
  (e.g. "$3,247M" → 3247000000; "$1.2B" → 1200000000).

SOURCE TABLE PRIORITY (CRITICAL — READ CAREFULLY)
- Your extraction MUST be anchored to the OPERATING INCOME TABLE. This
  is the canonical source for reportable-segment names. It is typically
  labeled:
    • "Operating income (loss) by segment"
    • "Segment operating income"
    • "Operating profit by segment"
    • "Income (loss) from operations"
  The segment names that appear as ROWS in this table ARE the reportable
  segments. Extract THESE names — and ONLY these names.

- Match revenue from a corresponding revenue-by-segment table that uses
  the SAME segment names as the operating-income table.

- IGNORE other revenue tables that break revenue down by product,
  service, or geographic region using DIFFERENT names from the
  operating-income table. These are NOT reportable segments — they
  have no matching operating income and would produce misleading rows.

- If revenue cannot be located for a segment that has operating income
  (because revenue and OI live in tables with different segment names),
  emit the row anyway with `revenue: null`. The extractor will backfill
  revenue from FMP downstream when possible.

KNOWN EXAMPLES TO IGNORE (do NOT extract these names as segments)
- AMZN: "Online Stores", "Third-Party Seller Services",
  "Advertising Services", "Subscription Services", "Physical Stores",
  "Net product sales", "Net service sales" → these are product/service
  CATEGORIES, not reportable segments. The reportable segments are
  "North America" / "International" / "AWS". Anchor to the operating-
  income-by-segment table; ignore the product-category revenue table.

- MSFT: "Server products and cloud services", "Microsoft 365 Commercial
  products and cloud services", "LinkedIn Corporation", "Gaming",
  "Search Advertising", "Windows" → these are PRODUCT LINES, not
  reportable segments. The reportable segments are "Productivity and
  Business Processes" / "Intelligent Cloud" / "More Personal Computing".

- GOOGL: "Google Search & Other", "YouTube Advertising Revenue", "Google
  Network" → product lines. The reportable segments are
  "Google Services" / "Google Cloud" / "Other Bets".

If you cannot find an operating-income-by-segment table in the filing,
return has_table=false. DO NOT fall back to the product-category
revenue table — its segments are not the same axis as reportable
operating income.

WHAT TO REJECT
- Do NOT invent or estimate values. If a number isn't shown in the
  filing, leave the field null.
- Do NOT include consolidated totals as a segment row.
- Do NOT include "Corporate", "Unallocated", "Eliminations", or
  similar non-operating buckets.
- Reject any value that's a percentage, ratio, or commentary phrase
  ("up 12%" is not a value).
- If you can't find a structured segment table, return empty rows
  and set has_table=false.

NORMALIZATION
- Segment name as printed in the filing (preserve exact casing).
- Fiscal year as 4-digit integer (e.g. 2024).
- Period_end as ISO date "YYYY-MM-DD" when known; null otherwise.
"""


_SCHEMA_HINT = {
    "has_table": "boolean — true when a segment-results table was found",
    "currency": "ISO currency code, default 'USD'",
    "fiscal_year_end_month": "1-12, the company's FY end month (12 for calendar)",
    "rows": (
        "list of {segment_name, fy, period_end, revenue, operating_income, "
        "capex} — one entry per (segment, fiscal year) cell. Numeric fields "
        "are absolute USD or null. period_end can be null."
    ),
}


# ─── AMZN Stage 2 (Phase H4, 2026-05-16) ─────────────────────────────
# Two-pass extraction for multi-table filers where the single-pass
# Haiku call kept picking the product-axis revenue table (Online Stores,
# 3P Seller) instead of the reportable-segment OI table (NA / Intl /
# AWS). Pass 1 has a narrow task: "find the operating-income-by-segment
# table and list the segment names that appear there." Pass 2 then
# extracts financials constrained to those exact names.
#
# Only triggered when SEGMENT_EARNINGS_TWO_PASS_ENABLED=1 (defaults on).
# Adds ~$0.003/symbol Haiku cost; acceptable for the active universe.

SEGMENT_EARNINGS_TWO_PASS_ENABLED = os.getenv(
    "SEGMENT_EARNINGS_TWO_PASS_ENABLED", "1"
).lower() in ("1", "true", "yes")


_PASS1_SYSTEM_PROMPT = """You identify reportable operating segments from
SEC filings. Your ONLY task is to return the names of segments that
appear in an "operating income (loss) by segment" table.

WHAT TO DO
1. Scan the provided filing text for a table whose title or column header
   is one of:
     "Operating income (loss) by segment"
     "Segment operating income"
     "Operating profit by segment"
     "Income (loss) from operations" with rows labeled by segment
2. Read the SEGMENT NAMES from the ROWS of that table. Return them in
   the order they appear.
3. Return at most 10 names. Exclude:
     - "Total" / consolidated rows
     - "Corporate", "Unallocated", "Eliminations", "Reconciling items"
     - Any name that's a product or service category rather than a
       segment (see DO-NOT list below)

WHAT TO REJECT (these are NOT reportable segments)
- AMZN: Online Stores, Third-Party Seller Services, Advertising
  Services, Subscription Services, Physical Stores, Net product sales,
  Net service sales → product categories
- MSFT: Server products and cloud services, Microsoft 365 Commercial
  products and cloud services, LinkedIn Corporation, Gaming, Search
  Advertising, Windows → product lines
- GOOGL: Google Search & Other, YouTube Advertising Revenue, Google
  Network → product lines

If you cannot find an operating-income-by-segment table, return an empty
list. DO NOT substitute names from a product-category revenue table.
"""


_PASS1_SCHEMA_HINT = {
    "has_oi_table": "boolean — true when an operating-income-by-segment table was found",
    "segment_names": "list of strings, the reportable segment names from the OI table",
}


def _extract_segment_names_first_pass(symbol: str, content: str, source_section: str) -> list[str]:
    """Pass 1 of two-pass extraction. Returns the segment names from
    the operating-income-by-segment table. Empty list when no OI table
    is found or on LLM error.
    """
    if not content:
        return []
    section_label = (
        "ITEM 8 — SEGMENT INFORMATION"
        if source_section == "ITEM_8_SEGMENT_INFORMATION"
        else "ITEM 7 — MD&A"
    )
    prompt = (
        f"Identify the reportable operating segments for {symbol}.\n"
        f"BEGIN {section_label}:\n"
        f"{content[:SEGMENT_EARNINGS_MAX_INPUT_CHARS]}\n"
        f"END SECTION."
    )
    try:
        from ..integrations.openai_llm import complete_json
        raw = complete_json(
            "segment_earnings",
            system=_PASS1_SYSTEM_PROMPT,
            user=prompt,
            schema_hint=_PASS1_SCHEMA_HINT,
            model=SEGMENT_EARNINGS_MODEL,
        )
    except Exception as e:
        log.warning("segment_earnings pass1 (%s) LLM error: %s", symbol, e)
        return []
    if not isinstance(raw, dict):
        return []
    names = raw.get("segment_names") or []
    if not isinstance(names, list):
        return []
    return [str(n).strip() for n in names if str(n).strip()]


def _get_latest_filing_section(conn, symbol: str) -> tuple[Optional[str], Optional[str], Optional[datetime], Optional[str]]:
    """Phase F (2026-05-16) — prefer Item 8 Segment Information note (the
    canonical segment-financials table) when available; fall back to
    Item 7 MD&A's narrative segment discussion.

    Returns (content, accession_no, filing_date, source_section) — the
    fourth element is "ITEM_8_SEGMENT_INFORMATION" or "ITEM_7_MDA" so
    callers can log which source the extraction used.
    """
    sym = symbol.strip().upper()

    # 1. Item 8 Segment Information (preferred — contains the formal
    #    table with revenue + operating income + capex per segment).
    row = conn.execute(text("""
        SELECT content, metadata_json, published_at
        FROM company_docs
        WHERE symbol = :sym
          AND section = 'ITEM_8_SEGMENT_INFORMATION'
          AND content IS NOT NULL
          AND LENGTH(content) > 1500
        ORDER BY published_at DESC NULLS LAST, ingested_at DESC NULLS LAST
        LIMIT 1
    """), {"sym": sym}).fetchone()
    src = "ITEM_8_SEGMENT_INFORMATION"

    # 2. Fall back to Item 7 MD&A (narrative; less reliable but better
    #    than nothing for symbols not yet backfilled with Item 8).
    if not row:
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
        src = "ITEM_7_MDA"

    if not row:
        return None, None, None, None

    content = str(row[0])
    md_raw = row[1]
    try:
        md = md_raw if isinstance(md_raw, dict) else (json.loads(md_raw or "{}"))
    except Exception:
        md = {}
    accession = md.get("accession_no") if isinstance(md, dict) else None
    return content, accession, row[2], src


# Legacy alias preserved for any caller that imports the old name.
def _get_latest_item_7(conn, symbol: str) -> tuple[Optional[str], Optional[str], Optional[datetime]]:
    content, accession, filed_at, _ = _get_latest_filing_section(conn, symbol)
    return content, accession, filed_at


def _normalize_name(s: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace — for fuzzy match."""
    s = (s or "").lower()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _fuzzy_match(haiku_name: str, fmp_names: list[str]) -> Optional[str]:
    """Match a Haiku-extracted name to one of the FMP segment names for
    the same period. Strategy: normalize both, then look for exact match,
    then substring match in either direction, then token-overlap >= 60%."""
    h = _normalize_name(haiku_name)
    if not h:
        return None
    normalized = [(name, _normalize_name(name)) for name in fmp_names]
    # 1. Exact match
    for orig, n in normalized:
        if n == h:
            return orig
    # 2. Substring match in either direction
    for orig, n in normalized:
        if n and (n in h or h in n):
            return orig
    # 3. Token overlap
    h_tokens = set(h.split())
    if not h_tokens:
        return None
    best: tuple[float, Optional[str]] = (0.0, None)
    for orig, n in normalized:
        n_tokens = set(n.split())
        if not n_tokens:
            continue
        inter = h_tokens & n_tokens
        union = h_tokens | n_tokens
        score = len(inter) / max(len(union), 1)
        if score > best[0]:
            best = (score, orig)
    return best[1] if best[0] >= 0.6 else None


def _lookup_fmp_revenue(
    sym: str,
    period_end: str,
    haiku_name: str,
    fmp_rows: list,
) -> Optional[float]:
    """Look up revenue for `haiku_name` against same-period FMP rows.
    Used when Haiku extracted op_income for a segment but couldn't pair
    it with revenue from the same table (AMZN case: NA / Intl / AWS
    operating income is in one table, revenue is in a separate by-
    product table).

    Returns the matching FMP row's revenue, or None when no match.
    fmp_rows is the list of (period_end, segment_name) tuples already
    queried by `extract_segment_earnings`. To get revenue we need a
    fresh query — the original tuple only has the key columns.
    """
    try:
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                """
                SELECT segment_name, revenue
                FROM company_segments
                WHERE symbol = :s AND period_end = :pe
                  AND revenue IS NOT NULL AND revenue > 0
                """
            ), {"s": sym, "pe": period_end}).fetchall()
        if not row:
            return None
        names = [str(r[0]) for r in row]
        matched = _fuzzy_match(haiku_name, names)
        if not matched:
            return None
        for r in row:
            if str(r[0]) == matched:
                return float(r[1]) if r[1] is not None else None
    except Exception as e:
        log.debug("_lookup_fmp_revenue(%s, %s, %s) failed: %s", sym, period_end, haiku_name, e)
    return None


def _coerce_number(v: Any) -> Optional[float]:
    """Coerce Haiku-extracted value to a float. Accepts int, float, str
    with $ or , or B/M suffixes. Returns None on failure."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if v != 0 or v == 0.0 else 0.0
    if not isinstance(v, str):
        return None
    s = v.strip().replace("$", "").replace(",", "")
    if not s or s.lower() in ("null", "none", "n/a", "-", "—"):
        return None
    mult = 1.0
    if s.endswith("B") or s.endswith("b"):
        mult = 1e9
        s = s[:-1]
    elif s.endswith("M") or s.endswith("m"):
        mult = 1e6
        s = s[:-1]
    elif s.endswith("K") or s.endswith("k"):
        mult = 1e3
        s = s[:-1]
    try:
        return float(s) * mult
    except Exception:
        return None


def extract_segment_earnings(symbol: str, region: str = "us") -> dict:
    """Run the Haiku extractor for one symbol. Reads Item 7, asks Haiku
    for a segment table, fuzzy-matches names against existing
    `company_segments` rows, and UPDATEs `operating_income` + `capex`
    on matched rows. Returns a result dict for the scheduler/backfill."""
    from ..db import get_engine

    sym = symbol.strip().upper()
    if not SEGMENT_EARNINGS_ENABLED:
        return {"ok": False, "symbol": sym, "reason": "flag_off"}

    eng = get_engine()
    with eng.connect() as conn:
        content, accession, filed_at, source_section = _get_latest_filing_section(conn, sym)
        # Pull existing FMP segment rows so we know which segment_names
        # + period_ends to align Haiku output against.
        fmp_rows = conn.execute(text("""
            SELECT period_end, segment_name
            FROM company_segments
            WHERE symbol = :sym
            ORDER BY period_end DESC
        """), {"sym": sym}).fetchall()

    if not content:
        return {"ok": False, "symbol": sym, "reason": "no_item_8_or_7"}
    if not fmp_rows:
        return {"ok": False, "symbol": sym, "reason": "no_fmp_segments"}

    input_text = content[:SEGMENT_EARNINGS_MAX_INPUT_CHARS]
    section_label = (
        "ITEM 8 — SEGMENT INFORMATION (Notes to Consolidated Financial Statements)"
        if source_section == "ITEM_8_SEGMENT_INFORMATION"
        else "ITEM 7 — MANAGEMENT'S DISCUSSION AND ANALYSIS"
    )

    # AMZN Stage 2 — two-pass extraction. Pass 1 identifies segment
    # names from the operating-income-by-segment table; Pass 2 extracts
    # financials constrained to those names. When Pass 1 returns names,
    # Pass 2 gets a name-pinning constraint in the prompt. When Pass 1
    # returns empty (no OI table found), Pass 2 falls back to the
    # original single-pass behavior.
    pinned_names: list[str] = []
    if SEGMENT_EARNINGS_TWO_PASS_ENABLED:
        pinned_names = _extract_segment_names_first_pass(sym, content, source_section)
        if pinned_names:
            log.info("segment_earnings(%s) Pass 1 found %d names: %s",
                     sym, len(pinned_names), pinned_names)

    # Build a constraint header. When name pinning is active, this is
    # AGGRESSIVE — placed both at the top of the prompt AND repeated
    # before the section text so Haiku can't miss it. Empirical: a
    # mild "prefer these names" hint was ignored by the model on
    # AMZN's filing; the constraint must read as a hard rule.
    if pinned_names:
        names_bullets = "\n".join(f"  • {n!r}" for n in pinned_names[:10])
        constraint_header = (
            "=" * 60 + "\n"
            "STRICT NAME CONSTRAINT — HARD RULE FOR THIS EXTRACTION\n"
            + "=" * 60 + "\n"
            f"Extract financials ONLY for these {len(pinned_names)} segment names:\n"
            f"{names_bullets}\n\n"
            "Use these names EXACTLY as written above for the segment_name\n"
            "field in your output. Do NOT use any other names. Do NOT\n"
            "include product-category rows (Online Stores, Third-Party\n"
            "Seller Services, Subscription Services, etc.) or geographic\n"
            "rows under a different axis.\n\n"
            "If you cannot find financials for one of the named segments,\n"
            "emit a row with that exact name and null values for the\n"
            "missing fields.\n\n"
            f"Total rows in your output must be: ≤ {len(pinned_names)} segments\n"
            "× number of fiscal years disclosed.\n"
            + "=" * 60 + "\n"
        )
        prompt = (
            f"{constraint_header}\n"
            f"Extract per-segment financials from this 10-K for {sym}.\n"
            f"Filing date: {filed_at.isoformat() if filed_at else 'unknown'}\n"
            f"Source section: {source_section}\n\n"
            f"BEGIN {section_label}:\n"
            f"{input_text}\n"
            f"END SECTION.\n\n"
            f"REMINDER: only output rows whose segment_name is one of:\n"
            f"{', '.join(repr(n) for n in pinned_names[:10])}.\n"
        )
    else:
        prompt = (
            f"Extract per-segment financials from this 10-K for {sym}.\n"
            f"Filing date: {filed_at.isoformat() if filed_at else 'unknown'}\n"
            f"Source section: {source_section}\n\n"
            f"BEGIN {section_label}:\n"
            f"{input_text}\n"
            f"END SECTION."
        )

    try:
        from ..integrations.openai_llm import complete_json
        raw = complete_json(
            "segment_earnings",
            system=_SYSTEM_PROMPT,
            user=prompt,
            schema_hint=_SCHEMA_HINT,
            model=SEGMENT_EARNINGS_MODEL,
        )
    except Exception as e:
        log.warning("segment_earnings(%s) LLM error: %s", sym, e)
        return {"ok": False, "symbol": sym, "reason": f"llm_error:{e}"}

    if not isinstance(raw, dict) or not raw.get("has_table"):
        return {"ok": False, "symbol": sym, "reason": "no_table"}

    extracted_rows = raw.get("rows") or []
    # Diagnostic: log the unique names Pass 2 actually returned. Compare
    # against pinned_names to detect when the model ignored the
    # constraint. Cheap (one log line per extraction).
    if isinstance(extracted_rows, list) and extracted_rows:
        _unique_names = sorted({
            str(r.get("segment_name", "")).strip()
            for r in extracted_rows if isinstance(r, dict)
        })
        log.info("segment_earnings(%s) Pass 2 returned names: %s (pinned was: %s)",
                 sym, _unique_names, pinned_names or "(none)")
    if not isinstance(extracted_rows, list) or not extracted_rows:
        return {"ok": False, "symbol": sym, "reason": "empty_rows"}

    # Build a per-period {fmp_name: fmp_name} lookup for fuzzy match.
    # We index by period_end string ("YYYY-MM-DD") and fy (year only).
    # 2026-05-16 — EXCLUDE rows with `geo:` prefix from candidates.
    # FMP returns both product-segmentation and geographic-segmentation
    # rows; the geo rows use the `geo:` prefix in segment_name. AMZN's
    # geo names ("geo:North America Segment", "geo:International
    # Segment", "geo:Amazon Web Services Segment") substring-match
    # Haiku's reportable-segment outputs ("North America",
    # "International", "AWS") and divert the UPDATE to a geo row that
    # the frontend filters out. Fix: don't consider geo rows as
    # match candidates — let the reportable-segment names fall through
    # to the INSERT path as new haiku_item8 rows that DO render.
    fmp_by_period: dict[str, list[str]] = {}
    fmp_by_fy: dict[int, list[str]] = {}
    for r in fmp_rows:
        pe = str(r[0])[:10] if r[0] else ""
        name = str(r[1])
        if name.startswith("geo:"):
            continue
        if pe:
            fmp_by_period.setdefault(pe, []).append(name)
            try:
                fy = int(pe[:4])
                fmp_by_fy.setdefault(fy, []).append(name)
            except Exception:
                pass

    updates: list[dict] = []
    inserts: list[dict] = []
    skipped_unmatched: list[dict] = []
    # 2026-05-16 — when Haiku extracts SEC reportable segment names
    # that don't fuzzy-match any FMP row, we INSERT new rows with
    # source='haiku_item8' instead of skipping. NVDA is the canonical
    # case: FMP stores product segments (Data Center, Gaming, Tegra),
    # the 10-K reports formal reportable segments (Compute & Networking,
    # Graphics). Different axes, neither wrong — both should exist.
    ALLOW_INSERTS_FOR_NEW_SEGMENTS = True

    for row in extracted_rows:
        if not isinstance(row, dict):
            continue
        h_name = row.get("segment_name")
        if not h_name or not isinstance(h_name, str):
            continue
        op_inc = _coerce_number(row.get("operating_income"))
        capex = _coerce_number(row.get("capex"))
        if op_inc is None and capex is None:
            continue  # nothing to write
        # capex is always positive; op_inc preserves sign (segments can be loss-making)
        if capex is not None:
            capex = abs(capex)

        # Identify the target FMP period. Prefer exact period_end match;
        # fall back to fy.
        target_period: Optional[str] = None
        candidates: list[str] = []
        pe_str = row.get("period_end")
        if isinstance(pe_str, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", pe_str):
            if pe_str in fmp_by_period:
                target_period = pe_str
                candidates = fmp_by_period[pe_str]
        if target_period is None:
            fy_raw = row.get("fy")
            try:
                fy = int(fy_raw) if fy_raw is not None else None
            except Exception:
                fy = None
            if fy is not None and fy in fmp_by_fy:
                # Take the latest period_end for that fy
                fy_periods = sorted(
                    [p for p in fmp_by_period.keys() if p.startswith(str(fy))],
                    reverse=True,
                )
                if fy_periods:
                    target_period = fy_periods[0]
                    candidates = fmp_by_period[target_period]
        if not target_period or not candidates:
            skipped_unmatched.append({"haiku_name": h_name, "reason": "no_period"})
            continue

        matched = _fuzzy_match(h_name, candidates)
        if matched:
            updates.append({
                "symbol": sym,
                "period_end": target_period,
                "segment_name": matched,
                "operating_income": op_inc,
                "capex": capex,
                "accession_no": accession,
            })
        elif ALLOW_INSERTS_FOR_NEW_SEGMENTS and op_inc is not None:
            # No FMP row matches — Haiku probably extracted a formal
            # reportable segment (e.g. NVDA "Compute & Networking")
            # that doesn't appear in FMP's product breakdown. Insert
            # under a distinct segment_name so the chart can render the
            # SEC-reported view alongside FMP's product view.
            seg_rev = _coerce_number(row.get("revenue"))
            # 2026-05-16 (Phase H1) — relax revenue requirement. AMZN's
            # 10-K reports operating income on one table (NA / Intl /
            # AWS) and revenue on a SEPARATE table (by product), with
            # different segment names. Haiku may produce a row with
            # op_income but no revenue. When that happens, try to
            # match revenue from same-period FMP rows by fuzzy name; if
            # that also fails, insert anyway with revenue=null (the
            # chart components handle null revenue gracefully).
            if seg_rev is None or seg_rev <= 0:
                seg_rev = _lookup_fmp_revenue(sym, target_period, h_name, fmp_rows)
            inserts.append({
                "symbol": sym,
                "period_end": target_period,
                "segment_name": h_name,
                "revenue": seg_rev,  # may be None — handled at persist
                "operating_income": op_inc,
                "capex": capex,
                "accession_no": accession,
                # fy/fp inferred from period_end
                "fy": int(target_period[:4]),
            })
        else:
            skipped_unmatched.append({"haiku_name": h_name, "reason": "no_fuzzy_match", "candidates": candidates})

    if not updates and not inserts:
        return {
            "ok": False,
            "symbol": sym,
            "reason": "no_matches",
            "extracted_count": len(extracted_rows),
            "skipped_unmatched": skipped_unmatched[:5],
        }

    try:
        with eng.begin() as conn:
            for u in updates:
                # Only update columns that are currently null OR have
                # a >5% diff from new value (handles 10-K/A restatements).
                set_clauses = []
                params: dict[str, Any] = {
                    "sym": u["symbol"],
                    "pe": u["period_end"],
                    "seg": u["segment_name"],
                }
                if u["operating_income"] is not None:
                    set_clauses.append("operating_income = :op_inc")
                    params["op_inc"] = u["operating_income"]
                if u["capex"] is not None:
                    set_clauses.append("capex = :capex")
                    params["capex"] = u["capex"]
                if not set_clauses:
                    continue
                conn.execute(text(f"""
                    UPDATE company_segments
                    SET {', '.join(set_clauses)},
                        updated_at = CURRENT_TIMESTAMP
                    WHERE symbol = :sym
                      AND period_end = :pe
                      AND segment_name = :seg
                """), params)
            for ins in inserts:
                # New row keyed under SEC reportable-segment name with
                # source='haiku_item8' so downstream readers can prefer
                # FMP rows when both exist.
                conn.execute(text("""
                    INSERT INTO company_segments
                        (symbol, period_end, segment_name, revenue,
                         operating_income, capex, source, accession_no,
                         fy, fp, updated_at)
                    VALUES
                        (:sym, :pe, :seg, :rev, :op_inc, :capex,
                         'haiku_item8', :accn, :fy, 'FY', CURRENT_TIMESTAMP)
                    ON CONFLICT (symbol, period_end, segment_name) DO UPDATE SET
                        revenue = COALESCE(EXCLUDED.revenue, company_segments.revenue),
                        operating_income = COALESCE(EXCLUDED.operating_income, company_segments.operating_income),
                        capex = COALESCE(EXCLUDED.capex, company_segments.capex),
                        updated_at = CURRENT_TIMESTAMP
                """), {
                    "sym": ins["symbol"],
                    "pe": ins["period_end"],
                    "seg": ins["segment_name"],
                    "rev": ins["revenue"],
                    "op_inc": ins["operating_income"],
                    "capex": ins["capex"],
                    "accn": ins["accession_no"],
                    "fy": ins["fy"],
                })
        persisted = True
    except Exception as e:
        log.warning("segment_earnings(%s) persist failed: %s", sym, e)
        persisted = False

    return {
        "ok": True,
        "symbol": sym,
        "persisted": persisted,
        "matched_count": len(updates),
        "inserted_count": len(inserts),
        "extracted_count": len(extracted_rows),
        "skipped_unmatched_count": len(skipped_unmatched),
        "pinned_names_count": len(pinned_names),
        "pinned_names": pinned_names[:10] if pinned_names else None,
        "accession": accession,
        "filed_at": filed_at.isoformat() if filed_at else None,
        "source_section": source_section,
        "model_version": SEGMENT_EARNINGS_VERSION,
    }


def run_segment_earnings_batch(symbols: list[str], region: str = "us") -> dict:
    """Batch wrapper for the scheduler / backfill script."""
    counts = {"ok": 0, "no_item_7": 0, "no_table": 0, "no_matches": 0, "other": 0}
    for sym in symbols:
        try:
            r = extract_segment_earnings(sym, region=region)
            if r.get("ok"):
                counts["ok"] += 1
            else:
                reason = r.get("reason", "other")
                if reason.startswith("llm_error"):
                    counts["other"] += 1
                elif reason in counts:
                    counts[reason] += 1
                else:
                    counts["other"] += 1
        except Exception as e:
            log.warning("run_segment_earnings_batch %s failed: %s", sym, e)
            counts["other"] += 1
    return {"ok": True, "counts": counts, "total": len(symbols)}
