# app/engines/risk_analytics.py
"""Portfolio-level risk analytics: VaR, CVaR, Sharpe, Sortino, max drawdown, stress tests.

Computes from market_price_daily using historical simulation.
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

RISK_ANALYTICS_ENABLED = os.getenv("RISK_ANALYTICS_ENABLED", "1").lower() in ("1", "true", "yes")
RISK_LOOKBACK_DAYS = int(os.getenv("RISK_LOOKBACK_DAYS", "252"))
MARKET_SYMBOL = "SPY"  # S&P 500 ETF as market proxy
RISK_FREE_RATE = float(os.getenv("RISK_FREE_RATE", "0.05"))  # annualized, ~5% for 2024-era T-bills
TRADING_DAYS_PER_YEAR = 252

# Historical stress scenarios: market drawdowns to apply to portfolio betas
STRESS_SCENARIOS = [
    {"name": "2008 Financial Crisis", "market_shock": -0.38, "description": "S&P 500 peak-to-trough 2008"},
    {"name": "COVID Crash (2020)", "market_shock": -0.34, "description": "S&P 500 Feb-Mar 2020"},
    {"name": "Rate Hike Selloff (2022)", "market_shock": -0.19, "description": "S&P 500 Jan-Oct 2022"},
]

# ---------------------------------------------------------------------------
# Process-level TTL cache
# ---------------------------------------------------------------------------
_RISK_CACHE: dict[str, tuple[float, dict]] = {}
_RISK_CACHE_TTL = 120  # seconds


def _risk_cache_get(key: str) -> dict | None:
    entry = _RISK_CACHE.get(key)
    if entry and (time.monotonic() - entry[0]) < _RISK_CACHE_TTL:
        return entry[1]
    return None


def _risk_cache_set(key: str, value: dict) -> None:
    _RISK_CACHE[key] = (time.monotonic(), value)


def invalidate_risk_cache(user_id: str | None = None) -> None:
    if user_id:
        prefix = f"{user_id}:"
        keys = [k for k in _RISK_CACHE if k.startswith(prefix)]
        for k in keys:
            _RISK_CACHE.pop(k, None)
    else:
        _RISK_CACHE.clear()


def compute_realized_beta(
    symbol_returns: list[float],
    market_returns: list[float],
    min_observations: int = 30,
) -> float:
    """Compute realized beta via OLS regression: cov(stock, market) / var(market).

    This is the standard CAPM beta — how much the stock moves per 1% market move.
    Uses raw daily returns, no adjustments (Blume or Vasicek) applied.
    """
    n = min(len(symbol_returns), len(market_returns))
    if n < min_observations:
        return 1.0  # insufficient data → assume market-like

    sr = symbol_returns[:n]
    mr = market_returns[:n]
    mean_s = sum(sr) / n
    mean_m = sum(mr) / n

    cov_sm = sum((sr[i] - mean_s) * (mr[i] - mean_m) for i in range(n)) / n
    var_m = sum((mr[i] - mean_m) ** 2 for i in range(n)) / n

    if var_m < 1e-12:
        return 1.0
    return round(cov_sm / var_m, 3)


def compute_betas_for_symbols(
    conn,
    symbols: list[str],
    lookback_days: int = 252,
) -> dict[str, float]:
    """Compute realized beta for each symbol against SPY.

    Returns dict[symbol → beta]. Symbols without sufficient data get beta=1.0.
    """
    all_symbols = list(set(symbols + [MARKET_SYMBOL]))
    returns = _fetch_returns(conn, all_symbols, lookback_days)
    market_rets = returns.get(MARKET_SYMBOL, [])

    if len(market_rets) < 30:
        log.warning("compute_betas: insufficient SPY data (%d days)", len(market_rets))
        return {s: 1.0 for s in symbols}

    betas: dict[str, float] = {}
    for sym in symbols:
        sym_rets = returns.get(sym, [])
        betas[sym] = compute_realized_beta(sym_rets, market_rets)

    return betas


def _fetch_returns(conn, symbols: list[str], lookback_days: int = 252) -> dict[str, list[float]]:
    """Fetch daily returns for each symbol from market_price_daily."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days + 30)).isoformat()
    returns: dict[str, list[float]] = {}

    for sym in symbols:
        rows = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :sym AND region = 'us' AND ts >= :cutoff
            ORDER BY ts ASC
        """), {"sym": sym, "cutoff": cutoff}).fetchall()
        closes = [float(r[0]) for r in rows if r[0]]
        if len(closes) >= 30:
            rets = [(closes[i] / closes[i - 1]) - 1.0 for i in range(1, len(closes))]
            returns[sym] = rets[-lookback_days:] if len(rets) > lookback_days else rets

    return returns


def _correlation(x: list[float], y: list[float]) -> float | None:
    """Pearson correlation between two return series."""
    n = min(len(x), len(y))
    if n < 20:
        return None
    x, y = x[:n], y[:n]
    mx = sum(x) / n
    my = sum(y) / n
    cov = sum((x[i] - mx) * (y[i] - my) for i in range(n)) / n
    sx = (sum((xi - mx) ** 2 for xi in x) / n) ** 0.5
    sy = (sum((yi - my) ** 2 for yi in y) / n) ** 0.5
    if sx == 0 or sy == 0:
        return None
    return round(cov / (sx * sy), 4)


def _compute_sharpe(port_rets: list[float], risk_free: float = RISK_FREE_RATE) -> float | None:
    """Annualized Sharpe ratio: (annualized return - Rf) / annualized vol."""
    if len(port_rets) < 30:
        return None
    mean_daily = sum(port_rets) / len(port_rets)
    var_daily = sum((r - mean_daily) ** 2 for r in port_rets) / len(port_rets)
    vol_daily = var_daily ** 0.5
    if vol_daily < 1e-12:
        return None
    ann_return = mean_daily * TRADING_DAYS_PER_YEAR
    ann_vol = vol_daily * (TRADING_DAYS_PER_YEAR ** 0.5)
    return round((ann_return - risk_free) / ann_vol, 3)


def _compute_sortino(port_rets: list[float], risk_free: float = RISK_FREE_RATE) -> float | None:
    """Annualized Sortino ratio: (annualized return - Rf) / annualized downside vol.

    Downside deviation only counts returns below the daily risk-free threshold.
    """
    if len(port_rets) < 30:
        return None
    daily_rf = risk_free / TRADING_DAYS_PER_YEAR
    mean_daily = sum(port_rets) / len(port_rets)
    downside_sq = [
        (r - daily_rf) ** 2 for r in port_rets if r < daily_rf
    ]
    if not downside_sq:
        return None  # no downside days → ratio undefined (infinitely good)
    downside_vol_daily = (sum(downside_sq) / len(port_rets)) ** 0.5
    if downside_vol_daily < 1e-12:
        return None
    ann_return = mean_daily * TRADING_DAYS_PER_YEAR
    ann_downside_vol = downside_vol_daily * (TRADING_DAYS_PER_YEAR ** 0.5)
    return round((ann_return - risk_free) / ann_downside_vol, 3)


def _compute_max_drawdown(port_rets: list[float]) -> dict[str, Any] | None:
    """Max drawdown and duration from daily portfolio returns.

    Returns dict with max_drawdown (positive number = loss), peak_idx, trough_idx,
    duration_days (trading days from peak to trough).
    """
    if len(port_rets) < 10:
        return None

    # Build cumulative wealth index
    cum = [1.0]
    for r in port_rets:
        cum.append(cum[-1] * (1.0 + r))

    peak = cum[0]
    peak_idx = 0
    max_dd = 0.0
    max_dd_peak_idx = 0
    max_dd_trough_idx = 0

    for i in range(1, len(cum)):
        if cum[i] > peak:
            peak = cum[i]
            peak_idx = i
        dd = (peak - cum[i]) / peak
        if dd > max_dd:
            max_dd = dd
            max_dd_peak_idx = peak_idx
            max_dd_trough_idx = i

    if max_dd < 1e-8:
        return {"max_drawdown": 0.0, "duration_days": 0}

    return {
        "max_drawdown": round(max_dd, 4),
        "duration_days": max_dd_trough_idx - max_dd_peak_idx,
    }


def _compute_contribution_to_risk(
    symbols: list[str],
    weights: list[float],
    returns: dict[str, list[float]],
    port_rets: list[float],
) -> list[dict[str, Any]]:
    """Marginal contribution to risk (MCR) for each position.

    MCR_i = w_i * cov(r_i, r_p) / vol_p
    Component VaR = MCR_i (as fraction of portfolio VaR).
    """
    if len(port_rets) < 30:
        return []

    n = len(port_rets)
    port_mean = sum(port_rets) / n
    port_vol = (sum((r - port_mean) ** 2 for r in port_rets) / n) ** 0.5
    if port_vol < 1e-12:
        return []

    contributions = []
    total_mcr = 0.0

    for sym_idx, sym in enumerate(symbols):
        sym_rets = returns.get(sym, [])
        if len(sym_rets) < 30:
            contributions.append({"symbol": sym, "weight": round(weights[sym_idx], 4),
                                   "mcr": None, "pct_of_risk": None})
            continue

        # Align lengths
        m = min(len(sym_rets), n)
        sym_mean = sum(sym_rets[:m]) / m
        port_sub = port_rets[:m]
        port_sub_mean = sum(port_sub) / m

        cov_ip = sum((sym_rets[i] - sym_mean) * (port_sub[i] - port_sub_mean)
                      for i in range(m)) / m
        mcr = weights[sym_idx] * cov_ip / port_vol
        total_mcr += mcr
        contributions.append({
            "symbol": sym,
            "weight": round(weights[sym_idx], 4),
            "mcr": round(mcr, 6),
            "pct_of_risk": None,  # fill after loop
        })

    # Normalize to percentage of total risk
    if abs(total_mcr) > 1e-12:
        for c in contributions:
            if c["mcr"] is not None:
                c["pct_of_risk"] = round(c["mcr"] / total_mcr, 4)

    return contributions


def _compute_stress_tests(
    symbols: list[str],
    weights: list[float],
    betas: dict[str, float],
) -> list[dict[str, Any]]:
    """Apply historical stress scenarios to current portfolio via beta-adjusted shocks.

    For each scenario, portfolio loss ≈ Σ(w_i × β_i × market_shock).
    """
    results = []
    for scenario in STRESS_SCENARIOS:
        shock = scenario["market_shock"]
        portfolio_loss = 0.0
        position_impacts = []
        for sym_idx, sym in enumerate(symbols):
            beta = betas.get(sym, 1.0)
            sym_loss = weights[sym_idx] * beta * shock
            portfolio_loss += sym_loss
            position_impacts.append({
                "symbol": sym,
                "beta": beta,
                "estimated_loss_pct": round(sym_loss, 4),
            })
        # Sort by largest loss (most negative)
        position_impacts.sort(key=lambda x: x["estimated_loss_pct"])
        results.append({
            "scenario": scenario["name"],
            "description": scenario["description"],
            "market_shock_pct": round(shock * 100, 1),
            "portfolio_loss_pct": round(portfolio_loss * 100, 2),
            "top_losers": position_impacts[:5],
        })
    return results


def compute_portfolio_risk(
    user_id: str,
    account_id: str | None = None,
    region: str = "us",
) -> dict[str, Any]:
    """Compute portfolio-level risk metrics.

    Returns:
        portfolio_var_95: 1-day 95% VaR (% of portfolio)
        portfolio_cvar_95: conditional VaR
        stressed_var_95 / stressed_cvar_95: worst 60-day window VaR/CVaR
        sharpe_ratio: annualized (return - Rf) / vol
        sortino_ratio: annualized (return - Rf) / downside vol
        max_drawdown: largest peak-to-trough decline (fraction)
        max_drawdown_duration_days: trading days from peak to trough
        risk_contributions: per-position marginal contribution to risk
        stress_tests: 3 historical scenarios with beta-adjusted portfolio losses
        correlation_matrix: pairwise correlations for top holdings
        max_correlated_pair: highest correlated pair
        diversification_ratio: weighted avg vol / portfolio vol
        concentration_hhi: Herfindahl-Hirschman Index
    """
    if not RISK_ANALYTICS_ENABLED:
        return {"available": False, "reason": "disabled"}

    cache_key = f"{user_id}:{account_id or ''}:{region}"
    cached = _risk_cache_get(cache_key)
    if cached is not None:
        log.info("risk cache hit for %s", cache_key)
        return cached

    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Get portfolio positions
            acct_filter = "AND account_id = :acct" if account_id else ""
            pos_rows = conn.execute(text(f"""
                SELECT symbol, COALESCE(mkt_value, qty * COALESCE(mkt_price, avg_cost, 0)) AS value
                FROM portfolio_positions
                WHERE user_id = :uid {acct_filter}
                  AND qty > 0
                ORDER BY COALESCE(mkt_value, qty * COALESCE(mkt_price, avg_cost, 0)) DESC
                LIMIT 20
            """), {"uid": user_id, **({"acct": account_id} if account_id else {})}).fetchall()

            if not pos_rows or len(pos_rows) < 2:
                return {"available": False, "reason": "insufficient_positions"}

            symbols = [r[0] for r in pos_rows]
            values = [float(r[1]) for r in pos_rows]
            total = sum(values)
            if total <= 0:
                return {"available": False, "reason": "zero_value"}
            weights = [v / total for v in values]

            # Fetch returns
            returns = _fetch_returns(conn, symbols, RISK_LOOKBACK_DAYS)

            if len(returns) < 2:
                return {"available": False, "reason": "insufficient_price_data"}

            # --- Correlation matrix (top holdings) ---
            corr_symbols = [s for s in symbols if s in returns][:10]
            corr_matrix: dict[str, dict[str, float | None]] = {}
            max_corr_pair: tuple[str, str, float] | None = None
            max_corr_val = -2.0

            for i, s1 in enumerate(corr_symbols):
                corr_matrix[s1] = {}
                for j, s2 in enumerate(corr_symbols):
                    if i == j:
                        corr_matrix[s1][s2] = 1.0
                    elif j < i:
                        corr_matrix[s1][s2] = corr_matrix[s2][s1]
                    else:
                        c = _correlation(returns[s1], returns[s2])
                        corr_matrix[s1][s2] = c
                        if c is not None and c > max_corr_val and i != j:
                            max_corr_val = c
                            max_corr_pair = (s1, s2, c)

            # --- Portfolio VaR via historical simulation ---
            # Build weighted portfolio returns
            min_len = min(len(returns.get(s, [])) for s in corr_symbols if s in returns)
            if min_len < 30:
                portfolio_var = None
                portfolio_cvar = None
            else:
                port_rets: list[float] = []
                for day_idx in range(min_len):
                    day_ret = 0.0
                    w_sum = 0.0
                    for sym_idx, sym in enumerate(symbols):
                        if sym in returns and day_idx < len(returns[sym]):
                            w = weights[sym_idx]
                            day_ret += w * returns[sym][day_idx]
                            w_sum += w
                    if w_sum > 0:
                        port_rets.append(day_ret / w_sum * sum(weights))

                if len(port_rets) >= 30:
                    sorted_rets = sorted(port_rets)
                    idx_5pct = max(0, int(len(sorted_rets) * 0.05) - 1)
                    portfolio_var = round(-sorted_rets[idx_5pct], 4)
                    tail = sorted_rets[:idx_5pct + 1]
                    portfolio_cvar = round(-sum(tail) / len(tail), 4) if tail else portfolio_var
                else:
                    portfolio_var = None
                    portfolio_cvar = None

            # --- Diversification ratio ---
            # = weighted avg individual vol / portfolio vol
            # If ratio > 1, portfolio is well-diversified
            diversification_ratio: float | None = None
            if port_rets and len(port_rets) >= 30:
                port_mean = sum(port_rets) / len(port_rets)
                port_vol = (sum((r - port_mean) ** 2 for r in port_rets) / len(port_rets)) ** 0.5
                if port_vol > 0:
                    weighted_avg_vol = 0.0
                    for sym_idx, sym in enumerate(symbols):
                        if sym in returns and len(returns[sym]) >= 20:
                            sym_rets = returns[sym]
                            sym_mean = sum(sym_rets) / len(sym_rets)
                            sym_vol = (sum((r - sym_mean) ** 2 for r in sym_rets) / len(sym_rets)) ** 0.5
                            weighted_avg_vol += weights[sym_idx] * sym_vol
                    if weighted_avg_vol > 0:
                        diversification_ratio = round(weighted_avg_vol / port_vol, 3)

            # --- Stressed VaR (worst 60-day rolling window) ---
            stressed_var: float | None = None
            stressed_cvar: float | None = None
            if port_rets and len(port_rets) >= 60:
                window = 60
                worst_window_start = 0
                worst_window_loss = 0.0
                for start in range(len(port_rets) - window + 1):
                    window_loss = sum(port_rets[start:start + window])
                    if window_loss < worst_window_loss:
                        worst_window_loss = window_loss
                        worst_window_start = start
                worst_rets = port_rets[worst_window_start:worst_window_start + window]
                sorted_worst = sorted(worst_rets)
                idx_5pct = max(0, int(len(sorted_worst) * 0.05) - 1)
                stressed_var = round(-sorted_worst[idx_5pct], 4)
                tail = sorted_worst[:idx_5pct + 1]
                stressed_cvar = round(-sum(tail) / len(tail), 4) if tail else stressed_var

            # --- Sharpe & Sortino ratios ---
            sharpe_ratio = _compute_sharpe(port_rets) if port_rets else None
            sortino_ratio = _compute_sortino(port_rets) if port_rets else None

            # --- Max drawdown ---
            drawdown_info = _compute_max_drawdown(port_rets) if port_rets else None

            # --- Contribution to risk (marginal VaR per position) ---
            risk_contributions = _compute_contribution_to_risk(
                symbols, weights, returns, port_rets,
            ) if port_rets and len(port_rets) >= 30 else []

            # --- Stress tests (beta-adjusted scenario analysis) ---
            betas = compute_betas_for_symbols(conn, symbols, RISK_LOOKBACK_DAYS)
            stress_tests = _compute_stress_tests(symbols, weights, betas)

            # --- HHI concentration (raw position-level) ---
            # Note: this is intentionally raw position-level HHI for return-based
            # risk context. For ETF look-through HHI, see /portfolio/xray endpoint.
            hhi = round(sum(w ** 2 for w in weights), 4)

            # --- Correlation clusters (groups with pairwise corr > 0.7) ---
            correlation_clusters: list[dict] = []
            visited: set[str] = set()
            for s1 in corr_symbols:
                if s1 in visited:
                    continue
                cluster = [s1]
                for s2 in corr_symbols:
                    if s2 != s1 and s2 not in visited:
                        c = corr_matrix.get(s1, {}).get(s2)
                        if c is not None and c > 0.7:
                            cluster.append(s2)
                if len(cluster) > 1:
                    # Compute average pairwise correlation within cluster
                    pairs = []
                    for ci in range(len(cluster)):
                        for cj in range(ci + 1, len(cluster)):
                            c = corr_matrix.get(cluster[ci], {}).get(cluster[cj])
                            if c is not None:
                                pairs.append(c)
                    avg_corr = round(sum(pairs) / len(pairs), 2) if pairs else 0.7
                    correlation_clusters.append({
                        "symbols": cluster,
                        "avg_correlation": avg_corr,
                        "note": f"These {len(cluster)} holdings tend to move together (avg correlation {avg_corr}). If one drops, the others likely follow.",
                    })
                    visited.update(cluster)

            days_used = min_len if min_len >= 30 else 0
            timeframe_label = f"Based on {days_used} trading days of daily returns" if days_used > 0 else "Insufficient price history"

            result = {
                "available": True,
                "portfolio_var_95": portfolio_var,
                "portfolio_cvar_95": portfolio_cvar,
                "stressed_var_95": stressed_var,
                "stressed_cvar_95": stressed_cvar,
                "sharpe_ratio": sharpe_ratio,
                "sortino_ratio": sortino_ratio,
                "max_drawdown": drawdown_info.get("max_drawdown") if drawdown_info else None,
                "max_drawdown_duration_days": drawdown_info.get("duration_days") if drawdown_info else None,
                "diversification_ratio": diversification_ratio,
                "concentration_hhi": hhi,
                "concentration_hhi_note": "Raw position-level; see /portfolio/xray for ETF look-through",
                "risk_contributions": risk_contributions,
                "stress_tests": stress_tests,
                "max_correlated_pair": {
                    "pair": [max_corr_pair[0], max_corr_pair[1]],
                    "correlation": max_corr_pair[2],
                } if max_corr_pair else None,
                "correlation_matrix": corr_matrix,
                "correlation_clusters": correlation_clusters,
                "timeframe_label": timeframe_label,
                "symbols_analyzed": len(corr_symbols),
                "days_used": days_used,
            }
            _risk_cache_set(cache_key, result)
            return result

    except Exception as e:
        log.exception("compute_portfolio_risk failed: %s", e)
        return {"available": False, "reason": str(e)}
