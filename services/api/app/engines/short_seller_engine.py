from __future__ import annotations

"""
Short-seller report tracker engine (Tier B1.a — INDEPENDENT, MARKET-MOVING).

Persists short-seller / activist-research reports from a curated feed registry
(Hindenburg, Muddy Waters, Kerrisdale, Bear Cave, Friendly Bear, etc.) into
`short_seller_reports`. Symbol matching is regex-based at v1 ($TICKER + the
title text); a Haiku verifier can be layered in later if false positives prove
material.

For the LA briefing the cached row is read; no per-analysis external call.
Reports are independent and frequently market-moving (20%+ single-session
drops on publication); they're a critical evidence class the LA otherwise
has no visibility into until the news pipeline catches downstream coverage.

Default OFF (SHORT_SELLER_ENGINE_ENABLED) until coverage/quality validated.
All entry points return {"ok": bool} / dict | None and never raise.
"""

import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

SHORT_SELLER_ENGINE_ENABLED = os.getenv(
    "SHORT_SELLER_ENGINE_ENABLED", "0"
).lower() in ("1", "true", "yes")

# Look-back window for the LA briefing — 365 days. Older reports usually
# have been priced in or refuted; the LA already has news/filings for those
# names. Tunable via env.
SHORT_SELLER_BRIEFING_LOOKBACK_DAYS = int(
    os.getenv("SHORT_SELLER_BRIEFING_LOOKBACK_DAYS", "365")
)

# Symbol-extraction regex. Three patterns, ordered by precision:
#   $AAPL          — explicit cashtag (high-precision)
#   AAPL:US        — Bloomberg-style suffix
#   ... (AAPL)     — parenthetical ticker (Bear Cave's standard format:
#                    "Problems at Medical Properties Trust (MPT)")
# Bare-token matching (AAPL alone) is too noisy — short-seller titles often
# include common English words in uppercase. All three patterns require an
# unambiguous marker; the parenthetical match additionally requires
# preceding whitespace + 2-5 uppercase letters so it doesn't catch things
# like "(CEO)" or "(US)".
_CASHTAG_RE = re.compile(r"\$([A-Z]{1,5})\b")
_BLOOMBERG_RE = re.compile(r"\b([A-Z]{1,5}):US\b")
_PARENS_RE = re.compile(r"[\s\(]\(([A-Z]{2,5})\)")

# Short, common English/abbreviation tokens that occasionally end up in
# parentheses but are NOT tickers. Filtered out post-regex to keep the
# parenthetical pattern from generating noise.
_PARENS_BLOCKLIST = frozenset({
    "US", "USA", "UK", "EU", "CEO", "CFO", "COO", "CTO", "CIO",
    "ESG", "IPO", "IRS", "SEC", "DOJ", "FBI", "FTC", "FDA",
    "AI", "ML", "VR", "AR",
    "Q1", "Q2", "Q3", "Q4", "FY", "YOY", "YOY",
    "NEW", "OLD", "OUT", "IN", "TBD", "TBA",
})


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _strip_html(s: str) -> str:
    """Cheap HTML→text. Good enough for symbol matching; we keep the raw
    summary so the briefing block can later render markup-stripped excerpts
    via the same helper."""
    if not s:
        return ""
    return re.sub(r"<[^>]+>", " ", s)


def _extract_symbols(text_blob: str) -> set[str]:
    """Pull candidate tickers from a text blob. Combines all three regex
    forms + a uniqueness pass + a small blocklist for parenthetical
    abbreviations (CEO, IPO, US, etc.). Bounded to 5-char uppercase
    tokens (matches standard US equity ticker length). The known-symbols
    filter applied downstream is the final precision gate."""
    if not text_blob:
        return set()
    plain = _strip_html(text_blob)
    out: set[str] = set()
    for m in _CASHTAG_RE.finditer(plain):
        out.add(m.group(1))
    for m in _BLOOMBERG_RE.finditer(plain):
        out.add(m.group(1))
    for m in _PARENS_RE.finditer(plain):
        sym = m.group(1)
        if sym not in _PARENS_BLOCKLIST:
            out.add(sym)
    return out


def _extract_companies(text_blob: str, known_symbols: set[str]) -> set[str]:
    """S4 — company-name reverse lookup. Catches Hindenburg / Muddy Waters /
    Kerrisdale-style titles that use the company name without $ or
    parenthetical ticker ("Carvana: A Father-Son Accounting Grift").
    Reuses the curated `symbol_entity_map.company_name` + Wikipedia
    title + SEC company_tickers.json sources via company_name_index.

    Returns the set of resolved tickers filtered to the known-coverage
    universe. None-safe + never raises."""
    if not text_blob:
        return set()
    try:
        from .company_name_index import match_companies_in_text
        return match_companies_in_text(text_blob, known_symbols=known_symbols)
    except Exception as e:
        log.debug("short_seller: company-name lookup failed: %s", e)
        return set()


def _resolve_known_symbols() -> set[str]:
    """Load the active+watching coverage symbol set + the screener universe
    so we can filter regex hits to symbols we actually cover. Common-English
    false positives (e.g. CASH, DROP) drop out at this step.

    Resilient to either source table being absent — common in test fixtures
    that only run a subset of migrations."""
    out: set[str] = set()
    eng = get_engine()
    for sql in (
        "SELECT DISTINCT symbol FROM coverage_universe",
        "SELECT DISTINCT symbol FROM screen_results",
    ):
        try:
            with eng.connect() as conn:
                rows = conn.execute(text(sql)).fetchall()
            for r in rows:
                v = (r[0] or "").upper()
                if v:
                    out.add(v)
        except Exception as e:
            log.debug("short_seller: load known symbols (%s) failed: %s", sql, e)
            continue
    return out


