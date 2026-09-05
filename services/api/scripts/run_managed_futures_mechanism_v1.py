#!/usr/bin/env python3
"""Run the bounded AQR TSMOM mechanism falsification."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

import openpyxl


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.managed_futures_mechanism_v1 import evaluate, performance_metrics, supportive
from app.fund_policy.rebalancing_policy_v1 import simulate
from app.fund_policy.v6_modern_seven_point import POINT_WEIGHTS


SOURCE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/managed-futures-fast-path-v1/sources/aqr-tsmom-monthly.xlsx"
PANEL = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/exact-core-monthly-eur-v2.csv"
PUBLIC = ROOT / "docs/fund/managed-futures-mechanism-falsification-result-v1-2026-08-22.json"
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


def read_aqr(path: Path) -> dict[str, float]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheet = workbook["TSMOM Factors"]
    output: dict[str, float] = {}
    for row in sheet.iter_rows(min_row=19, max_col=2, values_only=True):
        if isinstance(row[0], datetime) and isinstance(row[1], (int, float)):
            output[row[0].strftime("%Y-%m")] = float(row[1])
    if len(output) < 480:
        raise ValueError("AQR history is unexpectedly short")
    return output


def main() -> int:
    aqr = read_aqr(SOURCE)
    aqr_values = [aqr[month] for month in sorted(aqr)]
    content_sanity = {
        "first_three": [{"month": month, "excess_return": aqr[month]} for month in sorted(aqr)[:3]],
        "last_three": [{"month": month, "excess_return": aqr[month]} for month in sorted(aqr)[-3:]],
        "minimum": min(aqr_values),
        "maximum": max(aqr_values),
        "positive": sum(value > 0 for value in aqr_values),
        "zero": sum(value == 0 for value in aqr_values),
        "negative": sum(value < 0 for value in aqr_values),
        "units_interpretation": "decimal monthly excess return; 0.01 means +1% for the month",
    }
    panel_rows = list(csv.DictReader(PANEL.open(encoding="utf-8", newline="")))
    overlap = [row for row in panel_rows if row["month"] in aqr]
    months = [row["month"] for row in overlap]
    sleeve_returns = [[float(row[key]) for key in ORDER] for row in overlap]
    cash = [row[-1] for row in sleeve_returns]
    bases = {
        point: simulate(
            months=months,
            sleeve_returns=sleeve_returns,
            cash_returns=cash,
            target_weights=POINT_WEIGHTS[point],
            policy="annual_plus_band_full",
        )["monthly_returns"]
        for point in ("R10", "R12", "R14")
    }
    primary = evaluate(
        base_returns=bases,
        cash_returns=cash,
        trend_excess_returns=[aqr[month] for month in months],
        annual_fee=0.0084,
    )
    sensitivity = evaluate(
        base_returns=bases,
        cash_returns=cash,
        trend_excess_returns=[aqr[month] for month in months],
        annual_fee=0.015,
        signal_multiplier=0.5,
    )
    full_months = sorted(aqr)
    zero_cash = [0.0] * len(full_months)
    full_history = performance_metrics([aqr[month] for month in full_months], zero_cash)
    crisis_windows = {}
    for label, start, end in (
        ("dot_com_and_aftermath", "2000-03", "2002-09"),
        ("global_financial_crisis", "2007-10", "2009-03"),
        ("covid_shock", "2020-02", "2020-04"),
        ("stock_bond_inflation_shock", "2022-01", "2022-10"),
    ):
        values = [aqr[month] for month in full_months if start <= month <= end]
        wealth = 1.0
        for value in values:
            wealth *= 1.0 + value
        crisis_windows[label] = {"start": start, "end": end, "months": len(values), "cumulative_excess_return": wealth - 1.0}

    primary_support = supportive(primary)
    sensitivity_support = supportive(sensitivity)
    payload = {
        "artifact": "managed_futures_mechanism_falsification_result_v1",
        "as_of_date": "2026-08-22",
        "status": "COMPLETE_ONE_SHOT_MECHANISM_ONLY",
        "source_history": {"first_month": full_months[0], "last_month": full_months[-1], "observations": len(full_months)},
        "source_content_sanity": content_sanity,
        "frontier_overlap": {"first_month": months[0], "last_month": months[-1], "observations": len(months)},
        "full_history_excess_factor": full_history,
        "crisis_windows": crisis_windows,
        "primary": primary,
        "conservative_sensitivity": sensitivity,
        "gates": {
            "primary_supportive": primary_support,
            "sensitivity_supportive": sensitivity_support,
            "diversification_mechanism_supported": primary_support and sensitivity_support,
            "higher_return_frontier_shift_established": False,
        },
        "interpretation": {
            "evidence_grade": "DISCOVERY_MECHANISM_ONLY",
            "product_return_inheritance": False,
            "monthly_constant_weight_bias": "optimistic; ignores product trading frictions and overlay rebalancing",
            "decision": (
                "PRESERVE_AND_EXPEDITE_PRODUCT_DILIGENCE"
                if primary_support and sensitivity_support
                else "DO_NOT_PROMOTE_MANAGED_FUTURES; CONTINUE_ONLY_ALREADY_OPEN_LOW_COST_PRODUCT_EVIDENCE"
            ),
            "economic_read": "The screen may pass through lower volatility and shallower drawdown even when CAGR falls; it is not a return-enhancement claim.",
        },
        "source_bindings": {"aqr_workbook": sha256(SOURCE), "exact_eur_panel": sha256(PANEL)},
        "authority": {"research_only": True, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    PUBLIC.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
