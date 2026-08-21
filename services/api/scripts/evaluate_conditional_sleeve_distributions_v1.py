#!/usr/bin/env python3
"""Run the one-shot F8.4 partially pooled conditional distribution test."""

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
from app.fund_policy.forward_regime_foundation_v1 import CORE_STATES, SLEEVES


PRIVATE_LABELS = API / ".fund-account-truth" / "pilot_project_owner_personal_fund" / "f8-regime-v1" / "core-feature-label-panel-v1.json"
PRIVATE_RETURNS = API / ".fund-account-truth" / "pilot_project_owner_personal_fund" / "strategic-outcomes" / "exact-core-monthly-eur-v2.csv"
PUBLIC_JSON = ROOT / "docs" / "fund" / "f8-conditional-sleeve-distribution-result-v1-2026-08-20.json"
PUBLIC_MD = ROOT / "docs" / "fund" / "f8-conditional-sleeve-distribution-result-v1-2026-08-20.md"
MINIMUM_TRAINING_OUTCOMES = 24
PRIOR_STRENGTH = 12.0
BLOCK_LENGTH = 4
BOOTSTRAP_DRAWS = 10_000
SEED = 8_202_026
RETURN_COLUMNS = {
    "global_equity": "return_global_equity",
    "nominal_bonds": "return_nominal_government_bonds",
    "inflation_linked_bonds": "return_inflation_linked_bonds",
    "gold": "return_gold",
    "broad_commodities": "return_broad_commodities",
    "cash": "return_cash",
}


def _add_months(month: str, offset: int) -> str:
    year, number = map(int, month.split("-"))
    serial = year * 12 + number - 1 + offset
    return f"{serial // 12:04d}-{serial % 12 + 1:02d}"


def _mean(values: list[float]) -> float:
    return math.fsum(values) / len(values)


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = probability * (len(ordered) - 1)
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def _bootstrap_lower(values: list[float]) -> float:
    rng = random.Random(SEED)
    means = []
    while len(means) < BOOTSTRAP_DRAWS:
        sample = []
        while len(sample) < len(values):
            start = rng.randrange(len(values))
            sample.extend(values[(start + offset) % len(values)] for offset in range(BLOCK_LENGTH))
        means.append(_mean(sample[:len(values)]))
    return _percentile(means, .05)


