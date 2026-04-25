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
import time
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

FACTOR_EXPOSURE_ENABLED = os.getenv("FACTOR_EXPOSURE_ENABLED", "1").lower() in ("1", "true", "yes")
FACTOR_DEPTH_ENABLED = os.getenv("FACTOR_DEPTH_ENABLED", "1").lower() in ("1", "true", "yes")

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
_SPY_SYMBOL = "SPY"       # market proxy for beta regression

# Sector median forward PE for value scoring (approximate S&P 500 sector medians)
_SECTOR_MEDIAN_PE: dict[str, float] = {
    "Technology": 28.0, "Communication Services": 22.0,
    "Consumer Cyclical": 22.0, "Consumer Defensive": 21.0,
    "Healthcare": 20.0, "Industrials": 20.0,
    "Financial Services": 14.0, "Energy": 12.0,
    "Utilities": 17.0, "Real Estate": 18.0,
    "Basic Materials": 16.0,
}
_DEFAULT_SECTOR_PE = 20.0

# Phase 7.47 — Multi-input Value factor. Single-axis P/E missed quality-
# at-a-fair-price portfolios (AAPL P/E 30 with strong FCF yield, Buffett
# financials with sub-sector P/B). Composite uses 3 sector-normalized
# components: P/E, FCF yield, dividend yield.
#
# The medians below are derived from the actual data distribution in
# `analyst_rankings.checklist_json` and `screen_results` (queried via
# `percentile_cont(0.5)` over the universe — see scripts/sector_medians.py).
# Using textbook S&P 500 sector medians produced miscalibrated scores
# because FCF yield is computed differently across data sources (FCF/EV vs
# FCF/market_cap; trailing vs forward). Self-calibrating against our own
# data distribution keeps the per-component z-scores meaningful.
_SECTOR_MEDIAN_FCF_YIELD: dict[str, float] = {
    "Technology": 0.020, "Communication Services": 0.029, "Consumer Cyclical": 0.068,
    "Consumer Defensive": 0.037, "Healthcare": 0.064, "Industrials": 0.042,
    "Financial Services": 0.143, "Energy": 0.008, "Utilities": 0.012,
    "Real Estate": 0.042, "Basic Materials": 0.040,
}
_DEFAULT_SECTOR_FCF_YIELD = 0.040

_SECTOR_MEDIAN_DIV_YIELD: dict[str, float] = {
    "Technology": 0.009, "Communication Services": 0.012, "Consumer Cyclical": 0.018,
    "Consumer Defensive": 0.032, "Healthcare": 0.022, "Industrials": 0.012,
    "Financial Services": 0.020, "Energy": 0.028, "Utilities": 0.027,
    "Real Estate": 0.040, "Basic Materials": 0.010,
}
_DEFAULT_SECTOR_DIV_YIELD = 0.018

# Phase 7.47 — bump on every formula change so existing cached factor results
# invalidate cleanly across rolling deploys without manual eviction.
_VALUE_FORMULA_VERSION = "v2-multi-input"

# ---------------------------------------------------------------------------
# Process-level TTL cache
# ---------------------------------------------------------------------------
_FACTOR_CACHE: dict[str, tuple[float, dict]] = {}
_FACTOR_CACHE_TTL = 120  # seconds


def _factor_cache_get(key: str) -> dict | None:
    entry = _FACTOR_CACHE.get(key)
    if entry and (time.monotonic() - entry[0]) < _FACTOR_CACHE_TTL:
        return entry[1]
    return None


def _factor_cache_set(key: str, value: dict) -> None:
    _FACTOR_CACHE[key] = (time.monotonic(), value)


