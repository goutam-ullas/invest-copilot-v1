# app/engines/analysis_eligibility.py
"""
Analysis Eligibility — single source of truth for which symbols get
full Lead Analyst analysis.

Eligible symbols = Pro user holdings UNION Top N screener symbols.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

ANALYSIS_ELIGIBLE_TOP_N = int(os.getenv("ANALYSIS_ELIGIBLE_TOP_N", "500"))


def get_analysis_eligible_symbols(
    region: str = "us",
    top_n: int | None = None,
) -> set[str]:
    """
    Return the set of symbols eligible for full Lead Analyst analysis.

    Union of:
      1. All holdings of Pro/Investor users (active subscriptions)
      2. Top N symbols by universe_scores.score_composite DESC

    N defaults to env var ANALYSIS_ELIGIBLE_TOP_N (default 500).
    """
    top_n = top_n or ANALYSIS_ELIGIBLE_TOP_N
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # ── Set 1: Pro user holdings ──────────────────────────────
            pro_rows = conn.execute(text("""
                SELECT DISTINCT pp.symbol
                FROM portfolio_positions pp
                JOIN user_subscriptions us ON us.user_id = pp.user_id
                WHERE us.plan_tier IN ('pro', 'investor')
                  AND us.status = 'active'
                  AND pp.symbol IS NOT NULL
            """)).fetchall()

            # ── Set 2: Top N by composite score ──────────────────────
            univ_rows = conn.execute(text("""
                SELECT symbol FROM universe_scores
                WHERE region = :region
                  AND run_ts = (
                      SELECT MAX(run_ts) FROM universe_scores
                      WHERE region = :region
                  )
                ORDER BY score_composite DESC NULLS LAST
                LIMIT :top_n
            """), {"region": region, "top_n": top_n}).fetchall()

            result = {r[0] for r in pro_rows} | {r[0] for r in univ_rows}
            log.info(
                "analysis_eligibility: %d eligible symbols "
                "(%d pro_holdings + %d top_%d_screener, %d overlap)",
                len(result), len(pro_rows), len(univ_rows), top_n,
                len(pro_rows) + len(univ_rows) - len(result),
            )
            return result

    except Exception as e:
        log.exception("get_analysis_eligible_symbols failed: %s", e)
        return set()


def get_symbols_needing_analysis(region: str = "us") -> list[str]:
    """
    Return eligible symbols that do NOT have fresh Lead Analyst analysis.

    Uses is_fresh(sym, "lead_analyst") to filter. Returns sorted list
    for deterministic ordering.
    """
    from .symbol_priority import is_fresh

    eligible = get_analysis_eligible_symbols(region=region)
    if not eligible:
        return []

    stale = sorted(
        sym for sym in eligible
        if not is_fresh(sym, "lead_analyst", region=region)
    )

    log.info(
        "analysis_eligibility: %d symbols need analysis (%d eligible, %d fresh)",
        len(stale), len(eligible), len(eligible) - len(stale),
    )
    return stale
