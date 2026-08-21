#!/usr/bin/env python3
"""Falsify F8 state conditioning on each frozen frontier point."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import random
from collections import Counter
from datetime import date
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services" / "api"
sys.path.insert(0, str(API))

from app.fund_policy.conditional_distribution_v1 import (
    compound_returns,
    gaussian_metrics,
    partially_pooled_moments,
    sample_moments,
)
from app.fund_policy.forward_regime_foundation_v1 import FRONTIER_POINTS, SLEEVES


PRIVATE_LABELS = API / ".fund-account-truth" / "pilot_project_owner_personal_fund" / "f8-regime-v1" / "core-feature-label-panel-v1.json"
PRIVATE_RETURNS = API / ".fund-account-truth" / "pilot_project_owner_personal_fund" / "strategic-outcomes" / "exact-core-monthly-eur-v2.csv"
FRONTIER = ROOT / "docs" / "fund" / "v9-frontier-convergence-kit-v1-2026-08-15.json"
PUBLIC_JSON = ROOT / "docs" / "fund" / "f8-frontier-conditional-distribution-result-v1-2026-08-20.json"
PUBLIC_MD = ROOT / "docs" / "fund" / "f8-frontier-conditional-distribution-result-v1-2026-08-20.md"
RETURN_COLUMNS = {
    "global_equity": "return_global_equity",
    "nominal_bonds": "return_nominal_government_bonds",
    "inflation_linked_bonds": "return_inflation_linked_bonds",
    "gold": "return_gold",
    "broad_commodities": "return_broad_commodities",
    "cash": "return_cash",
}
TRAINING = 24
PRIOR_STRENGTH = 12.0
BLOCK = 4
DRAWS = 10_000
SEED = 8_202_026


def _add_months(month: str, offset: int) -> str:
    year, number = map(int, month.split("-"))
    serial = year * 12 + number - 1 + offset
    return f"{serial // 12:04d}-{serial % 12 + 1:02d}"


def _mean(values: list[float]) -> float:
    return math.fsum(values) / len(values)


def _lower_bound(values: list[float]) -> float:
    rng = random.Random(SEED)
    means = []
    for _ in range(DRAWS):
        sample = []
        while len(sample) < len(values):
            start = rng.randrange(len(values))
            sample.extend(values[(start + offset) % len(values)] for offset in range(BLOCK))
        means.append(_mean(sample[:len(values)]))
    means.sort()
    position = .05 * (len(means) - 1)
    lower, upper = math.floor(position), math.ceil(position)
    return means[lower] if lower == upper else means[lower] + (means[upper] - means[lower]) * (position - lower)


def main() -> None:
    label_bytes = PRIVATE_LABELS.read_bytes()
    return_bytes = PRIVATE_RETURNS.read_bytes()
    frontier_bytes = FRONTIER.read_bytes()
    labels = json.loads(label_bytes)["quarterly_labels"]
    monthly = {row["month"]: row for row in csv.DictReader(return_bytes.decode().splitlines())}
    points = {item["point_id"]: item for item in json.loads(frontier_bytes)["points"]}

    outcomes = []
    for label in labels:
        months = [_add_months(label["month"], offset) for offset in (2, 3, 4)]
        if not all(month in monthly for month in months):
            continue
        sleeves = {
            sleeve: compound_returns([float(monthly[month][RETURN_COLUMNS[sleeve]]) for month in months])
            for sleeve in SLEEVES
        }
        outcomes.append({"origin_month": label["month"], "state": label["state"], "sleeves": sleeves})

    results = {}
    for point_id in FRONTIER_POINTS:
        weights = points[point_id]["composition"]["binary64_weights"]
        series = [
            math.fsum(weight * item["sleeves"][sleeve] for weight, sleeve in zip(weights, SLEEVES, strict=True))
            for item in outcomes
        ]
        rows = []
        for index in range(TRAINING, len(outcomes)):
            unconditional_values = series[:index]
            state_values = [series[j] for j in range(index) if outcomes[j]["state"] == outcomes[index]["state"]]
            um, uv = sample_moments(unconditional_values)
            cm, cv, weight = partially_pooled_moments(unconditional_values, state_values, prior_strength=PRIOR_STRENGTH)
            floor = .1 * uv
            rows.append({
                "unconditional": gaussian_metrics(series[index], um, max(uv, floor)),
                "conditional": gaussian_metrics(series[index], cm, max(cv, floor)),
                "conditional_weight": weight,
            })
        summary = {}
        for model in ("unconditional", "conditional"):
            summary[model] = {
                "mean_negative_log_likelihood": _mean([float(row[model]["negative_log_likelihood"]) for row in rows]),
                "coverage_80": _mean([float(row[model]["inside_80"]) for row in rows]),
                "lower_10_exceedance": _mean([float(row[model]["below_10"]) for row in rows]),
            }
        paired = [
            float(row["unconditional"]["negative_log_likelihood"])
            - float(row["conditional"]["negative_log_likelihood"])
            for row in rows
        ]
        improvement = _mean(paired)
        lower = _lower_bound(paired)
        u_cov_error = abs(summary["unconditional"]["coverage_80"] - .8)
        c_cov_error = abs(summary["conditional"]["coverage_80"] - .8)
        u_tail_error = abs(summary["unconditional"]["lower_10_exceedance"] - .1)
        c_tail_error = abs(summary["conditional"]["lower_10_exceedance"] - .1)
        passed = improvement > 0 and lower > 0 and c_cov_error <= u_cov_error + .02 and c_tail_error <= u_tail_error + .02
        results[point_id] = {
            "weights": dict(zip(SLEEVES, weights, strict=True)),
            "models": summary,
            "mean_nll_improvement": improvement,
            "moving_block_lower_90": lower,
            "verdict": "PASS" if passed else "REJECTED",
        }

    result = {
        "artifact": "f8-frontier-conditional-distribution-result-v1",
        "as_of": date.today().isoformat(),
        "authority": {"allocation": False, "deployment": False, "orders_or_trades": False, "portfolio_use": False},
        "sources": {
            "labels_sha256": hashlib.sha256(label_bytes).hexdigest(),
            "returns_sha256": hashlib.sha256(return_bytes).hexdigest(),
            "frontier_sha256": hashlib.sha256(frontier_bytes).hexdigest(),
        },
        "sample": {
            "complete_outcomes": len(outcomes),
            "evaluation_quarters": len(outcomes) - TRAINING,
            "block_equivalent_count": (len(outcomes) - TRAINING) // BLOCK,
            "evaluation_state_counts": dict(sorted(Counter(item["state"] for item in outcomes[TRAINING:]).items())),
        },
        "points": results,
        "passed_points": [point for point in FRONTIER_POINTS if results[point]["verdict"] == "PASS"],
        "consequence": "conditional_simulation_only_for_passed_points; all others use unconditional structural model plus named stresses",
    }
    canonical = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
    result["result_sha256"] = hashlib.sha256(canonical).hexdigest()
    PUBLIC_JSON.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")

    lines = [
        "# F8 Frontier Conditional Distribution Result V1",
        "",
        f"**Result SHA-256:** `{result['result_sha256']}`  ",
        "**Authority:** research evidence only; no selection, allocation, deployment, orders, or trades",
        "",
        f"The test contains {result['sample']['evaluation_quarters']} evaluation quarters, or {result['sample']['block_equivalent_count']} four-quarter block-equivalent observations.",
        "",
        "| Point | NLL improvement | 90% lower bound | Unconditional / conditional 80% coverage | Verdict |",
        "|---|---:|---:|---:|---|",
    ]
    for point in FRONTIER_POINTS:
        item = results[point]
        lines.append(
            f"| {point} | {item['mean_nll_improvement']:.4f} | {item['moving_block_lower_90']:.4f} | {item['models']['unconditional']['coverage_80']:.1%} / {item['models']['conditional']['coverage_80']:.1%} | {item['verdict']} |"
        )
    lines.extend([
        "",
        "## Consequence",
        "",
        "Only points that pass may carry the tested conditional distribution into F8.5 research simulation. Every other point uses the unconditional structural model and separately named, unprobabilized stresses. No result changes the frozen frontier weights or selects a point.",
    ])
    PUBLIC_MD.write_text("\n".join(lines) + "\n")
    print(json.dumps({"passed_points": result["passed_points"], "sha256": result["result_sha256"]}, sort_keys=True))


if __name__ == "__main__":
    main()
