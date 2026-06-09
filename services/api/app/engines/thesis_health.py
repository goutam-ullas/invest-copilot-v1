"""Thesis health scoring — deterministic comparison of current signals vs stored thesis.

For each portfolio symbol, checks whether the investment thesis is intact,
under pressure, or confirmed by recent events. No LLM calls.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone, timedelta

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

THESIS_HEALTH_ENABLED = os.getenv("THESIS_HEALTH_ENABLED", "1").lower() in ("1", "true", "yes")
THESIS_HEALTH_LOOKBACK_DAYS = int(os.getenv("THESIS_HEALTH_LOOKBACK_DAYS", "7"))


def _json_loads_safe(val):
    if val is None:
        return None
    if isinstance(val, dict):
        return val
    try:
        return json.loads(val)
    except Exception:
        return None


def _compute_symbol_health(conn, symbol: str, user_id: str, thesis: dict, lookback_days: int) -> dict:
    """Score a single symbol's thesis health against recent signals. Returns a health dict."""
    view = (thesis.get("view") or "").upper()
    conviction = thesis.get("conviction") or 0
    thesis_json = _json_loads_safe(thesis.get("thesis_json")) or {}
    target_base = thesis_json.get("target_base") or thesis_json.get("target_price")
    target_high = thesis_json.get("target_high")
    target_low = thesis_json.get("target_low")
    is_positive = view in ("POSITIVE", "BUY", "OUTPERFORM")

    cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
    score = 0
    reasons = []

    # --- Earnings actuals ---
    try:
        row = conn.execute(text(
            "SELECT surprise_dir, surprise_pct FROM earnings_actuals "
            "WHERE symbol = :sym AND reported_at >= :cutoff "
            "ORDER BY reported_at DESC LIMIT 1"
        ), {"sym": symbol, "cutoff": cutoff}).fetchone()
        if row:
            surprise_dir = (row[0] or "").lower()
            if surprise_dir == "beat":
                if is_positive:
                    score += 2
                    reasons.append("Earnings beat confirms thesis")
                else:
                    score -= 1
                    reasons.append("Earnings beat challenges bearish thesis")
            elif surprise_dir == "miss":
                if is_positive:
                    score -= 2
                    reasons.append("Earnings miss challenges thesis")
                else:
                    score += 2
                    reasons.append("Earnings miss confirms cautious thesis")
    except Exception:
        pass

    # --- Estimate revisions ---
    try:
        rows = conn.execute(text(
            "SELECT direction FROM estimate_revisions "
            "WHERE symbol = :sym AND revision_date >= :cutoff "
            "ORDER BY revision_date DESC LIMIT 3"
        ), {"sym": symbol, "cutoff": cutoff}).fetchall()
        if rows:
            ups = sum(1 for r in rows if (r[0] or "").lower() == "up")
            downs = sum(1 for r in rows if (r[0] or "").lower() == "down")
            net = ups - downs
            if (net > 0 and is_positive) or (net < 0 and not is_positive):
                score += 1
                reasons.append(f"Estimate revisions ({ups} up, {downs} down) align with thesis")
            elif (net < 0 and is_positive) or (net > 0 and not is_positive):
                score -= 1
                reasons.append(f"Estimate revisions ({ups} up, {downs} down) diverge from thesis")
    except Exception:
        pass

    # --- Sell-side ratings ---
    try:
        row = conn.execute(text(
            "SELECT consensus_rating FROM sell_side_ratings "
            "WHERE symbol = :sym ORDER BY run_ts DESC LIMIT 1"
        ), {"sym": symbol}).fetchone()
        if row and row[0]:
            rating = float(row[0])
            if is_positive and rating >= 3.5:
                score += 1
                reasons.append("Street consensus aligns with positive thesis")
            elif is_positive and rating <= 2.5:
                score -= 1
                reasons.append("Street consensus diverges from positive thesis")
            elif not is_positive and rating <= 2.5:
                score += 1
                reasons.append("Street caution aligns with thesis")
    except Exception:
        pass

    # --- Insider signals ---
    try:
        row = conn.execute(text(
            "SELECT net_buy_90d_usd, exec_buy_count, exec_sell_count "
            "FROM insider_signals WHERE symbol = :sym "
            "ORDER BY run_ts DESC LIMIT 1"
        ), {"sym": symbol}).fetchone()
        if row:
            net_buy = float(row[0] or 0)
            if is_positive and net_buy > 0:
                score += 1
                reasons.append("Insider buying supports positive thesis")
            elif is_positive and net_buy < -500_000:
                score -= 1
                reasons.append("Insider selling contradicts positive thesis")
    except Exception:
        pass

    # --- Material news events ---
    try:
        rows = conn.execute(text(
            "SELECT ne.severity FROM news_events ne "
            "JOIN news_event_symbol_link sl ON ne.article_id = sl.article_id "
            "WHERE sl.symbol = :sym AND ne.is_material = :mat "
            "AND ne.classified_at >= :cutoff "
            "ORDER BY ne.classified_at DESC LIMIT 5"
        ), {"sym": symbol, "cutoff": cutoff, "mat": True}).fetchall()
        if rows:
            pos = sum(1 for r in rows if (r[0] or "").lower() in ("positive", "bullish"))
            neg = sum(1 for r in rows if (r[0] or "").lower() in ("negative", "bearish"))
            if (pos > neg and is_positive) or (neg > pos and not is_positive):
                score += 1
                reasons.append(f"Material news sentiment ({pos} pos, {neg} neg) supports thesis")
            elif (neg > pos and is_positive) or (pos > neg and not is_positive):
                score -= 1
                reasons.append(f"Material news sentiment ({pos} pos, {neg} neg) challenges thesis")
    except Exception:
        pass

    # --- Price vs target range ---
    try:
        row = conn.execute(text(
            "SELECT close FROM market_price_daily "
            "WHERE symbol = :sym ORDER BY ts DESC LIMIT 1"
        ), {"sym": symbol}).fetchone()
        if row and target_base:
            price = float(row[0])
            if target_high and price > float(target_high):
                score += 1
                reasons.append("Price above target high — thesis playing out strongly")
            elif target_low and price < float(target_low):
                score -= 1
                reasons.append("Price below target low — under pressure")
    except Exception:
        pass

    # --- Current LA conviction vs thesis conviction ---
    conviction_delta = 0
    try:
        row = conn.execute(text(
            "SELECT conviction FROM analyst_research "
            "WHERE symbol = :sym AND model_version = 'lead_analyst:v1' "
            "ORDER BY run_ts DESC LIMIT 1"
        ), {"sym": symbol}).fetchone()
        if row and row[0] is not None:
            conviction_delta = int(row[0]) - int(conviction)
    except Exception:
        pass

    # Map score to status
    if score >= 3:
        status = "playing_out"
    elif score >= 1:
        status = "on_track"
    elif score >= -1:
        status = "watch"
    else:
        status = "threatened"

    return {
        "symbol": symbol,
        "status": status,
        "score": score,
        "reasons": reasons,
        "reason": reasons[0] if reasons else ("No recent signals" if score == 0 else "Mixed signals"),
        "conviction_delta": conviction_delta,
        "signals_checked": len(reasons),
    }


