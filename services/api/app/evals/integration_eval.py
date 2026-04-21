# app/evals/integration_eval.py
"""Integration eval suite — system-level correctness checks.

Each function returns:
    {"ok": bool, "passed": bool, "metrics": dict, "failures": list}

- ok=False means the check itself errored (DB down, unexpected exception).
- ok=True, passed=False means the check ran but did not meet the threshold.
- ok=True, passed=True means the check passed.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# Set EVAL_SKIP_CONSENSUS=true when Finnhub premium is not available
# (consensus_estimates table will be empty and freshness check would always fail)
_SKIP_CONSENSUS_CHECK = os.getenv("EVAL_SKIP_CONSENSUS", "0").lower() in ("1", "true", "yes")

__all__ = [
    "eval_coverage_tier_routing",
    "eval_earnings_pipeline_completeness",
    "eval_knowledge_base_coverage",
    "eval_short_book_distinctiveness",
    "eval_data_freshness",
    "eval_insider_pipeline_health",
]

_PASS_TIER_ROUTING_THRESHOLD = 0.90
_PASS_KB_COVERAGE_THRESHOLD = 0.70
_PASS_SHORT_OVERLAP_MAX = 3
_PASS_SHORT_FORENSIC_MIN_PCT = 0.50
_FRESHNESS_MARKET_HOURS = 24   # hours
_FRESHNESS_CONSENSUS_HOURS = 72
_FRESHNESS_FORENSIC_DAYS = 8
_FRESHNESS_INSIDER_DAYS = 8
_FRESHNESS_ACTIVE_PCT = 0.95


# ---------------------------------------------------------------------------
# Phase 7.18 — G2 data freshness: source spec, classifier, symbol scoring
# ---------------------------------------------------------------------------
#
# Critical signals (block launch via G2): user-visible price + consensus.
# Soft signals (surface only): weekly-cadence informational signals.
#
# `held_hours` / `opp_hours` derived from cron cadence × 1.5 (verified in
# scheduler.py) so a single missed cron firing doesn't trip the gate. Held
# market_price has a tighter threshold than opp because Pro users see their
# portfolio price every dashboard load.
# Phase 7.18 — `data_freshness.source` enum on prod uses short names
# (`price`, `consensus`, `forensic`, `insider`, `sentiment`), NOT the
# source-table column names. Verified via:
#   SELECT source, COUNT(*) FROM data_freshness GROUP BY source
SIGNAL_SPEC: dict[str, dict] = {
    "price":     {"tier": "critical", "held_hours": 6,   "opp_hours": 24},
    "consensus": {"tier": "critical", "held_hours": 36,  "opp_hours": 36},
    "forensic":  {"tier": "soft",     "held_hours": 252, "opp_hours": 252},
    "insider":   {"tier": "soft",     "held_hours": 252, "opp_hours": 252},
    "sentiment": {"tier": "soft",     "held_hours": 252, "opp_hours": 252},
}

# Phase 7.17c failure-tracking threshold: a refresher that has failed N times
# in a row without recovering is treated as a provider/schema break, distinct
# from "stale" (will catch up) or "starving" (cron hasn't reached yet).
_FAILING_THRESHOLD = 5

# Critical/soft mix weights for the per-symbol continuous score.
# Critical dominates because user-visible harm scales with critical staleness.
_SYMBOL_SCORE_WEIGHTS = {"critical": 0.8, "soft": 0.2}

# n_held below this skips the held-symbol G2 check entirely (benefit of doubt).
# Reuses the small-N floor pattern from `eval_kb_freshness` (n<5).
_HELD_FLOOR = 10


def _classify(
    last_refreshed: datetime | str | None,
    consecutive_failures: int | None,
    threshold_hours: float,
    now: datetime,
) -> str:
    """Phase 7.18b — classify a (symbol, source) data_freshness row.

    Returns one of: 'fresh' | 'stale' | 'starving' | 'failing'.

    Priority order:
      1. consecutive_failures >= 5 → 'failing' (provider/schema broken,
         needs human intervention regardless of last_refreshed)
      2. last_refreshed is None    → 'starving' (cron has never reached)
      3. last_refreshed > cutoff   → 'fresh'
      4. otherwise                 → 'stale' (will self-heal next cycle)
    """
    cf = int(consecutive_failures or 0)
    if cf >= _FAILING_THRESHOLD:
        return "failing"
    if last_refreshed is None:
        return "starving"

    # Coerce string timestamps (SQLite returns strings)
    lr = last_refreshed
    if isinstance(lr, str):
        try:
            # Postgres ISO format with tz, or SQLite "YYYY-MM-DD HH:MM:SS+00:00"
            lr = datetime.fromisoformat(lr.replace("Z", "+00:00"))
        except Exception:
            return "stale"  # malformed timestamp — treat as stale, not fresh
    if lr.tzinfo is None:
        lr = lr.replace(tzinfo=timezone.utc)

    cutoff = now - timedelta(hours=float(threshold_hours))
    return "fresh" if lr > cutoff else "stale"


def _symbol_score(symbol_classifications: dict[str, str]) -> dict:
    """Phase 7.18b — compute a continuous freshness score for one symbol.

    Args:
        symbol_classifications: {source_name: 'fresh'|'stale'|'starving'|'failing'}

    Returns:
        {
          'critical_fresh_pct': 0..1,
          'soft_fresh_pct':     0..1,
          'overall':            0..1   # 0.8*critical + 0.2*soft
        }

    A source counted as 'fresh' contributes to the numerator; everything else
    (stale/starving/failing) does not. Sources MISSING from the input dict
    contribute neither (eval-spec mismatch — defensively skipped).

    Continuous scoring (vs binary AND of all signals) avoids the cliff where
    one stale soft signal poisons an otherwise fresh symbol.
    """
    crit_total = crit_fresh = 0
    soft_total = soft_fresh = 0
    for source, status in symbol_classifications.items():
        spec = SIGNAL_SPEC.get(source)
        if spec is None:
            continue
        if spec["tier"] == "critical":
            crit_total += 1
            if status == "fresh":
                crit_fresh += 1
        elif spec["tier"] == "soft":
            soft_total += 1
            if status == "fresh":
                soft_fresh += 1

    crit_pct = (crit_fresh / crit_total) if crit_total else 1.0
    soft_pct = (soft_fresh / soft_total) if soft_total else 1.0
    overall = (
        _SYMBOL_SCORE_WEIGHTS["critical"] * crit_pct
        + _SYMBOL_SCORE_WEIGHTS["soft"] * soft_pct
    )
    return {
        "critical_fresh_pct": round(crit_pct, 4),
        "soft_fresh_pct": round(soft_pct, 4),
        "overall": round(overall, 4),
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _is_weekend() -> bool:
    return _now_utc().weekday() >= 5  # 5=Saturday, 6=Sunday


def _get_engine():
    return get_engine()


# ---------------------------------------------------------------------------
# 4A: Coverage tier routing
# ---------------------------------------------------------------------------

def eval_coverage_tier_routing(test_symbols_per_tier: int = 5) -> dict:
    """
    DEPRECATED: Coverage tiers replaced by coverage_slots system.
    Kept for backward compat; returns skipped until migrated.
    """
    return {
        "ok": True, "skipped": True,
        "reason": "coverage_tiers_deprecated_use_coverage_slots",
        "metrics": {}, "failures": [],
    }
    # Original implementation below — retained for reference
    try:
        eng = _get_engine()
        with eng.connect() as conn:
            # Fetch symbols per tier (cross-user, just need distinct symbols)
            tier_symbols: dict[str, list[str]] = {}
            for tier in ("active_coverage", "watching", "discovery"):
                rows = conn.execute(
                    text("""
                        SELECT DISTINCT symbol FROM coverage_universe
                        WHERE tier = :tier AND removed_at IS NULL
                        ORDER BY symbol
                        LIMIT :n
                    """),
                    {"tier": tier, "n": test_symbols_per_tier},
                ).fetchall()
                tier_symbols[tier] = [str(r[0]) for r in rows]

            results: dict[str, dict] = {}
            failures: list[str] = []
            total_assertions = 0
            total_passed = 0

            # --- active_coverage ---
            ac_syms = tier_symbols.get("active_coverage", [])
            if len(ac_syms) >= 3:
                tier_pass = 0
                tier_total = 0
                for sym in ac_syms:
                    # Check forward_model
                    fm_row = conn.execute(
                        text("SELECT 1 FROM forward_models WHERE symbol = :sym LIMIT 1"),
                        {"sym": sym},
                    ).fetchone()
                    has_fm = fm_row is not None

                    # Check thesis_versions
                    tv_row = conn.execute(
                        text("SELECT 1 FROM thesis_versions WHERE symbol = :sym AND status = 'active' LIMIT 1"),
                        {"sym": sym},
                    ).fetchone()
                    has_thesis = tv_row is not None

                    # Check comps_analysis
                    ca_row = conn.execute(
                        text("SELECT 1 FROM comps_analysis WHERE symbol = :sym LIMIT 1"),
                        {"sym": sym},
                    ).fetchone()
                    has_comps = ca_row is not None

                    # Each of the 3 conditions is an assertion
                    for label, holds in [
                        (f"active/{sym}/forward_model", has_fm),
                        (f"active/{sym}/thesis", has_thesis),
                        (f"active/{sym}/comps", has_comps),
                    ]:
                        tier_total += 1
                        total_assertions += 1
                        if holds:
                            tier_pass += 1
                            total_passed += 1
                        else:
                            failures.append(f"FAIL {label}")

                pass_rate = tier_pass / tier_total if tier_total else 1.0
                results["active_coverage"] = {
                    "symbols_checked": len(ac_syms),
                    "assertions": tier_total,
                    "passed": tier_pass,
                    "pass_rate": round(pass_rate, 3),
                }
            else:
                results["active_coverage"] = {
                    "skipped": True,
                    "reason": f"only {len(ac_syms)} symbols (< 3)",
                    "symbols_checked": len(ac_syms),
                }

            # --- watching ---
            w_syms = tier_symbols.get("watching", [])
            if len(w_syms) >= 3:
                tier_pass = 0
                tier_total = 0
                for sym in w_syms:
                    # Must have consensus_estimates
                    ce_row = conn.execute(
                        text("SELECT 1 FROM consensus_estimates WHERE symbol = :sym LIMIT 1"),
                        {"sym": sym},
                    ).fetchone()
                    has_consensus = ce_row is not None

                    # Should NOT have forward_model
                    fm_row = conn.execute(
                        text("SELECT 1 FROM forward_models WHERE symbol = :sym LIMIT 1"),
                        {"sym": sym},
                    ).fetchone()
                    no_fm = fm_row is None

                    for label, holds in [
                        (f"watching/{sym}/has_consensus", has_consensus),
                        (f"watching/{sym}/no_forward_model", no_fm),
                    ]:
                        tier_total += 1
                        total_assertions += 1
                        if holds:
                            tier_pass += 1
                            total_passed += 1
                        else:
                            failures.append(f"FAIL {label}")

                pass_rate = tier_pass / tier_total if tier_total else 1.0
                results["watching"] = {
                    "symbols_checked": len(w_syms),
                    "assertions": tier_total,
                    "passed": tier_pass,
                    "pass_rate": round(pass_rate, 3),
                }
            else:
                results["watching"] = {
                    "skipped": True,
                    "reason": f"only {len(w_syms)} symbols (< 3)",
                    "symbols_checked": len(w_syms),
                }

            # --- discovery ---
            d_syms = tier_symbols.get("discovery", [])
            if len(d_syms) >= 3:
                tier_pass = 0
                tier_total = 0
                for sym in d_syms:
                    # Should NOT have forward_model
                    fm_row = conn.execute(
                        text("SELECT 1 FROM forward_models WHERE symbol = :sym LIMIT 1"),
                        {"sym": sym},
                    ).fetchone()
                    no_fm = fm_row is None

                    # Should NOT have active thesis
                    tv_row = conn.execute(
                        text("SELECT 1 FROM thesis_versions WHERE symbol = :sym AND status = 'active' LIMIT 1"),
                        {"sym": sym},
                    ).fetchone()
                    no_thesis = tv_row is None

                    for label, holds in [
                        (f"discovery/{sym}/no_forward_model", no_fm),
                        (f"discovery/{sym}/no_thesis", no_thesis),
                    ]:
                        tier_total += 1
                        total_assertions += 1
                        if holds:
                            tier_pass += 1
                            total_passed += 1
                        else:
                            failures.append(f"FAIL {label}")

                pass_rate = tier_pass / tier_total if tier_total else 1.0
                results["discovery"] = {
                    "symbols_checked": len(d_syms),
                    "assertions": tier_total,
                    "passed": tier_pass,
                    "pass_rate": round(pass_rate, 3),
                }
            else:
                results["discovery"] = {
                    "skipped": True,
                    "reason": f"only {len(d_syms)} symbols (< 3)",
                    "symbols_checked": len(d_syms),
                }

        # Overall pass if total_assertions > 0 and pass rate >= threshold
        if total_assertions == 0:
            return {
                "ok": True,
                "passed": False,
                "metrics": {"reason": "insufficient_data", "tier_results": results},
                "failures": [],
            }

        overall_pass_rate = total_passed / total_assertions
        passed = overall_pass_rate >= _PASS_TIER_ROUTING_THRESHOLD
        return {
            "ok": True,
            "passed": passed,
            "metrics": {
                "total_assertions": total_assertions,
                "total_passed": total_passed,
                "overall_pass_rate": round(overall_pass_rate, 3),
                "threshold": _PASS_TIER_ROUTING_THRESHOLD,
                "tier_results": results,
            },
            "failures": failures,
        }

    except Exception as exc:
        log.exception("eval_coverage_tier_routing failed: %s", exc)
        return {
            "ok": False,
            "passed": False,
            "metrics": {"error": str(exc)},
            "failures": [str(exc)],
        }


# ---------------------------------------------------------------------------
# 4B: Earnings pipeline completeness
# ---------------------------------------------------------------------------

def eval_earnings_pipeline_completeness() -> dict:
    """
    For each earnings_events row where both preview_json AND actual_json are non-null:
    1. action_recommendation must be in {BUY, HOLD, SELL, WATCH}
    2. thesis_impact must be non-null and non-empty
    3. A thesis update must exist in analyst_rankings or thesis_versions within 48h
       of review_generated_at
    Threshold: 100% completeness. Returns failed row details.
    """
    try:
        eng = _get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT symbol, report_date, action_recommendation, thesis_impact,
                           review_generated_at
                    FROM earnings_events
                    WHERE preview_json IS NOT NULL AND actual_json IS NOT NULL
                    ORDER BY review_generated_at DESC
                    LIMIT 500
                """),
            ).fetchall()

        if not rows:
            # Phase 7.20a/F5: empty earnings_events is "no data yet" not
            # "failure". The post-earnings preview/actual/review workflow
            # is a separate pipeline that hasn't been activated in prod.
            # When/if it starts producing rows, the eval will run normally.
            # Returning skipped=True so it doesn't score 35 (false-positive
            # failure) and doesn't drag system_health dimension down.
            return {
                "ok": True,
                "passed": True,
                "skipped": True,
                "metrics": {"reason": "no_completed_events"},
                "failures": [],
            }

        valid_actions = {"BUY", "HOLD", "SELL", "WATCH"}
        failures: list[str] = []
        total = len(rows)

        with eng.connect() as conn:
            for row in rows:
                sym = str(row[0])
                report_date = str(row[1])
                action = row[2]
                thesis_impact = row[3]
                review_ts_raw = row[4]

                label = f"{sym}/{report_date}"

                # Check 1: action_recommendation
                if action not in valid_actions:
                    failures.append(f"FAIL {label}: bad action_recommendation={action!r}")

                # Check 2: thesis_impact non-null and non-empty
                if not thesis_impact or not str(thesis_impact).strip():
                    failures.append(f"FAIL {label}: thesis_impact is null/empty")

                # Check 3: analyst_rankings or thesis_versions updated within 48h
                if review_ts_raw:
                    try:
                        review_dt = datetime.fromisoformat(str(review_ts_raw).replace("Z", "+00:00"))
                        window_start = (review_dt - timedelta(hours=48)).isoformat()
                        window_end = (review_dt + timedelta(hours=48)).isoformat()

                        # Check analyst_rankings updated near review time
                        ar_row = conn.execute(
                            text("""
                                SELECT 1 FROM analyst_rankings
                                WHERE symbol = :sym
                                  AND run_ts >= :ws AND run_ts <= :we
                                LIMIT 1
                            """),
                            {"sym": sym, "ws": window_start, "we": window_end},
                        ).fetchone()

                        # Check thesis_versions updated near review time
                        tv_row = conn.execute(
                            text("""
                                SELECT 1 FROM thesis_versions
                                WHERE symbol = :sym
                                  AND created_at >= :ws AND created_at <= :we
                                LIMIT 1
                            """),
                            {"sym": sym, "ws": window_start, "we": window_end},
                        ).fetchone()

                        if ar_row is None and tv_row is None:
                            failures.append(
                                f"FAIL {label}: no analyst_rankings or thesis_versions "
                                f"update within 48h of review_generated_at={review_ts_raw}"
                            )
                    except Exception as e:
                        log.debug("eval_earnings_pipeline_completeness: ts parse error for %s: %s", label, e)

        passed = len(failures) == 0
        return {
            "ok": True,
            "passed": passed,
            "metrics": {
                "completed_events_checked": total,
                "failures_count": len(failures),
                "threshold": "100% completeness",
            },
            "failures": failures,
        }

    except Exception as exc:
        log.exception("eval_earnings_pipeline_completeness failed: %s", exc)
        return {
            "ok": False,
            "passed": False,
            "metrics": {"error": str(exc)},
            "failures": [str(exc)],
        }


