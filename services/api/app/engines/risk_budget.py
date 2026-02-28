from __future__ import annotations

import logging
import math
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Feature flags + tunables — all from env vars, safe defaults
# ---------------------------------------------------------------------------
RISK_BUDGET_ENABLED = os.getenv("RISK_BUDGET_ENABLED", "1").lower() in ("1", "true", "yes")
RISK_BUDGET_MIN_PCT = float(os.getenv("RISK_BUDGET_MIN_PCT", "0.02"))
RISK_BUDGET_SOFT_CAP = float(os.getenv("RISK_BUDGET_SOFT_CAP", "0.12"))
RISK_BUDGET_HARD_CAP = float(os.getenv("RISK_BUDGET_HARD_CAP", "0.20"))
RISK_BUDGET_TOTAL = float(os.getenv("RISK_BUDGET_TOTAL", "0.15"))


# ---------------------------------------------------------------------------
# Volatility
# ---------------------------------------------------------------------------

def compute_volatility(symbol: str, conn, lookback_days: int = 252) -> float | None:
    """
    Compute annualized volatility of daily returns from market_price_daily.
    Returns None if fewer than 60 rows available.
    Caps result at [0.05, 1.50].
    """
    try:
        rows = conn.execute(text("""
            SELECT close
            FROM market_price_daily
            WHERE symbol = :sym
            ORDER BY ts DESC
            LIMIT :lookback
        """), {"sym": symbol, "lookback": lookback_days}).fetchall()

        closes = [float(r[0]) for r in rows if r[0] is not None and float(r[0]) > 0]
        if len(closes) < 60:
            return None

        # Compute daily log returns (reversed so oldest first)
        closes = list(reversed(closes))
        returns = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
        if len(returns) < 2:
            return None

        mean_r = sum(returns) / len(returns)
        variance = sum((r - mean_r) ** 2 for r in returns) / (len(returns) - 1)
        daily_std = math.sqrt(variance)
        annualized = daily_std * math.sqrt(252)

        return max(0.05, min(1.50, annualized))
    except Exception as e:
        log.warning("compute_volatility(%s) failed: %s", symbol, e)
        return None


# ---------------------------------------------------------------------------
# Correlation matrix
# ---------------------------------------------------------------------------

def compute_correlation_matrix(
    symbols: list[str],
    conn,
    lookback_days: int = 252,
) -> dict | None:
    """
    Compute pairwise correlation of daily returns for all symbols.
    Returns {(sym_a, sym_b): correlation} for all pairs.
    Returns None if any symbol has < 60 days of return data.
    """
    if not symbols or len(symbols) < 2:
        return {}

    try:
        import pandas as pd

        placeholders = ", ".join(f":sym_{i}" for i in range(len(symbols)))
        params: dict[str, Any] = {"lookback": lookback_days}
        for i, sym in enumerate(symbols):
            params[f"sym_{i}"] = sym

        rows = conn.execute(text(f"""
            SELECT symbol, ts, close
            FROM market_price_daily
            WHERE symbol IN ({placeholders})
            ORDER BY symbol, ts ASC
        """), params).fetchall()

        if not rows:
            return None

        # Build a DataFrame: index=date, columns=symbols
        data: dict[str, dict] = {sym: {} for sym in symbols}
        for r in rows:
            sym = str(r[0]).upper().strip()
            ts = str(r[1])[:10]
            close = r[2]
            if sym in data and close is not None and float(close) > 0:
                data[sym][ts] = float(close)

        df = pd.DataFrame(data)
        if df.empty:
            return None

        # Check sufficient data per symbol
        returns_df = df.pct_change().dropna(how="all")
        for sym in symbols:
            if sym not in returns_df.columns or returns_df[sym].dropna().shape[0] < 60:
                return None

        # Use only last lookback_days rows of returns
        returns_df = returns_df.tail(lookback_days)
        corr_matrix = returns_df.corr()

        result: dict[tuple[str, str], float] = {}
        for i, sym_a in enumerate(symbols):
            for j, sym_b in enumerate(symbols):
                if sym_a in corr_matrix.columns and sym_b in corr_matrix.columns:
                    val = corr_matrix.loc[sym_a, sym_b]
                    if pd.isna(val):
                        val = 0.0 if sym_a != sym_b else 1.0
                    result[(sym_a, sym_b)] = float(val)
                else:
                    result[(sym_a, sym_b)] = 1.0 if sym_a == sym_b else 0.0

        return result
    except Exception as e:
        log.warning("compute_correlation_matrix failed: %s", e)
        return None


