from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine
from ..integrations import finnhub
from ..integrations import fmp as fmp_client
from .expectations import read_pref

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------
EARNINGS_ENGINE_ENABLED = os.getenv("EARNINGS_ENGINE_ENABLED", "1").lower() in ("1", "true", "yes")
EARNINGS_PREVIEW_DAYS_AHEAD = int(os.getenv("EARNINGS_PREVIEW_DAYS_AHEAD", "3"))
EARNINGS_CALENDAR_SOURCE = os.getenv("EARNINGS_CALENDAR_SOURCE", "fmp").lower()
# Earnings-season recap (post-earnings: actual vs estimate + Dawo's pre-earnings
# view + guidance credibility). Default on; recap shows the most recent report
# within this window (≈ one quarter, so it's still useful off-season).
EARNINGS_SEASON_MODE_ENABLED = os.getenv("EARNINGS_SEASON_MODE_ENABLED", "1").lower() in ("1", "true", "yes")
EARNINGS_RECAP_MAX_DAYS = int(os.getenv("EARNINGS_RECAP_MAX_DAYS", "120"))

# Module-level import so tests can monkeypatch cleanly
try:
    from ..integrations.openai_llm import call_openai_json, LLMError
except ImportError:
    call_openai_json = None  # type: ignore[assignment]

    class LLMError(RuntimeError):  # type: ignore[no-redef]
        pass


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_utc() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _today_str() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")


def _json_loads_safe(val) -> object:
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return None


def _surprise_pct(actual: float | None, estimate: float | None) -> float | None:
    if actual is None or estimate is None:
        return None
    denom = abs(estimate) if estimate and abs(estimate) > 1e-9 else 1.0
    return (actual - estimate) / denom * 100


def _beat_miss(surprise_pct: float | None) -> str:
    if surprise_pct is None:
        return "unknown"
    if surprise_pct >= 2.0:
        return "beat"
    if surprise_pct <= -2.0:
        return "miss"
    return "in_line"


# ---------------------------------------------------------------------------
# Guidance classification (LLM mini-call)
# ---------------------------------------------------------------------------

_GUIDANCE_SCHEMA = {
    "classification": "raised | maintained | lowered | withdrawn",
    "reasoning": "one sentence explaining the classification",
}


def _classify_guidance(guidance_text: str | None) -> str:
    """Call LLM to classify guidance as raised/maintained/lowered/withdrawn."""
    if not guidance_text:
        return "unknown"
    if call_openai_json is None:
        return "unknown"
    try:
        system = (
            "You are a financial analyst. Classify whether company earnings guidance "
            "was raised, maintained, lowered, or withdrawn. Reply with JSON only."
        )
        user = f"Guidance text: {guidance_text[:1000]}"
        result = call_openai_json(system, user, _GUIDANCE_SCHEMA, use_case="generic_json")
        classification = str(result.get("classification") or "").lower().strip()
        if classification in ("raised", "maintained", "lowered", "withdrawn"):
            return classification
        return "unknown"
    except Exception as e:
        log.warning("_classify_guidance failed: %s", e)
        return "unknown"


# ---------------------------------------------------------------------------
# Calendar refresh
# ---------------------------------------------------------------------------

