"""Factor-attribution engine for stress decomposition.

Phase 7.55-B3: per-position rates and credit betas, used to attribute
a stress-scenario loss across (market, rates, credit) factors.

Math:
- rates_beta β_r is OLS of daily stock returns on daily Δ(10y yield in
  basis points). Captures duration sensitivity.
- credit_beta β_c is OLS of daily stock returns on (HYG_return -
  LQD_return) — a clean HY-vs-IG credit spread proxy. Captures
  credit-cycle sensitivity.
- Each scenario carries `implied_factor_moves: {rates_bp, credit_bp}`.
  Position contribution from each factor:
      market   = β_m × market_shock × value
      rates    = β_r × rates_bp × value
      credit   = β_c × credit_bp × value
  Attribution % = contribution / sum(contributions).

Gracefully degrades when factor reference series are missing from
`market_price_daily` (returns betas of 0, attribution collapses to
100% market). Until the ^TNX / HYG / LQD backfill lands the API
behaves identically to the prior single-market-shock stress.

Shipping note: the regression is intentionally a simple OLS
without HAC/Newey-West correction. Sufficient for retail-grade
attribution; institutional precision deferred.
"""

from __future__ import annotations

import math
from typing import Any

from sqlalchemy import text as _text


# Reference symbols for factor proxies. Same ticker conventions as the
# rest of market_price_daily ingestion.
RATES_FACTOR_SYMBOL = "^TNX"   # 10-year Treasury yield (in %)
CREDIT_HY_SYMBOL = "HYG"       # iShares iBoxx $ High Yield Corporate
CREDIT_IG_SYMBOL = "LQD"       # iShares iBoxx $ Investment Grade Corporate

LOOKBACK_DAYS = 252            # 1 trading year
MIN_OBSERVATIONS = 60          # below this we degrade to zero beta


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------


def _load_daily_closes(
    conn, symbol: str, lookback_days: int = LOOKBACK_DAYS
) -> list[tuple[str, float]]:
    """Load up to `lookback_days` of daily closes for `symbol`, ordered by ts."""
    rows = conn.execute(_text("""
        SELECT ts, close FROM market_price_daily
        WHERE symbol = :sym
        ORDER BY ts DESC
        LIMIT :n
    """), {"sym": symbol, "n": lookback_days}).fetchall()
    return [(str(ts), float(close)) for ts, close in reversed(rows)]


