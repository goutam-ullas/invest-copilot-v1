"""Portfolio backtesting over modern instrument history.

Two constraints shape everything here, and both are refusals rather than
features.

**Accumulating share classes only.** The warehouse holds closing prices with no
adjusted close and no dividend series. For a *distributing* fund, a price-return
backtest silently drops the entire income stream — at a 1.8% yield over twenty
years that is roughly forty percent of terminal wealth, and it flatters every
result in the same direction. For an *accumulating* fund, income is reinvested
inside the fund, so its price is its total return by construction and the
computation is exact. The universe is restricted accordingly and anything else
is refused by name. This is the single most important honesty property in the
module.

**The out-of-sample split is not optional.** The series is cut chronologically
before anything is computed, the later portion is not touched during fitting,
and the gate is evaluated only there. In-sample numbers are reported as
descriptive and carry no gate, because a backtester that lets you grade your own
homework on the data you designed against is a machine for producing confidence
without evidence.
"""

from __future__ import annotations

import logging
import math
from datetime import date

from sqlalchemy import text

from ...db import get_engine
from . import multiplicity

log = logging.getLogger(__name__)

ENGINE_VERSION = "workbench_backtest:v1"

# Fraction of the history reserved for out-of-sample evaluation.
OUT_OF_SAMPLE_FRACTION = 0.30
# Below this, a split leaves neither half able to say anything.
MIN_OBSERVATIONS = 250
TRADING_DAYS = 252


