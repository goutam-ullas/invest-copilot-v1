"""News ingestion orchestrator (Phase A of the news-driven event pipeline).

Pulls Yahoo per-symbol RSS, GDELT 2.1, PR/Business/GlobeNewswire wires,
and Polygon news in a single tick. Dedupes by SHA-256 of a canonical
URL. Persists to `news_articles_raw` with `classification_status='pending'`
so Phase B's Haiku classifier can pick rows up.

No LLM cost. No symbol-fanout (that's Phase B). No retention cleanup
(that's a future cron). Default-OFF via NEWS_INGESTION_ENABLED.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import (
    parse_qsl,
    urlencode,
    urlsplit,
    urlunsplit,
)

from sqlalchemy import text

from ..core.config import settings

log = logging.getLogger(__name__)


# Tracking-style query parameters that change for the same article and
# should NOT contribute to the dedupe hash.
_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_content",
    "utm_term",
    "utm_id",
    "utm_name",
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "ref",
    "ref_src",
    "yptr",
    "soc_src",
    "soc_trk",
    "_ga",
    "icid",
    "ncid",
    "ito",
}


# ---------------------------------------------------------------------------
# Canonicalization + hashing
# ---------------------------------------------------------------------------

def _canonicalize_url(url: str) -> str:
    """Lowercase host, drop tracking params, normalize trailing slash.

    Used as the input to SHA-256 hashing. Idempotent.
    """
    if not url:
        return ""
    raw = url.strip()
    try:
        parts = urlsplit(raw)
    except Exception:
        return raw

    scheme = (parts.scheme or "https").lower()
    netloc = parts.netloc.lower()

    # Strip tracking params; preserve everything else and stable-order them.
    kept_pairs = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() not in _TRACKING_PARAMS
    ]
    kept_pairs.sort()
    query = urlencode(kept_pairs, doseq=True)

    path = parts.path or "/"
    # Normalize trailing slash on non-root paths.
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")

    # Drop fragment — never useful for dedupe.
    return urlunsplit((scheme, netloc, path, query, ""))


def _url_hash(canonical_url: str) -> str:
    """SHA-256 hex digest of the canonical URL."""
    return hashlib.sha256((canonical_url or "").encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _persist_articles(rows: list[dict[str, Any]], *, conn=None) -> dict[str, Any]:
    """Idempotent insert by url_hash. Returns counts.

    On URL-hash conflict the row is left untouched (DO NOTHING).
    """
    if not rows:
        return {"ok": True, "written": 0, "duplicates": 0, "errors": 0}

    if conn is None:
        from ..db import get_engine

        eng = get_engine()
        with eng.connect() as c:
            return _persist_with_conn(rows, c)
    return _persist_with_conn(rows, conn)


def _persist_with_conn(rows: list[dict[str, Any]], conn) -> dict[str, Any]:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    written = 0
    duplicates = 0
    errors = 0

    for row in rows:
        url = (row.get("url") or "").strip()
        if not url:
            errors += 1
            continue
        canonical = _canonicalize_url(url)
        url_hash = _url_hash(canonical)
        params = {
            "url_hash": url_hash,
            "url": url,
            "source": (row.get("source") or "unknown").strip(),
            "headline": (row.get("headline") or "")[:1000].strip(),
            "body_excerpt": (row.get("body_excerpt") or None),
            "published_at": (row.get("published_at") or _utc_iso()),
            "related_symbols_hint": (row.get("related_symbols_hint") or None),
        }
        if not params["headline"]:
            errors += 1
            continue

        try:
            if is_sqlite:
                stmt = text("""
                    INSERT INTO news_articles_raw
                        (url_hash, url, source, headline, body_excerpt,
                         published_at, related_symbols_hint)
                    VALUES (:url_hash, :url, :source, :headline, :body_excerpt,
                            :published_at, :related_symbols_hint)
                    ON CONFLICT(url_hash) DO NOTHING
                """)
            else:
                stmt = text("""
                    INSERT INTO news_articles_raw
                        (url_hash, url, source, headline, body_excerpt,
                         published_at, related_symbols_hint)
                    VALUES (:url_hash, :url, :source, :headline, :body_excerpt,
                            :published_at, :related_symbols_hint)
                    ON CONFLICT (url_hash) DO NOTHING
                """)
            result = conn.execute(stmt, params)
            row_count = getattr(result, "rowcount", None)
            if row_count is None:
                # Some drivers don't report rowcount on ON CONFLICT — treat as written.
                written += 1
            elif row_count > 0:
                written += 1
            else:
                duplicates += 1
        except Exception as e:
            log.warning("news_ingestion: persist failed for %s: %s", url, e)
            errors += 1

    try:
        conn.commit()
    except Exception:
        pass

    return {"ok": True, "written": written, "duplicates": duplicates, "errors": errors}


# ---------------------------------------------------------------------------
# Source orchestration
# ---------------------------------------------------------------------------

def _default_yahoo_symbols(conn) -> list[str]:
    """Pull distinct symbols from analyst_research as the default Yahoo
    polling list. Returns [] gracefully when the table is missing/empty."""
    try:
        rows = conn.execute(text(
            "SELECT DISTINCT symbol FROM analyst_research WHERE symbol IS NOT NULL"
        )).fetchall()
    except Exception as e:
        log.debug("news_ingestion: default_yahoo_symbols read failed: %s", e)
        return []
    out = []
    for r in rows:
        s = (r[0] or "").strip().upper()
        if s:
            out.append(s)
    return out


def fetch_all_sources(
    *,
    since: datetime | None = None,
    symbols: list[str] | None = None,
    conn=None,
) -> dict[str, Any]:
    """Run each enabled source in its own try/except, persist, return counts.

    Returns:
        {"ok": True, "per_source": {name: {fetched, written, duplicates, errors,
                                            ok, reason?}},
         "totals": {fetched, written, duplicates, errors}}
    Never raises.
    """
    if conn is None:
        from ..db import get_engine

        eng = get_engine()
        with eng.connect() as c:
            return _fetch_all_with_conn(c, since=since, symbols=symbols)
    return _fetch_all_with_conn(conn, since=since, symbols=symbols)


def _fetch_all_with_conn(
    conn,
    *,
    since: datetime | None,
    symbols: list[str] | None,
) -> dict[str, Any]:
    per_source: dict[str, dict[str, Any]] = {}
    totals = {"fetched": 0, "written": 0, "duplicates": 0, "errors": 0}

    # --- Yahoo
    if settings.NEWS_INGESTION_YAHOO_ENABLED:
        try:
            from .news_sources import yahoo_rss

            yahoo_symbols = symbols if symbols is not None else _default_yahoo_symbols(conn)
            res = yahoo_rss.fetch_yahoo_rss(yahoo_symbols, since=since)
            per_source["yahoo"] = _record_source_run("yahoo", res, conn, totals)
        except Exception as e:
            log.warning("news_ingestion: yahoo source failed: %s", e)
            per_source["yahoo"] = {
                "ok": False,
                "reason": f"unhandled:{e}",
                "fetched": 0,
                "written": 0,
                "duplicates": 0,
                "errors": 0,
            }
    else:
        per_source["yahoo"] = {"ok": True, "skipped": True, "reason": "source_disabled",
                               "fetched": 0, "written": 0, "duplicates": 0, "errors": 0}

    # --- GDELT
    if settings.NEWS_INGESTION_GDELT_ENABLED:
        try:
            from .news_sources import gdelt_client

            res = gdelt_client.fetch_gdelt(since=since)
            per_source["gdelt"] = _record_source_run("gdelt", res, conn, totals)
        except Exception as e:
            log.warning("news_ingestion: gdelt source failed: %s", e)
            per_source["gdelt"] = {
                "ok": False,
                "reason": f"unhandled:{e}",
                "fetched": 0,
                "written": 0,
                "duplicates": 0,
                "errors": 0,
            }
    else:
        per_source["gdelt"] = {"ok": True, "skipped": True, "reason": "source_disabled",
                               "fetched": 0, "written": 0, "duplicates": 0, "errors": 0}

    # --- PR wires
    if settings.NEWS_INGESTION_PRWIRE_ENABLED:
        try:
            from .news_sources import prwire_rss

            res = prwire_rss.fetch_prwire(since=since)
            per_source["prwire"] = _record_source_run("prwire", res, conn, totals)
        except Exception as e:
            log.warning("news_ingestion: prwire source failed: %s", e)
            per_source["prwire"] = {
                "ok": False,
                "reason": f"unhandled:{e}",
                "fetched": 0,
                "written": 0,
                "duplicates": 0,
                "errors": 0,
            }
    else:
        per_source["prwire"] = {"ok": True, "skipped": True, "reason": "source_disabled",
                                "fetched": 0, "written": 0, "duplicates": 0, "errors": 0}

    # --- Polygon
    if settings.NEWS_INGESTION_POLYGON_ENABLED:
        try:
            from .news_sources import polygon_news

            poly_symbols = symbols if symbols is not None else _default_yahoo_symbols(conn)
            res = polygon_news.fetch_polygon_news(since=since, symbols=poly_symbols or None)
            per_source["polygon"] = _record_source_run("polygon", res, conn, totals)
        except Exception as e:
            log.warning("news_ingestion: polygon source failed: %s", e)
            per_source["polygon"] = {
                "ok": False,
                "reason": f"unhandled:{e}",
                "fetched": 0,
                "written": 0,
                "duplicates": 0,
                "errors": 0,
            }
    else:
        per_source["polygon"] = {"ok": True, "skipped": True, "reason": "source_disabled",
                                 "fetched": 0, "written": 0, "duplicates": 0, "errors": 0}

    return {"ok": True, "per_source": per_source, "totals": totals}


def _record_source_run(
    name: str,
    res: dict[str, Any],
    conn,
    totals: dict[str, int],
) -> dict[str, Any]:
    rows = res.get("rows") or [] if isinstance(res, dict) else []
    fetched = len(rows)
    persist = _persist_with_conn(rows, conn) if rows else {
        "ok": True,
        "written": 0,
        "duplicates": 0,
        "errors": 0,
    }
    summary = {
        "ok": bool(res.get("ok")) if isinstance(res, dict) else False,
        "reason": res.get("reason") if isinstance(res, dict) else "non_dict_result",
        "fetched": fetched,
        "written": persist["written"],
        "duplicates": persist["duplicates"],
        "errors": persist["errors"],
    }
    totals["fetched"] += fetched
    totals["written"] += persist["written"]
    totals["duplicates"] += persist["duplicates"]
    totals["errors"] += persist["errors"]
    log.info(
        "news_ingestion: source=%s fetched=%d written=%d duplicates=%d errors=%d ok=%s",
        name,
        fetched,
        persist["written"],
        persist["duplicates"],
        persist["errors"],
        summary["ok"],
    )
    return summary


# ---------------------------------------------------------------------------
# Top-level entry
# ---------------------------------------------------------------------------

def run_news_ingestion(market_hours: bool = True) -> dict[str, Any]:
    """Top-level entry. Short-circuits when NEWS_INGESTION_ENABLED is false.

    `market_hours=True` uses a 15-min lookback window (frequent ticks);
    `market_hours=False` uses a 60-min window (off-hours sweeps).
    """
    if not settings.NEWS_INGESTION_ENABLED:
        return {
            "ok": True,
            "skipped": True,
            "reason": "feature_disabled",
            "per_source": {},
            "totals": {"fetched": 0, "written": 0, "duplicates": 0, "errors": 0},
        }

    minutes = 15 if market_hours else 60
    since = datetime.now(tz=timezone.utc) - timedelta(minutes=minutes)
    return fetch_all_sources(since=since)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _utc_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()
