"""Run the master-plan portfolio tournament on stored total-return history.

This is a read-only research command. It emits a provisional ranking and does
not create orders, recommendations, or portfolio mutations.

    python scripts/run_fund_portfolio_tournament.py
    python scripts/run_fund_portfolio_tournament.py --json-out report.json
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from typing import Any

from sqlalchemy import text

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy import DEFAULT_OWNER_PROFILE_PATH, load_owner_profile, run_tournament  # noqa: E402
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


PROXY_SYMBOLS: dict[str, dict[str, float]] = {
    "global_equity": {"SPY": 0.60, "EFA": 0.25, "EEM": 0.15},
    "short_treasury": {"SHY": 1.0},
    "intermediate_treasury": {"IEF": 1.0},
    "long_treasury": {"TLT": 1.0},
    "aggregate_bonds": {"AGG": 1.0},
    "gold": {"GLD": 1.0},
    "commodities": {"DBC": 1.0},
}

REGIME_WINDOWS = (
    ("2006-01", "2007-06", "pre_gfc_expansion"),
    ("2007-07", "2009-06", "gfc"),
    ("2009-07", "2015-12", "zirp_recovery"),
    ("2016-01", "2019-12", "late_cycle"),
    ("2020-01", "2021-12", "pandemic_policy_response"),
    ("2022-01", "2024-12", "inflation_rate_shock"),
    ("2025-01", "2026-12", "post_inflation_high_term_rate"),
)


def _monthly_returns(conn, symbol: str) -> dict[str, float]:
    from app.engines.macro_regime_outcomes import (
        _monthly_closes_from_history,
        _monthly_returns_from_closes,
    )

    rows = conn.execute(text(
        "SELECT ts, close_tr FROM market_price_daily "
        "WHERE symbol=:symbol AND region='us' AND close_tr IS NOT NULL ORDER BY ts"
    ), {"symbol": symbol}).fetchall()
    history = [{"ts": str(row[0]), "close": float(row[1])} for row in rows]
    return _monthly_returns_from_closes(_monthly_closes_from_history(history))


def _proxy_returns(symbol_returns: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
    result: dict[str, dict[str, float]] = {}
    for asset, components in PROXY_SYMBOLS.items():
        component_months = [set(symbol_returns[symbol]) for symbol in components]
        common = sorted(set.intersection(*component_months))
        result[asset] = {
            month: sum(weight * symbol_returns[symbol][month] for symbol, weight in components.items())
            for month in common
        }
    return result


def _inflation_returns(conn) -> dict[str, float]:
    rows = conn.execute(text(
        "SELECT date, value FROM macro_fred_series "
        "WHERE region='us' AND series_id='CPIAUCSL' AND value IS NOT NULL ORDER BY date"
    )).fetchall()
    levels = {str(row[0])[:7]: float(row[1]) for row in rows}
    months = sorted(levels)
    return {
        month: levels[month] / levels[months[index - 1]] - 1.0
        for index, month in enumerate(months)
        if index > 0 and levels[months[index - 1]] > 0
    }


def _regime_labels(months: set[str]) -> dict[str, str]:
    labels = {}
    for month in months:
        for start, end, label in REGIME_WINDOWS:
            if start <= month <= end:
                labels[month] = label
                break
    return labels


def build_report(owner_config: pathlib.Path = DEFAULT_OWNER_PROFILE_PATH) -> dict[str, Any]:
    _ensure_env()
    from app.db import get_engine

    owner_profile = load_owner_profile(owner_config)
    symbols = sorted({symbol for components in PROXY_SYMBOLS.values() for symbol in components})
    with get_engine().connect() as conn:
        raw = {symbol: _monthly_returns(conn, symbol) for symbol in symbols}
        proxies = _proxy_returns(raw)
        inflation = _inflation_returns(conn)
    all_months = {month for series in proxies.values() for month in series}
    report = run_tournament(
        proxies,
        inflation_returns=inflation,
        regime_labels=_regime_labels(all_months),
        evidence={
            "exact_policy_sleeves_covered": False,
            "starting_portfolio_returns_covered": False,
            "candidate_set_preregistered_before_evaluation": False,
            "after_tax_returns_covered": False,
            "policy_currency_returns_covered": False,
            "exact_cash_hurdle_covered": False,
            "exact_inflation_hurdle_covered": False,
        },
        config=owner_profile.tournament_config(),
    )
    report["data_manifest"] = {
        "asset_proxies": PROXY_SYMBOLS,
        "source_table": "market_price_daily.close_tr",
        "price_rule": "total_return_only_no_close_fallback",
        "global_equity_proxy": "60% SPY, 25% EFA, 15% EEM; fixed monthly-return blend",
        "known_proxy_mismatches": [
            "SHY is a 1-3 year Treasury proxy, not a 3-month Treasury-bill index",
            "AGG substitutes for unavailable TIPS total-return history in the covered-policy proxy",
            "The fixed SPY/EFA/EEM blend is not MSCI ACWI Net Total Return",
            "ETF histories contain fund fees and tracking differences from policy indexes",
        ],
        "unavailable_exact_sleeves": [
            "3-month Treasury-bill total return",
            "TIPS total return",
            "MSCI ACWI Net Total Return",
            "long-history funded managed-futures total return",
        ],
        "inflation_source": "macro_fred_series:CPIAUCSL",
        "inflation_coverage_complete": False,
        "starting_account_included": False,
        "owner_profile": owner_profile.profile_id,
        "objective_currency": owner_profile.objective_currency,
    }
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out", type=pathlib.Path)
    parser.add_argument("--owner-config", type=pathlib.Path, default=DEFAULT_OWNER_PROFILE_PATH)
    args = parser.parse_args()
    report = build_report(args.owner_config)
    encoded = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(encoded, encoding="utf-8")
    else:
        print(encoded, end="")


if __name__ == "__main__":
    main()
