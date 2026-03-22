# app/engines/risk_analytics.py
"""Portfolio-level risk analytics: VaR, CVaR, correlation matrix, diversification ratio.

Computes from market_price_daily using historical simulation.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

RISK_ANALYTICS_ENABLED = os.getenv("RISK_ANALYTICS_ENABLED", "1").lower() in ("1", "true", "yes")
RISK_LOOKBACK_DAYS = int(os.getenv("RISK_LOOKBACK_DAYS", "252"))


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


def compute_portfolio_risk(
    user_id: str,
    account_id: str | None = None,
    region: str = "us",
) -> dict[str, Any]:
    """Compute portfolio-level risk metrics.

    Returns:
        portfolio_var_95: 1-day 95% VaR (% of portfolio)
        portfolio_cvar_95: conditional VaR
        correlation_matrix: pairwise correlations for top holdings
        max_correlated_pair: highest correlated pair
        diversification_ratio: weighted avg vol / portfolio vol
        concentration_hhi: Herfindahl-Hirschman Index
    """
    if not RISK_ANALYTICS_ENABLED:
        return {"available": False, "reason": "disabled"}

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

            # --- HHI concentration ---
            hhi = round(sum(w ** 2 for w in weights), 4)

            return {
                "available": True,
                "portfolio_var_95": portfolio_var,
                "portfolio_cvar_95": portfolio_cvar,
                "diversification_ratio": diversification_ratio,
                "concentration_hhi": hhi,
                "max_correlated_pair": {
                    "pair": [max_corr_pair[0], max_corr_pair[1]],
                    "correlation": max_corr_pair[2],
                } if max_corr_pair else None,
                "correlation_matrix": corr_matrix,
                "symbols_analyzed": len(corr_symbols),
                "days_used": min_len if min_len >= 30 else 0,
            }

    except Exception as e:
        log.exception("compute_portfolio_risk failed: %s", e)
        return {"available": False, "reason": str(e)}
