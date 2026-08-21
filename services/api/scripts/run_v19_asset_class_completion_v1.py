#!/usr/bin/env python3
"""Run the bounded V19 owned-data asset-class completion audit."""

from __future__ import annotations

import csv
import json
import os
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

from sqlalchemy import text


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v19_asset_class_completion import (  # noqa: E402
    disposition, eur_returns, metrics, ordinary_least_squares, replacement_test,
)

OUTPUT = ROOT / "docs/fund/v19-asset-class-completion-result-v1-2026-08-18.json"
FX_PATH = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv"
SOURCE_MAP = {
    "SPY": "yfinance", "IEF": "yfinance_deep", "SHY": "yfinance_deep",
    "GLD": "yfinance", "DBC": "yfinance", "VNQ": "yfinance",
    "LQD": "yfinance_deep", "HYG": "yfinance_deep",
}
CANDIDATES = {
    "listed_reits": {"symbol": "VNQ", "parent": "SPY", "cost_bps": 35.0},
    "investment_grade_credit": {"symbol": "LQD", "parent": "IEF", "cost_bps": 20.0},
    "high_yield_credit": {"symbol": "HYG", "parent": "IEF", "cost_bps": 50.0},
}


def _month(value: str) -> str:
    return value[:7]


def _load_fx() -> dict[str, tuple[str, float]]:
    by_month: dict[str, tuple[str, float]] = {}
    with FX_PATH.open(encoding="ascii", newline="") as handle:
        for row in csv.DictReader(handle):
            by_month[_month(row["date"])] = (row["date"], float(row["value"]))
    return by_month


def _load_assets(connection) -> dict[str, dict[str, tuple[str, float]]]:
    result = defaultdict(dict)
    for symbol, source in SOURCE_MAP.items():
        rows = connection.execute(text("""
            SELECT substr(CAST(ts AS text),1,10) AS day, close_tr
              FROM market_price_daily
             WHERE symbol=:symbol AND source=:source AND close_tr IS NOT NULL
             ORDER BY ts
        """), {"symbol": symbol, "source": source}).fetchall()
        by_day = {}
        for day, value in rows:
            value = float(value)
            if day in by_day and abs(by_day[day] - value) > 1e-8:
                raise RuntimeError(f"conflicting same-day total-return levels: {symbol} {day}")
            by_day[day] = value
        for day, value in sorted(by_day.items()):
            result[symbol][_month(day)] = (day, value)
    return dict(result)


def _sanity(levels: list[float], returns_: list[float]) -> dict:
    return {
        "first_3_levels": levels[:3], "last_3_levels": levels[-3:],
        "level_minimum": min(levels), "level_maximum": max(levels),
        "negative_return_count": sum(value < 0 for value in returns_),
        "zero_return_count": sum(value == 0 for value in returns_),
        "positive_return_count": sum(value > 0 for value in returns_),
        "units": "decimal monthly unhedged EUR total return",
    }


def main() -> int:
    if OUTPUT.exists():
        raise FileExistsError(OUTPUT)
    from dotenv import load_dotenv
    load_dotenv(ROOT / "services/.env", override=False)
    from app.db import get_engine

    fx = _load_fx()
    with get_engine().connect() as connection:
        assets = _load_assets(connection)
    months = sorted(set(fx).intersection(*(set(rows) for rows in assets.values())))
    if len(months) < 180:
        raise RuntimeError("insufficient common monthly history")
    series = {}
    sanity = {}
    for symbol, rows in assets.items():
        levels = [rows[month][1] for month in months]
        fx_levels = [fx[month][1] for month in months]
        series[symbol] = eur_returns(levels, fx_levels)
        sanity[symbol] = _sanity(levels, series[symbol])
    factors = ["SPY", "IEF", "DBC", "GLD"]
    results = {}
    for name, spec in CANDIDATES.items():
        symbol, parent = spec["symbol"], spec["parent"]
        factor_matrix = [
            [series[factor][i] for factor in factors]
            for i in range(len(series[symbol]))
        ]
        regression = ordinary_least_squares(series[symbol], factor_matrix)
        replacement = replacement_test(
            series[parent], series[symbol], {factor: series[factor] for factor in factors},
            dose=0.05, annual_cost_bps=spec["cost_bps"],
        )
        results[name] = {
            **spec,
            "candidate_metrics": metrics(series[symbol]),
            "factor_order": factors,
            "regression": regression,
            "replacement_test": replacement,
            "disposition": disposition(regression, replacement),
        }
    payload = {
        "schema_version": "1.0",
        "artifact": "v19_asset_class_completion_result",
        "as_of_date": "2026-08-18",
        "window": {"first_month": months[0], "last_month": months[-1], "return_observations": len(months) - 1},
        "measurement": {
            "currency": "EUR", "frequency": "monthly", "return_semantics": "total_return",
            "fx_quote": "DEXUSEU_USD_per_EUR", "fixed_replacement_dose": 0.05,
            "source_map": SOURCE_MAP,
        },
        "content_sanity": sanity,
        "candidates": results,
        "unresolved": {
            "catastrophe_bonds": "No admitted owner-controlled total-return history; exact UCITS access and data census required.",
            "emerging_market_debt": "Existing EMB history is only 2024-2026 and lacks validated total-return levels.",
        },
        "limitations": [
            "VNQ, LQD, and HYG are unhedged US discovery proxies, not exact global or EUR-hedged EEA products.",
            "A rejection applies to the tested proxy expression; a future exact EEA expression requires a new predeclared test.",
            "The common 2007-2026 window cannot represent century-scale inflation, war, or market-closure regimes.",
        ],
        "authority": {"research_only": True, "candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    OUTPUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
