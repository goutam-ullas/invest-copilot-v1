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
from .expectations import read_pref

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


def _safe_query(conn, sql, params):
    """Run a query inside a SAVEPOINT so failures don't poison the PostgreSQL transaction."""
    try:
        with conn.begin_nested():
            return conn.execute(text(sql), params).fetchall()
    except Exception:
        return None


def _safe_query_one(conn, sql, params):
    """Run a single-row query inside a SAVEPOINT."""
    rows = _safe_query(conn, sql, params)
    return rows[0] if rows else None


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
    row = _safe_query_one(conn,
        "SELECT surprise_dir, surprise_pct FROM earnings_actuals "
        "WHERE symbol = :sym AND reported_at >= :cutoff "
        "ORDER BY reported_at DESC LIMIT 1",
        {"sym": symbol, "cutoff": cutoff})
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

    # --- Estimate revisions ---
    rows = _safe_query(conn,
        "SELECT direction FROM estimate_revisions "
        "WHERE symbol = :sym AND revision_date >= :cutoff "
        "ORDER BY revision_date DESC LIMIT 3",
        {"sym": symbol, "cutoff": cutoff})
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

    # --- Sell-side ratings ---
    row = _safe_query_one(conn,
        "SELECT consensus_rating FROM sell_side_ratings "
        "WHERE symbol = :sym ORDER BY run_ts DESC LIMIT 1",
        {"sym": symbol})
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

    # --- Insider signals ---
    row = _safe_query_one(conn,
        "SELECT net_buy_90d_usd, exec_buy_count, exec_sell_count "
        "FROM insider_signals WHERE symbol = :sym "
        "ORDER BY run_ts DESC LIMIT 1",
        {"sym": symbol})
    if row:
        net_buy = float(row[0] or 0)
        if is_positive and net_buy > 0:
            score += 1
            reasons.append("Insider buying supports positive thesis")
        elif is_positive and net_buy < -500_000:
            score -= 1
            reasons.append("Insider selling contradicts positive thesis")

    # --- Material news events ---
    rows = _safe_query(conn,
        "SELECT ne.severity FROM news_events ne "
        "JOIN news_event_symbol_link sl ON ne.article_id = sl.article_id "
        "WHERE sl.symbol = :sym AND ne.is_material = 1 "
        "AND ne.classified_at >= :cutoff "
        "ORDER BY ne.classified_at DESC LIMIT 5",
        {"sym": symbol, "cutoff": cutoff})
    if rows:
        pos = sum(1 for r in rows if (r[0] or "").lower() in ("positive", "bullish"))
        neg = sum(1 for r in rows if (r[0] or "").lower() in ("negative", "bearish"))
        if (pos > neg and is_positive) or (neg > pos and not is_positive):
            score += 1
            reasons.append(f"Material news sentiment ({pos} pos, {neg} neg) supports thesis")
        elif (neg > pos and is_positive) or (pos > neg and not is_positive):
            score -= 1
            reasons.append(f"Material news sentiment ({pos} pos, {neg} neg) challenges thesis")

    # --- Price vs target range ---
    row = _safe_query_one(conn,
        "SELECT close FROM market_price_daily "
        "WHERE symbol = :sym ORDER BY ts DESC LIMIT 1",
        {"sym": symbol})
    if row and target_base:
        price = float(row[0])
        if target_high and price > float(target_high):
            score += 1
            reasons.append("Price above target high — thesis playing out strongly")
        elif target_low and price < float(target_low):
            score -= 1
            reasons.append("Price below target low — under pressure")

    # --- Current LA conviction vs thesis conviction ---
    conviction_delta = 0
    row = _safe_query_one(conn,
        "SELECT conviction FROM analyst_research "
        f"WHERE symbol = :sym AND {read_pref.mv_filter()} "
        f"ORDER BY {read_pref.mv_prefer_order()}run_ts DESC LIMIT 1",
        {"sym": symbol})
    if row and row[0] is not None:
        conviction_delta = int(row[0]) - int(conviction)

    # Map score to status. score 0 = no concerning signals → on_track, NOT
    # "watch" — a quiet thesis (most holdings, most days) must not read as
    # "needs attention" (that floods the Today surface with amber). Only a
    # net-negative signal (≤ -1) flags watch; ≤ -2 flags threatened.
    if score >= 3:
        status = "playing_out"
    elif score >= 0:
        status = "on_track"
    elif score == -1:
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
                thesis = None
                row = _safe_query_one(conn,
                    "SELECT id, symbol, user_id, view, conviction, thesis_json, status "
                    "FROM thesis_versions "
                    "WHERE symbol = :sym AND user_id = :uid AND status = 'active' "
                    "ORDER BY version_number DESC LIMIT 1",
                    {"sym": sym, "uid": user_id})
                if row:
                    thesis = dict(row._mapping)
                    thesis["thesis_json"] = _json_loads_safe(thesis.get("thesis_json"))

                if not thesis:
                    row = _safe_query_one(conn,
                        "SELECT symbol, view, conviction, thesis_json, target_range "
                        "FROM analyst_research "
                        f"WHERE symbol = :sym AND {read_pref.mv_filter()} "
                        f"ORDER BY {read_pref.mv_prefer_order()}run_ts DESC LIMIT 1",
                        {"sym": sym})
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

                if not thesis:
                    row = _safe_query_one(conn,
                        "SELECT symbol, analyst_view, conviction, target_range "
                        "FROM analyst_rankings "
                        "WHERE symbol = :sym "
                        "ORDER BY run_ts DESC LIMIT 1",
                        {"sym": sym})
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
