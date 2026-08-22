#!/usr/bin/env python3
"""Run the preregistered 100/150/200/250-stock QV compression study."""

from __future__ import annotations

import csv
import importlib
import json
import math
import sys
from datetime import date, timedelta
from pathlib import Path
from statistics import mean, stdev


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))
OWNER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
PUBLIC = ROOT / "docs/fund/qv-direct-index-compression-result-v1-2026-08-22.json"
PRIVATE = OWNER / "qv-direct-index-v1/private-paths-v1.json"
TARGETS = (100, 150, 200, 250)
DECISION_TARGETS = (150, 200, 250)
DOSES = (0.05, 0.10, 0.15, 0.20, 0.30, 0.50)

WEIGHTS = {
    "R10": {"global_equity": 0.5409090909090909, "nominal_bonds": 0.17727272727272728, "inflation_linked_bonds": 0.07727272727272727, "gold": 0.07727272727272727, "broad_commodities": 0.05, "cash": 0.07727272727272727},
    "R12": {"global_equity": 0.675, "nominal_bonds": 0.14166666666666666, "inflation_linked_bonds": 0.041666666666666664, "gold": 0.05, "broad_commodities": 0.041666666666666664, "cash": 0.05},
    "R14": {"global_equity": 0.775, "nominal_bonds": 0.10833333333333334, "inflation_linked_bonds": 0.008333333333333333, "gold": 0.05, "broad_commodities": 0.008333333333333333, "cash": 0.05},
}
COLUMNS = {
    "global_equity": "return_global_equity", "nominal_bonds": "return_nominal_government_bonds",
    "inflation_linked_bonds": "return_inflation_linked_bonds", "gold": "return_gold",
    "broad_commodities": "return_broad_commodities", "cash": "return_cash",
}


def anchors(first: str, maturity: date) -> list[str]:
    year, month = map(int, first.split("-"))
    output = []
    while True:
        anchor = date(year, month, 2)
        if anchor + timedelta(days=97) > maturity:
            return output
        output.append(anchor.isoformat())
        month += 3
        if month > 12:
            year, month = year + 1, month - 12


def read_series(path: Path) -> dict[str, float]:
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["date"]: float(row["value"]) for row in csv.DictReader(handle) if row["value"] not in {"", "."}}


def monthly_panel() -> dict[str, dict[str, float]]:
    path = OWNER / "strategic-outcomes/exact-core-monthly-eur-v2.csv"
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["month"]: {asset: float(row[column]) for asset, column in COLUMNS.items()} for row in csv.DictReader(handle)}


def quarter_months(anchor: str) -> list[str]:
    start = date.fromisoformat(anchor)
    year, month = start.year, start.month
    output = []
    for _ in range(3):
        output.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return output


def active_summary(candidate: list[float], comparator: list[float]) -> dict[str, float]:
    active = [left - right for left, right in zip(candidate, comparator, strict=True)]
    midpoint = len(active) // 2
    annual = mean(active) * 4
    tracking = stdev(active) * 2
    wealth = peak = 1.0
    drawdown = 0.0
    for value in active:
        wealth *= 1.0 + value
        peak = max(peak, wealth)
        drawdown = min(drawdown, wealth / peak - 1.0)
    return {
        "annualized_active_return": annual,
        "annualized_tracking_error": tracking,
        "information_ratio": annual / tracking if tracking else 0.0,
        "maximum_active_drawdown": drawdown,
        "first_half_annualized_active_return": mean(active[:midpoint]) * 4,
        "second_half_annualized_active_return": mean(active[midpoint:]) * 4,
    }