def invalidate_factor_cache(user_id: str | None = None) -> None:
    if user_id:
        prefix = f"{user_id}:"
        keys = [k for k in _FACTOR_CACHE if k.startswith(prefix)]
        for k in keys:
            _FACTOR_CACHE.pop(k, None)
    else:
        _FACTOR_CACHE.clear()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _compute_value_score_multi(symbol: str, conn) -> tuple[float | None, list[str]]:
    """
    Phase 7.47 — multi-input Value score.

    Combines up to three sector-normalized components: forward P/E, FCF yield,
    dividend yield. Each is computed against an S&P 500 sector median. The
    final score is the equal-weighted mean of resolvable components, clamped
    to [-1, 1]. Returns (None, []) when none of the inputs are available so
    the caller can fall back to other paths.

    This replaces the single-axis P/E formula that incorrectly tagged quality-
    growth portfolios (Berkshire-style: AAPL, KO, AXP, MA, MCO) as "weak in
    value" purely on P/E. The composite gives credit for high FCF yield (AAPL),
    sub-sector P/B in financials (BAC, AXP), and dividend income.

    Returns:
        (score, components_used) where components_used is a list of strings
        like ["pe_fwd", "fcf_yield", "div_yield"] for telemetry.
    """
    sym_u = (symbol or "").upper().strip()
    if not sym_u:
        return None, []

    try:
        from .symbol_enrichment import get_enriched_symbols
        enr = get_enriched_symbols([sym_u]).get(sym_u, {})
    except Exception as e:
        log.debug("_compute_value_score_multi(%s) enrichment failed: %s", sym_u, e)
        return None, []

    sector = enr.get("sector")

    components: list[float] = []
    used: list[str] = []

    # 1. Forward P/E — inverse direction (lower is more value).
    pe = enr.get("pe_fwd")
    try:
        pe_f = float(pe) if pe is not None else None
    except (TypeError, ValueError):
        pe_f = None
    if pe_f is not None and pe_f > 0:
        median = _SECTOR_MEDIAN_PE.get(sector, _DEFAULT_SECTOR_PE) if sector else _DEFAULT_SECTOR_PE
        score = (median - pe_f) / max(median, 1e-6)
        components.append(max(-1.0, min(1.0, score)))
        used.append("pe_fwd")

    # 2. FCF yield — direct (higher is more value).
    fcfy = enr.get("fcf_yield")
    try:
        fcfy_f = float(fcfy) if fcfy is not None else None
    except (TypeError, ValueError):
        fcfy_f = None
    if fcfy_f is not None and abs(fcfy_f) > 1e-9:
        median = _SECTOR_MEDIAN_FCF_YIELD.get(sector, _DEFAULT_SECTOR_FCF_YIELD) if sector else _DEFAULT_SECTOR_FCF_YIELD
        score = (fcfy_f - median) / max(median, 0.005)
        components.append(max(-1.0, min(1.0, score)))
        used.append("fcf_yield")

    # 3. Dividend yield — direct (higher is more value, with diminishing returns).
    div = enr.get("div_yield")
    try:
        div_f = float(div) if div is not None else None
    except (TypeError, ValueError):
        div_f = None
    if div_f is not None and div_f >= 0:
        median = _SECTOR_MEDIAN_DIV_YIELD.get(sector, _DEFAULT_SECTOR_DIV_YIELD) if sector else _DEFAULT_SECTOR_DIV_YIELD
        score = (div_f - median) / max(median, 0.005)
        components.append(max(-1.0, min(1.0, score)))
        used.append("div_yield")

    if not components:
        return None, []

    # Equal-weighted mean. With diminishing returns from a single saturated
    # component (e.g. very high div yield) — clamping each to [-1, 1] before
    # averaging prevents any single dimension from swinging the composite.
    score = sum(components) / len(components)
    return round(max(-1.0, min(1.0, score)), 4), used