def compute_thesis_health(user_id: str, symbols: list[str]) -> list[dict]:
    """Compute thesis health for a list of symbols.

    Returns [{symbol, status, reason, conviction_delta, signals_checked}, ...].
    Never raises.
    """
    if not THESIS_HEALTH_ENABLED or not symbols:
        return []
    try:
        eng = get_engine()
        results = []
        with eng.connect() as conn:
            for sym in symbols:
                sym = sym.strip().upper()
                # Try user-specific thesis first, then fall back to system thesis (user_id='system')
                thesis = None
                try:
                    row = conn.execute(text(
                        "SELECT id, symbol, user_id, view, conviction, thesis_json, status "
                        "FROM thesis_versions "
                        "WHERE symbol = :sym AND user_id = :uid AND status = 'active' "
                        "ORDER BY version_number DESC LIMIT 1"
                    ), {"sym": sym, "uid": user_id}).fetchone()
                    if row:
                        thesis = dict(row._mapping)
                        thesis["thesis_json"] = _json_loads_safe(thesis.get("thesis_json"))
                except Exception:
                    pass

                if not thesis:
                    # Fall back to Lead Analyst research (most common source of thesis data)
                    try:
                        row = conn.execute(text(
                            "SELECT symbol, view, conviction, thesis_json, target_range "
                            "FROM analyst_research "
                            "WHERE symbol = :sym AND model_version = 'lead_analyst:v1' "
                            "ORDER BY run_ts DESC LIMIT 1"
                        ), {"sym": sym}).fetchone()
                        if row:
                            d = dict(row._mapping)
                            tj = _json_loads_safe(d.get("thesis_json")) or {}
                            tr = _json_loads_safe(d.get("target_range")) or {}
                            thesis = {
                                "view": d.get("view"),
                                "conviction": d.get("conviction"),
                                "thesis_json": {
                                    "target_base": tj.get("target_base") or tr.get("target_base"),
                                    "target_high": tj.get("target_high") or tr.get("target_high"),
                                    "target_low": tj.get("target_low") or tr.get("target_low"),
                                },
                            }
                    except Exception:
                        pass

                if not thesis:
                    # Fall back to analyst_rankings (target_range is JSONB, not flat columns)
                    try:
                        row = conn.execute(text(
                            "SELECT symbol, analyst_view, conviction, target_range "
                            "FROM analyst_rankings "
                            "WHERE symbol = :sym "
                            "ORDER BY run_ts DESC LIMIT 1"
                        ), {"sym": sym}).fetchone()
                        if row:
                            d = dict(row._mapping)
                            tr = _json_loads_safe(d.get("target_range")) or {}
                            thesis = {
                                "view": d.get("analyst_view"),
                                "conviction": d.get("conviction"),
                                "thesis_json": {
                                    "target_base": tr.get("target_base"),
                                    "target_high": tr.get("target_high"),
                                    "target_low": tr.get("target_low"),
                                },
                            }
                    except Exception:
                        pass

                if not thesis:
                    results.append({
                        "symbol": sym,
                        "status": "on_track",
                        "score": 0,
                        "reason": "No thesis or analyst data available",
                        "conviction_delta": 0,
                        "signals_checked": 0,
                    })
                    continue

                health = _compute_symbol_health(
                    conn, sym, user_id, thesis, THESIS_HEALTH_LOOKBACK_DAYS
                )
                results.append(health)
        return results
    except Exception as e:
        log.exception("compute_thesis_health failed: %s", e)
        return []