def main() -> None:
    label_bytes = PRIVATE_LABELS.read_bytes()
    return_bytes = PRIVATE_RETURNS.read_bytes()
    labels = json.loads(label_bytes)["quarterly_labels"]
    monthly = {row["month"]: row for row in csv.DictReader(return_bytes.decode().splitlines())}
    outcomes = []
    for label in labels:
        months = [_add_months(label["month"], offset) for offset in (2, 3, 4)]
        if not all(month in monthly for month in months):
            continue
        returns = {
            sleeve: compound_returns([
                float(monthly[month][RETURN_COLUMNS[sleeve]]) for month in months
            ])
            for sleeve in SLEEVES
        }
        outcomes.append({
            "origin_month": label["month"],
            "information_cutoff": label["information_cutoff"],
            "outcome_months": months,
            "state": label["state"],
            "returns": returns,
        })

    scored = []
    for index in range(MINIMUM_TRAINING_OUTCOMES, len(outcomes)):
        training = outcomes[:index]
        current = outcomes[index]
        row = {"origin_month": current["origin_month"], "state": current["state"], "sleeves": {}}
        for sleeve in SLEEVES:
            unconditional_values = [item["returns"][sleeve] for item in training]
            state_values = [
                item["returns"][sleeve] for item in training
                if item["state"] == current["state"]
            ]
            unconditional_mean, unconditional_variance = sample_moments(unconditional_values)
            conditional_mean, conditional_variance, weight = partially_pooled_moments(
                unconditional_values, state_values, prior_strength=PRIOR_STRENGTH
            )
            floor = .1 * unconditional_variance
            unconditional_variance = max(unconditional_variance, floor)
            conditional_variance = max(conditional_variance, floor)
            realized = current["returns"][sleeve]
            row["sleeves"][sleeve] = {
                "conditional_weight": weight,
                "unconditional": gaussian_metrics(realized, unconditional_mean, unconditional_variance),
                "conditional": gaussian_metrics(realized, conditional_mean, conditional_variance),
            }
        scored.append(row)

    aggregate = {}
    for model in ("unconditional", "conditional"):
        metrics = [
            row["sleeves"][sleeve][model]
            for row in scored for sleeve in SLEEVES
        ]
        aggregate[model] = {
            "mean_negative_log_likelihood": _mean([float(item["negative_log_likelihood"]) for item in metrics]),
            "coverage_80": _mean([float(item["inside_80"]) for item in metrics]),
            "lower_10_exceedance": _mean([float(item["below_10"]) for item in metrics]),
        }
    quarterly_improvements = [
        _mean([
            float(row["sleeves"][sleeve]["unconditional"]["negative_log_likelihood"])
            - float(row["sleeves"][sleeve]["conditional"]["negative_log_likelihood"])
            for sleeve in SLEEVES
        ])
        for row in scored
    ]
    mean_improvement = _mean(quarterly_improvements)
    lower_bound = _bootstrap_lower(quarterly_improvements)
    unconditional_coverage_error = abs(aggregate["unconditional"]["coverage_80"] - .8)
    conditional_coverage_error = abs(aggregate["conditional"]["coverage_80"] - .8)
    unconditional_tail_error = abs(aggregate["unconditional"]["lower_10_exceedance"] - .1)
    conditional_tail_error = abs(aggregate["conditional"]["lower_10_exceedance"] - .1)
    passed = (
        mean_improvement > 0
        and lower_bound > 0
        and conditional_coverage_error <= unconditional_coverage_error + .02
        and conditional_tail_error <= unconditional_tail_error + .02
    )
    result = {
        "artifact": "f8-conditional-sleeve-distribution-result-v1",
        "as_of": date.today().isoformat(),
        "authority": {
            "allocation": False,
            "deployment": False,
            "orders_or_trades": False,
            "portfolio_use": False,
            "scope": "one-shot offline conditional distribution evaluation",
        },
        "sources": {
            "labels_sha256": hashlib.sha256(label_bytes).hexdigest(),
            "returns_sha256": hashlib.sha256(return_bytes).hexdigest(),
        },
        "sample": {
            "complete_outcomes": len(outcomes),
            "evaluation_quarters": len(scored),
            "evaluation_state_counts": dict(sorted(Counter(row["state"] for row in scored).items())),
            "first_evaluation_origin": scored[0]["origin_month"],
            "last_evaluation_origin": scored[-1]["origin_month"],
            "block_equivalent_count": len(scored) // BLOCK_LENGTH,
        },
        "aggregate_results": aggregate,
        "mean_nll_improvement": mean_improvement,
        "moving_block_lower_90": lower_bound,
        "verdict": "CONDITIONAL_DISTRIBUTION_PASS" if passed else "CONDITIONAL_DISTRIBUTION_REJECTED",
        "consequence": (
            "eligible_for_F8_5_simulation_then_tail_validation"
            if passed else
            "use_unconditional_structural_simulation_plus_named_regime_stresses"
        ),
        "limitations": [
            "The modern EUR return panel begins in 2011 and contains no prolonged-low-real-growth evaluation outcome.",
            "The Gaussian rule is used only for comparative scoring.",
            "Deep-history stress floors are not represented by this modern conditional test.",
        ],
    }
    canonical = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
    result["result_sha256"] = hashlib.sha256(canonical).hexdigest()
    PUBLIC_JSON.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")

    lines = [
        "# F8 Conditional Sleeve Distribution Result V1",
        "",
        f"**Verdict:** `{result['verdict']}`  ",
        f"**Result SHA-256:** `{result['result_sha256']}`  ",
        "**Authority:** research evidence only; no allocation, deployment, orders, or trades",
        "",
        "## Result",
        "",
        f"The exact test contains {len(scored)} evaluation quarters, or only {result['sample']['block_equivalent_count']} four-quarter block-equivalent observations.",
        "",
        "| Model | Mean negative log likelihood | 80% coverage | Lower-10% exceedance |",
        "|---|---:|---:|---:|",
    ]
    for model in ("unconditional", "conditional"):
        item = aggregate[model]
        lines.append(
            f"| {model} | {item['mean_negative_log_likelihood']:.4f} | {item['coverage_80']:.1%} | {item['lower_10_exceedance']:.1%} |"
        )
    lines.extend([
        "",
        f"Mean conditional NLL improvement is `{mean_improvement:.4f}`; its one-sided 90% moving-block lower bound is `{lower_bound:.4f}`.",
        "",
        "## Consequence",
        "",
    ])
    if passed:
        lines.append("The partially pooled core-state distribution clears this first scoring gate and may proceed to ten-year simulation and explicit tail falsification. It is not authorized for portfolio use.")
    else:
        lines.append("The state-conditioned distribution fails the frozen gate. F8 therefore falls back to unconditional structural simulations and separately disclosed named regime stresses; it may not attach measured probabilities to those stress paths.")
    lines.extend([
        "",
        "The result cannot establish behavior in prolonged low real growth, wartime, hyperinflation, or a decade-long 1970s analogue. Those remain deep-history stress questions.",
    ])
    PUBLIC_MD.write_text("\n".join(lines) + "\n")
    print(json.dumps({
        "path": str(PUBLIC_JSON.relative_to(ROOT)),
        "sha256": result["result_sha256"],
        "verdict": result["verdict"],
    }, sort_keys=True))


if __name__ == "__main__":
    main()