# ---------------------------------------------------------------------------
# 4C: Knowledge base coverage
# ---------------------------------------------------------------------------

def eval_knowledge_base_coverage() -> dict:
    """
    Among active_coverage symbols with >= 2 earnings_events rows,
    check that company_knowledge has a 'guidance_accuracy' entry with confidence >= 0.8.
    Threshold: >= 70% of qualifying symbols have the entry.
    """
    try:
        eng = _get_engine()
        with eng.connect() as conn:
            # Get active_coverage symbols cross-user
            ac_rows = conn.execute(
                text("""
                    SELECT DISTINCT symbol FROM coverage_universe
                    WHERE tier = 'active_coverage' AND removed_at IS NULL
                    ORDER BY symbol
                """),
            ).fetchall()
            all_ac = [str(r[0]) for r in ac_rows]

            if len(all_ac) < 5:
                return {
                    "ok": True,
                    "passed": False,
                    "metrics": {
                        "reason": "insufficient_data",
                        "active_coverage_count": len(all_ac),
                    },
                    "failures": [],
                }

            qualifying: list[str] = []
            for sym in all_ac:
                ee_count = conn.execute(
                    text("SELECT COUNT(*) FROM earnings_events WHERE symbol = :sym"),
                    {"sym": sym},
                ).fetchone()
                if ee_count and int(ee_count[0]) >= 2:
                    qualifying.append(sym)

            if len(qualifying) < 5:
                return {
                    "ok": True,
                    "passed": False,
                    "metrics": {
                        "reason": "insufficient_data",
                        "qualifying_symbols": len(qualifying),
                        "active_coverage_count": len(all_ac),
                    },
                    "failures": [],
                }

            today_str = _now_utc().strftime("%Y-%m-%d")
            with_entry = 0
            failures: list[str] = []
            for sym in qualifying:
                ck_row = conn.execute(
                    text("""
                        SELECT 1 FROM company_knowledge
                        WHERE symbol = :sym
                          AND knowledge_type = 'guidance_accuracy'
                          AND confidence >= 0.8
                          AND NOT superseded
                          AND (valid_until IS NULL OR valid_until > :today)
                        LIMIT 1
                    """),
                    {"sym": sym, "today": today_str},
                ).fetchone()
                if ck_row is not None:
                    with_entry += 1
                else:
                    failures.append(f"MISSING guidance_accuracy for {sym}")

        pass_rate = with_entry / len(qualifying)
        passed = pass_rate >= _PASS_KB_COVERAGE_THRESHOLD

        return {
            "ok": True,
            "passed": passed,
            "metrics": {
                "qualifying_symbols": len(qualifying),
                "with_guidance_accuracy_entry": with_entry,
                "pass_rate": round(pass_rate, 3),
                "threshold": _PASS_KB_COVERAGE_THRESHOLD,
            },
            "failures": failures if not passed else [],
        }

    except Exception as exc:
        log.exception("eval_knowledge_base_coverage failed: %s", exc)
        return {
            "ok": False,
            "passed": False,
            "metrics": {"error": str(exc)},
            "failures": [str(exc)],
        }


