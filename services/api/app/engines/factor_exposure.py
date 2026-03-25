"""
factor_exposure.py
Computes portfolio-level factor loadings (market beta, growth, value, momentum, quality, risk)
and compares to an S&P 500 benchmark to identify unintended factor tilts.
"""
from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

FACTOR_EXPOSURE_ENABLED = os.getenv("FACTOR_EXPOSURE_ENABLED", "1").lower() in ("1", "true", "yes")

# S&P 500 benchmark factor profile
BENCHMARK_FACTORS: dict[str, float] = {
    "beta": 1.0,
    "growth": 0.0,
    "value": 0.0,
    "momentum": 0.0,
    "quality": 0.0,
    "risk": 0.0,
}

# Factor volatilities for active risk approximation
_FACTOR_VOLS: dict[str, float] = {
    "beta": 0.15,
    "growth": 0.07,
    "value": 0.08,
    "momentum": 0.10,
    "quality": 0.06,
    "risk": 0.06,
}

_SP500_ANNUAL_VOL = 0.18  # approximate S&P 500 annualized return volatility


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _get_position_factor_scores(symbol: str, conn) -> dict | None:
    """
    Query screen_scores for the latest row for a symbol.
    Falls back to screen_results if screen_scores is unavailable.
    Returns {score_value, score_growth, score_quality, score_momentum, score_risk} or None.
    """
    try:
        # Try screen_scores first
        row = conn.execute(text("""
            SELECT score_value, score_growth, score_quality, score_momentum
            FROM screen_scores
            WHERE symbol = :sym
            ORDER BY run_ts DESC
            LIMIT 1
        """), {"sym": symbol}).mappings().first()

        if row:
            scores = dict(row)
            # score_risk may or may not exist; default to 0 if absent
            scores.setdefault("score_risk", 0.0)
            # Screener stores z-scores (centered at 0, range ~[-2, +2]).
            # Clip to [-1, 1] for factor tilt computation.
            for k in ("score_value", "score_growth", "score_quality", "score_momentum", "score_risk"):
                v = scores.get(k)
                if v is not None:
                    scores[k] = max(-1.0, min(1.0, float(v)))
                else:
                    scores[k] = 0.0
            return scores

    except Exception:
        pass

    # Fallback to screen_results for basic factor approximation
    try:
        row = conn.execute(text("""
            SELECT score_total
            FROM screen_results
            WHERE symbol = :sym
            ORDER BY run_ts DESC
            LIMIT 1
        """), {"sym": symbol}).mappings().first()

        if row:
            # score_total is a weighted sum of z-scores (centered ~0, range ~[-3,+3])
            score_total = float(row["score_total"] or 0.0)
            normalized = max(-1.0, min(1.0, score_total))
            return {
                "score_value": normalized,
                "score_growth": normalized,
                "score_quality": normalized,
                "score_momentum": normalized,
                "score_risk": 0.0,
            }
    except Exception:
        pass

    return None


def _compute_beta_from_prices(symbol: str, conn, lookback_days: int = 252) -> float | None:
    """
    Approximate beta from price volatility: beta ≈ vol_symbol / SP500_vol.
    Returns None if fewer than 60 rows of history.
    """
    try:
        rows = conn.execute(text("""
            SELECT close
            FROM market_price_daily
            WHERE symbol = :sym
            ORDER BY ts DESC
            LIMIT :n
        """), {"sym": symbol, "n": lookback_days}).fetchall()

        closes = [float(r[0]) for r in rows if r[0] is not None]
        if len(closes) < 60:
            return None

        # Compute daily returns (rows are DESC so reverse for chronological order)
        closes.reverse()
        returns = [(closes[i] - closes[i - 1]) / closes[i - 1]
                   for i in range(1, len(closes))
                   if closes[i - 1] > 0]

        if len(returns) < 20:
            return None

        n = len(returns)
        mean = sum(returns) / n
        variance = sum((r - mean) ** 2 for r in returns) / (n - 1)
        daily_vol = math.sqrt(variance)
        annual_vol = daily_vol * math.sqrt(252)

        beta = annual_vol / _SP500_ANNUAL_VOL
        return max(0.3, min(3.0, beta))

    except Exception as e:
        log.warning("_compute_beta_from_prices(%s) failed: %s", symbol, e)
        return None


def _safe_json_dumps(obj) -> str:
    return json.dumps(obj, default=str)


# ---------------------------------------------------------------------------
# Core computations
# ---------------------------------------------------------------------------

