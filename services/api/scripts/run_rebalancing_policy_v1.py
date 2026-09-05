#!/usr/bin/env python3
"""Compare fixed-target rebalancing policies on the exact EUR sleeve panel."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.rebalancing_policy_v1 import compare_policies
from app.fund_policy.v6_modern_seven_point import POINT_WEIGHTS


PRIVATE_PANEL = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/exact-core-monthly-eur-v2.csv"
PUBLIC = ROOT / "docs/fund/rebalancing-policy-result-v1-2026-08-22.json"
ORDER = (
    "return_global_equity",
    "return_nominal_government_bonds",
    "return_inflation_linked_bonds",
    "return_gold",
    "return_broad_commodities",
    "return_cash",
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    rows = list(csv.DictReader(PRIVATE_PANEL.open(encoding="utf-8", newline="")))
    months = [row["month"] for row in rows]
    returns = [[float(row[key]) for key in ORDER] for row in rows]
    cash = [row[-1] for row in returns]
    full = compare_policies(months=months, sleeve_returns=returns, cash_returns=cash, points=POINT_WEIGHTS)
    compact = {}
    for point, policies in full.items():
        control = policies["annual_plus_band_full"]
        compact[point] = {}
        for policy, result in policies.items():
            clean = {key: value for key, value in result.items() if key not in {"monthly_returns", "terminal_weights"}}
            clean["delta_cagr_vs_control"] = result["cagr"] - control["cagr"]
            clean["delta_maximum_drawdown_vs_control"] = result["maximum_drawdown"] - control["maximum_drawdown"]
            clean["delta_turnover_vs_control"] = result["annualized_one_way_turnover"] - control["annualized_one_way_turnover"]
            clean["delta_average_equity_weight_vs_control"] = result["average_equity_weight"] - control["average_equity_weight"]
            compact[point][policy] = clean
    payload = {
        "artifact": "rebalancing_policy_result_v1",
        "as_of_date": "2026-08-22",
        "status": "COMPLETE_RESEARCH_ONLY_NO_POLICY_SELECTION",
        "span": {"first_month": months[0], "last_month": months[-1], "observations": len(months)},
        "control": "annual_plus_band_full",
        "policies": compact,
        "interpretation": {
            "fixed_target_only": True,
            "calendar_dates_do_not_force_owner_trades": True,
            "qv_membership_buffer_not_tested": "Historical constituent targets are not preserved in the current quarterly QV path; materialize them before a PIT buffer test.",
            "selection_rule": "No alternative is selected from this in-sample comparison; carry robust turnover reductions into prospective shadow comparison only.",
        },
        "source_bindings": {"exact_core_monthly_eur_v2": sha256(PRIVATE_PANEL)},
        "authority": {"research_only": True, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    PUBLIC.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
