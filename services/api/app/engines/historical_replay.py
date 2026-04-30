"""Historical scenario replay engine.

Phase 7.55 (Risk-tools roadmap, Phase A):

Extracted from copilot_tools._historical_scenario_replay. Adds daily NAV
curve, max-drawdown / time-to-recover metrics, and explicit SPY-fallback
flagging so the user knows which positions were observed vs synthesized.

Future phases:
- A2: expand the SCENARIOS dict to ~14 named events.
- A3: handled in stress engine (crisis correlation overlay).
- B2: counterfactual rebalancing via the `overlay` parameter (already in
  the function signature; ignored in Phase A).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import bindparam, text as _text


# ---------------------------------------------------------------------------
# Scenario library
# ---------------------------------------------------------------------------

# Canonical historical events. Each entry:
#   label         human-readable name shown in UI
#   start, end    YYYY-MM-DD trading dates bounding the event window
#   spy_return    period return for SPY (peak-to-trough or full-window),
#                 used both as the benchmark display value AND as the
#                 fallback per-position return for symbols with no price
#                 history during the window.
SCENARIOS: dict[str, dict[str, Any]] = {
    # ── Pre-2000 ─────────────────────────────────────────────────────
    "1987_black_monday": {
        "label": "1987 Black Monday",
        "start": "1987-10-14",
        "end": "1987-12-04",
        "spy_return": -0.29,
    },
    "1997_asian_crisis": {
        "label": "1997 Asian Financial Crisis",
        "start": "1997-07-02",
        "end": "1998-01-12",
        "spy_return": -0.11,
    },
    "1998_ltcm": {
        "label": "1998 LTCM / Russia Default",
        "start": "1998-08-17",
        "end": "1998-10-08",
        "spy_return": -0.19,
    },
    # ── 2000s ────────────────────────────────────────────────────────
    "2000_dotcom": {
        "label": "Dot-com Bust (2000-2002)",
        "start": "2000-03-24",
        "end": "2002-10-09",
        "spy_return": -0.49,
    },
    "2008_financial": {
        "label": "2008 Financial Crisis",
        "start": "2008-09-01",
        "end": "2009-03-31",
        "spy_return": -0.51,
    },
    # ── 2010s ────────────────────────────────────────────────────────
    "2011_debt_downgrade": {
        "label": "2011 US Debt Downgrade",
        "start": "2011-07-22",
        "end": "2011-10-03",
        "spy_return": -0.18,
    },
    "2013_taper_tantrum": {
        "label": "2013 Taper Tantrum",
        "start": "2013-05-22",
        "end": "2013-09-05",
        "spy_return": -0.05,
    },
    "2018_q1_vol_shock": {
        "label": "2018 Q1 Volatility Shock",
        "start": "2018-01-26",
        "end": "2018-04-02",
        "spy_return": -0.10,
    },
    "2018_q4": {
        "label": "2018 Q4 Selloff",
        "start": "2018-10-01",
        "end": "2018-12-24",
        "spy_return": -0.20,
    },
    # ── 2020s ────────────────────────────────────────────────────────
    "2020_covid": {
        "label": "2020 COVID Crash",
        "start": "2020-02-19",
        "end": "2020-03-23",
        "spy_return": -0.34,
    },
    "2022_rate_hike": {
        "label": "2022 Rate Hike Cycle",
        "start": "2022-01-03",
        "end": "2022-10-12",
        "spy_return": -0.25,
    },
    "2023_svb": {
        "label": "2023 SVB Regional Banking Crisis",
        "start": "2023-03-08",
        "end": "2023-05-04",
        "spy_return": 0.02,
    },
    "2024_yen_carry": {
        "label": "2024 Yen Carry Unwind",
        "start": "2024-07-31",
        "end": "2024-08-08",
        "spy_return": -0.06,
    },
}

SPY_BENCHMARK_SYMBOL = "SPY"


def list_scenarios() -> list[dict[str, Any]]:
    """Return scenario metadata for UI consumption (dropdowns, etc.)."""
    return [
        {
            "id": sid,
            "label": meta["label"],
            "start": meta["start"],
            "end": meta["end"],
            "benchmark_return_pct": round(meta["spy_return"] * 100, 1),
        }
        for sid, meta in SCENARIOS.items()
    ]


# ---------------------------------------------------------------------------
# Internal: price loading / normalization
# ---------------------------------------------------------------------------


def _load_positions(conn, user_id: str) -> tuple[float, dict[str, float]]:
    """Return (total_value, {symbol: weight}). weight sums to 1.0.

    Phase HH2 — JOIN market_price_daily so CSV-imported portfolios
    (where pp.mkt_value / pp.mkt_price are NULL or 0) compute mkt_value
    via qty × latest_price. Without this fallback, replay returned
    "No portfolio data" on the SAME portfolio that stress_test reads
    cleanly. Mirrors the stress_test query in
    copilot_tools.py:_stress_test (lines 502-530).
    """
    rows = conn.execute(_text("""
        WITH latest_price AS (
            SELECT p.symbol, p.close
            FROM market_price_daily p
            JOIN (
                SELECT symbol, MAX(ts) AS max_ts
                FROM market_price_daily
                WHERE region = 'us'
                GROUP BY symbol
            ) latest ON latest.symbol = p.symbol AND latest.max_ts = p.ts
            WHERE p.region = 'us'
        )
        SELECT
            pp.symbol,
            COALESCE(
                NULLIF(pp.mkt_value, 0.0),
                pp.qty * COALESCE(NULLIF(pp.mkt_price, 0.0), lp.close, 0.0),
                0.0
            ) AS mkt_value
        FROM portfolio_positions pp
        LEFT JOIN latest_price lp ON UPPER(lp.symbol) = UPPER(pp.symbol)
        WHERE (pp.user_id = :uid OR pp.user_id IS NULL)
          AND pp.symbol IS NOT NULL
    """), {"uid": user_id}).fetchall()
    total = sum(float(r[1]) if r[1] else 0 for r in rows)
    if total <= 0:
        return 0.0, {}
    weights = {r[0]: float(r[1]) / total for r in rows if r[1] and float(r[1]) > 0}
    return total, weights


def _load_prices(
    conn, symbols: list[str], start: str, end: str
) -> dict[str, list[tuple[str, float]]]:
    """Load daily closing prices keyed by symbol, sorted ascending by ts."""
    if not symbols:
        return {}
    stmt = _text("""
        SELECT symbol, ts, close FROM market_price_daily
        WHERE symbol IN :syms
          AND ts >= :start AND ts <= :end
        ORDER BY symbol, ts
    """).bindparams(bindparam("syms", expanding=True))
    rows = conn.execute(
        stmt, {"syms": list(symbols), "start": start, "end": end}
    ).fetchall()
    out: dict[str, list[tuple[str, float]]] = {}
    for sym, ts, close in rows:
        out.setdefault(sym, []).append((str(ts), float(close)))
    return out


def _normalize_series(prices: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """Return (ts, price/start_price). Empty input → empty output."""
    if not prices:
        return []
    start_price = prices[0][1]
    if start_price <= 0:
        return []
    return [(ts, p / start_price) for ts, p in prices]


def _forward_fill_to_axis(
    series: list[tuple[str, float]], axis: list[str]
) -> list[float]:
    """Project a sparse (ts, value) series onto a complete date axis using
    forward-fill. If the series starts after the axis begins, the leading
    cells repeat the first observed value (anchors at 1.0 for normalized
    series).
    """
    if not series:
        # No data at all: caller decides what to do (typically substitute SPY)
        return [1.0] * len(axis)
    by_ts = dict(series)
    out: list[float] = []
    last = series[0][1]
    for ts in axis:
        if ts in by_ts:
            last = by_ts[ts]
        out.append(last)
    return out


# ---------------------------------------------------------------------------
# Internal: drawdown analytics
# ---------------------------------------------------------------------------


def _compute_drawdown_analytics(
    daily_nav: list[dict[str, Any]],
) -> dict[str, Any]:
    """From a daily NAV series compute max drawdown, the date it bottomed,
    and time-to-recover (or None if still underwater at end of window).

    daily_nav rows must contain `ts` (str) and `value` (float). This
    function additionally augments each row with a `drawdown_pct` field.
    """
    if not daily_nav:
        return {
            "max_drawdown_pct": 0.0,
            "max_drawdown_date": None,
            "time_to_recover_days": None,
            "recovery_status": "no_drawdown",
        }
    peak = daily_nav[0]["value"]
    max_dd = 0.0
    max_dd_idx = 0
    peak_before_dd = daily_nav[0]["value"]
    running_peak_before_dd = peak_before_dd
    for i, row in enumerate(daily_nav):
        v = row["value"]
        if v > peak:
            peak = v
        dd = (v - peak) / peak if peak > 0 else 0.0
        row["drawdown_pct"] = round(dd * 100, 2)
        if dd < max_dd:
            max_dd = dd
            max_dd_idx = i
            peak_before_dd = running_peak_before_dd
        if v >= running_peak_before_dd:
            running_peak_before_dd = v

    if max_dd >= -0.001:
        return {
            "max_drawdown_pct": 0.0,
            "max_drawdown_date": None,
            "time_to_recover_days": None,
            "recovery_status": "no_drawdown",
        }

    # Search for first date AFTER the trough where NAV >= peak_before_dd.
    recovery_idx: int | None = None
    for j in range(max_dd_idx + 1, len(daily_nav)):
        if daily_nav[j]["value"] >= peak_before_dd:
            recovery_idx = j
            break

    return {
        "max_drawdown_pct": round(max_dd * 100, 2),
        "max_drawdown_date": daily_nav[max_dd_idx]["ts"],
        "time_to_recover_days": (
            None if recovery_idx is None else recovery_idx - max_dd_idx
        ),
        "recovery_status": (
            "recovered" if recovery_idx is not None else "still_underwater"
        ),
    }


# ---------------------------------------------------------------------------
# Public: replay
# ---------------------------------------------------------------------------


def replay_scenario(
    conn,
    user_id: str,
    scenario_id: str,
    overlay: dict[str, Any] | None = None,
    custom_window: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Replay a named historical event against the user's current portfolio.

    The output shape is documented in the engine docstring. Phase A adds
    `daily_nav`, `max_drawdown_pct`, `max_drawdown_date`,
    `time_to_recover_days`, `recovery_status`, and `coverage` (fallback
    flagging) to the previous return shape.

    `overlay` enables counterfactual rebalancing (Phase B2):
        {swap_pct: 0.30, target_symbol: "AGG"}
    Each existing position is reduced to (1 - swap_pct) of its weight, and
    a new synthetic position in `target_symbol` takes the freed weight.
    The engine then re-runs against this counterfactual portfolio. Useful
    for "what if I had shifted 30% to bonds during the 2008 crash"
    questions. If `target_symbol` has no price history during the window,
    its slice falls back to the SPY series and is flagged as a fallback.

    `custom_window`: when present, overrides the named scenario's window
    with `{label, start, end, spy_return?}`. Used for the self-serve UI's
    "custom range" mode (Phase B1). `spy_return` defaults to 0.0 if not
    supplied — the caller can compute it from the loaded SPY series after
    the fact, but using 0.0 means a non-pulled holding falls back to
    "flat" which is closer to neutral than to a synthetic crash.
    """
    if custom_window:
        sc = {
            "label": custom_window.get("label") or "Custom range",
            "start": str(custom_window["start"]),
            "end": str(custom_window["end"]),
            "spy_return": float(custom_window.get("spy_return") or 0.0),
        }
    else:
        sc = SCENARIOS.get(scenario_id) or SCENARIOS["2020_covid"]

    total_value, weights = _load_positions(conn, user_id)
    if total_value == 0 or not weights:
        return {"type": "historical_scenario", "error": "No portfolio data"}

    # Phase 7.55-B2: counterfactual rebalancing overlay. Apply BEFORE
    # the price load so the new target symbol gets its prices fetched
    # in the same round trip.
    overlay_meta: dict[str, Any] | None = None
    if overlay:
        try:
            swap_pct = float(overlay.get("swap_pct") or 0.0)
            target_symbol = str(overlay.get("target_symbol") or "").upper().strip()
        except (TypeError, ValueError):
            swap_pct, target_symbol = 0.0, ""
        if 0.0 < swap_pct <= 1.0 and target_symbol:
            scaled_weights = {
                sym: w * (1.0 - swap_pct) for sym, w in weights.items()
            }
            scaled_weights[target_symbol] = (
                scaled_weights.get(target_symbol, 0.0) + swap_pct
            )
            weights = scaled_weights
            overlay_meta = {
                "applied": True,
                "swap_pct": round(swap_pct * 100, 1),
                "target_symbol": target_symbol,
            }

    # Load all symbol prices + SPY benchmark in one DB round trip.
    syms = list(weights.keys())
    syms_with_spy = list({*syms, SPY_BENCHMARK_SYMBOL})
    prices = _load_prices(conn, syms_with_spy, sc["start"], sc["end"])

    spy_prices = prices.get(SPY_BENCHMARK_SYMBOL, [])
    spy_normalized = _normalize_series(spy_prices)

    # For custom windows the caller doesn't know the SPY period return up
    # front — compute it from the loaded series (overrides any default
    # supplied via custom_window.spy_return, which is just a placeholder).
    if custom_window and spy_normalized:
        sc = dict(sc)
        sc["spy_return"] = spy_normalized[-1][1] - 1.0

    if not spy_normalized:
        # No SPY data for the window — degrade gracefully to the legacy
        # single-period output without a daily curve.
        return _legacy_period_only_result(sc, total_value, weights, prices)

    axis = [ts for ts, _ in spy_normalized]
    spy_series_on_axis = [v for _, v in spy_normalized]

    # Per-symbol normalized series, forward-filled onto the SPY date axis.
    # Symbols with no data fall back to the SPY series and are flagged.
    fallback_symbols: list[str] = []
    sym_series_on_axis: dict[str, list[float]] = {}
    for sym in syms:
        normed = _normalize_series(prices.get(sym, []))
        if normed:
            sym_series_on_axis[sym] = _forward_fill_to_axis(normed, axis)
        else:
            fallback_symbols.append(sym)
            sym_series_on_axis[sym] = list(spy_series_on_axis)

    # Daily portfolio NAV: total_value × Σ(weight × normalized_price[t]).
    daily_nav: list[dict[str, Any]] = []
    for i, ts in enumerate(axis):
        nav = sum(weights[sym] * sym_series_on_axis[sym][i] for sym in syms)
        daily_nav.append({
            "ts": ts,
            "value": round(total_value * nav, 2),
        })

    drawdown = _compute_drawdown_analytics(daily_nav)

    # Per-position period return.
    position_impacts: list[dict[str, Any]] = []
    portfolio_return = 0.0
    for sym, weight in weights.items():
        normed = _normalize_series(prices.get(sym, []))
        if normed:
            period_return = normed[-1][1] - 1.0
        else:
            period_return = sc["spy_return"]
        contribution = weight * period_return
        portfolio_return += contribution
        position_impacts.append({
            "symbol": sym,
            "weight_pct": round(weight * 100, 1),
            "period_return_pct": round(period_return * 100, 1),
            "dollar_impact": round(total_value * contribution),
            "fallback": sym in fallback_symbols,
        })
    position_impacts.sort(key=lambda x: x["dollar_impact"])

    observed_count = len(weights) - len(fallback_symbols)
    coverage = {
        "observed_count": observed_count,
        "fallback_count": len(fallback_symbols),
        "fallback_symbols": fallback_symbols,
        "observed_pct": round(100.0 * observed_count / len(weights), 1),
    }

    interpretation = (
        f"During the {sc['label']}, your portfolio would have "
        f"{'lost' if portfolio_return < 0 else 'gained'} "
        f"{abs(portfolio_return * 100):.1f}% "
        f"(${abs(total_value * portfolio_return):,.0f}) vs the S&P 500's "
        f"{abs(sc['spy_return'] * 100):.0f}% decline. "
        f"{'Better' if portfolio_return > sc['spy_return'] else 'Worse'} "
        f"than the market."
    )
    if drawdown["max_drawdown_pct"] < -0.5:
        interpretation += (
            f" Worst single-day drawdown reached "
            f"{drawdown['max_drawdown_pct']:.1f}% on "
            f"{drawdown['max_drawdown_date']}."
        )
        if drawdown["recovery_status"] == "recovered":
            interpretation += (
                f" Recovered to pre-event peak in "
                f"{drawdown['time_to_recover_days']} trading days."
            )
        elif drawdown["recovery_status"] == "still_underwater":
            interpretation += " Did not fully recover within the window."

    methodology = (
        f"Daily closing prices from {sc['start']} to {sc['end']} from "
        f"market_price_daily. "
    )
    if fallback_symbols:
        methodology += (
            f"{len(fallback_symbols)} of {len(weights)} positions had no "
            f"price history during this window and were modeled with the "
            f"S&P 500 series — see coverage.fallback_symbols."
        )
    else:
        methodology += "All positions had observed price history (no fallback)."

    return {
        "type": "historical_scenario",
        "scenario": sc["label"],
        "scenario_id": scenario_id,
        "period": f"{sc['start']} to {sc['end']}",
        "portfolio_return_pct": round(portfolio_return * 100, 1),
        "benchmark_return_pct": round(sc["spy_return"] * 100, 1),
        "portfolio_dollar_impact": round(total_value * portfolio_return),
        "total_value": round(total_value),
        "daily_nav": daily_nav,
        "benchmark_nav": [
            {"ts": ts, "value": round(total_value * v, 2)}
            for ts, v in zip(axis, spy_series_on_axis)
        ],
        "max_drawdown_pct": drawdown["max_drawdown_pct"],
        "max_drawdown_date": drawdown["max_drawdown_date"],
        "time_to_recover_days": drawdown["time_to_recover_days"],
        "recovery_status": drawdown["recovery_status"],
        "worst_positions": position_impacts[:5],
        "best_positions": (
            position_impacts[-3:] if len(position_impacts) > 3 else []
        ),
        "coverage": coverage,
        "overlay": overlay_meta,
        "interpretation": interpretation,
        "methodology": methodology,
    }


