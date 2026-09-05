#!/usr/bin/env python3
"""Run the preregistered MF-Direct recovered-universe research test."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))
load_dotenv(ROOT / "services/.env", override=False)

from app.fund_policy.mf_direct_d0_v1 import HORIZONS, build_strategy, performance
from app.fund_policy.mf_direct_d1_basis_v1 import (
    annual_risk_from_fixed_dv01,
    negative_yield_price_proxy,
    sign_agreement,
)
from app.fund_policy.mf_direct_d1_sizing_v1 import per_market_risk_budget_eur


PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/mf-direct-d1-recovery-v1"
SNAPSHOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/mf-direct-d0-v1/continuous-futures-snapshot.csv"
CENSUS = ROOT / "docs/fund/mf-direct-d1-implementation-recovery-result-v1-2026-08-23.json"
SIZING = ROOT / "docs/fund/mf-direct-d1-sizing-result-v1-2026-08-23.json"
PREREG = ROOT / "docs/fund/mf-direct-d1-recovered-universe-prereg-v1-2026-08-23.md"
PUBLIC = ROOT / "docs/fund/mf-direct-d1-recovered-universe-result-v1-2026-08-23.json"
SERIES = {"ZT": ("DGS2", 2.0), "ZF": ("DGS5", 4.5), "ZN": ("DGS10", 8.0), "ZB": ("DGS30", 16.0)}
NAV_EUR = 307_432.30


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch_fred(series_id: str, api_key: str) -> pd.Series:
    response = requests.get(
        "https://api.stlouisfed.org/fred/series/observations",
        params={
            "series_id": series_id,
            "api_key": api_key,
            "file_type": "json",
            "observation_start": "2005-01-01",
            "observation_end": "2026-07-31",
        },
        timeout=30,
    )
    response.raise_for_status()
    rows = [item for item in response.json()["observations"] if item["value"] != "."]
    result = pd.Series(
        [float(item["value"]) for item in rows],
        index=pd.to_datetime([item["date"] for item in rows]),
        name=series_id,
    )
    if result.empty or result.index.has_duplicates:
        raise RuntimeError(f"invalid FRED response for {series_id}")
    return result


def direction(prices: pd.Series) -> pd.Series:
    return sum(np.sign(prices.shift(1).div(prices.shift(1 + horizon)) - 1.0) for horizon in HORIZONS) / len(HORIZONS)


def half_metrics(returns: pd.Series) -> list[dict[str, object]]:
    split = len(returns) // 2
    return [
        {"half": 1, **performance(returns.iloc[:split])},
        {"half": 2, **performance(returns.iloc[split:])},
    ]


def main() -> int:
    api_key = os.environ.get("FRED_API_KEY")
    if not api_key:
        raise RuntimeError("FRED_API_KEY is unavailable")
    PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(PRIVATE, 0o700)
    yields = pd.concat([fetch_fred(series_id, api_key) for series_id, _ in SERIES.values()], axis=1)
    private_path = PRIVATE / "fred-treasury-yields-v1.csv"
    yields.to_csv(private_path, index_label="date")
    os.chmod(private_path, 0o600)

    raw = pd.read_csv(SNAPSHOT, parse_dates=["date"])
    futures = raw.pivot(index="date", columns="symbol", values="close").sort_index()
    recovered = pd.DataFrame(index=futures.index.union(yields.index).sort_values())
    for root in ("ES", "6E", "6J", "6B", "ZC"):
        recovered[root] = futures[f"@{root}"]
    proxies = {}
    basis = {}
    eurusd = float(futures["@6E"].dropna().iloc[-1])
    risk_budget = per_market_risk_budget_eur(NAV_EUR, 4)
    for root, (series_id, duration) in SERIES.items():
        proxy = negative_yield_price_proxy(yields[series_id], duration=duration)
        proxies[root] = proxy
        recovered[root] = proxy
        aligned = pd.concat([futures[f"@{root}"].pct_change(fill_method=None), proxy.pct_change(fill_method=None)], axis=1).dropna()
        standard_direction = direction(futures[f"@{root}"])
        proxy_direction = direction(proxy)
        annual_risk = annual_risk_from_fixed_dv01(yields[series_id].tail(61), dv01_usd=10.0, usd_per_eur=eurusd)
        basis[root] = {
            "fred_series": series_id,
            "duration_scale": duration,
            "overlapping_daily_observations": len(aligned),
            "daily_return_correlation": float(aligned.corr().iloc[0, 1]),
            "signal_direction_agreement": sign_agreement(standard_direction, proxy_direction),
            "one_contract_annual_risk_eur": annual_risk,
            "granularity_ratio": annual_risk / risk_budget,
            "passes_125_percent_granularity_limit": annual_risk / risk_budget <= 1.25,
        }

    classes = {
        "equity": ("ES",),
        "rates": ("ZT", "ZF", "ZN", "ZB"),
        "fx": ("6E", "6J", "6B"),
        "commodities": ("ZC",),
    }
    strategy_results = {}
    for cost in (2.0, 5.0):
        built = build_strategy(recovered, classes, one_way_cost_bps=cost)
        returns = built["net_returns"]
        strategy_results[f"{int(cost)}bp"] = {
            "full": performance(returns),
            "chronological_halves": half_metrics(returns),
            "annualized_turnover": float(built["turnover"].mean() * 252.0),
            "average_gross_notional": float(built["gross_notional"].mean()),
        }

    prior_sizing = json.loads(SIZING.read_text(encoding="ascii"))
    smallest = {item["d0_root"]: item for item in prior_sizing["smallest_expression_per_market"]}
    implementable = {
        root: bool(smallest[root]["passes_125_percent_granularity_limit"])
        for root in ("ES", "6E", "6J", "6B")
    }
    mzc_ratio = float(smallest["ZC"]["granularity_ratio"]) / 10.0
    implementable["ZC"] = mzc_ratio <= 1.25
    implementable.update({root: bool(item["passes_125_percent_granularity_limit"]) for root, item in basis.items()})
    five = strategy_results["5bp"]
    gates = {
        "all_nine_markets_pass_granularity": all(implementable.values()),
        "all_rate_daily_correlations_at_least_075": all(item["daily_return_correlation"] >= 0.75 for item in basis.values()),
        "all_rate_signal_agreements_at_least_070": all(item["signal_direction_agreement"] >= 0.70 for item in basis.values()),
        "five_bp_positive_sharpe": five["full"]["sharpe"] > 0,
        "five_bp_both_halves_positive_cagr": all(item["cagr"] > 0 for item in five["chronological_halves"]),
        "five_bp_maximum_drawdown_not_worse_than_minus_35_percent": five["full"]["maximum_drawdown"] >= -0.35,
    }
    payload = {
        "artifact": "mf_direct_d1_recovered_universe_result_v1",
        "as_of_date": "2026-08-23",
        "status": "PRESERVED_FOR_ADMISSION_DATA_DILIGENCE" if all(gates.values()) else "REJECTED_AT_RECOVERY_GATE",
        "authority": {"allocation": False, "deployment": False, "derivatives_activation": False, "orders": False, "trades": False},
        "lineage": {
            "preregistration_sha256": digest(PREREG),
            "contract_recovery_census_sha256": digest(CENSUS),
            "prior_sizing_sha256": digest(SIZING),
            "continuous_futures_snapshot_sha256": digest(SNAPSHOT),
            "private_fred_snapshot_sha256": digest(private_path),
        },
        "rate_basis_diagnostics": basis,
        "provisional_granularity": {
            "market_passes": implementable,
            "mzc_granularity_ratio": mzc_ratio,
            "all_nine_pass": all(implementable.values()),
        },
        "strategy_results": strategy_results,
        "frozen_gates": gates,
        "gate_count": {"passed": sum(gates.values()), "total": len(gates)},
        "limitations": [
            "rate_returns_before_yield-futures_launch_are_cash-yield proxies, not tradable contract returns",
            "yield-futures signal direction is inverted relative to Treasury-price futures",
            "continuous non-rate histories retain D0 roll-artifact limitations",
            "no actual spreads, fees, margin, volume, open interest, roll or prospective operations",
            "historical recovery does not admit a strategy or weight",
        ],
    }
    PUBLIC.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps({"status": payload["status"], "gate_count": payload["gate_count"], "orders": False, "trades": False}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