def compute_portfolio_factor_loadings(account_id: str, conn) -> dict | None:
    """
    Compute weighted-average factor loadings for all positions in an account.
    Returns {beta, size, value, momentum, quality, risk, total_value, position_count,
             position_factors: {symbol: {weight, beta, ...}}}.
    Returns None if no positions or zero total value.
    """
    try:
        rows = conn.execute(text("""
            SELECT symbol, qty, mkt_price, mkt_value
            FROM portfolio_positions
            WHERE account_id = :acct
              AND COALESCE(qty, 0) <> 0
        """), {"acct": account_id}).mappings().all()
    except Exception as e:
        log.warning("compute_portfolio_factor_loadings: failed to fetch positions for %s: %s", account_id, e)
        return None

    if not rows:
        return None

    # Build position market values
    positions: list[dict] = []
    for r in rows:
        sym = str(r["symbol"]).upper().strip()
        qty = float(r["qty"] or 0.0)
        mkt_val = float(r["mkt_value"] or 0.0)
        mkt_price = float(r["mkt_price"] or 0.0)

        if mkt_val == 0.0 and mkt_price > 0:
            mkt_val = qty * mkt_price

        if mkt_val <= 0:
            continue

        positions.append({"symbol": sym, "qty": qty, "mkt_value": mkt_val})

    if not positions:
        return None

    total_value = sum(p["mkt_value"] for p in positions)
    if total_value <= 0:
        return None

    # Weighted factor accumulation
    weighted: dict[str, float] = {k: 0.0 for k in BENCHMARK_FACTORS}
    position_factors: dict[str, dict] = {}

    for pos in positions:
        sym = pos["symbol"]
        weight = pos["mkt_value"] / total_value

        factor_scores = _get_position_factor_scores(sym, conn)
        beta = _compute_beta_from_prices(sym, conn)

        pos_factors: dict[str, float] = {
            "weight": round(weight, 6),
            "beta": beta if beta is not None else 1.0,
        }

        if factor_scores:
            pos_factors["value"] = factor_scores.get("score_value", 0.0)
            pos_factors["momentum"] = factor_scores.get("score_momentum", 0.0)
            pos_factors["quality"] = factor_scores.get("score_quality", 0.0)
            pos_factors["risk"] = factor_scores.get("score_risk", 0.0)
            pos_factors["growth"] = factor_scores.get("score_growth", 0.0)
        else:
            for f in ("value", "momentum", "quality", "risk", "growth"):
                pos_factors[f] = 0.0

        position_factors[sym] = pos_factors

        # Accumulate weighted factors
        weighted["beta"] += weight * pos_factors["beta"]
        weighted["value"] += weight * pos_factors["value"]
        weighted["momentum"] += weight * pos_factors["momentum"]
        weighted["quality"] += weight * pos_factors["quality"]
        weighted["risk"] += weight * pos_factors["risk"]
        weighted["growth"] += weight * pos_factors["growth"]

    return {
        "beta": round(weighted["beta"], 4),
        "growth": round(weighted["growth"], 4),
        "value": round(weighted["value"], 4),
        "momentum": round(weighted["momentum"], 4),
        "quality": round(weighted["quality"], 4),
        "risk": round(weighted["risk"], 4),
        "total_value": round(total_value, 2),
        "position_count": len(positions),
        "position_factors": position_factors,
    }


def compute_tilts(portfolio_factors: dict) -> dict:
    """
    Compute portfolio tilts = portfolio[factor] - benchmark[factor].
    Adds qualitative interpretation for each factor tilt.
    """
    tilts: dict[str, dict] = {}
    for factor, bench_val in BENCHMARK_FACTORS.items():
        port_val = portfolio_factors.get(factor, 0.0)
        tilt = port_val - bench_val
        abs_tilt = abs(tilt)

        if abs_tilt < 0.2:
            label = "neutral"
        elif abs_tilt < 0.5:
            label = "mild_overweight" if tilt > 0 else "mild_underweight"
        else:
            label = "significant_overweight" if tilt > 0 else "significant_underweight"

        tilts[factor] = {
            "portfolio": round(port_val, 4),
            "benchmark": round(bench_val, 4),
            "tilt": round(tilt, 4),
            "label": label,
        }
    return tilts


def compute_active_risk(tilts: dict) -> float:
    """
    Approximate annualized tracking error (active risk) from factor tilts.
    active_risk ≈ sqrt(sum of (tilt * factor_vol)^2 for each factor).
    Capped at 0.30.
    """
    variance = 0.0
    for factor, tilt_data in tilts.items():
        tilt = tilt_data["tilt"] if isinstance(tilt_data, dict) else float(tilt_data)
        vol = _FACTOR_VOLS.get(factor, 0.05)
        variance += (tilt * vol) ** 2

    active_risk = math.sqrt(variance)
    return round(min(0.30, active_risk), 4)


