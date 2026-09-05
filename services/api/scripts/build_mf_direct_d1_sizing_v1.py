#!/usr/bin/env python3
"""Build research-only integer-contract sizing from the verified IBKR census."""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.mf_direct_d1_sizing_v1 import annualized_return_volatility, contract_sizing


CENSUS = ROOT / "docs/fund/mf-direct-d1-contract-census-result-v2-2026-08-23.json"
SNAPSHOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/mf-direct-d0-v1/continuous-futures-snapshot.csv"
PUBLIC = ROOT / "docs/fund/mf-direct-d1-sizing-result-v1-2026-08-23.json"
NAV_EUR = 307_432.30
DEPLOYABLE_RISK_BUDGET_EUR = 304_396.29
PRICE_SCALE = {"ZC": 0.01}
EXPRESSION_PRIORITY = {"micro": 0, "micro_candidate": 0, "mini_candidate": 0, "standard": 1}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    census = json.loads(CENSUS.read_text(encoding="ascii"))
    if census["status"] != "COMPLETE_READ_ONLY_CONTRACT_DETAILS":
        raise RuntimeError("contract census is not complete")
    panel = pd.read_csv(SNAPSHOT, parse_dates=["date"]).sort_values(["symbol", "date"])
    class_counts = Counter(item["asset_class"] for item in census["contracts"] if item["expression"] == "standard")
    eurusd = panel.loc[panel["symbol"] == "@6E", "close"].astype(float).iloc[-1]
    rows = []
    for item in census["contracts"]:
        symbol = f"@{item['d0_root']}"
        history = panel.loc[panel["symbol"] == symbol].tail(61)
        volatility = annualized_return_volatility(history["close"].astype(float).tolist())
        multipliers = {float(match["multiplier"]) for match in item["matches"]}
        if len(multipliers) != 1:
            raise RuntimeError(f"non-unique multiplier for {item['d0_root']} {item['expression']}")
        multiplier = multipliers.pop()
        latest = history.iloc[-1]
        sizing = contract_sizing(
            nav_eur=NAV_EUR,
            market_count_in_class=class_counts[item["asset_class"]],
            price=float(latest["close"]),
            price_scale=PRICE_SCALE.get(item["d0_root"], 1.0),
            multiplier=multiplier,
            annualized_volatility=volatility,
            usd_per_eur=float(eurusd),
        )
        rows.append({
            "d0_root": item["d0_root"],
            "asset_class": item["asset_class"],
            "expression": item["expression"],
            "requested_root": item["requested_root"],
            "trading_class": item["expected_trading_class"],
            "multiplier": multiplier,
            "price_date": str(latest["date"].date()),
            "reference_price": float(latest["close"]),
            "price_scale": PRICE_SCALE.get(item["d0_root"], 1.0),
            "trailing_60_session_annualized_volatility": volatility,
            **sizing,
        })
    smallest = []
    for root in sorted({row["d0_root"] for row in rows}):
        choices = [row for row in rows if row["d0_root"] == root]
        selected = min(choices, key=lambda row: (row["one_contract_annual_risk_eur"], EXPRESSION_PRIORITY[row["expression"]]))
        smallest.append(selected)
    payload = {
        "artifact": "mf_direct_d1_sizing_result_v1",
        "as_of_date": "2026-08-23",
        "status": "COMPLETE_RESEARCH_ONLY_GRANULARITY_CENSUS",
        "authority": {"allocation": False, "deployment": False, "derivatives_activation": False, "orders": False, "trades": False},
        "capital_reference": {
            "signed_nav_eur_at_2026_08_03": NAV_EUR,
            "signed_deployable_risk_budget_eur_at_2026_08_03": DEPLOYABLE_RISK_BUDGET_EUR,
            "live_account_request_made": False,
        },
        "method": {
            "strategy_target_volatility": 0.10,
            "equal_class_risk_share": 0.25,
            "equal_market_budget_within_class": True,
            "granularity_limit_ratio": 1.25,
            "annual_risk_formula": "reference_price * price_scale * multiplier * trailing_60_session_return_volatility / USD_per_EUR",
            "eurusd_reference": float(eurusd),
            "price_source_boundary": "D0 mutable continuous-futures snapshot; sizing-grade reference, not settlement or admission-grade history",
        },
        "lineage": {"contract_census_sha256": digest(CENSUS), "continuous_snapshot_sha256": digest(SNAPSHOT)},
        "all_expressions": rows,
        "smallest_expression_per_market": smallest,
        "summary": {
            "markets": len(smallest),
            "markets_passing_granularity_limit": sum(bool(row["passes_125_percent_granularity_limit"]) for row in smallest),
            "markets_failing_granularity_limit": sum(not bool(row["passes_125_percent_granularity_limit"]) for row in smallest),
            "failed_roots": [row["d0_root"] for row in smallest if not row["passes_125_percent_granularity_limit"]],
        },
        "unresolved_for_implementation": [
            "initial_and_maintenance_margin",
            "current_and_historical_bid_ask_spread",
            "commission_and_exchange_fees",
            "individual_contract_settlements_and_rolls",
            "volume_open_interest_and_delivery_controls",
        ],
        "interpretation": "A passing integer-risk increment is necessary but not sufficient for implementability or admission.",
    }
    PUBLIC.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(payload["summary"], sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