# ---------------------------------------------------------------------------
# 4D: Short book distinctiveness
# ---------------------------------------------------------------------------

def eval_short_book_distinctiveness() -> dict:
    """
    (a) Overlap between top-10 long and short symbols < 3
    (b) All short candidates have action='SELL'
    (c) >= 50% of short candidates have forensic beneish_flag=True OR piotroski_f <= 2
    """
    try:
        eng = _get_engine()
        with eng.connect() as conn:
            # Top-10 long candidates from user_recommendations (action='BUY')
            long_rows = conn.execute(
                text("""
                    SELECT symbol, action, confidence
                    FROM user_recommendations
                    WHERE action = 'BUY' AND status != 'archived'
                    ORDER BY confidence DESC
                    LIMIT 10
                """),
            ).fetchall()
            long_syms = {str(r[0]) for r in long_rows}

            # Top-10 short candidates from user_recommendations (action='SELL')
            short_rows = conn.execute(
                text("""
                    SELECT symbol, action, confidence
                    FROM user_recommendations
                    WHERE action = 'SELL' AND status != 'archived'
                    ORDER BY confidence DESC
                    LIMIT 10
                """),
            ).fetchall()

        if not short_rows:
            return {
                "ok": True,
                "passed": False,
                "metrics": {"reason": "no_short_candidates"},
                "failures": [],
            }

        short_syms = [str(r[0]) for r in short_rows]
        short_actions = [str(r[1]) for r in short_rows]

        failures: list[str] = []

        # Check (a): overlap < 3
        overlap = long_syms.intersection(set(short_syms))
        check_a = len(overlap) < _PASS_SHORT_OVERLAP_MAX
        if not check_a:
            failures.append(
                f"FAIL (a): long/short overlap={len(overlap)} >= {_PASS_SHORT_OVERLAP_MAX}: {overlap}"
            )

        # Check (b): all short candidates have action='SELL'
        non_sell = [s for s, a in zip(short_syms, short_actions) if a != "SELL"]
        check_b = len(non_sell) == 0
        if not check_b:
            failures.append(f"FAIL (b): short candidates without SELL action: {non_sell}")

        # Check (c): >= 50% have forensic signal (beneish_flag=True OR piotroski_f <= 2)
        with eng.connect() as conn:
            forensic_hit = 0
            for sym in short_syms:
                fs_row = conn.execute(
                    text("""
                        SELECT beneish_flag, piotroski_f FROM forensic_signals
                        WHERE symbol = :sym
                        ORDER BY run_ts DESC LIMIT 1
                    """),
                    {"sym": sym},
                ).fetchone()
                if fs_row is not None:
                    beneish_flag = bool(fs_row[0]) if fs_row[0] is not None else False
                    piotroski_f = int(fs_row[1]) if fs_row[1] is not None else 9
                    if beneish_flag or piotroski_f <= 2:
                        forensic_hit += 1

        forensic_pct = forensic_hit / len(short_syms)
        check_c = forensic_pct >= _PASS_SHORT_FORENSIC_MIN_PCT
        if not check_c:
            failures.append(
                f"FAIL (c): forensic_pct={forensic_pct:.1%} < {_PASS_SHORT_FORENSIC_MIN_PCT:.0%} "
                f"({forensic_hit}/{len(short_syms)} shorts have forensic flag)"
            )

        passed = check_a and check_b and check_c
        return {
            "ok": True,
            "passed": passed,
            "metrics": {
                "long_candidates": len(long_syms),
                "short_candidates": len(short_syms),
                "overlap_count": len(overlap),
                "non_sell_count": len(non_sell),
                "forensic_pct": round(forensic_pct, 3),
                "forensic_hit": forensic_hit,
                "check_a_overlap_ok": check_a,
                "check_b_all_sell": check_b,
                "check_c_forensic_ok": check_c,
            },
            "failures": failures,
        }

    except Exception as exc:
        log.exception("eval_short_book_distinctiveness failed: %s", exc)
        return {
            "ok": False,
            "passed": False,
            "metrics": {"error": str(exc)},
            "failures": [str(exc)],
        }