def _refresh_earnings_calendar_fmp(
    symbols: list[str], region: str, conn, is_sqlite: bool,
) -> int:
    """Batch-fetch earnings calendar from FMP and upsert matching symbols.

    Returns count of upserted rows.
    """
    today = datetime.now(tz=timezone.utc)
    from_date = today.strftime("%Y-%m-%d")
    to_date = (today + timedelta(days=90)).strftime("%Y-%m-%d")

    data = fmp_client.get_earnings_calendar(from_date, to_date)
    if not data:
        return 0

    sym_set = {s.upper() for s in symbols}
    now = _now_utc()
    count = 0

    for row in data:
        sym = (row.get("symbol") or "").strip().upper()
        if sym not in sym_set:
            continue
        report_date = str(row.get("date") or "").strip()
        if not report_date:
            continue
        period_end = row.get("fiscalDateEnding") or None
        try:
            if is_sqlite:
                conn.execute(text("""
                    INSERT INTO earnings_calendar
                      (symbol, region, report_date, period_type, period_end,
                       is_confirmed, source, updated_at)
                    VALUES (:sym, :reg, :rd, :pt, :pe, 0, 'fmp', :now)
                    ON CONFLICT(symbol, report_date) DO UPDATE SET
                      period_type = excluded.period_type,
                      period_end  = excluded.period_end,
                      source      = 'fmp',
                      updated_at  = excluded.updated_at
                """), {
                    "sym": sym, "reg": region, "rd": report_date,
                    "pt": None, "pe": period_end, "now": now,
                })
            else:
                conn.execute(text("""
                    INSERT INTO earnings_calendar
                      (symbol, region, report_date, period_type, period_end,
                       is_confirmed, source, updated_at)
                    VALUES (:sym, :reg, :rd, :pt, :pe, false, 'fmp', now())
                    ON CONFLICT(symbol, report_date) DO UPDATE SET
                      period_type = EXCLUDED.period_type,
                      period_end  = EXCLUDED.period_end,
                      source      = 'fmp',
                      updated_at  = now()
                """), {
                    "sym": sym, "reg": region, "rd": report_date,
                    "pt": None, "pe": period_end,
                })
            count += 1
        except Exception as e:
            log.debug("fmp earnings_calendar upsert skip %s %s: %s", sym, report_date, e)

    return count


