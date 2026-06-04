"""Earnings revision breadth per sector.

Computes what percentage of analyst estimates were revised up vs down
over the last 90 days, grouped by sector. A key institutional signal
for sector momentum that's independent of price action.

Uses consensus_estimates (multiple fetched_at snapshots per symbol)
joined to company_profiles (sector classification).
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


def compute_revision_breadth(conn, lookback_days: int = 60) -> dict[str, dict[str, Any]]:
    """Per-sector revision breadth over the last N days.

    For each symbol:
      1. Get the latest eps_est_mean for the nearest forward period
      2. Get the eps_est_mean from ~lookback_days ago for the same period
      3. Compare: revised up, revised down, or flat (±1% threshold)

    Returns::

        {
            "Technology": {
                "pct_up": 62.0,
                "pct_down": 25.0,
                "pct_flat": 13.0,
                "net": 37.0,
                "sample_size": 40,
            },
            ...
        }
    """
    try:
        rows = conn.execute(text("""
            WITH latest AS (
                SELECT DISTINCT ON (c.symbol)
                    c.symbol, c.eps_est_mean, c.period_end, cp.sector
                FROM consensus_estimates c
                JOIN company_profiles cp ON c.symbol = cp.symbol
                WHERE c.eps_est_mean IS NOT NULL
                  AND c.period_end::date > CURRENT_DATE
                  AND cp.sector IS NOT NULL
                ORDER BY c.symbol, c.fetched_at DESC
            ),
            older AS (
                SELECT DISTINCT ON (c.symbol, c.period_end)
                    c.symbol, c.eps_est_mean, c.period_end
                FROM consensus_estimates c
                WHERE c.eps_est_mean IS NOT NULL
                  AND c.fetched_at < CURRENT_TIMESTAMP - MAKE_INTERVAL(days => :days)
                ORDER BY c.symbol, c.period_end, c.fetched_at DESC
            )
            SELECT
                l.sector,
                l.symbol,
                l.eps_est_mean AS latest_eps,
                o.eps_est_mean AS older_eps
            FROM latest l
            LEFT JOIN older o ON l.symbol = o.symbol AND l.period_end = o.period_end
            WHERE o.eps_est_mean IS NOT NULL
        """), {"days": lookback_days}).fetchall()
    except Exception as e:
        log.warning("revision_breadth: query failed: %s", e)
        return {}

    # Aggregate by sector
    by_sector: dict[str, dict[str, int]] = {}
    for sector, symbol, latest, older in rows:
        if not sector or older is None or older == 0:
            continue
        change_pct = (float(latest) - float(older)) / abs(float(older))
        bucket = by_sector.setdefault(sector, {"up": 0, "down": 0, "flat": 0})
        if change_pct > 0.01:
            bucket["up"] += 1
        elif change_pct < -0.01:
            bucket["down"] += 1
        else:
            bucket["flat"] += 1

    out: dict[str, dict[str, Any]] = {}
    for sector, counts in by_sector.items():
        total = counts["up"] + counts["down"] + counts["flat"]
        if total == 0:
            continue
        out[sector] = {
            "pct_up": round(counts["up"] / total * 100, 1),
            "pct_down": round(counts["down"] / total * 100, 1),
            "pct_flat": round(counts["flat"] / total * 100, 1),
            "net": round((counts["up"] - counts["down"]) / total * 100, 1),
            "sample_size": total,
        }
    return out