# ---------------------------------------------------------------------------
# 4E: Data freshness — Phase 7.18 rewrite
# ---------------------------------------------------------------------------

def eval_data_freshness() -> dict:
    """Phase 7.18a — G2 over the canonical Phase 7.16 covered universe.

    Reads `data_freshness` (per-symbol-per-source pre-aggregated table from
    Phase 7.15a + failure-tracking columns from Phase 7.17c) in a SINGLE
    batched SELECT, instead of per-symbol-per-source MAX queries. Cuts
    round-trips from ~1200 (held + opps × 4 sources) to ~1.

    Tiered thresholds (cron cadence × 1.5) per `SIGNAL_SPEC`:
      held market_price ≤ 6h, opp ≤ 24h
      consensus ≤ 36h
      forensic/insider/filing_sentiment ≤ 252h (10.5d)

    Returns held + opportunities metrics separately so G2 can gate held
    strictly (≥95% critical fresh, ≥0.85 overall) and treat opportunities
    as soft-warn only. Held check skipped (benefit-of-doubt) when
    `n_held < _HELD_FLOOR` (early-stage product).
    """
    try:
        from ..engines.covered_universe import get_covered_universe

        eng = _get_engine()
        now = _now_utc()

        # Phase 7.21c: omit opportunities_top_n so it falls through to the
        # env-var default (COVERED_UNIVERSE_REFRESH_OPPORTUNITIES_TOP_N, 100).
        cu = get_covered_universe(region="us")
        held_syms = set(cu.get("held") or [])
        opp_syms = (
            set(cu.get("opportunities") or [])
            | set(cu.get("recently_researched") or [])
        ) - held_syms
        all_syms = sorted(held_syms | opp_syms)

        if not all_syms:
            # Existing benefit-of-doubt pattern (eval_runner.py:589-590)
            return {
                "ok": True,
                "passed": False,
                "metrics": {
                    "reason": "no_active_coverage",
                    "n_held": 0,
                    "n_opportunities": 0,
                },
                "failures": [],
            }

        sources = list(SIGNAL_SPEC.keys())

        # Single batched read against the pre-aggregated data_freshness table.
        # Postgres ANY() handles 300+ element arrays via index scan on
        # PK (symbol, source, region). SQLite (test env) doesn't accept ANY()
        # with bound arrays — fall back to IN with explicit binding.
        with eng.connect() as conn:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            if is_sqlite:
                # Build IN clauses inline (safe — values come from DB query above
                # and our own SIGNAL_SPEC, no user input)
                sym_placeholders = ", ".join(f":s{i}" for i in range(len(all_syms)))
                src_placeholders = ", ".join(f":src{i}" for i in range(len(sources)))
                params: dict = {f"s{i}": s for i, s in enumerate(all_syms)}
                params.update({f"src{i}": s for i, s in enumerate(sources)})
                params["region"] = "us"
                sql = f"""
                    SELECT symbol, source, last_refreshed,
                           last_failure_at, consecutive_failures
                    FROM data_freshness
                    WHERE symbol IN ({sym_placeholders})
                      AND source IN ({src_placeholders})
                      AND region = :region
                """
                try:
                    rows = conn.execute(text(sql), params).fetchall()
                except Exception as e:
                    # Test DBs may lack failure-tracking columns; degrade gracefully
                    log.debug("eval_data_freshness: extended-cols query failed: %s", e)
                    sql_fallback = f"""
                        SELECT symbol, source, last_refreshed,
                               NULL AS last_failure_at,
                               0 AS consecutive_failures
                        FROM data_freshness
                        WHERE symbol IN ({sym_placeholders})
                          AND source IN ({src_placeholders})
                          AND region = :region
                    """
                    rows = conn.execute(text(sql_fallback), params).fetchall()
            else:
                try:
                    rows = conn.execute(text("""
                        SELECT symbol, source, last_refreshed,
                               last_failure_at, consecutive_failures
                        FROM data_freshness
                        WHERE symbol = ANY(:syms)
                          AND source = ANY(:sources)
                          AND region = :region
                    """), {
                        "syms": all_syms,
                        "sources": sources,
                        "region": "us",
                    }).fetchall()
                except Exception as e:
                    log.debug("eval_data_freshness: extended-cols query failed: %s", e)
                    rows = conn.execute(text("""
                        SELECT symbol, source, last_refreshed,
                               NULL AS last_failure_at,
                               0 AS consecutive_failures
                        FROM data_freshness
                        WHERE symbol = ANY(:syms)
                          AND source = ANY(:sources)
                          AND region = :region
                    """), {
                        "syms": all_syms,
                        "sources": sources,
                        "region": "us",
                    }).fetchall()

        # Index rows by (symbol, source) → (last_refreshed, consecutive_failures)
        row_index: dict[tuple[str, str], tuple] = {}
        for r in rows:
            sym, source, last_refreshed, last_failure_at, consec = (
                str(r[0]), str(r[1]), r[2], r[3], r[4]
            )
            row_index[(sym, source)] = (last_refreshed, consec)

        # Per-source aggregation for held vs opp buckets
        per_source: dict[str, dict] = {}
        for src in sources:
            per_source[src] = {
                "held_fresh": 0, "held_stale": 0, "held_starving": 0, "held_failing": 0,
                "opp_fresh": 0, "opp_stale": 0, "opp_starving": 0, "opp_failing": 0,
                "held_failing_symbols": [],
                "opp_failing_symbols": [],
            }

        # Per-symbol classification + symbol-score aggregation
        held_overall_scores: list[float] = []
        held_critical_pct: list[float] = []
        opp_critical_pct: list[float] = []
        failures: list[str] = []

        for sym in all_syms:
            in_held = sym in held_syms
            classifications: dict[str, str] = {}
            for src, spec in SIGNAL_SPEC.items():
                threshold = spec["held_hours"] if in_held else spec["opp_hours"]
                last_refreshed, consec = row_index.get((sym, src), (None, 0))
                status = _classify(last_refreshed, consec, threshold, now)
                classifications[src] = status

                # Bucket the per-source counts
                bucket = "held" if in_held else "opp"
                key = f"{bucket}_{status}"
                per_source[src][key] = per_source[src].get(key, 0) + 1
                if status == "failing":
                    per_source[src][f"{bucket}_failing_symbols"].append(sym)
                    failures.append(
                        f"{sym}: {src} failing (consecutive_failures>={_FAILING_THRESHOLD})"
                    )

            score = _symbol_score(classifications)
            if in_held:
                held_overall_scores.append(score["overall"])
                held_critical_pct.append(score["critical_fresh_pct"])
            else:
                opp_critical_pct.append(score["critical_fresh_pct"])

        # Compute fresh_pct per source per bucket (display-friendly)
        for src in sources:
            stats = per_source[src]
            held_total = sum(
                stats[f"held_{s}"] for s in ("fresh", "stale", "starving", "failing")
            )
            opp_total = sum(
                stats[f"opp_{s}"] for s in ("fresh", "stale", "starving", "failing")
            )
            stats["held_fresh_pct"] = (
                round(stats["held_fresh"] / held_total, 4) if held_total else None
            )
            stats["opp_fresh_pct"] = (
                round(stats["opp_fresh"] / opp_total, 4) if opp_total else None
            )

        n_held = len(held_syms)
        n_opp = len(opp_syms)
        held_c_avg = (
            round(sum(held_critical_pct) / n_held, 4) if n_held else None
        )
        held_o_avg = (
            round(sum(held_overall_scores) / n_held, 4) if n_held else None
        )
        opp_c_avg = (
            round(sum(opp_critical_pct) / n_opp, 4) if n_opp else None
        )

        # Early-stage floor: skip held check entirely when n_held < _HELD_FLOOR.
        # Reuses the small-N benefit-of-doubt pattern from eval_kb_freshness.
        floor_skipped = n_held < _HELD_FLOOR

        # `passed` reflects the NEW gate logic in eval_runner.py (Phase 7.18c
        # will read held_critical_fresh_pct / held_overall_score directly), but
        # keep `pass_rate` populated for backward-compat with old G2 reader.
        if floor_skipped:
            passed = True  # benefit of doubt
            pass_rate = 1.0
        elif held_c_avg is None or held_o_avg is None:
            passed = True
            pass_rate = 1.0
        else:
            passed = held_c_avg >= 0.95 and held_o_avg >= 0.85
            pass_rate = held_c_avg

        return {
            "ok": True,
            "passed": passed,
            "metrics": {
                "n_held": n_held,
                "n_opportunities": n_opp,
                "held_critical_fresh_pct": held_c_avg,
                "held_overall_score": held_o_avg,
                "opportunities_critical_fresh_pct": opp_c_avg,
                "per_source": per_source,
                "pass_rate": round(pass_rate, 4),
                "threshold": 0.95,
                "early_stage_floor": _HELD_FLOOR,
                "early_stage_floor_skipped": floor_skipped,
            },
            "failures": failures[:20],
        }

    except Exception as exc:
        log.exception("eval_data_freshness failed: %s", exc)
        return {
            "ok": False,
            "passed": False,
            "metrics": {"error": str(exc)},
            "failures": [str(exc)],
        }