def _get_position_factor_scores(symbol: str, conn) -> dict | None:
    """
    Get factor scores for a symbol. Priority chain:
    1. screen_scores (best — screener z-scores), with Value upgraded
       to the Phase 7.47 multi-input composite when ≥2 components resolve.
    2. _compute_factor_scores_from_fundamentals (good — from raw data)
    3. None (honest — no data)
    """
    # Pre-compute multi-input value once; reused on both paths below.
    try:
        multi_value, _multi_used = _compute_value_score_multi(symbol, conn)
    except Exception as e:
        log.debug("_compute_value_score_multi(%s) raised: %s", symbol, e)
        multi_value, _multi_used = None, []

    # Priority 1: screen_scores (screener z-scores)
    try:
        row = conn.execute(text("""
            SELECT score_value, score_growth, score_quality, score_momentum
            FROM screen_scores
            WHERE symbol = :sym
            ORDER BY run_ts DESC
            LIMIT 1
        """), {"sym": symbol}).mappings().first()

        if row:
            scores = dict(row)
            scores.setdefault("score_risk", 0.0)
            for k in ("score_value", "score_growth", "score_quality", "score_momentum", "score_risk"):
                v = scores.get(k)
                if v is not None:
                    scores[k] = max(-1.0, min(1.0, float(v)))
                else:
                    scores[k] = 0.0
            # Phase 7.47 — override Value with the multi-input composite when
            # it has ≥2 resolved components. The single-axis P/E z-score in
            # screen_scores under-weights cash-flow and income value; the
            # composite fixes that. <2 components → fall through to whatever
            # screen_scores already had (typically still P/E-driven).
            if multi_value is not None and len(_multi_used) >= 2:
                scores["score_value"] = multi_value
            return scores
    except Exception:
        pass

    # Priority 2: compute from fundamentals (consensus, forensic, prices)
    try:
        result = _compute_factor_scores_from_fundamentals(symbol, conn)
        if result:
            # Phase 7.47 — overwrite the legacy single-axis value field with
            # the composite when available. Don't drop the fallback though —
            # if multi_value is None, the legacy P/E-only signal still
            # populates score_value (better than nothing).
            if multi_value is not None:
                result["score_value"] = multi_value
            return result
    except Exception:
        pass

    return None


def _get_daily_returns(symbol: str, conn, lookback_days: int = 252) -> list[float] | None:
    """Fetch daily close prices and return daily returns (chronological)."""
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

        closes.reverse()  # chronological
        returns = [(closes[i] - closes[i - 1]) / closes[i - 1]
                   for i in range(1, len(closes))
                   if closes[i - 1] > 0]
        return returns if len(returns) >= 20 else None
    except Exception:
        return None


def _compute_beta_from_prices(symbol: str, conn, lookback_days: int = 252) -> float | None:
    """
    Compute CAPM beta via covariance regression against SPY.
    Falls back to volatility-ratio if SPY data unavailable.
    """
    try:
        stock_returns = _get_daily_returns(symbol, conn, lookback_days)
        if not stock_returns:
            return None

        # Try proper beta = cov(stock, market) / var(market)
        market_returns = _get_daily_returns(_SPY_SYMBOL, conn, lookback_days)
        if market_returns and len(market_returns) >= 20:
            # Align to same length (use shorter)
            n = min(len(stock_returns), len(market_returns))
            sr = stock_returns[-n:]
            mr = market_returns[-n:]

            mean_s = sum(sr) / n
            mean_m = sum(mr) / n
            cov_sm = sum((sr[i] - mean_s) * (mr[i] - mean_m) for i in range(n)) / (n - 1)
            var_m = sum((mr[i] - mean_m) ** 2 for i in range(n)) / (n - 1)

            if var_m > 1e-12:
                beta = cov_sm / var_m
                return max(0.3, min(3.0, round(beta, 4)))

        # Fallback: volatility ratio
        n = len(stock_returns)
        mean = sum(stock_returns) / n
        variance = sum((r - mean) ** 2 for r in stock_returns) / (n - 1)
        annual_vol = math.sqrt(variance) * math.sqrt(252)
        beta = annual_vol / _SP500_ANNUAL_VOL
        return max(0.3, min(3.0, round(beta, 4)))

    except Exception as e:
        log.warning("_compute_beta_from_prices(%s) failed: %s", symbol, e)
        return None