def refresh_earnings_calendar(symbols: list[str], region: str = "us") -> dict:
    """
    For each symbol, fetch upcoming earnings dates from Finnhub and upsert
    into earnings_calendar. Returns {"ok": bool, "count": N}.
    Never raises.
    """
    if not EARNINGS_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    symbols = symbols or []
    if not symbols:
        return {"ok": True, "count": 0}
    try:
        eng = get_engine()
        count = 0
        is_sqlite: bool | None = None
        with eng.connect() as conn:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            now = _now_utc()
            # Try FMP batch endpoint first (more reliable, single API call)
            if EARNINGS_CALENDAR_SOURCE != "finnhub":
                fmp_count = _refresh_earnings_calendar_fmp(symbols, region, conn, is_sqlite)
                if fmp_count > 0:
                    conn.commit()
                    return {"ok": True, "count": fmp_count, "source": "fmp"}
            for sym in symbols:
                sym = (sym or "").strip().upper()
                if not sym:
                    continue
                rows = finnhub.get_earnings_calendar(sym)
                for row in rows:
                    report_date = str(row.get("date") or "").strip()
                    if not report_date:
                        continue
                    period_type = str(row.get("quarter") or "").strip() or None
                    eps_est = row.get("epsEstimate")
                    period_end = None  # not always available from this endpoint
                    try:
                        if is_sqlite:
                            conn.execute(text("""
                                INSERT INTO earnings_calendar
                                  (symbol, region, report_date, period_type, period_end,
                                   is_confirmed, source, updated_at)
                                VALUES (:sym, :reg, :rd, :pt, :pe, 0, 'finnhub', :now)
                                ON CONFLICT(symbol, report_date) DO UPDATE SET
                                  period_type = excluded.period_type,
                                  updated_at  = excluded.updated_at
                            """), {
                                "sym": sym, "reg": region, "rd": report_date,
                                "pt": period_type, "pe": period_end, "now": now,
                            })
                        else:
                            conn.execute(text("""
                                INSERT INTO earnings_calendar
                                  (symbol, region, report_date, period_type, period_end,
                                   is_confirmed, source, updated_at)
                                VALUES (:sym, :reg, :rd, :pt, :pe, false, 'finnhub', now())
                                ON CONFLICT(symbol, report_date) DO UPDATE SET
                                  period_type = EXCLUDED.period_type,
                                  updated_at  = now()
                            """), {
                                "sym": sym, "reg": region, "rd": report_date,
                                "pt": period_type, "pe": period_end,
                            })
                        count += 1
                    except Exception as e:
                        log.debug("earnings_calendar upsert skip %s %s: %s", sym, report_date, e)
            conn.commit()
        return {"ok": True, "count": count}
    except Exception as e:
        log.exception("refresh_earnings_calendar failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Get upcoming earnings for covered symbols
# ---------------------------------------------------------------------------

def get_upcoming_for_coverage(
    user_id: str,
    region: str = "us",
    days: int = 14,
) -> list[dict]:
    """
    Return earnings events for covered symbols (watching/active_coverage) reporting
    within the next `days` days. Never raises.
    """
    try:
        today = _today_str()
        cutoff = (datetime.now(tz=timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%d")
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT ec.symbol, ec.report_date, ec.period_type, ec.is_confirmed
                FROM earnings_calendar ec
                JOIN coverage_universe cu
                  ON cu.symbol = ec.symbol AND cu.region = ec.region
                WHERE ec.region = :reg
                  AND ec.report_date >= :today
                  AND ec.report_date <= :cutoff
                  AND cu.user_id = :uid
                  AND cu.tier IN ('watching', 'active_coverage')
                  AND cu.removed_at IS NULL
                ORDER BY ec.report_date ASC
            """), {
                "reg": region, "today": today, "cutoff": cutoff, "uid": user_id,
            }).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as e:
        log.warning("get_upcoming_for_coverage(%s) failed: %s", user_id, e)
        return []


# ---------------------------------------------------------------------------
# Preview generation
# ---------------------------------------------------------------------------

def generate_preview(
    symbol: str,
    user_id: str,
    report_date: str,
    conn,
) -> dict:
    """
    Build and persist a pre-earnings preview for (symbol, report_date).
    Returns the preview dict. Never raises.
    """
    sym = (symbol or "").strip().upper()
    try:
        from ..engines.consensus_engine import compute_beat_streak

        # 1. Consensus estimates (nearest period)
        est_row = conn.execute(text("""
            SELECT eps_est_mean, rev_est_mean, num_analysts, period_end
            FROM consensus_estimates
            WHERE symbol = :sym AND region = 'us'
            ORDER BY period_end ASC, fetched_at DESC
            LIMIT 1
        """), {"sym": sym}).fetchone()

        consensus_eps: float | None = None
        consensus_revenue: float | None = None
        num_analysts: int | None = None
        if est_row:
            consensus_eps = est_row[0]
            consensus_revenue = est_row[1]
            num_analysts = est_row[2]

        # 2. Forward model base case
        fm_row = conn.execute(text("""
            SELECT scenario_json, intrinsic_value_json
            FROM forward_models
            WHERE symbol = :sym
            ORDER BY run_ts DESC
            LIMIT 1
        """), {"sym": sym}).fetchone()

        our_model_eps: float | None = None
        our_model_revenue: float | None = None
        if fm_row:
            scenarios = _json_loads_safe(fm_row[0]) or {}
            base = scenarios.get("base") or {}
            if isinstance(base, dict):
                our_model_revenue = base.get("revenue")
                # EPS proxy from net_income / shares_outstanding not stored, skip
                our_model_eps = base.get("eps")

        # 3. Beat streak
        beat_info = compute_beat_streak(sym, conn)
        beat_streak = beat_info.get("streak", 0)
        beat_rate_8q = beat_info.get("beat_rate_8q")

        # 4. Thesis monitoring signals
        monitoring_signals: list[str] = []
        try:
            thesis_row = conn.execute(text("""
                SELECT thesis_json FROM thesis_versions
                WHERE symbol = :sym AND user_id = :uid AND status = 'active'
                ORDER BY version_number DESC
                LIMIT 1
            """), {"sym": sym, "uid": user_id}).fetchone()
            if thesis_row:
                tj = _json_loads_safe(thesis_row[0]) or {}
                monitoring_signals = tj.get("monitoring_signals") or []
        except Exception as e:
            log.debug("generate_preview: thesis fetch failed for %s: %s", sym, e)

        # 5. Price returns leading into report_date
        price_return_5d: float | None = None
        price_return_20d: float | None = None
        try:
            report_dt = datetime.strptime(report_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            start_5d = (report_dt - timedelta(days=7)).strftime("%Y-%m-%d")
            start_20d = (report_dt - timedelta(days=28)).strftime("%Y-%m-%d")

            price_rows_5d = conn.execute(text("""
                SELECT ts, close FROM market_price_daily
                WHERE symbol = :sym AND ts >= :start AND ts <= :end
                ORDER BY ts ASC
            """), {"sym": sym, "start": start_5d, "end": report_date}).fetchall()

            price_rows_20d = conn.execute(text("""
                SELECT ts, close FROM market_price_daily
                WHERE symbol = :sym AND ts >= :start AND ts <= :end
                ORDER BY ts ASC
            """), {"sym": sym, "start": start_20d, "end": report_date}).fetchall()

            if len(price_rows_5d) >= 2:
                p0 = float(price_rows_5d[0][1])
                p1 = float(price_rows_5d[-1][1])
                if p0 > 0:
                    price_return_5d = (p1 - p0) / p0

            if len(price_rows_20d) >= 2:
                p0 = float(price_rows_20d[0][1])
                p1 = float(price_rows_20d[-1][1])
                if p0 > 0:
                    price_return_20d = (p1 - p0) / p0
        except Exception as e:
            log.debug("generate_preview: price return calc failed for %s: %s", sym, e)

        # 6. Model vs consensus delta
        model_vs_consensus: dict = {}
        if our_model_eps is not None and consensus_eps is not None and consensus_eps != 0:
            eps_delta = (our_model_eps - consensus_eps) / abs(consensus_eps)
            model_vs_consensus["eps"] = "above" if eps_delta > 0 else "below"
            model_vs_consensus["eps_delta_pct"] = round(eps_delta, 4)
        if our_model_revenue is not None and consensus_revenue is not None and consensus_revenue != 0:
            rev_delta = (our_model_revenue - consensus_revenue) / abs(consensus_revenue)
            model_vs_consensus["revenue"] = "above" if rev_delta > 0 else "below"

        preview = {
            "consensus_eps": consensus_eps,
            "consensus_revenue": consensus_revenue,
            "num_analysts": num_analysts,
            "our_model_eps": our_model_eps,
            "our_model_revenue": our_model_revenue,
            "model_vs_consensus": model_vs_consensus or None,
            "beat_streak": beat_streak,
            "beat_rate_8q": beat_rate_8q,
            "key_metrics_to_watch": [],
            "monitoring_signals_at_risk": monitoring_signals,
            "price_return_5d_into_earnings": price_return_5d,
            "price_return_20d_into_earnings": price_return_20d,
            "options_implied_move": None,
        }

        now = _now_utc()
        is_sqlite = conn.engine.dialect.name == "sqlite"
        if is_sqlite:
            conn.execute(text("""
                INSERT INTO earnings_events
                  (symbol, user_id, report_date, preview_json, preview_generated_at)
                VALUES (:sym, :uid, :rd, :pj, :now)
                ON CONFLICT(symbol, report_date) DO UPDATE SET
                  preview_json          = excluded.preview_json,
                  preview_generated_at  = excluded.preview_generated_at
            """), {
                "sym": sym, "uid": user_id, "rd": report_date,
                "pj": json.dumps(preview), "now": now,
            })
        else:
            conn.execute(text("""
                INSERT INTO earnings_events
                  (symbol, user_id, report_date, preview_json, preview_generated_at)
                VALUES (:sym, :uid, :rd, :pj, now())
                ON CONFLICT(symbol, report_date) DO UPDATE SET
                  preview_json          = EXCLUDED.preview_json,
                  preview_generated_at  = now()
            """), {
                "sym": sym, "uid": user_id, "rd": report_date,
                "pj": json.dumps(preview),
            })

        return preview

    except Exception as e:
        log.warning("generate_preview(%s, %s) failed: %s", sym, report_date, e)
        return {}


# ---------------------------------------------------------------------------
# Post-earnings review
# ---------------------------------------------------------------------------

def process_earnings_actuals(
    symbol: str,
    user_id: str,
    report_date: str,
    actual_json: dict,
    conn,
) -> dict:
    """
    Process post-earnings actuals: compute beat/miss, classify guidance,
    determine thesis_impact and action_recommendation, update thesis, persist.
    Returns review dict. Never raises.
    """
    sym = (symbol or "").strip().upper()
    try:
        actual_eps = actual_json.get("actual_eps")
        actual_revenue = actual_json.get("actual_revenue")
        guidance_text = actual_json.get("guidance_text")

        # 1. Get preview to retrieve consensus figures
        event_row = conn.execute(text("""
            SELECT preview_json FROM earnings_events
            WHERE symbol = :sym AND report_date = :rd
        """), {"sym": sym, "rd": report_date}).fetchone()

        consensus_eps: float | None = None
        consensus_revenue: float | None = None
        monitoring_signals: list[str] = []
        thesis_breakers: list[str] = []

        if event_row and event_row[0]:
            preview = _json_loads_safe(event_row[0]) or {}
            consensus_eps = preview.get("consensus_eps")
            consensus_revenue = preview.get("consensus_revenue")
            monitoring_signals = preview.get("monitoring_signals_at_risk") or []

        # 2. Beat/miss calculations
        eps_surprise = _surprise_pct(actual_eps, consensus_eps)
        eps_beat_miss = _beat_miss(eps_surprise)
        rev_surprise = _surprise_pct(actual_revenue, consensus_revenue)
        rev_beat_miss = _beat_miss(rev_surprise)

        # 3. Classify guidance
        guidance_delta = _classify_guidance(guidance_text)

        # 4. Get thesis data for signal checking
        try:
            thesis_row = conn.execute(text("""
                SELECT thesis_json, conviction FROM thesis_versions
                WHERE symbol = :sym AND user_id = :uid AND status = 'active'
                ORDER BY version_number DESC LIMIT 1
            """), {"sym": sym, "uid": user_id}).fetchone()
            if thesis_row:
                tj = _json_loads_safe(thesis_row[0]) or {}
                monitoring_signals = tj.get("monitoring_signals") or monitoring_signals
                thesis_breakers = tj.get("thesis_breakers") or []
        except Exception as e:
            log.debug("process_earnings_actuals: thesis fetch failed for %s: %s", sym, e)

        # 5. Determine confirmed/challenged monitoring signals (heuristic)
        confirmed_signals: list[str] = []
        challenged_signals: list[str] = []
        breakers_triggered: list[str] = []

        for sig in monitoring_signals:
            low = sig.lower()
            if "revenue" in low or "growth" in low:
                if rev_beat_miss == "beat":
                    confirmed_signals.append(sig)
                elif rev_beat_miss == "miss":
                    challenged_signals.append(sig)
            elif "margin" in low or "profit" in low:
                if eps_beat_miss == "beat":
                    confirmed_signals.append(sig)
                elif eps_beat_miss == "miss":
                    challenged_signals.append(sig)

        # Check thesis breakers
        for breaker in thesis_breakers:
            low = breaker.lower()
            if guidance_delta == "withdrawn" and "guidance" in low:
                breakers_triggered.append(breaker)
            elif eps_beat_miss == "miss" and rev_beat_miss == "miss" and any(
                kw in low for kw in ("revenue", "growth", "decline")
            ):
                breakers_triggered.append(breaker)

        # 6. Determine thesis_impact (most severe wins)
        if breakers_triggered:
            thesis_impact = "thesis_broken"
        elif challenged_signals or eps_beat_miss == "miss":
            thesis_impact = "challenges"
        elif confirmed_signals and eps_beat_miss == "beat" and guidance_delta in ("raised", "maintained"):
            thesis_impact = "strongly_confirms"
        elif confirmed_signals or eps_beat_miss == "beat":
            thesis_impact = "confirms"
        else:
            thesis_impact = "neutral"

        # 7. Action recommendation
        if thesis_impact == "thesis_broken" and eps_beat_miss == "miss":
            action_recommendation = "exit"
        elif thesis_impact == "thesis_broken":
            action_recommendation = "trim"
        elif thesis_impact == "challenges" and eps_beat_miss == "miss":
            action_recommendation = "trim"
        elif thesis_impact in ("confirms", "strongly_confirms") and eps_beat_miss == "beat":
            action_recommendation = "add"
        else:
            action_recommendation = "maintain"

        review = {
            "actual_eps": actual_eps,
            "actual_revenue": actual_revenue,
            "eps_beat_miss": eps_beat_miss,
            "eps_surprise_pct": round(eps_surprise, 2) if eps_surprise is not None else None,
            "revenue_beat_miss": rev_beat_miss,
            "revenue_surprise_pct": round(rev_surprise, 2) if rev_surprise is not None else None,
            "guidance_delta": guidance_delta,
            "guidance_details": guidance_text,
            "thesis_impact_reasoning": (
                f"{eps_beat_miss.upper()} EPS; guidance {guidance_delta}; "
                f"{len(confirmed_signals)} confirmed / {len(challenged_signals)} challenged signals"
            ),
            "confirmed_signals": confirmed_signals,
            "challenged_signals": challenged_signals,
            "breakers_triggered": breakers_triggered,
        }

        # 8. Call thesis_manager.update_thesis()
        try:
            from ..engines.thesis_manager import update_thesis
            analyst_proxy = {
                "view": "BUY" if action_recommendation == "add" else (
                    "SELL" if action_recommendation in ("trim", "exit") else "HOLD"
                ),
                "conviction": 60 if eps_beat_miss == "beat" else 40,
                "upside_pct": 0.10 if eps_beat_miss == "beat" else -0.05,
            }
            update_thesis(sym, user_id, analyst_proxy, "earnings_release", conn)
        except Exception as e:
            log.warning("process_earnings_actuals: thesis update failed for %s: %s", sym, e)

        # 9. Persist review
        now = _now_utc()
        is_sqlite = conn.engine.dialect.name == "sqlite"
        if is_sqlite:
            conn.execute(text("""
                INSERT INTO earnings_events
                  (symbol, user_id, report_date, actual_json, review_json,
                   thesis_impact, action_recommendation, review_generated_at)
                VALUES (:sym, :uid, :rd, :aj, :rj, :ti, :ar, :now)
                ON CONFLICT(symbol, report_date) DO UPDATE SET
                  actual_json           = excluded.actual_json,
                  review_json           = excluded.review_json,
                  thesis_impact         = excluded.thesis_impact,
                  action_recommendation = excluded.action_recommendation,
                  review_generated_at   = excluded.review_generated_at
            """), {
                "sym": sym, "uid": user_id, "rd": report_date,
                "aj": json.dumps(actual_json),
                "rj": json.dumps(review),
                "ti": thesis_impact,
                "ar": action_recommendation,
                "now": now,
            })
        else:
            conn.execute(text("""
                INSERT INTO earnings_events
                  (symbol, user_id, report_date, actual_json, review_json,
                   thesis_impact, action_recommendation, review_generated_at)
                VALUES (:sym, :uid, :rd, :aj, :rj, :ti, :ar, now())
                ON CONFLICT(symbol, report_date) DO UPDATE SET
                  actual_json           = EXCLUDED.actual_json,
                  review_json           = EXCLUDED.review_json,
                  thesis_impact         = EXCLUDED.thesis_impact,
                  action_recommendation = EXCLUDED.action_recommendation,
                  review_generated_at   = now()
            """), {
                "sym": sym, "uid": user_id, "rd": report_date,
                "aj": json.dumps(actual_json),
                "rj": json.dumps(review),
                "ti": thesis_impact,
                "ar": action_recommendation,
            })

        # 10. Update company knowledge base from this earnings review (Phase 7B)
        try:
            from ..engines.knowledge_base import update_from_earnings
            review_with_period = dict(review)
            review_with_period["estimated_eps"] = consensus_eps
            review_with_period["period"] = report_date[:7]  # YYYY-MM as period label
            update_from_earnings(symbol=sym, earnings_review_json=review_with_period, conn=conn)
        except Exception as e:
            log.warning("knowledge_base update_from_earnings failed for %s: %s", sym, e)

        return {
            "ok": True,
            "thesis_impact": thesis_impact,
            "action_recommendation": action_recommendation,
            **review,
        }

    except Exception as e:
        log.warning("process_earnings_actuals(%s, %s) failed: %s", sym, report_date, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Public fetch
# ---------------------------------------------------------------------------

def get_earnings_recap(symbol: str) -> dict | None:
    """Post-earnings recap for a symbol: the most recent report (within ≈ one
    quarter) — actual vs estimate (beat/miss) — paired with Dawo's PRE-earnings
    view + conviction (the analyst_research row just before the report), whether
    the view has shifted since, and management's guidance-credibility band. The
    "how did my holdings do, and was Dawo right?" read. Returns None when off,
    no recent report, or on error. Never raises.
    """
    if not EARNINGS_SEASON_MODE_ENABLED:
        return None
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    try:
        eng = get_engine()
        cut = (datetime.now(tz=timezone.utc) - timedelta(days=EARNINGS_RECAP_MAX_DAYS)).strftime("%Y-%m-%d")
        with eng.connect() as conn:
            ea = conn.execute(text("""
                SELECT actual_eps, estimated_eps, surprise_pct, surprise_dir, reported_at
                FROM earnings_actuals
                WHERE UPPER(symbol) = :sym AND reported_at IS NOT NULL AND reported_at >= :cut
                ORDER BY reported_at DESC LIMIT 1
            """), {"sym": sym, "cut": cut}).mappings().fetchone()
            if not ea:
                return None
            rep = str(ea["reported_at"])
            # Dawo's view JUST BEFORE the report (the call going in).
            pre = conn.execute(text(f"""
                SELECT view, conviction FROM analyst_research
                WHERE UPPER(symbol) = :sym AND {read_pref.mv_filter()}
                  AND view IS NOT NULL AND run_ts <= :rep
                ORDER BY {read_pref.mv_prefer_order()}run_ts DESC LIMIT 1
            """), {"sym": sym, "rep": rep}).mappings().fetchone()
            # Dawo's current view (did the print move it?).
            now = conn.execute(text(f"""
                SELECT view, conviction FROM analyst_research
                WHERE UPPER(symbol) = :sym AND {read_pref.mv_filter()} AND view IS NOT NULL
                ORDER BY {read_pref.mv_prefer_order()}run_ts DESC LIMIT 1
            """), {"sym": sym}).mappings().fetchone()
            guidance: dict = {}
            try:
                from .quant_briefing import get_guidance_track_record
                guidance = get_guidance_track_record(sym, conn) or {}
            except Exception:
                guidance = {}

        pre_view = pre["view"] if pre else None
        now_view = now["view"] if now else None

        def _f(v):
            try:
                return float(v) if v is not None else None
            except (TypeError, ValueError):
                return None

        def _i(v):
            try:
                return int(v) if v is not None else None
            except (TypeError, ValueError):
                return None

        return {
            "symbol": sym,
            "reported_at": rep[:10],
            "actual_eps": _f(ea["actual_eps"]),
            "estimated_eps": _f(ea["estimated_eps"]),
            "surprise_pct": _f(ea["surprise_pct"]),
            "surprise_dir": ea["surprise_dir"],
            "pre_view": pre_view,
            "pre_conviction": _i(pre["conviction"]) if pre else None,
            "now_view": now_view,
            "now_conviction": _i(now["conviction"]) if now else None,
            "view_changed": bool(pre_view and now_view and str(pre_view) != str(now_view)),
            "guidance_band": guidance.get("guidance_credibility_band"),
            "guidance_reliability": guidance.get("reliability_score"),
            "guidance_streak": guidance.get("recent_streak"),
        }
    except Exception as e:
        log.warning("get_earnings_recap(%s) failed: %s", sym, e)
        return None


def fetch_latest_earnings_event(symbol: str) -> dict | None:
    """Return the most recent earnings_events row for symbol. None on miss/error."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT * FROM earnings_events
                WHERE symbol = :sym
                ORDER BY report_date DESC
                LIMIT 1
            """), {"sym": sym}).fetchone()
        if row is None:
            return None
        result = dict(row._mapping)
        result["preview_json"] = _json_loads_safe(result.get("preview_json"))
        result["actual_json"] = _json_loads_safe(result.get("actual_json"))
        result["review_json"] = _json_loads_safe(result.get("review_json"))
        return result
    except Exception as e:
        log.warning("fetch_latest_earnings_event(%s) failed: %s", sym, e)
        return None
