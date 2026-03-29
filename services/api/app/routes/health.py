from __future__ import annotations

import logging
from fastapi import APIRouter, Depends
from sqlalchemy import text
from datetime import datetime, timezone

from ..core.auth import require_api_key
from ..db import get_engine

log = logging.getLogger(__name__)

router = APIRouter(prefix="/health", tags=["health"])

@router.get("")
def health_root():
    return {
        "ok": True,
        "ts_utc": datetime.now(timezone.utc).isoformat(),
        "service": "invest-copilot-api",
    }

@router.get("/db", dependencies=[Depends(require_api_key)])
def debug_db():
    engine = get_engine()
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT
              current_database() AS db,
              current_schema() AS schema,
              current_setting('search_path') AS search_path
        """)).mappings().one()

        tables = conn.execute(text("""
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_name IN ('screen_results','universe_us','universe_india')
            ORDER BY table_name
        """)).mappings().all()

    return {"connection": dict(row), "public_tables_found": [dict(t) for t in tables]}


@router.get("/freshness", dependencies=[Depends(require_api_key)])
def data_freshness():
    """Per-source data freshness across all tracked symbols.

    Combines symbol-level freshness from data_freshness table with
    table-level freshness from compute_ops_data_freshness().
    """
    from ..engines.symbol_priority import FRESHNESS_HOURS

    now = datetime.now(timezone.utc)
    engine = get_engine()
    sources: dict = {}
    stale_sources: list[str] = []

    try:
        with engine.connect() as conn:
            # Per-source freshness from data_freshness table
            for source, max_age_h in FRESHNESS_HOURS.items():
                try:
                    row = conn.execute(text("""
                        SELECT
                            COUNT(*) AS total,
                            COUNT(*) FILTER (
                                WHERE last_refreshed IS NOT NULL
                                AND last_refreshed > :cutoff
                            ) AS fresh_count,
                            MIN(EXTRACT(EPOCH FROM (:now - last_refreshed)) / 3600.0) AS newest_h,
                            MAX(EXTRACT(EPOCH FROM (:now - last_refreshed)) / 3600.0) AS oldest_h
                        FROM data_freshness
                        WHERE source = :src
                    """), {
                        "src": source,
                        "cutoff": now - __import__("datetime").timedelta(hours=max_age_h),
                        "now": now,
                    }).mappings().one()

                    total = int(row["total"] or 0)
                    fresh = int(row["fresh_count"] or 0)
                    pct = round(100 * fresh / total, 1) if total > 0 else None
                    oldest = round(float(row["oldest_h"]), 1) if row["oldest_h"] is not None else None

                    sources[source] = {
                        "max_age_h": max_age_h,
                        "oldest_h": oldest,
                        "fresh_pct": pct,
                        "total": total,
                        "stale": total - fresh,
                    }

                    if pct is not None and pct < 80:
                        stale_sources.append(source)
                except Exception as exc:
                    log.warning("freshness check for %s failed: %s", source, exc)
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    sources[source] = {
                        "max_age_h": max_age_h,
                        "oldest_h": None,
                        "fresh_pct": None,
                        "total": 0,
                        "stale": 0,
                        "error": str(exc),
                    }
    except Exception as exc:
        log.exception("data_freshness failed: %s", exc)
        return {
            "ok": False,
            "ts_utc": now.isoformat(),
            "error": str(exc),
            "sources": {},
            "tables": {},
            "overall_fresh": False,
            "stale_sources": [],
        }

    # Table-level freshness from existing ops check
    tables = {}
    try:
        from ..evals.conviction_accuracy import compute_ops_data_freshness
        tables = compute_ops_data_freshness()
    except Exception as exc:
        log.warning("compute_ops_data_freshness failed: %s", exc)
        tables = {"error": str(exc)}

    overall = len(stale_sources) == 0 and tables.get("overall_fresh", True)

    return {
        "ok": True,
        "ts_utc": now.isoformat(),
        "sources": sources,
        "tables": tables,
        "overall_fresh": overall,
        "stale_sources": stale_sources,
    }