def _compute_factor_scores_from_fundamentals(symbol: str, conn) -> dict | None:
    """
    Compute factor scores from raw data when screen_scores is unavailable.
    Uses consensus estimates, forensic signals, and price history.
    Returns {score_value, score_growth, score_quality, score_momentum, score_risk} or None.
    """
    scores: dict[str, float] = {}
    has_any = False

    # --- Value: forward PE vs sector median ---
    try:
        row = conn.execute(text("""
            SELECT ce.eps_est_mean, pp.mkt_price
            FROM consensus_estimates ce
            JOIN portfolio_positions pp ON UPPER(pp.symbol) = UPPER(ce.symbol)
            WHERE UPPER(ce.symbol) = :sym AND ce.eps_est_mean IS NOT NULL AND ce.eps_est_mean > 0
            ORDER BY ce.fetched_at DESC
            LIMIT 1
        """), {"sym": symbol.upper()}).fetchone()

        if row and row[0] and row[1] and float(row[1]) > 0 and float(row[0]) > 0:
            fwd_pe = float(row[1]) / float(row[0])
            # Sector from centralized enrichment (replaces LEFT JOIN screen_results)
            try:
                from .symbol_enrichment import get_enriched_symbols
                _enr = get_enriched_symbols([symbol.upper()])
                sector = _enr.get(symbol.upper(), {}).get("sector")
            except Exception:
                sector = None
            median_pe = _SECTOR_MEDIAN_PE.get(sector, _DEFAULT_SECTOR_PE) if sector else _DEFAULT_SECTOR_PE
            # Lower PE = more value. Score as (median - actual) / median, clipped.
            value_score = (median_pe - fwd_pe) / median_pe
            scores["score_value"] = max(-1.0, min(1.0, round(value_score, 4)))
            has_any = True
    except Exception:
        pass

    # --- Growth: consensus revenue growth estimate ---
    try:
        rows = conn.execute(text("""
            SELECT rev_est_mean, period_end
            FROM consensus_estimates
            WHERE UPPER(symbol) = :sym AND rev_est_mean IS NOT NULL AND rev_est_mean > 0
            ORDER BY period_end DESC
            LIMIT 2
        """), {"sym": symbol.upper()}).fetchall()

        if len(rows) >= 2:
            rev_future = float(rows[0][0])
            rev_past = float(rows[1][0])
            if rev_past > 0:
                growth_rate = (rev_future - rev_past) / rev_past
                # Normalize: 10% growth = ~0, 30%+ = +1, -10% = -1
                growth_score = (growth_rate - 0.10) / 0.20
                scores["score_growth"] = max(-1.0, min(1.0, round(growth_score, 4)))
                has_any = True
    except Exception:
        pass

    # --- Momentum: 12m-1m price momentum ---
    try:
        returns = _get_daily_returns(symbol, conn, lookback_days=270)
        if returns and len(returns) >= 230:
            # 12-month return (skip last 21 days for momentum reversal)
            mom_12m = 1.0
            for r in returns[-252:-21] if len(returns) >= 252 else returns[:-21]:
                mom_12m *= (1 + r)
            mom_12m -= 1.0
            # Normalize: 0% = ~0, ±40% = ±1
            mom_score = mom_12m / 0.40
            scores["score_momentum"] = max(-1.0, min(1.0, round(mom_score, 4)))
            has_any = True
        elif returns and len(returns) >= 60:
            # Shorter momentum: 3-month
            mom_3m = 1.0
            for r in returns[-63:]:
                mom_3m *= (1 + r)
            mom_3m -= 1.0
            mom_score = mom_3m / 0.20  # 20% = strong
            scores["score_momentum"] = max(-1.0, min(1.0, round(mom_score, 4)))
            has_any = True
    except Exception:
        pass

    # --- Quality: Piotroski F-score from forensic_signals ---
    try:
        row = conn.execute(text("""
            SELECT piotroski_f, accruals_ratio
            FROM forensic_signals
            WHERE UPPER(symbol) = :sym
            ORDER BY run_ts DESC
            LIMIT 1
        """), {"sym": symbol.upper()}).fetchone()

        if row and row[0] is not None:
            piotroski = float(row[0])
            # Piotroski 0-9: map to [-1, 1] where 4.5 = neutral
            quality_score = (piotroski - 4.5) / 4.5
            # Adjust for accruals: high accruals = lower quality
            if row[1] is not None:
                accruals = float(row[1])
                if abs(accruals) > 0.10:  # high accruals penalty
                    quality_score -= 0.2 if accruals > 0 else -0.1
            scores["score_quality"] = max(-1.0, min(1.0, round(quality_score, 4)))
            has_any = True
    except Exception:
        pass

    # --- Risk: annualized volatility vs market ---
    try:
        returns = _get_daily_returns(symbol, conn, lookback_days=252)
        if returns:
            n = len(returns)
            mean = sum(returns) / n
            variance = sum((r - mean) ** 2 for r in returns) / (n - 1)
            annual_vol = math.sqrt(variance) * math.sqrt(252)
            # Higher vol = higher risk score. Market vol ~18%.
            # Normalize: 18% = 0 (neutral), 36% = +1, 9% = -1
            risk_score = (annual_vol - _SP500_ANNUAL_VOL) / _SP500_ANNUAL_VOL
            scores["score_risk"] = max(-1.0, min(1.0, round(risk_score, 4)))
            has_any = True
    except Exception:
        pass

    if not has_any:
        return None

    # Fill missing factors with 0 (neutral)
    for k in ("score_value", "score_growth", "score_quality", "score_momentum", "score_risk"):
        scores.setdefault(k, 0.0)

    return scores


