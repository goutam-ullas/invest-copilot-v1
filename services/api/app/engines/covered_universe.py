"""Phase 7.16 — Covered universe v2: single source of truth.

The "covered universe" is the set of symbols Dawo actively refreshes +
analyzes. Three disjoint sources:

  1. HELD — every symbol in any Pro user's portfolio. Unbounded: Pro users
     expect coverage on every stock they hold, regardless of count.

  2. OPPORTUNITIES — top-N deterministically-scored symbols from
     `universe_scores` (produced by `universe_scorer.py`). Capped per caller:
     analyst runs use N=50 (expensive LA calls); refresh orchestrator uses
     N=200 (cheap provider fetches).

  3. RECENTLY_RESEARCHED — symbols a Pro user clicked within the last 7d.
     Stored in `coverage_universe` with tier='recently_researched' +
     expires_at. Written by the on-demand research path (Phase 7.16f).

Every downstream consumer (nightly analyst, 15-min refresh orchestrator,
/dashboard, etc.) reads from one function to prevent the parallel-definition
drift that Phase 7.15 audit found.

Design notes:
  - Held is NEVER capped. If a Pro base grows to 5,000 held symbols the
    provider rate limit becomes the bottleneck, not the universe definition.
  - Opportunities are capped BY CALLER via `top_n` kwarg (or env). Inside
    this function we fetch the max (=200 default for refresh callers) and
    callers slice further if they want fewer.
  - `all` is sorted unique. Callers who need ordering by score should read
    `opportunities` which preserves score_composite DESC ordering.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# Default opportunity-set size for the refresh orchestrator.
# Phase 7.21c: lowered from 200 → 100. At current LA pipeline throughput
# the top-200 produced G10b FAIL (only 51/178 opps with fresh
# analyst_research); halving to 100 brings the covered universe from
# ~232 to ~155 distinct symbols and makes G10b achievable without
# requiring a throughput increase first. Override via env var if needed.
# Analyst runs use a smaller cap via their own env var — see
# analysis_eligibility.ANALYSIS_OPPORTUNITIES_TOP_N (50) for that path.
COVERED_UNIVERSE_REFRESH_OPPORTUNITIES_TOP_N = int(
    os.getenv("COVERED_UNIVERSE_REFRESH_OPPORTUNITIES_TOP_N", "100")
)


def get_covered_universe(
    region: str = "us",
    *,
    opportunities_top_n: int | None = None,
) -> dict[str, Any]:
    """Return the canonical covered-universe dict.

    Args:
        region: region code (defaults to 'us'; production is us-only today)
        opportunities_top_n: optional override for the opportunity set cap.
            When None, uses COVERED_UNIVERSE_REFRESH_OPPORTUNITIES_TOP_N (200).

    Returns:
        {
          "held": list[str],                 # Pro-held, unbounded, sorted
          "opportunities": list[str],        # top-N from universe_scores, ranked
          "recently_researched": list[str],  # Pro on-demand, TTL-filtered, sorted
          "all": list[str],                  # union, sorted
          "run_ts": str | None,              # latest universe_scores run_ts used
          "n_held": int,
          "n_opportunities": int,
          "n_recently_researched": int,
          "n_overlap_held_opps": int,        # for diagnostic display
        }

    Empty defaults on error — the scheduler must keep running even when one
    of the sub-queries fails.
    """
    top_n = opportunities_top_n if opportunities_top_n is not None else COVERED_UNIVERSE_REFRESH_OPPORTUNITIES_TOP_N

    held: set[str] = set()
    opportunities: list[str] = []
    recently_researched: set[str] = set()
    run_ts: str | None = None

    try:
        eng = get_engine()
    except Exception as e:
        log.exception("covered_universe: get_engine failed: %s", e)
        return _empty_result(top_n)

    with eng.connect() as conn:
        # ── Set 1: Pro user holdings ─────────────────────────────────────
        try:
            rows = conn.execute(text("""
                SELECT DISTINCT pp.symbol
                FROM portfolio_positions pp
                JOIN user_subscriptions us ON us.user_id = pp.user_id
                WHERE us.plan_tier = 'pro'
                  AND us.status IN ('active', 'trialing')
                  AND pp.symbol IS NOT NULL
                  AND pp.symbol <> ''
            """)).fetchall()
            held = {str(r[0]).upper() for r in rows if r[0]}
        except Exception as e:
            log.warning("covered_universe: held query failed: %s", e)

        # ── Set 2: Top-N from latest universe_scores run ─────────────────
        # Tolerate schema gaps (dev SQLite without universe_scores) — we
        # catch and log; the held + recently_researched sets are still useful.
        try:
            rows = conn.execute(text("""
                SELECT symbol, run_ts
                FROM universe_scores
                WHERE region = :region
                  AND run_ts = (
                      SELECT MAX(run_ts) FROM universe_scores
                      WHERE region = :region
                  )
                  AND symbol IS NOT NULL
                  AND symbol <> ''
                ORDER BY score_composite DESC NULLS LAST
                LIMIT :n
            """), {"region": region, "n": top_n}).fetchall()
            if rows:
                run_ts = str(rows[0][1]) if rows[0][1] is not None else None
                opportunities = [str(r[0]).upper() for r in rows if r[0]]
        except Exception as e:
            log.debug("covered_universe: universe_scores query failed: %s", e)

        # ── Set 2b: Smart multi-channel funnel (flag-gated, default OFF) ──
        # Widens + diversifies the opportunity set beyond the single factor-
        # score lens (screener top+contrarian tails, regulatory/alt-demand/
        # insider channels) with per-sector caps + a random holdout. Strictly
        # additive: unioned ahead of the legacy top so it never narrows
        # coverage. Production selection is unchanged until SMART_FUNNEL_ENABLED.
        # NB: read the cached daily snapshot — never run get_smart_candidates()
        # here. get_covered_universe() is on hot request paths
        # (analysis_eligibility etc.); calling the full funnel per request
        # re-scanned the universe and (when SMART_FUNNEL_HAIKU_ENABLED) re-
        # triaged ~400 symbols via Haiku on every request — a sustained spend
        # leak. The scheduler's daily job_candidate_channels_snapshot computes
        # the funnel once and persists it; here we just read those symbols.
        try:
            from .candidate_generator import SMART_FUNNEL_ENABLED, get_cached_smart_symbols
            if SMART_FUNNEL_ENABLED:
                smart = get_cached_smart_symbols(conn, region=region)
                if smart:
                    opportunities = list(dict.fromkeys(smart + opportunities))
                    log.info(
                        "covered_universe: smart funnel (cached snapshot) %d symbols unioned",
                        len(smart),
                    )
        except Exception as e:
            log.warning("covered_universe: smart funnel failed, using legacy opportunities: %s", e)

        # ── Set 3: Recently-researched (Pro on-demand, TTL-filtered) ─────
        try:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            now_clause = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
            rows = conn.execute(text(f"""
                SELECT DISTINCT symbol
                FROM coverage_universe
                WHERE tier = 'recently_researched'
                  AND region = :region
                  AND expires_at IS NOT NULL
                  AND expires_at > {now_clause}
                  AND removed_at IS NULL
            """), {"region": region}).fetchall()
            recently_researched = {str(r[0]).upper() for r in rows if r[0]}
        except Exception as e:
            # coverage_universe may not have the `expires_at` column yet
            # (pre-7.16f schema) or may not exist in test DBs. Degrade silently.
            log.debug("covered_universe: recently_researched query failed: %s", e)

        # ── Phase 7.18f: soft-exclude retired symbols ─────────────────────
        # A symbol is treated as retired iff it has consecutive_failures >= 10
        # on BOTH critical sources (market_price_daily AND consensus_estimates)
        # AND last_refreshed is NULL OR > 30d ago. Heuristic for delisted /
        # acquired tickers that will never refresh.
        # User intent overrides: held symbols are NEVER excluded.
        retired_set: set[str] = set()
        try:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            cutoff_clause = (
                "datetime('now', '-30 days')" if is_sqlite
                else "now() - interval '30 days'"
            )
            # Phase 7.18 — `data_freshness.source` uses short names
            # (`price`, `consensus`, ...), not source-table names.
            rows = conn.execute(text(f"""
                SELECT symbol FROM data_freshness
                WHERE region = :region
                  AND source IN ('price', 'consensus')
                  AND consecutive_failures >= 10
                  AND (last_refreshed IS NULL OR last_refreshed < {cutoff_clause})
                GROUP BY symbol
                HAVING COUNT(*) >= 2
            """), {"region": region}).fetchall()
            retired_set = {str(r[0]).upper() for r in rows if r[0]}
        except Exception as e:
            # data_freshness may lack consecutive_failures column on
            # pre-Phase-7.17c installs. Degrade silently.
            log.debug("covered_universe: retired-exclude query failed: %s", e)

    # Apply retired exclusion ONLY to opportunities + recently_researched.
    # Held overrides — if a Pro user is holding the symbol, keep it.
    excluded_from_opps = retired_set & set(opportunities)
    opportunities = [s for s in opportunities if s not in retired_set]
    excluded_from_rr = retired_set & recently_researched
    recently_researched = recently_researched - retired_set

    opp_set = set(opportunities)
    all_syms = held | opp_set | recently_researched

    return {
        "held": sorted(held),
        "opportunities": opportunities,  # preserve score-DESC order
        "recently_researched": sorted(recently_researched),
        "all": sorted(all_syms),
        "run_ts": run_ts,
        "n_held": len(held),
        "n_opportunities": len(opp_set),
        "n_recently_researched": len(recently_researched),
        "n_overlap_held_opps": len(held & opp_set),
        # Phase 7.18f diagnostic — non-zero indicates the symbol_lifecycle
        # heuristic is excluding apparently-dead tickers from refresh.
        "n_retired_excluded": len(excluded_from_opps | excluded_from_rr),
    }


def _empty_result(top_n: int) -> dict[str, Any]:
    return {
        "held": [],
        "opportunities": [],
        "recently_researched": [],
        "all": [],
        "run_ts": None,
        "n_held": 0,
        "n_opportunities": 0,
        "n_recently_researched": 0,
        "n_overlap_held_opps": 0,
        "n_retired_excluded": 0,
    }
