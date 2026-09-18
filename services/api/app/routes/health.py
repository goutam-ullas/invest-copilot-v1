from __future__ import annotations

import logging
from fastapi import APIRouter, Depends
from sqlalchemy import text
from datetime import datetime, timezone, timedelta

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


@router.get("/analysis-operator", dependencies=[Depends(require_api_key)])
def analysis_operator_health(
    scope: str = "demo_portfolio",
    region: str = "us",
    symbols: str | None = None,
):
    """Owner-only analysis integrity status.

    This endpoint intentionally reports repair diagnostics and operator tasks
    that are not shown to end users.
    """
    selected = [s.strip().upper() for s in (symbols or "").split(",") if s.strip()]
    engine = get_engine()
    with engine.connect() as conn:
        from ..engines.drivers import forecast_ledger as FL

        return FL.operator_health_report(
            conn,
            region=region,
            scope=scope,
            symbols=selected or None,
        )


@router.get("/freshness")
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


@router.get("/user-experience")
def user_experience():
    """Aggregate data quality as all users combined experience it.

    Returns coverage metrics, data gaps, capacity, quotas, and
    held-symbol freshness across all 12 tracked sources.
    """
    from ..engines.symbol_priority import FRESHNESS_HOURS
    from ..core.config import settings

    now = datetime.now(timezone.utc)
    engine = get_engine()

    _COVERAGE_CAPS = {
        "starter": settings.COVERAGE_CAP_STARTER,
        "pro": settings.COVERAGE_CAP_PRO,
        "advisor": settings.COVERAGE_CAP_ADVISOR,
    }

    def _safe_query(conn, sql, params=None):
        try:
            return conn.execute(text(sql), params or {}).mappings().all()
        except Exception as e:
            log.warning("user-experience query failed: %s", e)
            try:
                conn.rollback()
            except Exception:
                pass
            return []

    def _coverage_pct(count, total):
        if total == 0:
            return {"count": 0, "total": 0, "pct": 0.0}
        return {"count": count, "total": total, "pct": round(100 * count / total, 1)}

    try:
        with engine.connect() as conn:
            # ── Held symbols (qty > 0), capped at 500 ──
            # `held_symbols` stays demand-driven and DOES include demo holdings:
            # the demo portfolio is the product's front door and its data has to
            # be fresh. The counts below are a different question — "how many
            # people" — so those exclude demo sessions (see core/demo_users).
            from ..core.demo_users import not_demo_subquery
            _not_demo = not_demo_subquery("pp.user_id")
            held_rows = _safe_query(conn, f"""
                SELECT pp.symbol,
                       COUNT(DISTINCT CASE WHEN {_not_demo} THEN pp.user_id END) AS holders,
                       COUNT(DISTINCT pp.user_id) AS holders_incl_demo
                FROM portfolio_positions pp
                WHERE pp.qty > 0
                GROUP BY pp.symbol
                ORDER BY COUNT(DISTINCT pp.user_id) DESC
                LIMIT 500
            """)
            held_symbols = [r["symbol"] for r in held_rows]
            holder_map = {r["symbol"]: int(r["holders"]) for r in held_rows}
            holder_demo_map = {
                r["symbol"]: int(r["holders_incl_demo"]) - int(r["holders"])
                for r in held_rows
            }

            # Active users (exclude eval_* synthetic users AND demo sessions).
            # Before 2026-07-30 this counted every "Try demo" click as a user
            # and reported ~100x the real number.
            active_rows = _safe_query(conn, f"""
                SELECT COUNT(DISTINCT pp.user_id) AS cnt FROM portfolio_positions pp
                WHERE pp.qty > 0 AND pp.user_id NOT LIKE 'eval_%' AND {_not_demo}
            """)
            active_users = int(active_rows[0]["cnt"]) if active_rows else 0

            demo_rows = _safe_query(conn, """
                SELECT COUNT(DISTINCT pp.user_id) AS cnt FROM portfolio_positions pp
                WHERE pp.qty > 0 AND pp.user_id NOT LIKE 'eval_%'
                  AND EXISTS (SELECT 1 FROM app_users _du
                              WHERE CAST(_du.id AS TEXT) = CAST(pp.user_id AS TEXT)
                                AND COALESCE(_du.is_demo, FALSE) = TRUE)
            """)
            demo_sessions = int(demo_rows[0]["cnt"]) if demo_rows else 0

            if not held_symbols:
                return {
                    "ok": True, "ts_utc": now.isoformat(),
                    "snapshot": {
                        "active_users": 0, "demo_sessions": 0, "held_symbols_count": 0,
                        "verdict_coverage": _coverage_pct(0, 0),
                        "consensus_coverage": _coverage_pct(0, 0),
                        "sentiment_coverage": _coverage_pct(0, 0),
                        "forensic_coverage": _coverage_pct(0, 0),
                        "deep_research_coverage": _coverage_pct(0, 0),
                    },
                    "gaps": [], "coverage_capacity": {},
                    "user_quotas": [], "held_freshness": {},
                }

            total = len(held_symbols)

            # ── Verdict coverage (any analyst_rankings row per held symbol) ──
            # Matches portfolio_rebalance.py which uses DISTINCT ON (symbol)
            # ORDER BY run_ts DESC — i.e. each symbol's own latest verdict,
            # not just symbols from the single most recent batch run.
            verdict_rows = _safe_query(conn, """
                SELECT DISTINCT symbol FROM analyst_rankings
                WHERE symbol = ANY(:syms)
            """, {"syms": held_symbols})
            verdict_set = {r["symbol"] for r in verdict_rows}

            # ── Consensus coverage (within 48h) ──
            consensus_rows = _safe_query(conn, """
                SELECT DISTINCT symbol FROM consensus_estimates
                WHERE fetched_at > :cutoff AND symbol = ANY(:syms)
            """, {"cutoff": now - timedelta(hours=48), "syms": held_symbols})
            consensus_set = {r["symbol"] for r in consensus_rows}

            # ── Sentiment coverage (within 14d) ──
            # Count symbols that have filing_sentiment data OR have been checked
            # (data_freshness marked) — some symbols have no SEC filings to analyze
            sentiment_rows = _safe_query(conn, """
                SELECT DISTINCT symbol FROM filing_sentiment
                WHERE run_ts > :cutoff AND symbol = ANY(:syms)
            """, {"cutoff": now - timedelta(days=14), "syms": held_symbols})
            sentiment_set = {r["symbol"] for r in sentiment_rows}
            # Also count symbols where we checked but found no filings
            sentiment_fresh_rows = _safe_query(conn, """
                SELECT DISTINCT symbol FROM data_freshness
                WHERE source = 'sentiment' AND symbol = ANY(:syms)
                  AND last_refreshed > :cutoff
            """, {"cutoff": now - timedelta(days=14), "syms": held_symbols})
            sentiment_set |= {r["symbol"] for r in sentiment_fresh_rows}

            # ── Forensic coverage (within 14d) ──
            forensic_rows = _safe_query(conn, """
                SELECT DISTINCT symbol FROM forensic_signals
                WHERE run_ts > :cutoff AND symbol = ANY(:syms)
            """, {"cutoff": now - timedelta(days=14), "syms": held_symbols})
            forensic_set = {r["symbol"] for r in forensic_rows}

            # ── Deep research coverage (thesis_json not null) ──
            research_rows = _safe_query(conn, """
                SELECT DISTINCT symbol FROM analyst_research
                WHERE thesis_json IS NOT NULL AND symbol = ANY(:syms)
            """, {"syms": held_symbols})
            research_set = {r["symbol"] for r in research_rows}

            # ── Snapshot ──
            snapshot = {
                "active_users": active_users,
                "demo_sessions": demo_sessions,
                "held_symbols_count": total,
                "verdict_coverage": _coverage_pct(len(verdict_set), total),
                "consensus_coverage": _coverage_pct(len(consensus_set), total),
                "sentiment_coverage": _coverage_pct(len(sentiment_set), total),
                "forensic_coverage": _coverage_pct(len(forensic_set), total),
                "deep_research_coverage": _coverage_pct(len(research_set), total),
            }

            # ── Per-symbol staleness (price + ratings age) ──
            stale_rows = _safe_query(conn, """
                SELECT symbol, source,
                       EXTRACT(EPOCH FROM (:now - last_refreshed)) / 3600.0 AS age_h
                FROM data_freshness
                WHERE symbol = ANY(:syms) AND source IN ('price', 'ratings')
            """, {"now": now, "syms": held_symbols})
            stale_map: dict = {}
            for r in stale_rows:
                sym = r["symbol"]
                if sym not in stale_map:
                    stale_map[sym] = {}
                stale_map[sym][r["source"]] = round(float(r["age_h"]), 1) if r["age_h"] is not None else None

            # ── Gaps table ──
            gaps = []
            for sym in held_symbols:
                has_v = sym in verdict_set
                has_c = sym in consensus_set
                has_s = sym in sentiment_set
                has_f = sym in forensic_set
                has_r = sym in research_set
                missing = sum(1 for x in [has_v, has_c, has_s, has_f, has_r] if not x)
                if missing == 0:
                    continue
                ages = stale_map.get(sym, {})
                gaps.append({
                    "symbol": sym,
                    "holders": holder_map.get(sym, 0),
                    "demo_holders": holder_demo_map.get(sym, 0),
                    "has_verdict": has_v,
                    "has_consensus": has_c,
                    "has_sentiment": has_s,
                    "has_forensic": has_f,
                    "has_deep_research": has_r,
                    "price_age_h": ages.get("price"),
                    "analyst_age_h": ages.get("ratings"),
                })

            # ── Coverage capacity ──
            cap_rows = _safe_query(conn, """
                SELECT us.user_id, COALESCE(us.tier, 'starter') AS tier,
                       COUNT(cu.symbol) AS slots_used
                FROM user_subscriptions us
                LEFT JOIN coverage_universe cu
                  ON cu.user_id = us.user_id AND cu.removed_at IS NULL
                GROUP BY us.user_id, us.tier
            """)
            by_tier: dict = {}
            near_capacity = []
            total_active_slots = 0
            total_max_slots = 0
            for r in cap_rows:
                tier = r["tier"] or "starter"
                used = int(r["slots_used"])
                cap = _COVERAGE_CAPS.get(tier, 30)
                total_active_slots += used
                total_max_slots += cap
                if tier not in by_tier:
                    by_tier[tier] = {"users": 0, "slots_used": 0, "max_per_user": cap}
                by_tier[tier]["users"] += 1
                by_tier[tier]["slots_used"] += used
                if cap > 0 and used / cap >= 0.9:
                    near_capacity.append({
                        "user_id": r["user_id"][:8] + "…",
                        "tier": tier, "used": used, "max": cap,
                    })

            coverage_capacity = {
                "total_active_slots": total_active_slots,
                "total_max_slots": total_max_slots,
                "by_tier": by_tier,
                "near_capacity": near_capacity,
            }

            # ── User daily quotas ──
            quota_rows = _safe_query(conn, """
                SELECT us.user_id, COALESCE(us.tier, 'starter') AS tier,
                       COALESCE(udu.chat_count, 0) AS chat_used,
                       COALESCE(udu.research_count, 0) AS research_used
                FROM user_subscriptions us
                LEFT JOIN user_daily_usage udu
                  ON udu.user_id = us.user_id AND udu.usage_date = CURRENT_DATE
            """)
            TIER_LIMITS = {"starter": {"chat": 3, "research": 1}, "pro": {"chat": -1, "research": -1}, "advisor": {"chat": -1, "research": -1}}
            user_quotas = []
            for r in quota_rows:
                tier = r["tier"] or "starter"
                limits = TIER_LIMITS.get(tier, TIER_LIMITS["starter"])
                user_quotas.append({
                    "user_id": r["user_id"][:8] + "…",
                    "tier": tier,
                    "chat_used": int(r["chat_used"]),
                    "chat_limit": limits["chat"],
                    "research_used": int(r["research_used"]),
                    "research_limit": limits["research"],
                })

            # ── Held symbol freshness (all 12 sources) ──
            held_freshness: dict = {}
            for source, max_age_h in FRESHNESS_HOURS.items():
                try:
                    row = conn.execute(text("""
                        SELECT
                            COUNT(*) AS total,
                            COUNT(*) FILTER (
                                WHERE last_refreshed IS NOT NULL
                                AND last_refreshed > :cutoff
                            ) AS fresh_count,
                            MAX(EXTRACT(EPOCH FROM (:now - last_refreshed)) / 3600.0) AS oldest_h
                        FROM data_freshness
                        WHERE source = :src AND symbol = ANY(:syms)
                    """), {
                        "src": source,
                        "cutoff": now - timedelta(hours=max_age_h),
                        "now": now,
                        "syms": held_symbols,
                    }).mappings().one()

                    tracked = int(row["total"] or 0)
                    f = int(row["fresh_count"] or 0)
                    # Use held symbol count as denominator — symbols with no
                    # data_freshness entry are implicitly stale
                    t = len(held_symbols)
                    held_freshness[source] = {
                        "fresh_pct": round(100 * f / t, 1) if t > 0 else None,
                        "total": t,
                        "stale": t - f,
                        "oldest_h": round(float(row["oldest_h"]), 1) if row["oldest_h"] is not None else None,
                        "max_age_h": max_age_h,
                    }
                except Exception as e:
                    log.warning("held freshness for %s failed: %s", source, e)
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    held_freshness[source] = {
                        "fresh_pct": None, "total": 0, "stale": 0,
                        "oldest_h": None, "max_age_h": max_age_h,
                    }

        return {
            "ok": True,
            "ts_utc": now.isoformat(),
            "snapshot": snapshot,
            "gaps": gaps,
            "coverage_capacity": coverage_capacity,
            "user_quotas": user_quotas,
            "held_freshness": held_freshness,
        }

    except Exception as exc:
        log.exception("user-experience endpoint failed: %s", exc)
        return {"ok": False, "ts_utc": now.isoformat(), "error": str(exc)}