def admitted_universe() -> list[dict]:
    """Instruments the workbench will price. Returns [] on failure."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT symbol, region, display_name, currency, asset_class "
                    "FROM workbench_instrument WHERE admitted ORDER BY symbol"
                )
            ).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as exc:
        log.warning("admitted_universe failed: %s", exc)
        return []


def _instrument_status(conn, symbol: str, region: str) -> dict | None:
    row = conn.execute(
        text(
            "SELECT symbol, admitted, distribution_policy, refusal_reason "
            "FROM workbench_instrument WHERE symbol = :s AND region = :r"
        ),
        {"s": symbol.upper(), "r": region},
    ).fetchone()
    return dict(row._mapping) if row else None


def _load_closes(conn, symbol: str, region: str) -> dict[str, float]:
    rows = conn.execute(
        text(
            "SELECT ts, close FROM market_price_daily "
            "WHERE symbol = :s AND region = :r AND close > 0 ORDER BY ts ASC"
        ),
        {"s": symbol.upper(), "r": region},
    ).fetchall()
    out: dict[str, float] = {}
    for ts, close in rows:
        key = ts.isoformat()[:10] if hasattr(ts, "isoformat") else str(ts)[:10]
        out[key] = float(close)
    return out


def _metrics(path: list[float], dates: list[str]) -> dict:
    """Summary statistics for a wealth path. Pure."""
    if len(path) < 2:
        return {"observations": len(path)}

    rets = [path[i] / path[i - 1] - 1.0 for i in range(1, len(path))]
    n = len(rets)
    mean = sum(rets) / n
    var = sum((r - mean) ** 2 for r in rets) / (n - 1) if n > 1 else 0.0
    sd = math.sqrt(var)

    years = n / TRADING_DAYS
    total_growth = path[-1] / path[0]
    cagr = total_growth ** (1.0 / years) - 1.0 if years > 0 and total_growth > 0 else 0.0
    vol = sd * math.sqrt(TRADING_DAYS)

    peak = path[0]
    max_dd = 0.0
    for value in path:
        peak = max(peak, value)
        max_dd = min(max_dd, value / peak - 1.0)

    # t statistic on mean daily excess-of-zero return; the gate uses this.
    t_stat = (mean / (sd / math.sqrt(n))) if sd > 0 and n > 1 else 0.0

    return {
        "observations": n,
        "start": dates[0],
        "end": dates[-1],
        "cagr": round(cagr, 6),
        "annualised_volatility": round(vol, 6),
        "max_drawdown": round(max_dd, 6),
        "total_growth": round(total_growth, 6),
        "sharpe_excess_zero": round((cagr / vol) if vol > 0 else 0.0, 4),
        "t_stat": round(t_stat, 4),
    }


def _run_path(
    closes_by_symbol: dict[str, dict[str, float]],
    weights: dict[str, float],
    dates: list[str],
    rebalance_every: int,
) -> list[float]:
    """Wealth path for a fixed-weight portfolio rebalanced on a fixed cadence."""
    units = {
        symbol: weights[symbol] / closes_by_symbol[symbol][dates[0]] for symbol in weights
    }
    path = [1.0]

    for index in range(1, len(dates)):
        day = dates[index]
        value = sum(units[s] * closes_by_symbol[s][day] for s in weights)
        path.append(value)
        if rebalance_every > 0 and index % rebalance_every == 0 and value > 0:
            units = {s: (weights[s] * value) / closes_by_symbol[s][day] for s in weights}

    return path


def run_backtest(
    weights: dict[str, float],
    region: str = "us",
    rebalance_every_days: int = TRADING_DAYS,
    variant_index: int = 1,
) -> dict:
    """Backtest a user-specified allocation. Always returns ``{"ok": bool, ...}``.

    ``variant_index`` is supplied by the pre-registration layer and determines
    the out-of-sample bar via Holm correction. It is not a free parameter.
    """
    try:
        if not weights:
            return {"ok": False, "error": "no_weights"}
        if any(w < 0 for w in weights.values()):
            return {"ok": False, "error": "negative_weights_not_supported"}
        total = sum(weights.values())
        if total <= 0:
            return {"ok": False, "error": "weights_must_sum_above_zero"}
        if abs(total - 1.0) > 0.01:
            return {"ok": False, "error": "weights_must_sum_to_one", "sum": round(total, 4)}

        eng = get_engine()
        with eng.connect() as conn:
            # Refuse anything we cannot price honestly, naming which and why.
            refusals: list[dict] = []
            for symbol in weights:
                status = _instrument_status(conn, symbol, region)
                if status is None:
                    refusals.append({"symbol": symbol, "reason": "not_in_universe"})
                elif not status["admitted"]:
                    refusals.append(
                        {
                            "symbol": symbol,
                            "reason": status.get("refusal_reason") or "not_admitted",
                            "distribution_policy": status.get("distribution_policy"),
                        }
                    )
            if refusals:
                return {
                    "ok": False,
                    "error": "instrument_not_admitted",
                    "refusals": refusals,
                    "hint": (
                        "Only accumulating share classes are priced. Our history is "
                        "close-only, so a distributing fund's income would be silently "
                        "omitted rather than approximated."
                    ),
                }

            closes = {s: _load_closes(conn, s, region) for s in weights}

        # Common trading days only: a portfolio cannot be valued on a day when
        # one leg did not trade, and forward-filling would invent prices.
        common = set.intersection(*(set(v.keys()) for v in closes.values())) if closes else set()
        dates = sorted(common)
        if len(dates) < MIN_OBSERVATIONS:
            return {
                "ok": False,
                "error": "insufficient_common_history",
                "observations": len(dates),
                "required": MIN_OBSERVATIONS,
            }

        normalised = {s: w / total for s, w in weights.items()}

        # Chronological split, computed before anything else touches the data.
        split = int(len(dates) * (1.0 - OUT_OF_SAMPLE_FRACTION))
        in_dates, out_dates = dates[:split], dates[split - 1 :]

        in_metrics = _metrics(_run_path(closes, normalised, in_dates, rebalance_every_days), in_dates)
        out_metrics = _metrics(_run_path(closes, normalised, out_dates, rebalance_every_days), out_dates)

        threshold = multiplicity.holm_threshold(variant_index)
        nominal_p = multiplicity.one_sided_p_from_t(
            out_metrics.get("t_stat", 0.0), out_metrics.get("observations", 0)
        )
        passed = nominal_p < threshold

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "weights": {s: round(w, 6) for s, w in normalised.items()},
            "rebalance_every_days": rebalance_every_days,
            "in_sample": in_metrics,
            "out_of_sample": out_metrics,
            "gate": {
                "variant_index": variant_index,
                "nominal_p": round(nominal_p, 6),
                "adjusted_threshold": round(threshold, 6),
                "passed": passed,
                "exhausted": multiplicity.is_exhausted(variant_index),
                "explanation": multiplicity.describe_penalty(variant_index),
                "expected_false_positives": round(
                    multiplicity.expected_false_positives(variant_index), 3
                ),
                "chance_of_any_false_positive": round(
                    multiplicity.probability_any_false_positive(variant_index), 4
                ),
            },
            "caveats": _CAVEATS,
        }

    except Exception as exc:
        log.exception("run_backtest failed: %s", exc)
        return {"ok": False, "error": str(exc)}


_CAVEATS: list[str] = [
    "accumulating_share_classes_only_price_equals_total_return",
    "no_transaction_costs_or_spreads",
    "no_tax",
    "no_currency_conversion_results_in_instrument_currency",
    "modern_history_only_no_century_stress",
    "in_sample_figures_are_descriptive_and_carry_no_gate",
]