# ---------------------------------------------------------------------------
# Marginal risk contribution
# ---------------------------------------------------------------------------

def compute_marginal_risk_contribution(
    symbol: str,
    portfolio_weights: dict[str, float],
    volatilities: dict[str, float],
    correlations: dict[tuple[str, str], float],
) -> float:
    """
    Compute the marginal risk contribution of adding `symbol` to the portfolio.

    MRC_i = sigma_i * sum_j(w_j * sigma_j * corr_ij) / portfolio_vol

    If the portfolio has no weight, returns sigma_i (standalone risk).
    Result is clamped to [0.001, 1.0].
    """
    sigma_i = volatilities.get(symbol, 0.20)  # default 20% vol if unknown

    if not portfolio_weights:
        return max(0.001, min(1.0, sigma_i))

    # Portfolio variance = sum_i sum_j w_i * w_j * sigma_i * sigma_j * corr_ij
    port_variance = 0.0
    syms = list(portfolio_weights.keys())
    for s1 in syms:
        for s2 in syms:
            w1 = portfolio_weights[s1]
            w2 = portfolio_weights[s2]
            sig1 = volatilities.get(s1, 0.20)
            sig2 = volatilities.get(s2, 0.20)
            corr = correlations.get((s1, s2), 1.0 if s1 == s2 else 0.3)
            port_variance += w1 * w2 * sig1 * sig2 * corr

    port_vol = math.sqrt(max(port_variance, 1e-10))

    # Marginal contribution of the new symbol (not yet in portfolio)
    cross_term = sum(
        portfolio_weights[s] * volatilities.get(s, 0.20) * correlations.get((symbol, s), 0.3)
        for s in portfolio_weights
    )
    mrc = sigma_i * cross_term / port_vol

    return max(0.001, min(1.0, mrc))


# ---------------------------------------------------------------------------
# Risk budget allocation
# ---------------------------------------------------------------------------

def allocate_risk_budget(
    candidates: list[dict],
    total_risk_budget: float = 0.15,
) -> dict[str, float]:
    """
    Allocate `total_risk_budget` proportional to conviction across candidates.
    Each candidate dict must have 'symbol' and 'conviction' keys.

    Returns {symbol: risk_budget_pct}.
    """
    if not candidates:
        return {}

    total_conviction = sum(max(1, int(c.get("conviction", 60))) for c in candidates)
    if total_conviction <= 0:
        equal_share = total_risk_budget / len(candidates)
        return {c["symbol"]: equal_share for c in candidates}

    return {
        c["symbol"]: total_risk_budget * max(1, int(c.get("conviction", 60))) / total_conviction
        for c in candidates
    }


# ---------------------------------------------------------------------------
# Size a single position
# ---------------------------------------------------------------------------

