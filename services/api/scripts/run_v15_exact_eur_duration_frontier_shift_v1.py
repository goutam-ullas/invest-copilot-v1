#!/usr/bin/env python3
"""Run the frozen exact-EUR long-duration frontier-shift test once."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import sys

import numpy as np


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v15_proxy_frontier_shift_v1 import (  # noqa: E402
    WEIGHT_LADDER,
    disposition,
    match_risk_with_cash,
    performance_metrics,
    portfolio_returns,
    substitute_weights,
)


PREREG = ROOT / "docs/fund/v15-program-b-exact-eur-duration-frontier-shift-preregistration-v1-2026-08-21.md"
BASE_PANEL = ROOT / "docs/fund/v14-extended-modern-joint-panel-v1-2026-08-21.csv"
FRONTIER = ROOT / "docs/fund/v14-robust-frontier-kit-v1-2026-08-21.json"
HISTORY = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/long-nominal-government-bonds-ishares-eur-15-30-history.csv"
LINEAGE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/long-nominal-government-bonds-ishares-eur-15-30-lineage.json"
OUT_JSON = ROOT / "docs/fund/v15-program-b-exact-eur-duration-frontier-shift-result-v1-2026-08-21.json"
OUT_CSV = ROOT / "docs/fund/v15-program-b-exact-eur-duration-frontier-shift-cells-v1-2026-08-21.csv"
OUT_MD = ROOT / "docs/fund/v15-program-b-exact-eur-duration-frontier-shift-result-v1-2026-08-21.md"

START_MONTH = "2008-01"
END_MONTH = "2026-06"
CANDIDATE = "exact_eur_duration_15_30"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_base() -> tuple[list[str], dict[str, np.ndarray]]:
    with BASE_PANEL.open(newline="") as handle:
        rows = [row for row in csv.DictReader(handle) if START_MONTH <= row["month"] <= END_MONTH]
    months = [row["month"] for row in rows]
    sleeves = {
        "broad_commodities": "return_broad_commodities",
        "cash": "return_cash",
        "global_equity": "return_global_equity",
        "gold": "return_gold",
        "inflation_linked_bonds": "return_inflation_linked_bonds",
        "nominal_bonds": "return_nominal_government_bonds",
    }
    if months != sorted(set(months)) or len(months) != 222:
        raise RuntimeError("frozen common base sample differs")
    return months, {
        sleeve: np.array([float(row[column]) for row in rows], dtype=float)
        for sleeve, column in sleeves.items()
    }


def read_candidate(months: list[str]) -> tuple[np.ndarray, dict[str, object]]:
    lineage = json.loads(LINEAGE.read_text())
    if sha(HISTORY) != lineage["normalized_sha256"] or sha(HISTORY) != "23064cc9fcfe0a93693376dbef6c275327ef4f0662f24b6ca95137b859a5b5c2":
        raise RuntimeError("exact issuer history binding differs")
    monthly: dict[str, tuple[str, float]] = {}
    with HISTORY.open(newline="") as handle:
        for row in csv.DictReader(handle):
            month = row["date"][:7]
            if "2007-12" <= month <= END_MONTH:
                current = monthly.get(month)
                if current is None or row["date"] > current[0]:
                    monthly[month] = (row["date"], float(row["value"]))
    expected = ["2007-12", *months]
    missing = [month for month in expected if month not in monthly]
    if missing:
        raise RuntimeError(f"exact issuer history months missing: {missing[:5]}")
    levels = np.array([monthly[month][1] for month in expected], dtype=float)
    returns = levels[1:] / levels[:-1] - 1.0
    sanity = {
        "observations": len(returns),
        "first_month": months[0],
        "last_month": months[-1],
        "first_three_returns": [float(value) for value in returns[:3]],
        "last_three_returns": [float(value) for value in returns[-3:]],
        "minimum_return": float(np.min(returns)),
        "maximum_return": float(np.max(returns)),
        "negative_months": int(np.sum(returns < 0)),
        "zero_months": int(np.sum(returns == 0)),
        "positive_months": int(np.sum(returns > 0)),
        "units": "decimal_monthly_EUR_official_total_return",
    }
    return returns, sanity


def main() -> int:
    if any(path.exists() for path in (OUT_JSON, OUT_CSV, OUT_MD)):
        raise RuntimeError("one-shot exact-EUR output already exists")
    months, base_returns = read_base()
    candidate_returns, sanity = read_candidate(months)
    frontier = json.loads(FRONTIER.read_text())["points"]
    cells: list[dict[str, object]] = []
    for point, point_data in frontier.items():
        weights = {key: float(value) for key, value in point_data["weights"].items()}
        base_values = portfolio_returns(weights, base_returns)
        base_metrics = performance_metrics(base_values)
        for weight in WEIGHT_LADDER:
            if weight > weights["nominal_bonds"] + 1e-12:
                continue
            raw_weights = substitute_weights(
                weights, candidate=CANDIDATE, funding_sleeve="nominal_bonds", candidate_weight=weight
            )
            expanded = {**base_returns, CANDIDATE: candidate_returns}
            matched = match_risk_with_cash(
                raw_weights, expanded, float(base_metrics["annualized_volatility"])
            )
            matched_metrics = performance_metrics(matched["returns"])
            raw_label = disposition(base_metrics, matched_metrics, matched_status=str(matched["status"]))
            label = {
                "ADVANCE_EXACT_PRODUCT_DILIGENCE": "EXACT_EUR_DURATION_FRONTIER_IMPROVEMENT",
                "ADVANCE_DEFENSIVE_ROLE_ONLY": "EXACT_EUR_DURATION_DEFENSIVE_ROLE_ONLY",
                "NO_PROXY_FRONTIER_IMPROVEMENT": "NO_EXACT_EUR_DURATION_FRONTIER_IMPROVEMENT",
                "UNAVAILABLE_NOT_MATCHED_RISK": "UNAVAILABLE_NOT_MATCHED_RISK",
            }[raw_label]
            cells.append({
                "risk_point": point,
                "candidate_weight": weight,
                "base": base_metrics,
                "matched_risk": {
                    **matched_metrics,
                    "status": matched["status"],
                    "multiplier": matched["multiplier"],
                    "volatility_difference": matched["volatility_difference"],
                    "weights": matched["weights"],
                },
                "changes_vs_base": {
                    "annualized_geometric_return": float(matched_metrics["annualized_geometric_return"]) - float(base_metrics["annualized_geometric_return"]),
                    "maximum_drawdown": float(matched_metrics["maximum_drawdown"]) - float(base_metrics["maximum_drawdown"]),
                    "monthly_expected_shortfall_5pct": float(matched_metrics["monthly_expected_shortfall_5pct"]) - float(base_metrics["monthly_expected_shortfall_5pct"]),
                },
                "disposition": label,
            })
    priority = {
        "EXACT_EUR_DURATION_FRONTIER_IMPROVEMENT": 3,
        "EXACT_EUR_DURATION_DEFENSIVE_ROLE_ONLY": 2,
        "NO_EXACT_EUR_DURATION_FRONTIER_IMPROVEMENT": 1,
        "UNAVAILABLE_NOT_MATCHED_RISK": 0,
    }
    ordered = sorted(cells, key=lambda cell: (-priority[str(cell["disposition"])], -float(cell["changes_vs_base"]["annualized_geometric_return"]), float(cell["candidate_weight"]), str(cell["risk_point"])))
    best = ordered[0]
    summary = {
        "family_disposition": best["disposition"],
        "priority_cell": {
            "risk_point": best["risk_point"],
            "candidate_weight": best["candidate_weight"],
            "changes_vs_base": best["changes_vs_base"],
        },
        "cell_disposition_counts": {
            label: sum(cell["disposition"] == label for cell in cells) for label in priority
        },
        "interpretation": "historical_exact_expression_priority_only_not_expected_return_or_weight_selection",
    }
    payload = {
        "schema_version": "1.0",
        "artifact": "v15_program_b_exact_eur_duration_frontier_shift_result_v1",
        "status": "COMPLETE_RESEARCH_ONLY_NO_INSTRUMENT_OR_WEIGHT_ADMISSION",
        "sample": {"first_month": months[0], "last_month": months[-1], "observations": len(months)},
        "bindings": {"preregistration": sha(PREREG), "base_panel": sha(BASE_PANEL), "frontier": sha(FRONTIER), "issuer_history": sha(HISTORY), "issuer_lineage": sha(LINEAGE)},
        "content_sanity": sanity,
        "summary": summary,
        "cells": cells,
        "limitations": ["MODERN_SAMPLE_DOMINATED_BY_POST_GFC_ERA", "HISTORICAL_DURATION_RETURN_NOT_CURRENT_EXPECTED_RETURN", "NO_CURRENT_YIELD_ROLLDOWN_TAX_TRANSITION_OR_D3_COSTS", "MATCHED_RISK_SCALE_IS_COMPARISON_DEVICE_NOT_PROPOSED_PORTFOLIO"],
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    with OUT_CSV.open("w", newline="") as handle:
        fields = ["risk_point", "candidate_weight", "disposition", "return_change", "drawdown_change", "tail_change", "matched_volatility_difference", "matched_multiplier"]
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for cell in cells:
            change = cell["changes_vs_base"]
            matched = cell["matched_risk"]
            writer.writerow({"risk_point": cell["risk_point"], "candidate_weight": cell["candidate_weight"], "disposition": cell["disposition"], "return_change": change["annualized_geometric_return"], "drawdown_change": change["maximum_drawdown"], "tail_change": change["monthly_expected_shortfall_5pct"], "matched_volatility_difference": matched["volatility_difference"], "matched_multiplier": matched["multiplier"]})
    changes = best["changes_vs_base"]
    OUT_MD.write_text("\n".join([
        "# V15 Program B Exact EUR Duration Frontier-Shift Result v1", "",
        "**Status:** complete research-only exact-expression test; no instrument or weight admitted.", "",
        f"Sample: **{len(months)} monthly EUR observations, {months[0]} through {months[-1]}**.", "",
        "| Family disposition | Priority cell | Return change | Drawdown change | Tail change |", "|---|---|---:|---:|---:|",
        f"| `{summary['family_disposition']}` | {best['risk_point']} at {best['candidate_weight']:.0%} | {changes['annualized_geometric_return']:+.2%} | {changes['maximum_drawdown']:+.2%} | {changes['monthly_expected_shortfall_5pct']:+.2%} |", "",
        "The result measures one historical exact EUR expression. It does not forecast a repeat of the post-2008 duration return, select a weight, or replace current-yield and scenario analysis.", "",
        "No selection, allocation, deployment, orders, or trades are authorized.", "",
    ]))
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
