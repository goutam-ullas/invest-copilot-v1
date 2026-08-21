#!/usr/bin/env python3
"""Run the results-blind Program A rates proper-score power gate."""

from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v15_rates_score_power import (  # noqa: E402
    block_count_power_grid,
    estimate_power_curve,
    evaluation_origins,
    power_disposition,
)


PREREG = ROOT / "docs/fund/v15-program-a-v3-rates-score-power-preregistration-v1-2026-08-21.md"
ASOF = ROOT / "docs/fund/v15-program-a-v3-asof-feature-receipt-v1-2026-08-21.json"
ASOF_REVIEW = ROOT / "docs/fund/v15-program-a-v3-asof-feature-terminal-independent-review-v1-2026-08-21.md"
SOURCE_RESULT = ROOT / "docs/fund/v15-program-a-v3-source-resolution-result-v1-2026-08-21.json"
OUT = ROOT / "docs/fund/v15-program-a-v3-rates-score-power-result-v1-2026-08-21.json"
POWER_MODULE = ROOT / "services/api/app/fund_policy/v15_rates_score_power.py"
RUNNER = Path(__file__).resolve()
TEST = ROOT / "services/api/tests/test_v15_rates_score_power.py"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    if OUT.exists():
        raise FileExistsError("rates score-power result is write-once")
    asof = json.loads(ASOF.read_text())
    source = json.loads(SOURCE_RESULT.read_text())
    origins = evaluation_origins(
        first_feature_origin=asof["panel"]["first_origin"],
        last_outcome_month=source["joint_window"]["end"],
    )
    blocks = len(origins)
    if blocks != 9 or asof["panel"]["rows"] != 188:
        raise ValueError("bound sample geometry differs from preregistration")
    review_text = ASOF_REVIEW.read_text()
    if "**Verdict:** PASS; no unresolved P0-P2 findings" not in review_text:
        raise ValueError("as-of panel lacks a clean bound review")
    effects = (0.0, 0.25, 0.50, 0.75, 1.00, 1.25, 1.50)
    seeds = {
        "normal": 20260821,
        "student_t3": 20260822,
        "negative_contamination": 20260823,
        "ar1_rho_0_5": 20260824,
    }
    curves = {
        distribution: estimate_power_curve(
            blocks=blocks,
            standardized_effects=effects,
            distribution=distribution,
            seed=seed,
        )
        for distribution, seed in seeds.items()
    }
    grids = {
        distribution: block_count_power_grid(
            block_counts=(9, 12, 18, 24, 30),
            standardized_effects=(0.50, 0.75, 1.00),
            distribution=distribution,
            seed=seed,
        )
        for distribution, seed in seeds.items()
    }
    moderate_power = min(
        curve.power_by_standardized_effect["0.50"] for curve in curves.values()
    )
    large_edge_power = min(
        curve.power_by_standardized_effect["1.00"] for curve in curves.values()
    )
    status = power_disposition(
        moderate_power=moderate_power, large_edge_power=large_edge_power
    )
    next_decision = (
        "Choose between a separately frozen cross-market rates evidence extension and prospective-only evidence; euro-only historical V3.1 is retired."
        if status == "HISTORICAL_V3_1_UNDERPOWERED_PROSPECTIVE_ONLY"
        else "After review, choose between the historically testable edge tier, a separately frozen cross-market rates evidence extension, or prospective-only evidence."
    )
    payload = {
        "schema_version": "1.0",
        "artifact": "v15_program_a_v3_rates_score_power_result_v1",
        "status": status,
        "bindings": {
            "preregistration_sha256": sha256(PREREG),
            "asof_feature_receipt_sha256": sha256(ASOF),
            "asof_feature_review_sha256": sha256(ASOF_REVIEW),
            "source_resolution_result_sha256": sha256(SOURCE_RESULT),
            "power_module_sha256": sha256(POWER_MODULE),
            "runner_sha256": sha256(RUNNER),
            "test_sha256": sha256(TEST),
        },
        "results_blind": {
            "outcome_values_accessed": False,
            "candidate_constructed": False,
            "portfolio_outcomes_accessed": False,
        },
        "sample": {
            "resolved_training_labels": 60,
            "horizon_months": 12,
            "independent_blocks": blocks,
            "evaluation_origins": origins,
        },
        "power": {
            "current_sample_curves": {
                distribution: asdict(curve)
                for distribution, curve in curves.items()
            },
            "extension_block_count_grid": grids,
            "simulation_contract": {
                "current_sample_trials": 200000,
                "extension_grid_trials": 80000,
                "base_seeds": seeds,
                "extension_seed_rule": "base_seed_plus_block_count",
            },
        },
        "interpretation": {
            "moderate_standardized_effect_0_50_adequately_powered": moderate_power >= 0.80,
            "large_standardized_effect_1_00_adequately_powered": large_edge_power >= 0.80,
            "absolute_log_loss_improvement_inferred": False,
            "generally_feasible_claim": False,
            "next_decision": next_decision,
        },
        "runtime": {
            "python": sys.version.split()[0],
            "numpy": __import__("numpy").__version__,
        },
        "authority": {
            "candidate_implementation": False,
            "outcome_access": False,
            "calibration": False,
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    OUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": status, "blocks": blocks, "mde_80": {name: curve.mde_80 for name, curve in curves.items()}}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