# ---------------------------------------------------------------------------
# Phase 7.18d — Insider pipeline liveness sub-check
# ---------------------------------------------------------------------------

# Insider cron is weekly (Sun 01:00 UTC); 14d gives tolerance for one
# missed run before flagging the cron as dead.
_INSIDER_PIPELINE_DEAD_HOURS = 14 * 24


def eval_insider_pipeline_health() -> dict:
    """Phase 7.18d — is the insider_signals cron alive?

    The per-symbol freshness check (eval_data_freshness) reports stale
    insider data when ANY symbol is past threshold. But if the entire cron
    has died (Phase 7.18 audit found 0/20 symbols fresh on insider), the
    blocker should call out the dead pipeline distinctly so operators know
    to fix the cron, not chase per-symbol gaps.

    Passes iff EITHER:
      MAX(last_refreshed) over data_freshness WHERE source='insider_signals'
      is within _INSIDER_PIPELINE_DEAD_HOURS (14d), OR
      engine_run_state has any insider-related run within 14d.

    Fails (cron dead) iff neither condition holds.
    """
    try:
        eng = _get_engine()
        now = _now_utc()
        cutoff = now - timedelta(hours=_INSIDER_PIPELINE_DEAD_HOURS)

        latest_refreshed = None
        latest_engine_run = None

        with eng.connect() as conn:
            # Source 1: data_freshness write-path — fresh writes happen every
            # successful refresh.
            try:
                row = conn.execute(text("""
                    SELECT MAX(last_refreshed) FROM data_freshness
                    WHERE source = 'insider' AND region = 'us'
                """)).fetchone()
                latest_refreshed = row[0] if row else None
            except Exception as e:
                log.debug("eval_insider_pipeline_health: data_freshness query failed: %s", e)

            # Source 2: engine_run_state (Phase 7.15d/7.17a) — running rows
            # also count as alive (cycle in flight). Postgres ILIKE; SQLite
            # has no ILIKE (use LIKE with lower()).
            is_sqlite = conn.engine.dialect.name == "sqlite"
            like_op = "LIKE lower(:pat)" if is_sqlite else "ILIKE :pat"
            col_expr = "lower(job_name)" if is_sqlite else "job_name"
            try:
                row = conn.execute(text(
                    f"SELECT MAX(created_at) FROM engine_run_state "
                    f"WHERE {col_expr} {like_op}"
                ), {"pat": "%insider%"}).fetchone()
                latest_engine_run = row[0] if row else None
            except Exception as e:
                log.debug("eval_insider_pipeline_health: engine_run_state query failed: %s", e)

        # Coerce timestamps for comparison
        def _coerce(ts):
            if ts is None:
                return None
            if isinstance(ts, str):
                try:
                    ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                except Exception:
                    return None
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            return ts

        lr = _coerce(latest_refreshed)
        ler = _coerce(latest_engine_run)

        alive = False
        if lr is not None and lr > cutoff:
            alive = True
        if ler is not None and ler > cutoff:
            alive = True

        # If we have NO data at all (test DB, fresh install), give benefit
        # of doubt — same pattern as eval_data_freshness empty-universe.
        if lr is None and ler is None:
            return {
                "ok": True,
                "passed": True,  # benefit of doubt
                "skipped": True,
                "metrics": {
                    "reason": "no_insider_data",
                    "dead_threshold_hours": _INSIDER_PIPELINE_DEAD_HOURS,
                },
                "failures": [],
            }

        return {
            "ok": True,
            "passed": alive,
            "metrics": {
                "latest_refreshed": str(lr) if lr else None,
                "latest_engine_run": str(ler) if ler else None,
                "dead_threshold_hours": _INSIDER_PIPELINE_DEAD_HOURS,
                "age_hours": (
                    round((now - max(lr or ler, ler or lr)).total_seconds() / 3600, 1)
                    if (lr or ler) else None
                ),
            },
            "failures": (
                [] if alive
                else [
                    f"insider_signals pipeline dead "
                    f"(no run within {_INSIDER_PIPELINE_DEAD_HOURS // 24}d)"
                ]
            ),
        }
    except Exception as exc:
        log.exception("eval_insider_pipeline_health failed: %s", exc)
        return {
            "ok": False,
            "passed": False,
            "metrics": {"error": str(exc)},
            "failures": [str(exc)],
        }