def run_short_seller_refresh(region: str = "us") -> dict:
    """Fetch every registered feed, extract symbol matches per entry, persist
    one row per (symbol, report_url) into short_seller_reports. UNIQUE
    constraint prevents duplicates across re-runs.

    Returns a dict with counters (fetched / written / skipped) so the
    scheduler logs are actionable."""
    if not SHORT_SELLER_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    from ..integrations.short_seller_feeds import fetch_all_feeds

    try:
        entries = fetch_all_feeds()
    except Exception as e:
        log.exception("short_seller fetch_all_feeds failed: %s", e)
        return {"ok": False, "error": str(e)}

    known = _resolve_known_symbols()
    if not known:
        log.warning("short_seller: known-symbol set empty; persisting no rows")
        return {"ok": True, "written": 0, "fetched": len(entries), "reason": "no_known_symbols"}

    written = 0
    skipped_no_match = 0
    skipped_dupe = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for ent in entries:
                if not isinstance(ent, dict):
                    continue
                title = (ent.get("title") or "").strip()
                url = (ent.get("url") or "").strip()
                if not (title and url):
                    continue
                summary = (ent.get("summary") or "")[:600]
                firm = ent.get("firm") or "Unknown"
                published_at = ent.get("published_at")

                # Symbol matching:
                #   1. Cashtag / Bloomberg / parenthetical regex (Bear Cave's
                #      "Problems at Yelp (YELP)" format → YELP).
                #   2. S4 — company-name reverse lookup against the curated
                #      index (Hindenburg's "Carvana: ..." format → CVNA).
                # Filter to coverage universe at the end. Title gets highest
                # weight (real reports name the target up front).
                title_syms = _extract_symbols(title)
                summary_syms = _extract_symbols(summary)
                name_syms = _extract_companies(title, known) | _extract_companies(
                    summary, known
                )
                candidates = ((title_syms | summary_syms) & known) | name_syms
                if not candidates:
                    skipped_no_match += 1
                    continue

                for sym in candidates:
                    try:
                        conn.execute(text("""
                            INSERT INTO short_seller_reports
                              (symbol, region, short_seller_firm,
                               report_url, report_title, published_at,
                               summary_text, run_ts)
                            VALUES (:s, :r, :firm,
                                    :url, :title, :pub,
                                    :sum, :ts)
                            ON CONFLICT (symbol, report_url) DO NOTHING
                        """), {
                            "s": sym,
                            "r": region,
                            "firm": firm,
                            "url": url,
                            "title": title,
                            "pub": published_at,
                            "sum": _strip_html(summary)[:600],
                            "ts": _now_iso(),
                        })
                        # SQLAlchemy doesn't expose ON CONFLICT skipped count
                        # portably; count the optimistic INSERT here and
                        # rely on UNIQUE to keep the table tidy.
                        written += 1
                    except Exception as e:
                        # Race / dialect quirk — count as duped and move on.
                        skipped_dupe += 1
                        log.debug("short_seller insert race (%s, %s): %s", sym, url, e)
            conn.commit()
        return {
            "ok": True,
            "fetched": len(entries),
            "written_attempts": written,
            "skipped_no_match": skipped_no_match,
            "skipped_dupe": skipped_dupe,
        }
    except Exception as e:
        log.exception("run_short_seller_refresh failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_short_seller_signal(symbol: str, region: str = "us") -> dict | None:
    """Read the most recent short-seller reports for `symbol` within the
    configured lookback window. Returns None when there are no reports —
    the briefing block must render nothing in that case (the absence of a
    short report is good news, not noise)."""
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(
            days=SHORT_SELLER_BRIEFING_LOOKBACK_DAYS
        )
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT short_seller_firm, report_url, report_title,
                       published_at, summary_text
                FROM short_seller_reports
                WHERE symbol = :s AND region = :r
                  AND (published_at IS NULL OR published_at >= :cutoff)
                ORDER BY published_at DESC NULLS LAST
                LIMIT 10
            """), {"s": symbol.upper(), "r": region, "cutoff": cutoff}).fetchall()
        if not rows:
            return None
        reports = []
        firms_seen: set[str] = set()
        most_recent_date = None
        for r in rows:
            m = dict(r._mapping)
            firms_seen.add(m.get("short_seller_firm") or "")
            pa = m.get("published_at")
            if pa and (most_recent_date is None or pa > most_recent_date):
                most_recent_date = pa
            reports.append({
                "firm": m.get("short_seller_firm"),
                "url": m.get("report_url"),
                "title": m.get("report_title"),
                "published_at": (
                    pa.isoformat() if hasattr(pa, "isoformat") else (str(pa) if pa else None)
                ),
                "summary": m.get("summary_text"),
            })
        return {
            "symbol": symbol.upper(),
            "count": len(reports),
            "firms": sorted(f for f in firms_seen if f),
            "most_recent_at": (
                most_recent_date.isoformat()
                if hasattr(most_recent_date, "isoformat") else None
            ),
            "reports": reports,
        }
    except Exception as e:
        log.warning("fetch_short_seller_signal(%s) failed: %s", symbol, e)
        return None