def _safe_json_dumps(obj) -> str:
    return json.dumps(obj, default=str)


# ---------------------------------------------------------------------------
# Core computations
# ---------------------------------------------------------------------------

def compute_portfolio_factor_loadings(account_id: str, conn, user_id: str | None = None) -> dict | None:
    """
    Compute weighted-average factor loadings for all positions in an account.
    Returns {beta, size, value, momentum, quality, risk, total_value, position_count,
             position_factors: {symbol: {weight, beta, ...}}}.
    Returns None if no positions or zero total value.
    """
    try:
        rows = conn.execute(text("""
            WITH latest_price AS (
                SELECT p.symbol, p.close
                FROM market_price_daily p
                JOIN (
                  SELECT symbol, MAX(ts) AS max_ts
                  FROM market_price_daily
                  WHERE region = :region
                  GROUP BY symbol
                ) latest
                  ON latest.symbol = p.symbol AND latest.max_ts = p.ts
                WHERE p.region = :region
            )
            SELECT
                pp.symbol,
                pp.qty,
                COALESCE(NULLIF(pp.mkt_price, 0.0), lp.close, 0.0) AS mkt_price,
                COALESCE(
                    NULLIF(pp.mkt_value, 0.0),
                    pp.qty * COALESCE(NULLIF(pp.mkt_price, 0.0), lp.close, 0.0),
                    0.0
                ) AS mkt_value
            FROM portfolio_positions pp
            LEFT JOIN latest_price lp
              ON UPPER(lp.symbol) = UPPER(pp.symbol)
            WHERE pp.account_id = :acct
              AND (pp.user_id = :uid OR pp.user_id IS NULL)
              AND COALESCE(pp.qty, 0) <> 0
        """), {"acct": account_id, "uid": user_id or "", "region": "us"}).mappings().all()
    except Exception as e:
        log.warning("compute_portfolio_factor_loadings: failed to fetch positions for %s/%s: %s", user_id, account_id, e)
        return None

    log.info("compute_portfolio_factor_loadings: account_id=%s user_id=%s rows=%d", account_id, user_id, len(rows))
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

    uid = user_id or "default"
    # Phase 7.47 — version-suffix the cache key so a deploy with a new Value
    # formula doesn't keep serving stale 120s cached factor scores from the
    # previous formula version.
    cache_key = f"{uid}:{account_id}:{region}:{_VALUE_FORMULA_VERSION}"
    cached = _factor_cache_get(cache_key)
    if cached is not None:
        log.info("factor cache hit for %s", cache_key)
        return cached

    try:
        eng = get_engine()
        run_ts = datetime.now(timezone.utc)

        with eng.connect() as conn:
            portfolio = compute_portfolio_factor_loadings(account_id, conn, user_id=uid)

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

        # --- Interpretation + factor drivers ---
        interpretation_parts = []
        beta_val = tilts_json.get("beta") if isinstance(tilts_json, dict) else None
        if isinstance(beta_val, dict):
            beta_val = beta_val.get("portfolio", beta_val.get("tilt", beta_val.get("value")))
        beta_val = float(beta_val) if beta_val is not None and not isinstance(beta_val, dict) else None
        if beta_val and beta_val > 1.3:
            interpretation_parts.append(f"High beta ({beta_val:.1f}×) — your portfolio amplifies market moves")
        elif beta_val and beta_val < 0.8:
            interpretation_parts.append(f"Low beta ({beta_val:.1f}×) — defensive positioning, less market sensitivity")
        growth_val = tilts_json.get("growth") if isinstance(tilts_json, dict) else None
        if isinstance(growth_val, dict):
            growth_val = growth_val.get("portfolio", growth_val.get("tilt"))
        growth_val = float(growth_val) if growth_val is not None and not isinstance(growth_val, dict) else None
        value_val = tilts_json.get("value") if isinstance(tilts_json, dict) else None
        if isinstance(value_val, dict):
            value_val = value_val.get("portfolio", value_val.get("tilt"))
        value_val = float(value_val) if value_val is not None and not isinstance(value_val, dict) else None
        if growth_val and growth_val > 0.2:
            interpretation_parts.append("Growth-tilted — high-growth holdings dominate")
        elif value_val and value_val > 0.2:
            interpretation_parts.append("Value-tilted — cheap stocks with potential mean-reversion risk")
        if not interpretation_parts:
            interpretation_parts.append("Balanced factor exposure — no extreme tilts")
        interpretation = ". ".join(interpretation_parts) + "."

        # Factor drivers — top 2 contributors per factor from top_contributors
        factor_drivers = {}
        if isinstance(top_contributors, dict):
            for factor_name, contributors in top_contributors.items():
                if isinstance(contributors, list):
                    factor_drivers[factor_name] = contributors[:2]

        result = {
            "ok": True,
            "account_id": account_id,
            "factor_json": factor_json,
            "benchmark_json": benchmark_json,
            "tilts_json": tilts_json,
            "active_risk": active_risk,
            "top_contributors_json": top_contributors,
            "interpretation": interpretation,
            "factor_drivers": factor_drivers,
            "position_count": portfolio["position_count"],
            "total_value": portfolio["total_value"],
        }
        _factor_cache_set(cache_key, result)
        return result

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


