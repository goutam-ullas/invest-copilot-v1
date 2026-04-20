"""Phase 7.15a — `data_freshness` ghost-row reconciliation.

The `data_freshness` table accumulates rows for every symbol ever tracked by
any cron. When a symbol drops out of the active universe (removed from the
screener, no longer held by any user, coverage tier demoted), its
`data_freshness` rows stop refreshing but linger — silently dragging down
the per-source fresh_pct computation in `/health/freshness` and making the
dashboard report false-positive staleness.

This module provides a reusable cleanup helper that:
  1. Identifies "ghost" rows — symbols not in the active universe AND whose
     `last_refreshed` is older than N days.
  2. Deletes them (or returns a dry-run preview).

Active universe definition (union):
  - symbols in `screen_results` refreshed in the last 14 days, OR
  - symbols held by any user in `portfolio_positions` (qty > 0), OR
  - symbols in `coverage_universe` with a non-null coverage_tier.

Called by:
  - `scripts/reconcile_data_freshness.py` (ops CLI, one-shot or ad-hoc)
  - `job_reconcile_data_freshness_weekly` (scheduler, Sundays 02:00 UTC)
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

# Ghost-threshold: rows older than this count as candidates for deletion
# (combined with the active-universe check — both must be true).
_GHOST_AGE_DAYS = 14

# Screener-recency: only symbols seen in the screener within the last N days
# count as "actively tracked".
_SCREENER_RECENT_DAYS = 14


def _active_universe_symbols(conn) -> set[str]:
    """Return the union of symbols considered actively tracked.

    Resilient to missing tables (coverage_universe is optional) — any
    per-source lookup that raises is logged + skipped, so a fresh install
    or SQLite test DB doesn't break cleanup.
    """
    now = datetime.now(timezone.utc)
    recent = (now - timedelta(days=_SCREENER_RECENT_DAYS)).isoformat()
    active: set[str] = set()

    # 1. Screener results (last 14 days)
    try:
        rows = conn.execute(text("""
            SELECT DISTINCT symbol FROM screen_results
            WHERE run_ts >= :recent
        """), {"recent": recent}).fetchall()
        for r in rows:
            if r[0]:
                active.add(str(r[0]).upper())
    except Exception as e:
        log.debug("cleanup: screen_results lookup failed: %s", e)

    # 2. Held portfolio positions (any user, non-zero qty)
    try:
        rows = conn.execute(text("""
            SELECT DISTINCT symbol FROM portfolio_positions
            WHERE qty > 0
        """)).fetchall()
        for r in rows:
            if r[0]:
                active.add(str(r[0]).upper())
    except Exception as e:
        log.debug("cleanup: portfolio_positions lookup failed: %s", e)

    # 3. Coverage universe with a tier assignment
    try:
        rows = conn.execute(text("""
            SELECT DISTINCT symbol FROM coverage_universe
            WHERE coverage_tier IS NOT NULL
        """)).fetchall()
        for r in rows:
            if r[0]:
                active.add(str(r[0]).upper())
    except Exception as e:
        log.debug("cleanup: coverage_universe lookup failed: %s", e)

    return active


def identify_ghost_rows(conn, age_days: int = _GHOST_AGE_DAYS) -> list[dict]:
    """Return the list of ghost rows (symbol, source, last_refreshed) that
    would be deleted by `cleanup_ghost_rows`. Read-only.
    """
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=age_days)).isoformat()

    active = _active_universe_symbols(conn)

    # Fetch data_freshness rows older than cutoff; filter out active symbols
    # in Python (portable across SQLite/Postgres; avoids a big IN clause).
    try:
        rows = conn.execute(text("""
            SELECT symbol, source, region, last_refreshed
            FROM data_freshness
            WHERE last_refreshed IS NOT NULL
              AND last_refreshed < :cutoff
            ORDER BY last_refreshed ASC
        """), {"cutoff": cutoff}).fetchall()
    except Exception as e:
        log.warning("cleanup: data_freshness fetch failed: %s", e)
        return []

    ghosts: list[dict] = []
    for r in rows:
        sym = str(r[0]).upper() if r[0] else ""
        if not sym or sym in active:
            continue
        ghosts.append({
            "symbol": sym,
            "source": str(r[1]) if r[1] else "",
            "region": str(r[2]) if r[2] else "us",
            "last_refreshed": str(r[3]) if r[3] else None,
        })
    return ghosts


def cleanup_ghost_rows(
    conn,
    age_days: int = _GHOST_AGE_DAYS,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Delete ghost rows. Returns per-source counts + totals.

    Shape:
        {
          "ok": True,
          "dry_run": False,
          "active_universe_size": 123,
          "total_before": 4500,
          "ghosts_identified": 412,
          "per_source_before": {"price": 126, "technical": 115, ...},
          "per_source_ghosts": {"price": 58, "technical": 52, ...},
          "deleted": 412,
          "total_after": 4088,
        }
    """
    # Per-source totals BEFORE
    per_source_before: dict[str, int] = {}
    try:
        rows = conn.execute(text("""
            SELECT source, COUNT(*) FROM data_freshness GROUP BY source
        """)).fetchall()
        for r in rows:
            per_source_before[str(r[0])] = int(r[1])
    except Exception as e:
        log.warning("cleanup: per-source count failed: %s", e)

    total_before = sum(per_source_before.values())
    active = _active_universe_symbols(conn)
    ghosts = identify_ghost_rows(conn, age_days=age_days)

    per_source_ghosts: dict[str, int] = {}
    for g in ghosts:
        per_source_ghosts[g["source"]] = per_source_ghosts.get(g["source"], 0) + 1

    deleted = 0
    if not dry_run and ghosts:
        # Delete in batches of 500 to avoid a massive IN clause.
        batch_size = 500
        for i in range(0, len(ghosts), batch_size):
            batch = ghosts[i:i + batch_size]
            # Use parameterised composite-key DELETE
            for g in batch:
                try:
                    conn.execute(text("""
                        DELETE FROM data_freshness
                        WHERE symbol = :sym AND source = :src AND region = :region
                    """), {
                        "sym": g["symbol"],
                        "src": g["source"],
                        "region": g["region"],
                    })
                    deleted += 1
                except Exception as e:
                    log.warning("cleanup: delete failed for %s/%s: %s",
                                g["symbol"], g["source"], e)
        try:
            conn.commit()
        except Exception:
            pass

    # Phase 7.16f: piggyback expired `recently_researched` cleanup into the
    # same weekly sweep. Safe to call even when the main cleanup skipped
    # (dry_run=True) — we still delete expired universe rows because they're
    # definitely stale.
    expired_rr = 0
    if not dry_run:
        try:
            from .coverage_manager import cleanup_expired_recently_researched
            expired_rr = cleanup_expired_recently_researched(conn)
            try:
                conn.commit()
            except Exception:
                pass
        except Exception as e:
            log.warning("cleanup: expired recently_researched cleanup failed: %s", e)

    # Per-source totals AFTER
    total_after = total_before - deleted

    return {
        "ok": True,
        "dry_run": dry_run,
        "age_days": age_days,
        "active_universe_size": len(active),
        "total_before": total_before,
        "ghosts_identified": len(ghosts),
        "expired_recently_researched_deleted": expired_rr,
        "per_source_before": per_source_before,
        "per_source_ghosts": per_source_ghosts,
        "deleted": deleted,
        "total_after": total_after,
    }
