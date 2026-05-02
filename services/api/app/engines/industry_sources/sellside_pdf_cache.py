# app/engines/industry_sources/sellside_pdf_cache.py
"""Sell-side PDF excerpts cache.

A small lazily-created `sellside_cache` table stores **extracted text**
+ URL pointers from PUBLIC sell-side commentary (Goldman GIR Weekly
Kickstart, JPM "Eye on the Market", Bridgewater Daily Observations).

We never redistribute the PDFs themselves (ToS concerns). Storing a
text excerpt + the canonical URL is fine and gives the synthesis
prompt a quotable grounding source.

Population is out-of-band — a separate ingest script (TBD) writes to
the cache. This module exposes a `lookup(industries=[...])` reader
for industry_outlook to pull recent excerpts that match its industry.

If the cache table doesn't yet exist, lookup returns an empty result
gracefully (no schema error, no crash).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


def _ensure_cache_table(conn) -> None:
    """Lazily CREATE TABLE IF NOT EXISTS — safe to call repeatedly."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    try:
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS sellside_cache (
              url             TEXT PRIMARY KEY,
              fetched_at      {ts_type} NOT NULL,
              title           TEXT,
              text_excerpt    TEXT,
              industries_json {json_type}
            )
        """))
    except Exception as e:
        log.debug("sellside_pdf_cache: ensure_table swallowed: %s", e)


def lookup(
    industries: list[str] | None = None,
    *,
    conn=None,
    max_items: int = 5,
) -> dict[str, Any]:
    """Return cached sell-side excerpts whose `industries_json`
    overlaps the requested industry tags.

    Returns:
        {"ok": bool, "excerpts": [{"url", "title", "text_excerpt", "industries"}],
         "reason": str}
    """
    industries = industries or []
    if conn is None:
        try:
            from ...db import get_engine
            eng = get_engine()
            with eng.connect() as c:
                _ensure_cache_table(c)
                return _lookup_with_conn(c, industries, max_items=max_items)
        except Exception as e:
            log.warning("sellside_pdf_cache.lookup failed: %s", e)
            return {"ok": False, "excerpts": [], "reason": str(e)}
    else:
        _ensure_cache_table(conn)
        return _lookup_with_conn(conn, industries, max_items=max_items)


def _lookup_with_conn(conn, industries: list[str], *, max_items: int) -> dict[str, Any]:
    try:
        rows = conn.execute(text("""
            SELECT url, fetched_at, title, text_excerpt, industries_json
            FROM sellside_cache
            ORDER BY fetched_at DESC
        """)).fetchall()
    except Exception as e:
        log.debug("sellside_cache select failed: %s", e)
        return {"ok": True, "excerpts": [], "reason": ""}

    matches: list[dict[str, Any]] = []
    requested = {i.lower() for i in industries}
    for r in rows:
        try:
            tags_raw = r[4]
            tags = json.loads(tags_raw) if isinstance(tags_raw, str) else (tags_raw or [])
        except Exception:
            tags = []
        tag_set = {str(t).lower() for t in tags or []}
        if industries and not (requested & tag_set):
            continue
        matches.append({
            "url": r[0],
            "fetched_at": str(r[1]) if r[1] is not None else "",
            "title": r[2] or "",
            "text_excerpt": r[3] or "",
            "industries": list(tags or []),
        })
        if len(matches) >= max_items:
            break
    return {"ok": True, "excerpts": matches, "reason": ""}


def upsert(
    *,
    url: str,
    title: str,
    text_excerpt: str,
    industries: list[str],
    conn=None,
) -> dict[str, Any]:
    """Insert or update a single cache row.

    Used by an out-of-band ingest job (not by industry_outlook itself).
    Surfaced here so the cache lifecycle lives in one file.
    """
    if conn is None:
        from ...db import get_engine
        eng = get_engine()
        with eng.connect() as c:
            return _upsert_with_conn(c, url, title, text_excerpt, industries)
    else:
        return _upsert_with_conn(conn, url, title, text_excerpt, industries)


def _upsert_with_conn(conn, url, title, text_excerpt, industries) -> dict[str, Any]:
    _ensure_cache_table(conn)
    is_sqlite = conn.engine.dialect.name == "sqlite"
    now_iso = datetime.now(tz=timezone.utc).isoformat()
    params = {
        "url": url,
        "fetched_at": now_iso,
        "title": title,
        "excerpt": text_excerpt,
        "industries": json.dumps(industries or []),
    }
    try:
        if is_sqlite:
            conn.execute(text("""
                INSERT INTO sellside_cache (url, fetched_at, title, text_excerpt, industries_json)
                VALUES (:url, :fetched_at, :title, :excerpt, :industries)
                ON CONFLICT(url) DO UPDATE SET
                  fetched_at = excluded.fetched_at,
                  title = excluded.title,
                  text_excerpt = excluded.text_excerpt,
                  industries_json = excluded.industries_json
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO sellside_cache (url, fetched_at, title, text_excerpt, industries_json)
                VALUES (:url, :fetched_at, :title, :excerpt, CAST(:industries AS jsonb))
                ON CONFLICT (url) DO UPDATE SET
                  fetched_at = EXCLUDED.fetched_at,
                  title = EXCLUDED.title,
                  text_excerpt = EXCLUDED.text_excerpt,
                  industries_json = EXCLUDED.industries_json
            """), params)
        try:
            conn.commit()
        except Exception:
            pass
        return {"ok": True}
    except Exception as e:
        log.warning("sellside_cache upsert failed: %s", e)
        return {"ok": False, "reason": str(e)}