# ---------------------------------------------------------------------------
# Per-symbol factor scores (Phase 2 depth)
# ---------------------------------------------------------------------------

def _classify_style_box(market_cap: float | None, value_score: float, growth_score: float) -> str:
    """
    Morningstar-style 3x3 classification: size × style.
    Returns e.g. "large_growth", "mid_blend", "small_value".
    """
    if market_cap is None or market_cap >= 10e9:
        size = "large"
    elif market_cap >= 2e9:
        size = "mid"
    else:
        size = "small"

    diff = growth_score - value_score
    if diff > 0.2:
        style = "growth"
    elif diff < -0.2:
        style = "value"
    else:
        style = "blend"

    return f"{size}_{style}"


def fetch_symbol_factor_scores(symbol: str) -> dict | None:
    """
    Per-symbol factor scores for analyst.py integration.
    Cached in symbol_factor_scores table (7-day TTL).
    Returns {symbol, beta, value, growth, momentum, quality, risk, style_box} or None.
    """
    if not FACTOR_DEPTH_ENABLED:
        return None
    sym = (symbol or "").strip().upper()
    if not sym:
        return None

    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Check cache
            cutoff = (datetime.now(timezone.utc) - __import__("datetime").timedelta(days=7)).isoformat()
            cached = conn.execute(text("""
                SELECT beta, value_score, growth_score, momentum_score, quality_score,
                       risk_score, style_box
                FROM symbol_factor_scores
                WHERE symbol = :sym AND region = 'us' AND run_ts >= :cutoff
                LIMIT 1
            """), {"sym": sym, "cutoff": cutoff}).fetchone()

            if cached:
                return {
                    "symbol": sym,
                    "beta": cached[0],
                    "value": cached[1],
                    "growth": cached[2],
                    "momentum": cached[3],
                    "quality": cached[4],
                    "risk": cached[5],
                    "style_box": cached[6],
                }

            # Compute fresh
            factor_scores = _get_position_factor_scores(sym, conn)
            beta = _compute_beta_from_prices(sym, conn)

            if factor_scores is None and beta is None:
                return None

            fs = factor_scores or {}
            value_s = fs.get("score_value", 0.0)
            growth_s = fs.get("score_growth", 0.0)
            momentum_s = fs.get("score_momentum", 0.0)
            quality_s = fs.get("score_quality", 0.0)
            risk_s = fs.get("score_risk", 0.0)
            beta_val = beta if beta is not None else 1.0

            # Get market cap for style box via centralized enrichment
            market_cap = None
            try:
                from .symbol_enrichment import get_enriched_symbols
                _enr_mc = get_enriched_symbols([sym])
                mc_val = _enr_mc.get(sym, {}).get("market_cap")
                if mc_val is not None:
                    market_cap = float(mc_val)
            except Exception:
                pass

            style_box = _classify_style_box(market_cap, value_s, growth_s)
            now = datetime.now(timezone.utc).isoformat()

            # Upsert cache
            try:
                conn.execute(text(
                    "DELETE FROM symbol_factor_scores WHERE symbol = :sym AND region = 'us'"
                ), {"sym": sym})
                conn.execute(text("""
                    INSERT INTO symbol_factor_scores
                        (symbol, region, beta, size_score, value_score, growth_score,
                         momentum_score, quality_score, risk_score, style_box, run_ts)
                    VALUES (:sym, 'us', :beta, :size, :value, :growth,
                            :momentum, :quality, :risk, :style_box, :run_ts)
                """), {
                    "sym": sym, "beta": beta_val,
                    "size": math.log10(market_cap) if market_cap and market_cap > 0 else None,
                    "value": value_s, "growth": growth_s,
                    "momentum": momentum_s, "quality": quality_s, "risk": risk_s,
                    "style_box": style_box, "run_ts": now,
                })
                conn.commit()
            except Exception as e:
                log.debug("fetch_symbol_factor_scores: cache write failed for %s: %s", sym, e)

            return {
                "symbol": sym,
                "beta": beta_val,
                "value": value_s,
                "growth": growth_s,
                "momentum": momentum_s,
                "quality": quality_s,
                "risk": risk_s,
                "style_box": style_box,
            }

    except Exception as e:
        log.warning("fetch_symbol_factor_scores(%s) failed: %s", sym, e)
        return None