@router.post("/refresh-held")
def refresh_held():
    """Refresh only stale data sources for symbols users actually hold.

    For each held symbol, checks per-source freshness against FRESHNESS_HOURS
    thresholds. Only sources that are stale get refreshed. Symbols with all-fresh
    data are skipped entirely. Also triggers analyst re-run for held symbols
    missing a verdict within 7 days.

    Capped at 50 symbols to bound execution time.
    """
    from ..engines.symbol_priority import get_stale_sources
    from ..engines.pipeline_orchestrator import refresh_stale_sources

    now = datetime.now(timezone.utc)
    engine = get_engine()

    try:
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT DISTINCT symbol
                FROM portfolio_positions
                WHERE qty > 0
                LIMIT 50
            """)).fetchall()
        held_symbols = [r[0] for r in rows]
    except Exception as exc:
        log.exception("refresh-held: failed to query held symbols: %s", exc)
        return {"ok": False, "ts_utc": now.isoformat(), "error": str(exc)}

    if not held_symbols:
        return {
            "ok": True,
            "ts_utc": now.isoformat(),
            "held_count": 0,
            "stale_count": 0,
            "refreshed": 0,
            "failed": 0,
            "analyst_triggered": 0,
            "details": [],
        }

    refreshed_total = 0
    failed_total = 0
    stale_count = 0
    details: list[dict] = []

    for sym in held_symbols:
        try:
            stale = get_stale_sources(sym)
        except Exception as exc:
            log.warning("refresh-held: get_stale_sources(%s) failed: %s", sym, exc)
            stale = []

        if not stale:
            continue

        stale_count += 1
        try:
            results = refresh_stale_sources(sym, stale)
            ok_count = sum(1 for v in results.values() if v)
            fail_count = sum(1 for v in results.values() if not v)
            refreshed_total += ok_count
            failed_total += fail_count
            details.append({
                "symbol": sym,
                "sources_refreshed": [s for s, v in results.items() if v],
                "sources_failed": [s for s, v in results.items() if not v],
            })
        except Exception as exc:
            log.warning("refresh-held: refresh_stale_sources(%s) failed: %s", sym, exc)
            failed_total += len(stale)
            details.append({
                "symbol": sym,
                "sources_refreshed": [],
                "sources_failed": stale,
                "error": str(exc),
            })

    # Analyst re-run for held symbols missing a recent verdict
    analyst_triggered = 0
    try:
        with engine.connect() as conn:
            verdict_rows = conn.execute(text("""
                SELECT DISTINCT symbol FROM analyst_rankings
                WHERE run_ts > :cutoff AND symbol = ANY(:syms)
            """), {
                "cutoff": now - timedelta(days=7),
                "syms": held_symbols,
            }).fetchall()
        has_verdict = {r[0] for r in verdict_rows}
        missing_verdict = [s for s in held_symbols if s not in has_verdict]

        if missing_verdict:
            from ..engines.analyst import run_analyst_latest
            capped = missing_verdict[:20]
            log.info("refresh-held: triggering analyst for %d symbols", len(capped))
            run_analyst_latest(symbols_override=capped)
            analyst_triggered = len(capped)
    except Exception as exc:
        log.warning("refresh-held: analyst re-run failed: %s", exc)

    return {
        "ok": True,
        "ts_utc": now.isoformat(),
        "held_count": len(held_symbols),
        "stale_count": stale_count,
        "refreshed": refreshed_total,
        "failed": failed_total,
        "analyst_triggered": analyst_triggered,
        "details": details,
    }


@router.post("/refresh-held-source")
def refresh_held_source(source: str):
    """Refresh a single data source for all held symbols where that source is stale.

    Lighter than refresh-held — only touches one source type.
    Example: POST /health/refresh-held-source?source=consensus
    """
    from ..engines.symbol_priority import get_stale_sources, FRESHNESS_HOURS
    from ..engines.pipeline_orchestrator import refresh_stale_sources

    now = datetime.now(timezone.utc)

    # Validate source
    if source not in FRESHNESS_HOURS:
        return {"ok": False, "error": f"Unknown source '{source}'. Valid: {sorted(FRESHNESS_HOURS.keys())}"}

    engine = get_engine()
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT DISTINCT symbol
                FROM portfolio_positions
                WHERE qty > 0
                LIMIT 50
            """)).fetchall()
        held_symbols = [r[0] for r in rows]
    except Exception as exc:
        log.exception("refresh-held-source: failed to query held symbols: %s", exc)
        return {"ok": False, "ts_utc": now.isoformat(), "error": str(exc)}

    if not held_symbols:
        return {"ok": True, "ts_utc": now.isoformat(), "source": source,
                "held_count": 0, "stale_count": 0, "refreshed": 0, "failed": 0, "details": []}

    refreshed_total = 0
    failed_total = 0
    stale_count = 0
    details: list[dict] = []

    for sym in held_symbols:
        try:
            stale = get_stale_sources(sym, sources=[source])
        except Exception as exc:
            log.warning("refresh-held-source: get_stale_sources(%s, %s) failed: %s", sym, source, exc)
            stale = []

        if not stale:
            continue

        stale_count += 1
        try:
            results = refresh_stale_sources(sym, [source])
            ok_count = sum(1 for v in results.values() if v)
            fail_count = sum(1 for v in results.values() if not v)
            refreshed_total += ok_count
            failed_total += fail_count
            details.append({
                "symbol": sym,
                "success": ok_count > 0,
            })
        except Exception as exc:
            log.warning("refresh-held-source: refresh %s/%s failed: %s", sym, source, exc)
            failed_total += 1
            details.append({"symbol": sym, "success": False, "error": str(exc)})

    return {
        "ok": True,
        "ts_utc": now.isoformat(),
        "source": source,
        "held_count": len(held_symbols),
        "stale_count": stale_count,
        "refreshed": refreshed_total,
        "failed": failed_total,
        "details": details,
    }