def _compute_top_contributors(position_factors: dict, tilts: dict) -> dict:
    """
    For each factor, find top 3 positions by absolute weighted contribution to the tilt.
    """
    top: dict[str, list] = {}
    for factor in BENCHMARK_FACTORS:
        contributions = []
        for sym, pf in position_factors.items():
            weight = pf.get("weight", 0.0)
            val = pf.get(factor, 0.0)
            bench = BENCHMARK_FACTORS.get(factor, 0.0)
            contrib = weight * (val - bench)
            contributions.append({"symbol": sym, "contribution": round(contrib, 4), "weight": round(weight, 4)})
        contributions.sort(key=lambda x: abs(x["contribution"]), reverse=True)
        top[factor] = contributions[:3]
    return top


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_factor_exposure(
    account_id: str,
    user_id: str | None = None,
    region: str = "us",
) -> dict:
    """
    Compute factor loadings → tilts → active_risk and persist to portfolio_factor_exposure.
    Returns {"ok": True, "factor_json": ..., "tilts_json": ..., "active_risk": ...}.
    Never raises.
    """
    if not FACTOR_EXPOSURE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        eng = get_engine()
        run_ts = datetime.now(timezone.utc)

        with eng.connect() as conn:
            portfolio = compute_portfolio_factor_loadings(account_id, conn)

            if portfolio is None:
                return {"ok": True, "account_id": account_id, "position_count": 0, "message": "no_positions"}

            tilts = compute_tilts(portfolio)
            active_risk = compute_active_risk(tilts)
            top_contributors = _compute_top_contributors(portfolio["position_factors"], tilts)

            factor_json = {k: portfolio[k] for k in BENCHMARK_FACTORS}
            benchmark_json = dict(BENCHMARK_FACTORS)
            tilts_json = tilts

            factor_str = _safe_json_dumps(factor_json)
            benchmark_str = _safe_json_dumps(benchmark_json)
            tilts_str = _safe_json_dumps(tilts_json)
            top_str = _safe_json_dumps(top_contributors)

            # Delete existing row for this account, then insert fresh
            conn.execute(text(
                "DELETE FROM portfolio_factor_exposure WHERE account_id = :acct"
            ), {"acct": account_id})

            conn.execute(text("""
                INSERT INTO portfolio_factor_exposure
                    (account_id, user_id, run_ts, factor_json, benchmark_json,
                     tilts_json, active_risk, top_contributors_json)
                VALUES
                    (:acct, :uid, :run_ts, :factor_json, :benchmark_json,
                     :tilts_json, :active_risk, :top_contributors_json)
            """), {
                "acct": account_id,
                "uid": user_id,
                "run_ts": run_ts,
                "factor_json": factor_str,
                "benchmark_json": benchmark_str,
                "tilts_json": tilts_str,
                "active_risk": active_risk,
                "top_contributors_json": top_str,
            })

            conn.commit()

        return {
            "ok": True,
            "account_id": account_id,
            "factor_json": factor_json,
            "benchmark_json": benchmark_json,
            "tilts_json": tilts_json,
            "active_risk": active_risk,
            "top_contributors_json": top_contributors,
            "position_count": portfolio["position_count"],
            "total_value": portfolio["total_value"],
        }

    except Exception as e:
        log.exception("run_factor_exposure(%s) failed: %s", account_id, e)
        return {"ok": False, "error": str(e)}


def fetch_factor_exposure(account_id: str) -> dict | None:
    """
    Return the latest portfolio_factor_exposure row for an account, or None.
    Never raises.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT account_id, user_id, run_ts, factor_json, benchmark_json,
                       tilts_json, active_risk, top_contributors_json, created_at
                FROM portfolio_factor_exposure
                WHERE account_id = :acct
                ORDER BY run_ts DESC
                LIMIT 1
            """), {"acct": account_id}).mappings().first()

        if row is None:
            return None

        result = dict(row)
        # Deserialize JSON columns
        for col in ("factor_json", "benchmark_json", "tilts_json", "top_contributors_json"):
            val = result.get(col)
            if isinstance(val, str):
                try:
                    result[col] = json.loads(val)
                except Exception:
                    pass
        return result

    except Exception as e:
        log.warning("fetch_factor_exposure(%s) failed: %s", account_id, e)
        return None