# ---------------------------------------------------------------------------
# Internal: graceful degradation
# ---------------------------------------------------------------------------


def _legacy_period_only_result(
    sc: dict[str, Any],
    total_value: float,
    weights: dict[str, float],
    prices: dict[str, list[tuple[str, float]]],
) -> dict[str, Any]:
    """Fallback path used when SPY price data is missing for the window
    (rare, but should not crash the tool). Mirrors the pre-A1 single-period
    output without a daily curve, plus the new coverage block.
    """
    fallback_symbols: list[str] = []
    position_impacts: list[dict[str, Any]] = []
    portfolio_return = 0.0
    for sym, weight in weights.items():
        sym_prices = prices.get(sym, [])
        if len(sym_prices) >= 2:
            period_return = (
                (sym_prices[-1][1] - sym_prices[0][1]) / sym_prices[0][1]
                if sym_prices[0][1] > 0
                else 0.0
            )
        else:
            period_return = sc["spy_return"]
            fallback_symbols.append(sym)
        contribution = weight * period_return
        portfolio_return += contribution
        position_impacts.append({
            "symbol": sym,
            "weight_pct": round(weight * 100, 1),
            "period_return_pct": round(period_return * 100, 1),
            "dollar_impact": round(total_value * contribution),
            "fallback": sym in fallback_symbols,
        })
    position_impacts.sort(key=lambda x: x["dollar_impact"])

    observed_count = len(weights) - len(fallback_symbols)
    coverage = {
        "observed_count": observed_count,
        "fallback_count": len(fallback_symbols),
        "fallback_symbols": fallback_symbols,
        "observed_pct": round(100.0 * observed_count / len(weights), 1),
    }

    return {
        "type": "historical_scenario",
        "scenario": sc["label"],
        "period": f"{sc['start']} to {sc['end']}",
        "portfolio_return_pct": round(portfolio_return * 100, 1),
        "benchmark_return_pct": round(sc["spy_return"] * 100, 1),
        "portfolio_dollar_impact": round(total_value * portfolio_return),
        "total_value": round(total_value),
        "worst_positions": position_impacts[:5],
        "best_positions": (
            position_impacts[-3:] if len(position_impacts) > 3 else []
        ),
        "coverage": coverage,
        "interpretation": (
            f"During the {sc['label']}, your portfolio would have "
            f"{'lost' if portfolio_return < 0 else 'gained'} "
            f"{abs(portfolio_return * 100):.1f}% "
            f"(${abs(total_value * portfolio_return):,.0f}) vs the S&P "
            f"500's {abs(sc['spy_return'] * 100):.0f}% decline. "
            f"{'Better' if portfolio_return > sc['spy_return'] else 'Worse'} "
            f"than the market."
        ),
        "methodology": (
            "Per-position period return from market_price_daily. SPY "
            "benchmark unavailable for this window — daily curve omitted."
        ),
    }