def size_position(
    symbol: str,
    conviction: int,
    portfolio_state: dict[str, dict],
    conn,
    total_risk_budget: float = 0.15,
) -> dict:
    """
    Compute a risk-budget-driven position size for `symbol`.

    `portfolio_state`: {symbol: {"weight": float, "volatility": float}}
    `conviction`: integer 0-100.

    Returns:
        {
            "recommended_pct": float,
            "risk_budget_pct": float,
            "volatility": float | None,
            "conviction": int,
            "rationale": str,
            "guardrail": None | "soft_cap" | "hard_cap",
        }
    """
    min_pct = RISK_BUDGET_MIN_PCT
    soft_cap = RISK_BUDGET_SOFT_CAP
    hard_cap = RISK_BUDGET_HARD_CAP

    conviction_clamped = max(0, min(100, int(conviction)))

    # Step 1: compute this symbol's volatility
    sigma = compute_volatility(symbol, conn)
    fallback_vol = sigma is None

    if sigma is None:
        sigma = 0.25  # default 25% annualized vol when data is sparse

    # Step 2: extract current portfolio weights + vols
    portfolio_weights = {s: float(v.get("weight", 0.0)) for s, v in portfolio_state.items()}
    volatilities: dict[str, float] = {s: float(v.get("volatility", 0.20)) for s, v in portfolio_state.items()}
    volatilities[symbol] = sigma

    # Use identity correlations (no cross-symbol corr data in single-symbol path)
    correlations: dict[tuple[str, str], float] = {}
    all_syms = list(portfolio_weights.keys()) + [symbol]
    for s1 in all_syms:
        for s2 in all_syms:
            correlations[(s1, s2)] = 1.0 if s1 == s2 else 0.3  # default moderate correlation

    # Step 3: compute MRC at trial weight 0.05
    trial_weights = {**portfolio_weights, symbol: 0.05}
    mrc = compute_marginal_risk_contribution(
        symbol=symbol,
        portfolio_weights=trial_weights,
        volatilities=volatilities,
        correlations=correlations,
    )

    # Step 4: risk budget for this symbol
    risk_budget_for_symbol = total_risk_budget * conviction_clamped / 100.0

    # Step 5: implied weight = risk_budget / MRC
    if mrc > 0:
        implied_weight = risk_budget_for_symbol / mrc
    else:
        implied_weight = min_pct

    # Step 6: apply guardrails
    guardrail: str | None = None
    recommended_pct = max(min_pct, implied_weight)
    if recommended_pct > hard_cap:
        recommended_pct = hard_cap
        guardrail = "hard_cap"
    elif recommended_pct > soft_cap:
        guardrail = "soft_cap"

    recommended_pct = round(recommended_pct, 4)

    # Step 7: rationale
    vol_pct = f"{sigma * 100:.0f}%"
    conv_desc = "High" if conviction_clamped >= 75 else ("Moderate" if conviction_clamped >= 50 else "Low")
    vol_desc = "low" if sigma < 0.20 else ("moderate" if sigma < 0.40 else "high")
    data_note = " (est.)" if fallback_vol else ""
    guardrail_note = f" [{guardrail} applied]" if guardrail else ""
    rationale = (
        f"{conv_desc} conviction ({conviction_clamped}) + {vol_desc} volatility "
        f"({vol_pct}{data_note}) → {recommended_pct * 100:.1f}% position{guardrail_note}"
    )

    return {
        "recommended_pct": recommended_pct,
        "risk_budget_pct": round(risk_budget_for_symbol, 4),
        "volatility": round(sigma, 4),
        "conviction": conviction_clamped,
        "rationale": rationale,
        "guardrail": guardrail,
    }


# ---------------------------------------------------------------------------
# Size all recommendations
# ---------------------------------------------------------------------------

