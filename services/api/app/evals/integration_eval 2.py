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
    For each coverage tier (active_coverage, watching, discovery):
    - active_coverage: must have forward_model row + thesis row + comps_analysis row
    - watching: must have consensus_estimates row; should NOT have forward_model
    - discovery: should NOT have forward_model; should NOT have thesis
    Returns per-tier pass rates; overall pass = all tiers >= 90% (skips tiers with < 3 symbols).
    """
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
            return {
                "ok": True,
                "passed": False,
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
# 4E: Data freshness
# ---------------------------------------------------------------------------

def eval_data_freshness() -> dict:
    """
    For each active_coverage symbol check:
      - market_price_daily: most recent <= 24h (skipped on weekends)
      - consensus_estimates: most recent <= 72h
      - forensic_signals: most recent <= 8 days
      - insider_signals: most recent <= 8 days
    Threshold: >= 95% of active_coverage symbols pass all applicable checks.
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