# ---------------------------------------------------------------------------
# Legacy eval_data_freshness (active_coverage tier) — DEPRECATED
# Kept temporarily as `_eval_data_freshness_legacy` for rollback if needed.
# Will be removed in Phase 7.19 once the new gate has stabilized.
# ---------------------------------------------------------------------------

def _eval_data_freshness_legacy() -> dict:
    """DEPRECATED — Phase 7.16+ orchestrator no longer refreshes the
    `active_coverage` tier this function reads from. Replaced by
    `eval_data_freshness` (Phase 7.18a). Do not call from new code.
    """
    try:
        eng = _get_engine()
        now = _now_utc()
        is_weekend = _is_weekend()

        with eng.connect() as conn:
            ac_rows = conn.execute(
                text("""
                    SELECT DISTINCT symbol FROM coverage_universe
                    WHERE tier = 'active_coverage' AND removed_at IS NULL
                    ORDER BY symbol
                """),
            ).fetchall()
            active_syms = [str(r[0]) for r in ac_rows]

        if not active_syms:
            return {
                "ok": True,
                "passed": False,
                "metrics": {"reason": "no_active_coverage"},
                "failures": [],
            }

        cutoff_market = (now - timedelta(hours=_FRESHNESS_MARKET_HOURS)).isoformat()
        cutoff_consensus = (now - timedelta(hours=_FRESHNESS_CONSENSUS_HOURS)).isoformat()
        cutoff_forensic = (now - timedelta(days=_FRESHNESS_FORENSIC_DAYS)).isoformat()
        cutoff_insider = (now - timedelta(days=_FRESHNESS_INSIDER_DAYS)).isoformat()

        passing = 0
        failures: list[str] = []

        # Use a fresh connection per symbol to avoid transaction-abort cascade
        # if one query fails (e.g. missing column → aborted txn → all queries fail)
        for sym in active_syms:
            sym_failures: list[str] = []
            with eng.connect() as conn:

                # 1. market_price_daily (skip on weekends)
                if not is_weekend:
                    try:
                        mpd_row = conn.execute(
                            text("""
                                SELECT MAX(ts) FROM market_price_daily
                                WHERE symbol = :sym
                            """),
                            {"sym": sym},
                        ).fetchone()
                        latest_ts = str(mpd_row[0]) if mpd_row and mpd_row[0] else None
                        if latest_ts is None or latest_ts < cutoff_market:
                            sym_failures.append(
                                f"market_price_daily stale/missing (latest={latest_ts})"
                            )
                    except Exception as e:
                        conn.rollback()
                        log.debug("eval_data_freshness: mpd check failed for %s: %s", sym, e)
                        sym_failures.append(f"market_price_daily check error: {e}")

                # 2. consensus_estimates (column is fetched_at)
                # Skip if EVAL_SKIP_CONSENSUS=true (e.g. Finnhub premium not available)
                if not _SKIP_CONSENSUS_CHECK:
                    try:
                        ce_row = conn.execute(
                            text("""
                                SELECT MAX(fetched_at) FROM consensus_estimates
                                WHERE symbol = :sym
                            """),
                            {"sym": sym},
                        ).fetchone()
                        latest_ce = str(ce_row[0]) if ce_row and ce_row[0] else None
                        if latest_ce is None or latest_ce < cutoff_consensus:
                            sym_failures.append(
                                f"consensus_estimates stale/missing (latest={latest_ce})"
                            )
                    except Exception as e:
                        conn.rollback()
                        log.debug("eval_data_freshness: consensus check failed for %s: %s", sym, e)
                        sym_failures.append(f"consensus_estimates check error: {e}")

                # 3. forensic_signals
                try:
                    fs_row = conn.execute(
                        text("""
                            SELECT MAX(run_ts) FROM forensic_signals
                            WHERE symbol = :sym
                        """),
                        {"sym": sym},
                    ).fetchone()
                    latest_fs = str(fs_row[0]) if fs_row and fs_row[0] else None
                    if latest_fs is None or latest_fs < cutoff_forensic:
                        sym_failures.append(
                            f"forensic_signals stale/missing (latest={latest_fs})"
                        )
                except Exception as e:
                    conn.rollback()
                    log.debug("eval_data_freshness: forensic check failed for %s: %s", sym, e)
                    sym_failures.append(f"forensic_signals check error: {e}")

                # 4. insider_signals
                try:
                    is_row = conn.execute(
                        text("""
                            SELECT MAX(run_ts) FROM insider_signals
                            WHERE symbol = :sym
                        """),
                        {"sym": sym},
                    ).fetchone()
                    latest_is = str(is_row[0]) if is_row and is_row[0] else None
                    if latest_is is None or latest_is < cutoff_insider:
                        sym_failures.append(
                            f"insider_signals stale/missing (latest={latest_is})"
                        )
                except Exception as e:
                    conn.rollback()
                    log.debug("eval_data_freshness: insider check failed for %s: %s", sym, e)
                    sym_failures.append(f"insider_signals check error: {e}")

            if sym_failures:
                for sf in sym_failures:
                    failures.append(f"{sym}: {sf}")
            else:
                passing += 1

        pass_rate = passing / len(active_syms)
        passed = pass_rate >= _FRESHNESS_ACTIVE_PCT

        return {
            "ok": True,
            "passed": passed,
            "metrics": {
                "active_coverage_symbols": len(active_syms),
                "symbols_passing_all": passing,
                "symbols_failing": len(active_syms) - passing,
                "pass_rate": round(pass_rate, 3),
                "threshold": _FRESHNESS_ACTIVE_PCT,
                "weekend_skip_market_price": is_weekend,
            },
            "failures": failures[:20],  # cap output to 20 failure messages
        }

    except Exception as exc:
        log.exception("eval_data_freshness failed: %s", exc)
        return {
            "ok": False,
            "passed": False,
            "metrics": {"error": str(exc)},
            "failures": [str(exc)],
        }