@router.get("/conviction-diagnostics")
def conviction_diagnostics():
    """Diagnostic: shows conviction formula inputs for all held symbols.

    Returns scores, caps, evidence_count, data_quality, uncertainty_flags
    from the latest analyst_rankings checklist_json for each held symbol.
    Temporary endpoint for production debugging.
    """
    engine = get_engine()
    now = datetime.now(timezone.utc)

    try:
        with engine.connect() as conn:
            # Get held symbols
            held_rows = conn.execute(text("""
                SELECT DISTINCT symbol FROM portfolio_positions WHERE qty > 0
            """)).fetchall()
            held_symbols = [r[0] for r in held_rows]

            if not held_symbols:
                return {"ok": True, "ts_utc": now.isoformat(), "symbols": []}

            # Get latest analyst_rankings with checklist_json for each symbol
            rows = conn.execute(text("""
                SELECT DISTINCT ON (symbol)
                    symbol, analyst_view, conviction, analyst_score, upside_pct,
                    checklist_json, run_ts, user_id
                FROM analyst_rankings
                WHERE symbol = ANY(:syms)
                ORDER BY symbol, run_ts DESC
            """), {"syms": held_symbols}).mappings().all()

            results = []
            for r in rows:
                cj = r["checklist_json"] or {}
                if isinstance(cj, str):
                    import json as _json
                    try:
                        cj = _json.loads(cj)
                    except Exception:
                        cj = {}

                scores = cj.get("scores") or {}
                dq = cj.get("data_quality") or {}

                results.append({
                    "symbol": r["symbol"],
                    "analyst_view": r["analyst_view"],
                    "conviction": r["conviction"],
                    "analyst_score": r["analyst_score"],
                    "upside_pct": r["upside_pct"],
                    "run_ts": str(r["run_ts"]),
                    "user_id": str(r["user_id"])[:8] + "…" if r["user_id"] else None,
                    "scores": {
                        "quality": scores.get("quality"),
                        "valuation": scores.get("valuation"),
                        "risk": scores.get("risk"),
                        "composite": scores.get("composite"),
                    },
                    "data_quality": {
                        "score_0_100": dq.get("score_0_100"),
                        "grade": dq.get("grade"),
                        "penalties": dq.get("penalties"),
                    },
                    "evidence_count": cj.get("evidence_count"),
                    "data_sufficiency": cj.get("data_sufficiency"),
                    "data_sources": cj.get("data_sources"),
                    "has_sellside_target": cj.get("has_sellside_target"),
                    "conviction_caps_applied": cj.get("conviction_caps_applied", []),
                    "uncertainty_flags": cj.get("uncertainty_flags", []),
                    "action_gate": cj.get("action_gate"),
                    "valuation_gap": cj.get("valuation_gap"),
                    "price_sanity": cj.get("price_sanity"),
                })

            # Sort by conviction desc for easy reading
            results.sort(key=lambda x: x["conviction"] or 0, reverse=True)

            return {
                "ok": True,
                "ts_utc": now.isoformat(),
                "count": len(results),
                "symbols": results,
            }

    except Exception as exc:
        log.exception("conviction-diagnostics failed: %s", exc)
        return {"ok": False, "ts_utc": now.isoformat(), "error": str(exc)}