def _to_returns(closes: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """Convert price levels to simple daily returns."""
    out: list[tuple[str, float]] = []
    for i in range(1, len(closes)):
        prev = closes[i - 1][1]
        if prev > 0:
            out.append((closes[i][0], (closes[i][1] - prev) / prev))
    return out


def _to_yield_diffs_bp(closes: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """Convert ^TNX (yield %) levels to daily Δ(yield) in basis points.

    ^TNX is quoted as percent (e.g. 4.25). Δ in bp = (today - yesterday) × 100.
    """
    out: list[tuple[str, float]] = []
    for i in range(1, len(closes)):
        out.append((closes[i][0], (closes[i][1] - closes[i - 1][1]) * 100.0))
    return out


def _align_pairs(
    a: list[tuple[str, float]], b: list[tuple[str, float]]
) -> tuple[list[float], list[float]]:
    """Inner-join two timeseries on date. Return parallel arrays of values."""
    b_map = dict(b)
    xs: list[float] = []
    ys: list[float] = []
    for ts, av in a:
        bv = b_map.get(ts)
        if bv is None:
            continue
        xs.append(av)
        ys.append(bv)
    return xs, ys


# ---------------------------------------------------------------------------
# OLS
# ---------------------------------------------------------------------------


def _ols_beta(xs: list[float], ys: list[float]) -> float:
    """Plain OLS slope for y on x. Returns 0.0 if undefined."""
    n = min(len(xs), len(ys))
    if n < MIN_OBSERVATIONS:
        return 0.0
    mx = sum(xs[:n]) / n
    my = sum(ys[:n]) / n
    num = 0.0
    den = 0.0
    for i in range(n):
        dx = xs[i] - mx
        num += dx * (ys[i] - my)
        den += dx * dx
    if den <= 0 or not math.isfinite(num) or not math.isfinite(den):
        return 0.0
    return num / den


# ---------------------------------------------------------------------------
# Public: factor betas + attribution
# ---------------------------------------------------------------------------


def compute_factor_betas(conn, symbol: str) -> dict[str, float]:
    """Per-symbol rates_beta and credit_beta from market_price_daily.

    Both default to 0.0 when reference data is missing or has too few
    overlapping observations. Callers should treat 0.0 as "no signal"
    rather than "definitely zero exposure".
    """
    sym_closes = _load_daily_closes(conn, symbol)
    sym_returns = _to_returns(sym_closes)
    if not sym_returns:
        return {"rates_beta": 0.0, "credit_beta": 0.0}

    # Rates beta: stock_return on Δ(10y yield in bp).
    tnx_closes = _load_daily_closes(conn, RATES_FACTOR_SYMBOL)
    tnx_diffs = _to_yield_diffs_bp(tnx_closes)
    if tnx_diffs:
        x_rates, y_rates = _align_pairs(tnx_diffs, sym_returns)
        rates_beta = _ols_beta(x_rates, y_rates)
    else:
        rates_beta = 0.0

    # Credit beta: stock_return on (HYG_return - LQD_return).
    hyg_returns = _to_returns(_load_daily_closes(conn, CREDIT_HY_SYMBOL))
    lqd_returns = _to_returns(_load_daily_closes(conn, CREDIT_IG_SYMBOL))
    if hyg_returns and lqd_returns:
        lqd_map = dict(lqd_returns)
        spread_series: list[tuple[str, float]] = []
        for ts, hv in hyg_returns:
            lv = lqd_map.get(ts)
            if lv is None:
                continue
            spread_series.append((ts, hv - lv))
        x_credit, y_credit = _align_pairs(spread_series, sym_returns)
        credit_beta = _ols_beta(x_credit, y_credit)
    else:
        credit_beta = 0.0

    return {
        "rates_beta": round(rates_beta, 5),
        "credit_beta": round(credit_beta, 5),
    }


def compute_factor_betas_batch(conn, symbols: list[str]) -> dict[str, dict[str, float]]:
    """Compute rates + credit betas for every symbol. Convenience wrapper
    so the stress engine can do a single batch call."""
    out: dict[str, dict[str, float]] = {}
    for sym in symbols:
        try:
            out[sym] = compute_factor_betas(conn, sym)
        except Exception:
            out[sym] = {"rates_beta": 0.0, "credit_beta": 0.0}
    return out


# Phase 7.55-F-fix: implied HY-LQD return-diff per basis point of spread
# widening. Used to convert `credit_bp` (a spread move) into the
# return-diff units that `credit_beta` regresses on.
#
# Calibration:
#   HYG effective duration ≈ 4y, LQD spread duration ≈ 0.5y.
#   For Δspread_bp = 100, ΔHYG ≈ -4 × 0.01 = -4%; ΔLQD ≈ -0.5%; diff ≈ -3.5%.
#   So 1bp of spread widening implies ~ -0.00035 in (HYG_return - LQD_return).
#   Negative because spread widening hurts HY more than IG.
_CREDIT_RETURN_DIFF_PER_BP = -0.00035


def attribute_position_loss(
    *,
    market_beta: float,
    rates_beta: float,
    credit_beta: float,
    market_shock: float,        # e.g. -0.30
    rates_bp: float = 0.0,      # e.g. +200 bp
    credit_bp: float = 0.0,     # e.g. +50 bp (HY-IG spread widening)
    crisis_beta_blend: float = 0.0,
) -> dict[str, float]:
    """Decompose a position's percentage shock across factors.

    Returns:
        {
          "market":  pct contribution from market beta × market_shock
          "rates":   pct contribution from rates beta × Δyield_bp
          "credit":  pct contribution from credit beta × implied HY-LQD diff
          "total":   sum of the three
        }

    All values are RETURN percentages (e.g. -0.21 = -21%). Attribution
    shares can be derived by `(factor / total)` outside this function.

    Unit-consistency notes:
    - `rates_beta` is regressed on Δyield in bp → multiply by `rates_bp` directly.
    - `credit_beta` is regressed on `(HYG_return - LQD_return)` (a decimal
       return diff) → must convert `credit_bp` (a spread move) to an
       implied return diff via _CREDIT_RETURN_DIFF_PER_BP first.
    """
    effective_market_beta = (
        market_beta * (1.0 - crisis_beta_blend) + 1.0 * crisis_beta_blend
    )
    market = effective_market_beta * market_shock
    rates = rates_beta * rates_bp
    credit = credit_beta * (credit_bp * _CREDIT_RETURN_DIFF_PER_BP)
    total = market + rates + credit
    return {
        "market": market,
        "rates": rates,
        "credit": credit,
        "total": total,
    }
