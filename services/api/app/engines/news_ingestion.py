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
import json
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
        # D7.a (2026-05-20) — Pass polygon_metadata through as JSON. The
        # value is a dict from Polygon's ingester carrying publisher
        # homepage, insights[] (sentiment + reasoning), keywords[], and
        # the polygon article id. Persist as JSON string for portable
        # storage; the DB column is JSONB on PG / TEXT on SQLite.
        poly_md = row.get("polygon_metadata")
        if poly_md is not None and not isinstance(poly_md, str):
            try:
                poly_md = json.dumps(poly_md, ensure_ascii=False)
            except Exception:
                poly_md = None
        # T1-news upgrade (2026-05-21) — preserve the publisher domain
        # (reuters.com, bloomberg.com, ...) emitted by GDELT and Google
        # News so credibility classification picks up Tier 1 directly.
        # Falls back to a urlparse on the article URL when upstream
        # didn't supply one.
        pub_domain = row.get("publisher_domain")
        if not pub_domain and url:
            try:
                from urllib.parse import urlparse as _urlparse
                host = (_urlparse(url).netloc or "").lower()
                pub_domain = host[4:] if host.startswith("www.") else (host or None)
            except Exception:
                pub_domain = None
        params = {
            "url_hash": url_hash,
            "url": url,
            "source": (row.get("source") or "unknown").strip(),
            "headline": (row.get("headline") or "")[:1000].strip(),
            "body_excerpt": (row.get("body_excerpt") or None),
            "published_at": (row.get("published_at") or _utc_iso()),
            "related_symbols_hint": (row.get("related_symbols_hint") or None),
            "polygon_metadata": poly_md,
            "publisher_domain": (pub_domain or None),
        }
        if not params["headline"]:
            errors += 1
            continue

        try:
            if is_sqlite:
                stmt = text("""
                    INSERT INTO news_articles_raw
                        (url_hash, url, source, headline, body_excerpt,
                         published_at, related_symbols_hint, polygon_metadata,
                         publisher_domain)
                    VALUES (:url_hash, :url, :source, :headline, :body_excerpt,
                            :published_at, :related_symbols_hint, :polygon_metadata,
                            :publisher_domain)
                    ON CONFLICT(url_hash) DO NOTHING
                """)
            else:
                # CAST() rather than ::jsonb postfix — SQLAlchemy's text()
                # parses `::` after `:name` as a continuation of the bind
                # parameter syntax and falls over on the keyword (`jsonb`
                # gets read as a parameter name). CAST(... AS jsonb) is
                # the portable form. NULL stays NULL through the cast.
                stmt = text("""
                    INSERT INTO news_articles_raw
                        (url_hash, url, source, headline, body_excerpt,
                         published_at, related_symbols_hint, polygon_metadata,
                         publisher_domain)
                    VALUES (:url_hash, :url, :source, :headline, :body_excerpt,
                            :published_at, :related_symbols_hint,
                            CAST(:polygon_metadata AS jsonb),
                            :publisher_domain)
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


# D7.e (2026-05-20) — Sliding-window staleness gate. The ~1500-symbol
# universe takes ~10 min to fully sweep at our raised 150 calls/min
# Polygon cap. Instead of refreshing every symbol on every tick, scope
# each tick to symbols whose news has already aged past a tier-specific
# threshold. This trades freshness for steady-state API budget:
#
#   active_coverage tier  → refresh if news_age >= 30 min
#   watching tier         → refresh if news_age >= 6 hours
#   anything else         → refresh if news_age >= 24 hours
#
# A symbol with NO news on file is always processed (first-time
# coverage). The gate is best-effort — a DB error reverts to the full
# symbol list so the ingestion job never stops working entirely.


def _stale_symbols(
    conn,
    candidates: list[str],
    *,
    source_filter: str = "polygon",
) -> list[str]:
    """Return the subset of `candidates` whose latest news from
    `source_filter` is older than the tier-specific threshold.

    Tier thresholds:
        active_coverage  → 30 minutes
        watching         → 6 hours
        other / unknown  → 24 hours

    First-time coverage (no news on file) always returns the symbol.
    """
    if not candidates:
        return []
    candidates = [(s or "").strip().upper() for s in candidates if s]
    candidates = [s for s in candidates if s]
    if not candidates:
        return []

    # Tier assignments — graceful degradation if coverage_manager isn't
    # available (e.g. SQLite tests).
    active_set: set[str] = set()
    watching_set: set[str] = set()
    try:
        active_set = set(conn.execute(text(
            "SELECT symbol FROM coverage_universe "
            "WHERE tier = 'active_coverage' AND (removed_at IS NULL)"
        )).scalars().all())
        watching_set = set(conn.execute(text(
            "SELECT symbol FROM coverage_universe "
            "WHERE tier = 'watching' AND (removed_at IS NULL)"
        )).scalars().all())
    except Exception:
        # Best-effort: if coverage table is missing, all symbols treated
        # as "other" (24h threshold).
        pass

    # Pull latest fetched_at per symbol from news_articles_raw. The
    # `source_filter` arg limits to polygon rows so Yahoo/GDELT/PR
    # cadences don't influence Polygon's refresh decision.
    try:
        rows = conn.execute(
            text(
                """
                SELECT related_symbols_hint, MAX(fetched_at) AS latest
                FROM news_articles_raw
                WHERE source LIKE :pat
                GROUP BY related_symbols_hint
                """
            ),
            {"pat": f"{source_filter}%"},
        ).fetchall()
    except Exception as e:
        log.debug("news_ingestion._stale_symbols read failed: %s — returning full list", e)
        return candidates

    # Build a per-symbol latest map. related_symbols_hint may carry
    # comma-joined tickers per article; explode to symbol-level.
    latest_by_sym: dict[str, datetime] = {}
    for hint, latest in rows:
        if not hint or latest is None:
            continue
        try:
            latest_dt = (
                latest if hasattr(latest, "tzinfo") and latest.tzinfo
                else (
                    latest.replace(tzinfo=timezone.utc)
                    if hasattr(latest, "tzinfo")
                    else datetime.fromisoformat(str(latest).replace("Z", "+00:00")).replace(
                        tzinfo=timezone.utc
                    )
                )
            )
        except Exception:
            continue
        for tk in str(hint).split(","):
            tk_u = tk.strip().upper()
            if not tk_u:
                continue
            existing = latest_by_sym.get(tk_u)
            if existing is None or latest_dt > existing:
                latest_by_sym[tk_u] = latest_dt

    now = datetime.now(timezone.utc)
    out: list[str] = []
    for sym in candidates:
        latest = latest_by_sym.get(sym)
        if latest is None:
            # No news on file yet — always include for first-time
            # coverage.
            out.append(sym)
            continue
        age = now - latest
        if sym in active_set:
            if age >= timedelta(minutes=30):
                out.append(sym)
        elif sym in watching_set:
            if age >= timedelta(hours=6):
                out.append(sym)
        else:
            if age >= timedelta(hours=24):
                out.append(sym)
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
            # D7.e (2026-05-20) — apply staleness gate so each tick
            # processes only symbols whose Polygon news has aged past
            # their tier-specific threshold (30m active / 6h watching
            # / 24h other). This keeps the 150 calls/min budget within
            # reach across the ~1500-symbol universe.
            poly_symbols = _stale_symbols(
                conn, poly_symbols or [], source_filter="polygon"
            )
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

    # --- Specialist trade pubs (B1.b) — Endpoints / Stat News / Fierce
    # Biotech / Modern Healthcare / Reuters Agency / etc. Order-of-magnitude
    # higher signal density than GDELT for sector-specific catalysts.
    if getattr(settings, "NEWS_INGESTION_SPECIALIST_ENABLED", False):
        try:
            from .news_sources import specialist_rss

            res = specialist_rss.fetch_specialist(since=since)
            per_source["specialist"] = _record_source_run(
                "specialist", res, conn, totals
            )
        except Exception as e:
            log.warning("news_ingestion: specialist source failed: %s", e)
            per_source["specialist"] = {
                "ok": False,
                "reason": f"unhandled:{e}",
                "fetched": 0,
                "written": 0,
                "duplicates": 0,
                "errors": 0,
            }
    else:
        per_source["specialist"] = {
            "ok": True, "skipped": True, "reason": "source_disabled",
            "fetched": 0, "written": 0, "duplicates": 0, "errors": 0,
        }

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