def size_all_recommendations(
    recommendations: list[dict],
    account_id: str,
    conn,
    total_risk_budget: float = 0.15,
) -> list[dict]:
    """
    Apply risk-budget sizing to a list of recommendation dicts.
    Each dict must have 'symbol' and 'conviction' (or 'confidence' as fallback).

    Updates 'position_size_pct' and adds 'size_rationale' on each recommendation.
    Returns the updated list (in-place mutation + return).
    """
    if not recommendations:
        return recommendations

    if not RISK_BUDGET_ENABLED:
        return recommendations

    # Extract symbols and convictions
    symbols = [str(r.get("symbol", "")).upper().strip() for r in recommendations if r.get("symbol")]
    valid_recs = [r for r in recommendations if str(r.get("symbol", "")).upper().strip()]

    if not symbols:
        return recommendations

    # Step 1: compute volatilities for all symbols
    volatilities: dict[str, float] = {}
    for sym in symbols:
        vol = compute_volatility(sym, conn)
        volatilities[sym] = vol if vol is not None else 0.25

    # Step 2: compute correlation matrix
    correlations = compute_correlation_matrix(symbols, conn) or {}

    # Build default correlations if matrix is empty
    if not correlations:
        for s1 in symbols:
            for s2 in symbols:
                correlations[(s1, s2)] = 1.0 if s1 == s2 else 0.3

    # Step 3: allocate risk budget by conviction
    candidates = []
    for r in valid_recs:
        sym = str(r.get("symbol", "")).upper().strip()
        conviction_raw = r.get("conviction") or r.get("confidence")
        if conviction_raw is None:
            conviction_int = 60
        elif isinstance(conviction_raw, float) and conviction_raw <= 1.0:
            conviction_int = int(conviction_raw * 100)
        else:
            conviction_int = int(conviction_raw)
        candidates.append({"symbol": sym, "conviction": conviction_int})

    budget_map = allocate_risk_budget(candidates, total_risk_budget)

    # Step 4: size each position iteratively (build up portfolio_state)
    portfolio_state: dict[str, dict] = {}
    sized: dict[str, dict] = {}

    for cand in sorted(candidates, key=lambda x: x["conviction"], reverse=True):
        sym = cand["symbol"]
        conviction = cand["conviction"]
        symbol_budget = budget_map.get(sym, total_risk_budget / max(1, len(candidates)))

        mrc = compute_marginal_risk_contribution(
            symbol=sym,
            portfolio_weights={s: v["weight"] for s, v in portfolio_state.items()},
            volatilities={**{s: v["volatility"] for s, v in portfolio_state.items()}, sym: volatilities[sym]},
            correlations=correlations,
        )

        if mrc > 0:
            implied_weight = symbol_budget / mrc
        else:
            implied_weight = RISK_BUDGET_MIN_PCT

        guardrail: str | None = None
        recommended_pct = max(RISK_BUDGET_MIN_PCT, implied_weight)
        if recommended_pct > RISK_BUDGET_HARD_CAP:
            recommended_pct = RISK_BUDGET_HARD_CAP
            guardrail = "hard_cap"
        elif recommended_pct > RISK_BUDGET_SOFT_CAP:
            guardrail = "soft_cap"

        recommended_pct = round(recommended_pct, 4)
        sigma = volatilities[sym]
        fallback = sigma == 0.25 and compute_volatility(sym, conn) is None

        conv_desc = "High" if conviction >= 75 else ("Moderate" if conviction >= 50 else "Low")
        vol_desc = "low" if sigma < 0.20 else ("moderate" if sigma < 0.40 else "high")
        vol_pct = f"{sigma * 100:.0f}%"
        data_note = " (est.)" if fallback else ""
        guardrail_note = f" [{guardrail} applied]" if guardrail else ""
        rationale = (
            f"{conv_desc} conviction ({conviction}) + {vol_desc} volatility "
            f"({vol_pct}{data_note}) → {recommended_pct * 100:.1f}% position{guardrail_note}"
        )

        sized[sym] = {
            "recommended_pct": recommended_pct,
            "risk_budget_pct": round(symbol_budget, 4),
            "volatility": round(sigma, 4),
            "conviction": conviction,
            "rationale": rationale,
            "guardrail": guardrail,
        }

        # Update portfolio state for next iteration
        portfolio_state[sym] = {"weight": recommended_pct, "volatility": sigma}

    # Step 5: apply sizing back to recommendations
    for r in recommendations:
        sym = str(r.get("symbol", "")).upper().strip()
        if sym in sized:
            r["position_size_pct"] = sized[sym]["recommended_pct"]
            r["size_rationale"] = sized[sym]["rationale"]

    return recommendations
