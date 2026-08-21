#!/usr/bin/env python3
"""Build F8 core-state walk-forward null benchmarks from the private label panel."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from datetime import date
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services" / "api"
sys.path.insert(0, str(API))

from app.fund_policy.forward_regime_foundation_v1 import CORE_STATES
from app.fund_policy.regime_probability_v1 import walk_forward_null_forecasts


PRIVATE_PANEL = API / ".fund-account-truth" / "pilot_project_owner_personal_fund" / "f8-regime-v1" / "core-feature-label-panel-v1.json"
PUBLIC_JSON = ROOT / "docs" / "fund" / "f8-regime-null-benchmarks-v1-2026-08-20.json"
PUBLIC_MD = ROOT / "docs" / "fund" / "f8-regime-null-benchmarks-v1-2026-08-20.md"
MINIMUM_TRAINING_TRANSITIONS = 60
BLOCK_LENGTH_QUARTERS = 4


def _mean(values: list[float]) -> float:
    return math.fsum(values) / len(values)


def _summary(rows: list[dict[str, object]], name: str) -> dict[str, float]:
    log_losses = [float(row["losses"][name]["log_loss"]) for row in rows]
    brier_losses = [float(row["losses"][name]["brier_loss"]) for row in rows]
    top_correct = []
    for row in rows:
        probabilities = row["forecasts"][name]
        top_state = max(probabilities, key=lambda state: (probabilities[state], state))
        top_correct.append(float(top_state == row["outcome"]))
    return {
        "mean_log_loss": _mean(log_losses),
        "mean_brier_loss": _mean(brier_losses),
        "top_state_accuracy": _mean(top_correct),
    }


def main() -> None:
    panel_bytes = PRIVATE_PANEL.read_bytes()
    panel = json.loads(panel_bytes)
    quarterly = panel["quarterly_labels"]
    labels = [row["state"] for row in quarterly]
    rows = walk_forward_null_forecasts(
        labels,
        CORE_STATES,
        minimum_training_transitions=MINIMUM_TRAINING_TRANSITIONS,
    )
    selected_losses = {
        metric: _mean([
            float(row["losses"][row["selected_best_null"]][metric])
            for row in rows
        ])
        for metric in ("log_loss", "brier_loss")
    }
    result = {
        "artifact": "f8-regime-null-benchmarks-v1",
        "as_of": date.today().isoformat(),
        "authority": {
            "allocation": False,
            "deployment": False,
            "model_admission": False,
            "orders_or_trades": False,
            "scope": "offline core-state null benchmark construction only",
        },
        "source": {
            "private_panel_sha256": hashlib.sha256(panel_bytes).hexdigest(),
            "quarterly_label_count": len(labels),
        },
        "evaluation_contract": {
            "minimum_training_transitions": MINIMUM_TRAINING_TRANSITIONS,
            "first_target_month": quarterly[rows[0]["target_index"]]["month"],
            "last_target_month": quarterly[rows[-1]["target_index"]]["month"],
            "forecast_count": len(rows),
            "moving_block_length_quarters": BLOCK_LENGTH_QUARTERS,
            "block_equivalent_count": len(rows) // BLOCK_LENGTH_QUARTERS,
            "candidate_must_use_exact_same_rows": True,
        },
        "evaluation_state_counts": dict(sorted(Counter(row["outcome"] for row in rows).items())),
        "null_results": {
            "climatology": _summary(rows, "climatology"),
            "persistence": _summary(rows, "persistence"),
            "training_selected_best_null": {
                "mean_log_loss": selected_losses["log_loss"],
                "mean_brier_loss": selected_losses["brier_loss"],
                "selection_counts": dict(sorted(Counter(row["selected_best_null"] for row in rows).items())),
            },
        },
        "latest_core_probabilities": rows[-1]["forecasts"],
        "interpretation": [
            "These are hurdles, not evidence that regime forecasting adds value.",
            "The block-equivalent count is a dependence warning, not a precision estimate.",
            "A candidate must improve both proper scores on these exact rows and clear the preregistered bootstrap gate.",
        ],
    }
    canonical = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
    result["result_sha256"] = hashlib.sha256(canonical).hexdigest()
    PUBLIC_JSON.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")

    lines = [
        "# F8 Regime Null Benchmarks V1",
        "",
        "**Status:** `BASELINES_BUILT_CANDIDATE_NOT_TESTED`  ",
        f"**Result SHA-256:** `{result['result_sha256']}`  ",
        "**Authority:** offline null construction only; no allocation, deployment, orders, or trades",
        "",
        "## Exact Walk-Forward Mask",
        "",
        f"The evaluation contains {len(rows)} one-quarter forecasts from {result['evaluation_contract']['first_target_month']} through {result['evaluation_contract']['last_target_month']}, after 60 training transitions. At a four-quarter block length this is only {result['evaluation_contract']['block_equivalent_count']} block-equivalent observations.",
        "",
        "| Null | Mean log loss | Mean Brier loss | Top-state accuracy |",
        "|---|---:|---:|---:|",
    ]
    for name in ("climatology", "persistence"):
        item = result["null_results"][name]
        lines.append(
            f"| {name} | {item['mean_log_loss']:.4f} | {item['mean_brier_loss']:.4f} | {item['top_state_accuracy']:.1%} |"
        )
    selected = result["null_results"]["training_selected_best_null"]
    lines.extend([
        f"| training-selected best null | {selected['mean_log_loss']:.4f} | {selected['mean_brier_loss']:.4f} | n/a |",
        "",
        "## Evaluation Outcomes",
        "",
        "| Core state | Count |",
        "|---|---:|",
    ])
    for state in CORE_STATES:
        lines.append(f"| {state} | {result['evaluation_state_counts'].get(state, 0)} |")
    lines.extend([
        "",
        "## Meaning",
        "",
        "This establishes the minimum forecasting hurdle. It does not establish a tactical regime edge. The next step is a separately frozen, low-dimensional candidate whose probabilities are scored on this exact mask; failure retires that candidate and leaves climatology/persistence in place.",
        "",
        "Liquidity and fiscal-policy overlays remain unscoreable. No 24-state joint probabilities are issued.",
    ])
    PUBLIC_MD.write_text("\n".join(lines) + "\n")
    print(json.dumps({
        "forecast_count": len(rows),
        "path": str(PUBLIC_JSON.relative_to(ROOT)),
        "sha256": result["result_sha256"],
    }, sort_keys=True))


if __name__ == "__main__":
    main()
