#!/usr/bin/env python3
"""Run the one-shot F8 analogue regime candidate evaluation."""

from __future__ import annotations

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

from app.fund_policy.forward_regime_foundation_v1 import CORE_STATES
from app.fund_policy.regime_probability_v1 import (
    analogue_successor_forecast,
    multiclass_brier_loss,
    multiclass_log_loss,
    walk_forward_null_forecasts,
)


PRIVATE_PANEL = API / ".fund-account-truth" / "pilot_project_owner_personal_fund" / "f8-regime-v1" / "core-feature-label-panel-v1.json"
PUBLIC_JSON = ROOT / "docs" / "fund" / "f8-core-regime-candidate-result-v1-2026-08-20.json"
PUBLIC_MD = ROOT / "docs" / "fund" / "f8-core-regime-candidate-result-v1-2026-08-20.md"
MINIMUM_TRAINING_TRANSITIONS = 60
NEIGHBOR_COUNT = 12
BLOCK_LENGTH = 4
BOOTSTRAP_DRAWS = 10_000
SEED = 8_202_026


def _mean(values: list[float]) -> float:
    return math.fsum(values) / len(values)


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = probability * (len(ordered) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def _moving_block_lower_bound(values: list[float]) -> float:
    rng = random.Random(SEED)
    count = len(values)
    means = []
    for _ in range(BOOTSTRAP_DRAWS):
        sample = []
        while len(sample) < count:
            start = rng.randrange(count)
            sample.extend(values[(start + offset) % count] for offset in range(BLOCK_LENGTH))
        means.append(_mean(sample[:count]))
    return _percentile(means, 0.05)


def main() -> None:
    panel_bytes = PRIVATE_PANEL.read_bytes()
    panel = json.loads(panel_bytes)
    quarterly = panel["quarterly_labels"]
    labels = [row["state"] for row in quarterly]
    null_rows = walk_forward_null_forecasts(
        labels, CORE_STATES, minimum_training_transitions=MINIMUM_TRAINING_TRANSITIONS
    )
    candidate_rows = []
    for null_row in null_rows:
        target_index = int(null_row["target_index"])
        training_scores = [quarterly[index]["scores"] for index in range(target_index - 1)]
        successors = labels[1:target_index]
        probabilities = analogue_successor_forecast(
            training_scores,
            successors,
            quarterly[target_index - 1]["scores"],
            CORE_STATES,
            neighbor_count=NEIGHBOR_COUNT,
        )
        outcome = labels[target_index]
        candidate_rows.append({
            "target_index": target_index,
            "outcome": outcome,
            "probabilities": probabilities,
            "log_loss": multiclass_log_loss(probabilities, outcome),
            "brier_loss": multiclass_brier_loss(probabilities, outcome),
        })

    candidate_mean = {
        metric: _mean([float(row[metric]) for row in candidate_rows])
        for metric in ("log_loss", "brier_loss")
    }
    null_means = {}
    for name in ("climatology", "persistence"):
        null_means[name] = {
            metric: _mean([float(row["losses"][name][metric]) for row in null_rows])
            for metric in ("log_loss", "brier_loss")
        }
    selected_means = {
        metric: _mean([
            float(row["losses"][row["selected_best_null"]][metric])
            for row in null_rows
        ])
        for metric in ("log_loss", "brier_loss")
    }
    null_means["training_selected_best_null"] = selected_means
    improvements = {
        name: {
            metric: null_means[name][metric] - candidate_mean[metric]
            for metric in ("log_loss", "brier_loss")
        }
        for name in null_means
    }
    paired_log_improvements = [
        float(null_row["losses"][null_row["selected_best_null"]]["log_loss"])
        - float(candidate_row["log_loss"])
        for null_row, candidate_row in zip(null_rows, candidate_rows, strict=True)
    ]
    lower_bound = _moving_block_lower_bound(paired_log_improvements)
    state_counts = Counter(row["outcome"] for row in candidate_rows)
    state_occurrence_probabilities = {}
    for state in CORE_STATES:
        values = [
            float(row["probabilities"][state])
            for row in candidate_rows
            if row["outcome"] == state
        ]
        state_occurrence_probabilities[state] = _mean(values) if values else None
    score_pass = (
        all(value > 0 for result in improvements.values() for value in result.values())
        and lower_bound > 0
        and all(
            state_occurrence_probabilities[state] >= 0.05
            for state, count in state_counts.items()
            if count >= 3
        )
    )
    result = {
        "artifact": "f8-core-regime-candidate-result-v1",
        "as_of": date.today().isoformat(),
        "authority": {
            "allocation": False,
            "deployment": False,
            "orders_or_trades": False,
            "portfolio_use": False,
            "scope": "one-shot offline core-regime forecast evaluation",
        },
        "source": {
            "private_panel_sha256": hashlib.sha256(panel_bytes).hexdigest(),
            "evaluation_forecasts": len(candidate_rows),
        },
        "candidate": {
            "name": "analogue_12",
            "neighbor_count": NEIGHBOR_COUNT,
            "mean_losses": candidate_mean,
        },
        "null_mean_losses": null_means,
        "candidate_improvements": improvements,
        "moving_block_bootstrap": {
            "block_length_quarters": BLOCK_LENGTH,
            "draws": BOOTSTRAP_DRAWS,
            "seed": SEED,
            "paired_log_loss_improvement_lower_90": lower_bound,
        },
        "evaluation_state_counts": dict(sorted(state_counts.items())),
        "mean_candidate_probability_on_occurrence_dates": state_occurrence_probabilities,
        "latest_candidate_core_probabilities": candidate_rows[-1]["probabilities"],
        "verdict": "FORECAST_SCORE_PASS_TAIL_GATE_PENDING" if score_pass else "REJECTED",
        "limitations": [
            "Only 49 forecasts and 12 four-quarter block-equivalent observations are available.",
            "Prolonged low real growth has no occurrence in the evaluation mask.",
            "Liquidity and fiscal-policy overlays remain unscoreable.",
            "No conditional asset-return or portfolio-tail validation is included.",
        ],
    }
    canonical = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
    result["result_sha256"] = hashlib.sha256(canonical).hexdigest()
    PUBLIC_JSON.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")

    lines = [
        "# F8 Core Regime Candidate Result V1",
        "",
        f"**Verdict:** `{result['verdict']}`  ",
        f"**Result SHA-256:** `{result['result_sha256']}`  ",
        "**Authority:** research evidence only; no allocation, deployment, orders, or trades",
        "",
        "## Proper-Score Result",
        "",
        "| Forecast | Mean log loss | Mean Brier loss |",
        "|---|---:|---:|",
        f"| analogue_12 | {candidate_mean['log_loss']:.4f} | {candidate_mean['brier_loss']:.4f} |",
    ]
    for name in ("climatology", "persistence", "training_selected_best_null"):
        item = null_means[name]
        lines.append(f"| {name} | {item['log_loss']:.4f} | {item['brier_loss']:.4f} |")
    lines.extend([
        "",
        f"The paired one-sided 90% moving-block lower bound versus the training-selected best-null path is `{lower_bound:.4f}` log-loss points.",
        "",
        "## Meaning",
        "",
    ])
    if score_pass:
        lines.append("The simple analogue candidate clears the frozen probability-score gate. This is provisional forecasting evidence, not a tactical allocation signal: return-tail validation is still required and the sample remains small.")
    else:
        lines.append("The candidate fails the frozen forecast-score gate and is retired. Climatology and persistence remain the operative research baselines; the result does not justify feature or threshold mining.")
    lines.extend([
        "",
        "The evaluation contains no prolonged-low-real-growth outcome, and neither liquidity stress nor fiscal dominance is probability-scored. No 24-state distribution is available.",
    ])
    PUBLIC_MD.write_text("\n".join(lines) + "\n")
    print(json.dumps({
        "path": str(PUBLIC_JSON.relative_to(ROOT)),
        "sha256": result["result_sha256"],
        "verdict": result["verdict"],
    }, sort_keys=True))


if __name__ == "__main__":
    main()
