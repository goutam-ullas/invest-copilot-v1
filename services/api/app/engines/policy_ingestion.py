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

BIS_RSS_URL = "https://www.bis.org/list/cbspeeches/cbspeeches.rss"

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


def _parse_bis_entry(entry: Any) -> dict[str, Any] | None:
    """Map one feedparser entry to a raw-row dict.

    BIS RSS entries carry:
      title       — "Speech by <person>, <role>, <institution> — <topic>"
      link        — landing-page URL
      published   — RFC 2822 datestring
      summary     — short snippet
    The author/role/institution split lives in the title; we parse it
    out heuristically (fall through gracefully on unusual formats).
    """
    try:
        url = (entry.get("link") or "").strip()
        if not url:
            return None
        title = (entry.get("title") or "").strip()
        if not title:
            return None
        summary = (entry.get("summary") or "").strip()
        # BIS uses RFC 2822 "Mon, 15 May 2026 09:00:00 GMT"; feedparser
        # exposes `published_parsed` as a time.struct_time.
        published_iso = ""
        published_parsed = entry.get("published_parsed")
        if published_parsed:
            try:
                dt = datetime(*published_parsed[:6], tzinfo=timezone.utc)
                published_iso = dt.isoformat()
            except Exception:
                pass
        if not published_iso:
            published_iso = (entry.get("published") or "").strip()
            if not published_iso:
                published_iso = datetime.now(timezone.utc).isoformat()

        # Parse "Speaker, Role(s), Institution — Title".
        speaker = role = institution = None
        # BIS commonly uses "Speech/Remarks/Address by NAME, ROLE, BANK"
        m = re.match(
            r"^(?:speech|remarks|address|lecture|opening|keynote|panel|statement|interview|presentation|introduction)\s+by\s+(.+?)\s*[—–-]\s*",
            title,
            re.IGNORECASE,
        )
        author_block = m.group(1) if m else None
        if not author_block:
            # Fallback: maybe the format is just "NAME, ROLE, BANK: TITLE"
            m2 = re.match(r"^([^:]+):\s*", title)
            if m2:
                author_block = m2.group(1)
        if author_block:
            parts = [p.strip() for p in author_block.split(",") if p.strip()]
            if len(parts) >= 1:
                speaker = parts[0]
            if len(parts) >= 2:
                role = parts[1] if len(parts) == 2 else ", ".join(parts[1:-1])
            if len(parts) >= 3:
                institution = parts[-1]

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