def main(
    public: Path = PUBLIC,
    private: Path = PRIVATE,
    constructor_module: str = "app.fund_policy.qv_direct_index_v1",
    artifact: str = "qv_direct_index_compression_result_v1",
    design_generation: str = "V1_PREREGISTERED",
    targets: tuple[int, ...] = TARGETS,
    decision_targets: tuple[int, ...] = DECISION_TARGETS,
) -> int:
    if public.exists() or private.exists():
        raise FileExistsError("direct-index output already exists")
    from dotenv import load_dotenv
    load_dotenv(ROOT / "services/.env", override=False)
    from app.db import get_engine
    from app.fund_policy.d5_factor_satellite_f2a_us_pit import one_way_turnover
    from app.fund_policy.qv_direct_index_v1 import commission_floor_drag
    construct_compressed_arms = importlib.import_module(constructor_module).construct_compressed_arms
    from app.fund_policy.qv_frontier_shift_v1 import compound, metrics, net_arm_return, portfolio_fx_dates, risk_match_to_base, usd_return_to_eur
    from app.fund_policy.v20_qv_confidence import attach_outcomes, construct_cap_weighted_arms, summarize_comparison
    from app.fund_policy.v20_qv_confidence_data import build_domestic_chunk

    fx = read_series(OWNER / "stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv")
    panel = monthly_panel()
    resolved = {}
    concentration = {target: [] for target in targets}
    for offset in range(0, len(anchors("2005-01", date.today())), 12):
        chunk = anchors("2005-01", date.today())[offset:offset + 12]
        with get_engine().connect() as connection:
            cells = build_domestic_chunk(connection, chunk)
        for anchor in chunk:
            raw = cells[anchor]
            full = construct_cap_weighted_arms(raw)
            compressed = construct_compressed_arms(raw, targets)
            if full is None or compressed is None:
                continue
            arms = {"broad_cap": full["broad_cap"], "qv_full": full["qv_size_neutral"], **compressed}
            outcomes = {str(row["ticker"]): row.get("realized") for row in raw}
            fills = {str(row["ticker"]) for row in raw if row.get("execution_eligible") is True}
            attached = attach_outcomes(arms, outcomes, fills)
            if attached is None:
                continue
            resolved[anchor] = attached
            for target in targets:
                weights = arms[f"qv_direct_{target}"]
                concentration[target].append({"count": len(weights), "maximum_weight": max(weights.values())})
        print(f"direct-index reconstruction completed through {chunk[-1]}", flush=True)

    common = sorted(resolved)
    if len(common) != 86:
        raise RuntimeError(f"expected 86 accepted anchors, received {len(common)}")
    rows = [resolved[anchor] for anchor in common]
    vs_market = {target: summarize_comparison(rows, f"qv_direct_{target}", "broad_cap") for target in targets}

    previous = {name: None for name in ("broad_cap", "qv_full", *(f"qv_direct_{target}" for target in targets))}
    private_rows = []
    planning_costs = {target: {"100000_eur": [], "300000_eur": []} for target in targets}
    for anchor in common:
        attached = resolved[anchor]
        fx_contract = portfolio_fx_dates(anchor, fx)
        row = {"anchor": anchor, "fx_contract": fx_contract, "arms": {}}
        for name in previous:
            current = attached[name]
            turnover = one_way_turnover(previous[name], current["weights"])
            fee = 0.0 if name == "broad_cap" else 15.0
            usd_net = net_arm_return(current["return"], turnover, annual_fee_bps=fee)
            eur_net = usd_return_to_eur(usd_net, float(fx_contract["usd_per_eur_entry"]), float(fx_contract["usd_per_eur_exit"]))
            row["arms"][name] = {"net_usd_return": usd_net, "net_eur_return": eur_net, "turnover": turnover, "position_count": current["position_count"]}
            previous[name] = current["weights"]
        for target in targets:
            name = f"qv_direct_{target}"
            prior_weights = None if len(private_rows) == 0 else resolved[private_rows[-1]["anchor"]][name]["weights"]
            for notional in (100_000, 300_000):
                planning_costs[target][f"{notional}_eur"].append(
                    commission_floor_drag(prior_weights, attached[name]["weights"], sleeve_notional_eur=notional, usd_per_eur=float(fx_contract["usd_per_eur_entry"]))
                )
        private_rows.append(row)

    eligible = [row for row in private_rows if row["anchor"][:7] >= "2012-10"]
    cash_path = []
    base_paths = {point: [] for point in WEIGHTS}
    used = []
    for row in eligible:
        months = quarter_months(row["anchor"])
        if any(month not in panel for month in months):
            continue
        cash_path.append(compound([panel[month]["cash"] for month in months]))
        for point, weights in WEIGHTS.items():
            base_paths[point].append(compound([sum(weights[asset] * panel[month][asset] for asset in weights) for month in months]))
        used.append(row)

    full_eur = [row["arms"]["qv_full"]["net_eur_return"] for row in used]
    comparisons = {}
    basic_pass = {}
    for target in targets:
        name = f"qv_direct_{target}"
        candidate_eur = [row["arms"][name]["net_eur_return"] for row in used]
        tracking = active_summary(candidate_eur, full_eur)
        market = vs_market[target]
        concentration_pass = all(item["count"] == target and item["maximum_weight"] <= 0.020000000001 for item in concentration[target])
        basic = {
            "exact_count_and_cap": concentration_pass,
            "tracking_error_lte_2_5pct": tracking["annualized_tracking_error"] <= 0.025,
            "return_shortfall_gte_minus_0_5pct": tracking["annualized_active_return"] >= -0.005,
            "positive_market_active_full_halves_and_2x_cost": bool(market["falsification_passed"]),
        }
        basic_pass[target] = all(basic.values())
        cost_summary = {}
        for label, values in planning_costs[target].items():
            years = len(values) / 4
            cost_summary[label] = {
                "annualized_estimated_cost_fraction": sum(float(value["cost_fraction_of_sleeve"]) for value in values) / years,
                "mean_orders_per_rebalance": mean(int(value["order_count"]) for value in values),
                "mean_one_way_turnover": mean(float(value["one_way_turnover"]) for value in values),
            }
        comparisons[target] = {
            "absolute_eur_metrics": metrics(candidate_eur, cash_path),
            "tracking_vs_full_qv": tracking,
            "active_vs_eligible_market_usd": market,
            "concentration": {"minimum_holdings": min(item["count"] for item in concentration[target]), "maximum_holding_weight": max(item["maximum_weight"] for item in concentration[target])},
            "implementation_cost_planning": cost_summary,
            "basic_gates": {**basic, "status": "PASS" if basic_pass[target] else "FAIL"},
        }

    frontier = {}
    final_pass = {}
    for target in targets:
        if not basic_pass[target]:
            frontier[target] = {"status": "NOT_RUN_BASIC_GATE_FAILED"}
            final_pass[target] = False
            continue
        name = f"qv_direct_{target}"
        cells = {}
        fifty_passes = []
        for point, base in base_paths.items():
            base_metric = metrics(base, cash_path)
            point_cells = {}
            for dose in DOSES:
                raw = [base_return + WEIGHTS[point]["global_equity"] * dose * (row["arms"][name]["net_eur_return"] - row["arms"]["broad_cap"]["net_eur_return"]) for base_return, row in zip(base, used, strict=True)]
                matched, match = risk_match_to_base(raw, cash_path, base_metric["annualized_volatility"])
                candidate_metric = metrics(matched, cash_path) if matched is not None else None
                point_cells[f"{int(dose * 100)}pct_of_equity"] = {"risk_match": match, "metrics": candidate_metric, "base_metrics": base_metric}
                if dose == 0.50:
                    fifty_passes.append(candidate_metric is not None and candidate_metric["cagr"] > base_metric["cagr"] and candidate_metric["maximum_drawdown"] > base_metric["maximum_drawdown"])
            cells[point] = point_cells
        final_pass[target] = all(fifty_passes)
        frontier[target] = {"status": "PASS" if final_pass[target] else "FAIL", "cells": cells}

    survivors = [target for target in decision_targets if basic_pass[target] and final_pass[target]]
    recommendation = min(survivors) if survivors else None
    private.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    private.write_text(json.dumps({"rows": private_rows}, sort_keys=True, separators=(",", ":")) + "\n", encoding="ascii")
    payload = {
        "artifact": artifact,
        "as_of_date": "2026-08-22",
        "design_generation": design_generation,
        "status": "SMALLEST_PASSING_DIRECT_INDEX_IDENTIFIED" if recommendation else "NO_DIRECT_INDEX_CANDIDATE_PASSED",
        "pit_span": f"{common[0]}..{common[-1]}",
        "pit_observations": len(common),
        "common_eur_span": f"{used[0]['anchor']}..{used[-1]['anchor']}",
        "common_eur_observations": len(used),
        "comparisons": {str(key): value for key, value in comparisons.items()},
        "frontier_shift": {str(key): value for key, value in frontier.items()},
        "decision": {"eligible_targets": list(decision_targets), "smallest_passing_target": recommendation, "stress_reference_100_selectable": False},
        "limitations": [
            "No historical sector classifications were available, so sector neutrality is not claimed.",
            "Commission-floor estimates assume every changed target weight creates one order and are planning estimates, not IBKR quotes.",
            "Fractional eligibility, tax lots, dividends, corporate actions and live execution remain unverified.",
            "The historical sample is not an untouched holdout and cannot authorize capital.",
        ],
        "authority": {"research_only": True, "selection": False, "candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    public.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