def compute_factor_return_attribution(account_id: str, conn, lookback_days: int = 30) -> dict | None:
    """
    Decompose portfolio returns into factor contributions over lookback period.
    Uses a simplified attribution: group positions by factor score terciles,
    compute weighted returns for each group.

    Returns {total_return_pct, beta_contribution, value_contribution,
             momentum_contribution, quality_contribution, residual} or None.
    """
    if not FACTOR_DEPTH_ENABLED:
        return None
    try:
        from datetime import timedelta
        cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days + 5)).strftime("%Y-%m-%d")

        # Get positions
        pos_rows = conn.execute(text("""
            SELECT symbol, COALESCE(mkt_value, qty * COALESCE(mkt_price, avg_cost, 0)) AS value
            FROM portfolio_positions
            WHERE account_id = :acct AND qty > 0
        """), {"acct": account_id}).fetchall()

        if not pos_rows or len(pos_rows) < 2:
            return None

        symbols = [r[0] for r in pos_rows]
        values = [float(r[1]) for r in pos_rows]
        total_val = sum(values)
        if total_val <= 0:
            return None
        weights = {symbols[i]: values[i] / total_val for i in range(len(symbols))}

        # Get returns for each position
        position_returns: dict[str, float] = {}
        for sym in symbols:
            rows = conn.execute(text("""
                SELECT close FROM market_price_daily
                WHERE symbol = :sym AND region = 'us' AND ts >= :cutoff
                ORDER BY ts ASC
            """), {"sym": sym, "cutoff": cutoff}).fetchall()
            closes = [float(r[0]) for r in rows if r[0]]
            if len(closes) >= 2:
                position_returns[sym] = (closes[-1] / closes[0]) - 1.0

        if len(position_returns) < 2:
            return None

        # Total portfolio return
        total_return = sum(weights.get(s, 0) * r for s, r in position_returns.items())

        # Get factor scores per position
        pos_factors: dict[str, dict] = {}
        for sym in symbols:
            if sym in position_returns:
                fs = _get_position_factor_scores(sym, conn) or {}
                beta = _compute_beta_from_prices(sym, conn) or 1.0
                pos_factors[sym] = {
                    "beta": beta,
                    "value": fs.get("score_value", 0.0),
                    "momentum": fs.get("score_momentum", 0.0),
                    "quality": fs.get("score_quality", 0.0),
                }

        # Simple factor attribution via cross-sectional regression proxy:
        # For each factor, split positions into high/low by factor score,
        # contribution ≈ correlation between factor score and weighted return
        factor_contributions: dict[str, float] = {}
        for factor in ("beta", "value", "momentum", "quality"):
            scored_rets = []
            for sym, ret in position_returns.items():
                if sym in pos_factors:
                    score = pos_factors[sym].get(factor, 0.0)
                    w = weights.get(sym, 0)
                    scored_rets.append((score, ret, w))

            if len(scored_rets) < 2:
                factor_contributions[factor] = 0.0
                continue

            # Weighted covariance of score × return as proxy for factor contribution
            w_total = sum(s[2] for s in scored_rets)
            if w_total < 1e-12:
                factor_contributions[factor] = 0.0
                continue
            mean_score = sum(s[0] * s[2] for s in scored_rets) / w_total
            mean_ret = sum(s[1] * s[2] for s in scored_rets) / w_total
            cov = sum(s[2] * (s[0] - mean_score) * (s[1] - mean_ret) for s in scored_rets) / w_total
            var_score = sum(s[2] * (s[0] - mean_score) ** 2 for s in scored_rets) / w_total
            if abs(var_score) < 1e-12:
                factor_contributions[factor] = 0.0
            else:
                # Factor return ≈ beta_factor × factor_spread
                factor_contributions[factor] = round(cov / var_score * mean_score, 6)

        residual = total_return - sum(factor_contributions.values())

        return {
            "total_return_pct": round(total_return * 100, 2),
            "beta_contribution": round(factor_contributions.get("beta", 0) * 100, 2),
            "value_contribution": round(factor_contributions.get("value", 0) * 100, 2),
            "momentum_contribution": round(factor_contributions.get("momentum", 0) * 100, 2),
            "quality_contribution": round(factor_contributions.get("quality", 0) * 100, 2),
            "residual": round(residual * 100, 2),
            "lookback_days": lookback_days,
        }

    except Exception as e:
        log.warning("compute_factor_return_attribution(%s) failed: %s", account_id, e)
        return None
