#!/usr/bin/env python3
"""Build F8 fallback ten-year ranges from structural anchors and residual blocks."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import random
from datetime import date
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services" / "api"
sys.path.insert(0, str(API))

from app.fund_policy.forward_regime_foundation_v1 import FRONTIER_POINTS, SLEEVES
from app.fund_policy.forward_simulation_v1 import annual_to_monthly_log, path_statistics, portfolio_return


RETURNS = API / ".fund-account-truth" / "pilot_project_owner_personal_fund" / "strategic-outcomes" / "exact-core-monthly-eur-v2.csv"
STRUCTURAL = ROOT / "docs" / "fund" / "f8-structural-prior-preview-v2-2026-08-20.json"
FRONTIER = ROOT / "docs" / "fund" / "v9-frontier-convergence-kit-v1-2026-08-15.json"
PUBLIC_JSON = ROOT / "docs" / "fund" / "f8-unconditional-forward-simulation-v1-2026-08-20.json"
PUBLIC_MD = ROOT / "docs" / "fund" / "f8-unconditional-forward-simulation-v1-2026-08-20.md"
RETURN_COLUMNS = {
    "global_equity": "return_global_equity",
    "nominal_bonds": "return_nominal_government_bonds",
    "inflation_linked_bonds": "return_inflation_linked_bonds",
    "gold": "return_gold",
    "broad_commodities": "return_broad_commodities",
    "cash": "return_cash",
}
CASE_ORDER = ("pessimistic", "central", "optimistic")
CASE_OFFSETS = {"pessimistic": 1, "central": 2, "optimistic": 3}
PATHS = 10_000
MONTHS = 120
BLOCK = 12
SEED = 8_202_026


def _quantile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = probability * (len(ordered) - 1)
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def _percentiles(values: list[float]) -> dict[str, float]:
    return {f"p{int(probability * 100):02d}": _quantile(values, probability) for probability in (.05, .25, .5, .75, .95)}


def main() -> None:
    return_bytes = RETURNS.read_bytes()
    structural_bytes = STRUCTURAL.read_bytes()
    frontier_bytes = FRONTIER.read_bytes()
    monthly_rows = list(csv.DictReader(return_bytes.decode().splitlines()))
    log_rows = [
        [math.log1p(float(row[RETURN_COLUMNS[sleeve]])) for sleeve in SLEEVES]
        for row in monthly_rows
    ]
    log_means = [math.fsum(row[index] for row in log_rows) / len(log_rows) for index in range(len(SLEEVES))]
    residuals = [[value - log_means[index] for index, value in enumerate(row)] for row in log_rows]

    structural = json.loads(structural_bytes)
    frontier = json.loads(frontier_bytes)
    points = {item["point_id"]: item for item in frontier["points"]}
    results = {}
    for case in CASE_ORDER:
        anchors = structural["sleeve_nominal_annual_returns"][case]
        monthly_anchors = [annual_to_monthly_log(anchors[sleeve]) for sleeve in SLEEVES]
        inflation = structural["assumptions"]["global_equity"]["inflation"][case]
        cash_hurdle = anchors["cash"] + .025
        precomputed = {point: [] for point in FRONTIER_POINTS}
        for residual in residuals:
            sleeve_returns = [math.expm1(anchor + shock) for anchor, shock in zip(monthly_anchors, residual, strict=True)]
            for point in FRONTIER_POINTS:
                weights = points[point]["composition"]["binary64_weights"]
                precomputed[point].append(portfolio_return(sleeve_returns, weights))

        rng = random.Random(SEED + CASE_OFFSETS[case])
        metrics = {point: {name: [] for name in ("nominal_cagr", "real_cagr", "maximum_drawdown")} for point in FRONTIER_POINTS}
        for _ in range(PATHS):
            indexes = []
            for _ in range(MONTHS // BLOCK):
                start = rng.randrange(len(residuals))
                indexes.extend((start + offset) % len(residuals) for offset in range(BLOCK))
            for point in FRONTIER_POINTS:
                path = [precomputed[point][index] for index in indexes]
                stats = path_statistics(path, inflation)
                for name, value in stats.items():
                    metrics[point][name].append(value)

        results[case] = {}
        for point in FRONTIER_POINTS:
            results[case][point] = {
                "nominal_cagr": _percentiles(metrics[point]["nominal_cagr"]),
                "real_cagr": _percentiles(metrics[point]["real_cagr"]),
                "maximum_drawdown": _percentiles(metrics[point]["maximum_drawdown"]),
                "probability_clear_inflation_plus_3": sum(value > .03 for value in metrics[point]["real_cagr"]) / PATHS,
                "probability_clear_cash_plus_2_5": sum(value > cash_hurdle for value in metrics[point]["nominal_cagr"]) / PATHS,
            }

    result = {
        "artifact": "f8-unconditional-forward-simulation-v1",
        "as_of": date.today().isoformat(),
        "authority": {"allocation": False, "deployment": False, "orders_or_trades": False, "selection": False},
        "sources": {
            "modern_residual_panel_sha256": hashlib.sha256(return_bytes).hexdigest(),
            "structural_prior_v2_sha256": hashlib.sha256(structural_bytes).hexdigest(),
            "frontier_v9_sha256": hashlib.sha256(frontier_bytes).hexdigest(),
        },
        "simulation": {
            "paths_per_case": PATHS,
            "months_per_path": MONTHS,
            "block_length_months": BLOCK,
            "historical_return_level_removed": True,
            "shared_cross_sleeve_blocks": True,
            "structural_cases_have_probabilities": False,
        },
        "results": results,
        "boundaries": {
            "D3_transition_cost": "PENDING_SEPARATE_LAYER",
            "provisional_owner_tax": "PENDING_SEPARATE_LAYER",
            "named_deep_history_stresses": "REQUIRED_ALONGSIDE_NOT_INSIDE_SIMULATION",
            "probabilistic_regime_conditioning": "REJECTED_FOR_ALL_FRONTIER_POINTS",
        },
    }
    canonical = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
    result["result_sha256"] = hashlib.sha256(canonical).hexdigest()
    PUBLIC_JSON.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")

    lines = [
        "# F8 Unconditional Forward Simulation V1",
        "",
        f"**Result SHA-256:** `{result['result_sha256']}`  ",
        "**Status:** `STRUCTURAL_FALLBACK_RESEARCH_ONLY`  ",
        "**Authority:** no selection, allocation, deployment, orders, or trades",
        "",
        "The table uses today's structural return anchors and only the residual risk pattern from 2011-2026. It does not extrapolate that period's realized return. Cases are separate sensitivities, not assigned probabilities.",
        "",
        "## Central Assumptions",
        "",
        "| Point | Nominal CAGR p05 / p50 / p95 | Real CAGR p05 / p50 / p95 | Median / p05 max drawdown | P(inflation+3) | P(cash+2.5) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for point in FRONTIER_POINTS:
        item = results["central"][point]
        lines.append(
            f"| {point} | {item['nominal_cagr']['p05']:.1%} / {item['nominal_cagr']['p50']:.1%} / {item['nominal_cagr']['p95']:.1%} | {item['real_cagr']['p05']:.1%} / {item['real_cagr']['p50']:.1%} / {item['real_cagr']['p95']:.1%} | {item['maximum_drawdown']['p50']:.1%} / {item['maximum_drawdown']['p05']:.1%} | {item['probability_clear_inflation_plus_3']:.1%} | {item['probability_clear_cash_plus_2_5']:.1%} |"
        )
    lines.extend([
        "",
        "## Boundaries",
        "",
        "These are model ranges, not promised returns. The fifth percentile is not a worst case: century stresses can be materially worse. D3 transition costs and provisional owner tax are not included and remain separate pending layers. Since every frontier point failed conditional-return validation, no regime probability changes these ranges; named regime cases are displayed separately without probabilities.",
    ])
    PUBLIC_MD.write_text("\n".join(lines) + "\n")
    print(json.dumps({"path": str(PUBLIC_JSON.relative_to(ROOT)), "sha256": result["result_sha256"]}, sort_keys=True))


if __name__ == "__main__":
    main()
