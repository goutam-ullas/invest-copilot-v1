"""Policy statement ingestion — Phase A of Phase 4.

Pulls central-bank speeches from the BIS Central Bankers' Speeches RSS
feed (https://www.bis.org/list/cbspeeches/cbspeeches.rss) which
aggregates speeches from ~60 central banks worldwide on a near-real-time
basis. Free, no API key.

Each entry is mapped to a Dawo region via the speaker's institution:
  Federal Reserve   → US
  European Central Bank → EU
  Bank of England   → GB
  Bank of Japan     → JP
  People's Bank of China → CN
  (everything else  → "other"; not surfaced in the regional UI but
  still stored for future tagging)

Persists raw entries to `policy_statements_raw` with status='pending'.
Phase B (`policy_extraction.py`) consumes pending rows and runs
Haiku hawkish/dovish scoring.

Idempotent — re-running just dedupes against url_hash.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)


POLICY_INGEST_ENABLED = os.getenv("POLICY_INGEST_ENABLED", "1").lower() in ("1", "true", "yes")

# BIS RSS for central-bank speeches. The old /list/cbspeeches/cbspeeches.rss
# URL now 302-redirects to the HTML page; the canonical feed lives under
# /doclist/cbspeeches.rss. `paging_length=50` requests the full latest
# batch (default is 15).
BIS_RSS_URL = "https://www.bis.org/doclist/cbspeeches.rss?paging_length=50"

# Match the speaker's institution to a Dawo MacroRegion. Order matters
# — earlier patterns win. The trailing rules are intentionally loose
# to catch variants ("Federal Reserve Bank of NY", "Riksbank", etc.).
_INSTITUTION_REGION_PATTERNS: list[tuple[str, str]] = [
    (r"federal reserve|fomc|\bfed\b", "US"),
    (r"european central bank|\becb\b", "EU"),
    (r"bank of england|\bboe\b", "GB"),
    (r"bank of japan|\bboj\b", "JP"),
    (r"people'?s bank of china|\bpboc\b", "CN"),
]


def _region_for_institution(institution: str | None) -> str:
    """Return Dawo region code for an institution name; 'other' on no
    match."""
    if not institution:
        return "other"
    s = institution.lower()
    for pattern, region in _INSTITUTION_REGION_PATTERNS:
        if re.search(pattern, s):
            return region
    return "other"


def _extract_role_institution_from_summary(summary: str) -> tuple[str | None, str | None]:
    """Pull "<Role> of the <Institution>" or similar out of the BIS summary.

    Example summaries:
      "Keynote address by Mr Michael Atingi-Ego, Governor of the Bank of
       Uganda, at aBi Finance..."
      "Speech by Ms Christine Lagarde, President of the European Central
       Bank, at the ECB Forum..."
      "Remarks by Mr Jerome Powell, Chair of the Board of Governors of
       the Federal Reserve System, at the National Association..."

    Returns (role, institution) or (None, None) when no clean parse.
    """
    if not summary:
        return None, None
    # Look for "Role of the Institution" within the comma-bracketed
    # second clause after the speaker's name.
    # Greedy on institution, but stops at the next comma or "at " or
    # end-of-string.
    patterns = [
        # "Governor of the Bank of Uganda, at ..."
        r",\s*([A-Z][\w/\s\-]+?)\s+of\s+(?:the\s+)?([A-Z][\w\s\-&()]+?)\s*(?:,|\s+at\s|\s+during|\s*$)",
        # "Chair of the Board of Governors of the Federal Reserve System"
        r",\s*([A-Z][\w/\s\-]+?)\s+of\s+(?:the\s+)?([A-Z][\w\s\-&()/,]+?)(?:,\s+at|\s+at\s|\s*$)",
    ]
    for pat in patterns:
        m = re.search(pat, summary)
        if m:
            role = m.group(1).strip().rstrip(",")
            institution = m.group(2).strip().rstrip(",")
            # Strip a trailing "System" or similar over-capture.
            return role[:300], institution[:200]
    return None, None


def _parse_bis_entry(entry: Any) -> dict[str, Any] | None:
    """Map one feedparser entry to a raw-row dict.

    BIS RSS entries (as of 2026-05-18) include custom namespace fields:
      author / cb_byline / cb_nameaswritten — speaker name
      cb_simpletitle / title                — "<Name>: <Topic>"
      summary                                — "<Type> by <Honorific> <Name>,
                                                <Role> of the <Institution>,
                                                at <Venue>, <Date>."
      cb_occurrencedate / updated_parsed     — speech timestamp
      link                                    — HTML landing-page URL
    """
    try:
        url = (entry.get("link") or "").strip()
        if not url:
            return None
        title = (entry.get("title") or entry.get("cb_simpletitle") or "").strip()
        if not title:
            return None
        summary = (entry.get("summary") or "").strip()

        # Date: prefer cb_occurrencedate (ISO), then updated_parsed.
        published_iso = ""
        cb_occ = entry.get("cb_occurrencedate")
        if cb_occ:
            published_iso = str(cb_occ).strip()
        if not published_iso:
            for time_key in ("updated_parsed", "published_parsed"):
                tp = entry.get(time_key)
                if tp:
                    try:
                        dt = datetime(*tp[:6], tzinfo=timezone.utc)
                        published_iso = dt.isoformat()
                        break
                    except Exception:
                        continue
        if not published_iso:
            published_iso = datetime.now(timezone.utc).isoformat()

        # Speaker: prefer the BIS custom fields.
        speaker = (
            (entry.get("cb_byline") or "").strip()
            or (entry.get("cb_nameaswritten") or "").strip()
            or (entry.get("author") or "").strip()
            or None
        )

        # Role + institution: extracted from the summary text. We
        # could also use BIS's custom `cb_institutionabbrev` field,
        # but it's set to "BIS" on every entry (the aggregator), not
        # the speaker's home institution — so it isn't usable for
        # region routing.
        role, institution = _extract_role_institution_from_summary(summary)

        url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return {
            "url_hash": url_hash,
            "url": url,
            "source": "bis",
            "speaker": (speaker or "")[:200] or None,
            "role": (role or "")[:300] or None,
            "institution": (institution or "")[:200] or None,
            "title": title[:1000],
            "body_excerpt": summary[:2000] if summary else None,
            "statement_date": published_iso,
        }
    except Exception as e:
        log.debug("policy_ingestion: entry parse failed: %s", e)
        return None


def _upsert_raw(conn, row: dict[str, Any]) -> bool:
    """Insert one raw row (skip on duplicate url_hash). Returns True
    when a new row was inserted; False when the dedupe kicked in."""
    try:
        result = conn.execute(
            text("""
                INSERT INTO policy_statements_raw
                    (url_hash, url, source, speaker, role, institution,
                     title, body_excerpt, statement_date, classification_status)
                VALUES
                    (:url_hash, :url, :source, :speaker, :role, :institution,
                     :title, :body_excerpt, :statement_date, 'pending')
                ON CONFLICT (url_hash) DO NOTHING
            """),
            row,
        )
        return (result.rowcount or 0) > 0
    except Exception as e:
        log.debug("policy_ingestion: upsert failed url=%s: %s", row.get("url"), e)
        return False


def fetch_bis_speeches(
    *,
    max_entries: int = 50,
    feedparser_module: Any | None = None,
) -> dict[str, Any]:
    """Fetch the BIS Central Bankers' Speeches RSS feed and return a
    parsed-row list. Never raises; returns ok=False with empty rows
    on import or fetch failure."""
    try:
        if feedparser_module is None:
            import feedparser as feedparser_module  # type: ignore
    except Exception as e:
        log.warning("policy_ingestion: feedparser import failed: %s", e)
        return {"ok": False, "reason": f"feedparser_import_error:{e}", "rows": []}

    try:
        parsed = feedparser_module.parse(BIS_RSS_URL)
    except Exception as e:
        log.warning("policy_ingestion: feedparser.parse failed: %s", e)
        return {"ok": False, "reason": f"parse_error:{e}", "rows": []}

    entries = getattr(parsed, "entries", None) or parsed.get("entries", [])
    rows: list[dict[str, Any]] = []
    for entry in entries[:max_entries]:
        row = _parse_bis_entry(entry)
        if row:
            rows.append(row)
    return {"ok": True, "rows": rows, "n_entries": len(rows)}


def refresh_policy_statements(*, max_entries: int = 50) -> dict[str, Any]:
    """Pull the BIS RSS feed and persist new rows. Idempotent. Returns
    {"ok": bool, "n_fetched": int, "n_inserted": int, ...}; never
    raises."""
    if not POLICY_INGEST_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    pulled = fetch_bis_speeches(max_entries=max_entries)
    if not pulled.get("ok"):
        return {"ok": False, "error": pulled.get("reason", "fetch_failed"), "n_fetched": 0, "n_inserted": 0}

    rows = pulled.get("rows") or []
    eng = get_engine()
    n_inserted = 0
    with eng.connect() as conn:
        for row in rows:
            if _upsert_raw(conn, row):
                n_inserted += 1
        conn.commit()

    return {
        "ok": True,
        "n_fetched": len(rows),
        "n_inserted": n_inserted,
        "n_skipped_duplicate": len(rows) - n_inserted,
    }


def get_pending_statements(limit: int = 20) -> list[dict[str, Any]]:
    """Return up to `limit` rows with classification_status='pending'.
    Used by policy_extraction to know what to classify next."""
    eng = get_engine()
    try:
        with eng.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT id, url, source, speaker, role, institution,
                           title, body_excerpt, statement_date
                      FROM policy_statements_raw
                     WHERE classification_status = 'pending'
                     ORDER BY statement_date DESC
                     LIMIT :lim
                """),
                {"lim": limit},
            ).fetchall()
    except Exception as e:
        log.warning("policy_ingestion.get_pending: %s", e)
        return []
    return [dict(r._mapping) for r in rows]
