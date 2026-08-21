#!/usr/bin/env python3
"""Append the V14 methodology checkpoint without creating a portfolio forecast."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
sys.path.insert(0, str(API))

from app.fund_policy.v14_prospective_ledger_v1 import validate_entry  # noqa: E402


OUTPUT = ROOT / "docs/fund/f11-prospective-ledger/2026-08-21-v14-methodology-checkpoint-v1.json"
SOURCES = {
    "master_plan_v14": ROOT / "docs/fund/master-plan-v14-layered-forward-ranges-and-adaptive-policy-2026-08-21.md",
    "l1_terminal_disposition": ROOT / "docs/fund/v14-l1-terminal-disposition-v1-2026-08-21.md",
    "l1_independent_review": ROOT / "docs/fund/v14-l1-independent-adversarial-review-v1-2026-08-21.md",
    "l2_result": ROOT / "docs/fund/v14-external-cma-ensemble-v1-2026-08-21.json",
    "l3_result": ROOT / "docs/fund/v14-l3-deep-tail-transport-result-v1-2026-08-21.json",
    "l4_result": ROOT / "docs/fund/v14-l4-adaptive-policy-challenger-result-v1-2026-08-21.json",
    "predecessor_baseline": ROOT / "docs/fund/f11-prospective-ledger/2026-08-21-baseline-v1.json",
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    missing = [name for name, path in SOURCES.items() if not path.is_file()]
    if missing:
        raise ValueError(f"checkpoint sources are missing: {missing}")
    entry = {
        "artifact": "v14_prospective_ledger_methodology_checkpoint_v1",
        "forecast_origin": "2026-08-21",
        "entry_type": "METHODOLOGY_CHECKPOINT_NOT_NEW_FORECAST",
        "claim_layers": {
            "STRUCTURAL_RANGE": {
                "status": "PROVISIONAL_BOND_AND_CASH_ANCHORS_EQUITY_FORMULA_DEMOTED",
                "permitted_use": ["assumption_sensitivity", "transparent_current_anchor"],
                "prohibited_use": ["calibrated_probability", "automatic_portfolio_use"],
            },
            "SOURCE_SPECIFIC_MODEL_REFERENCE": {
                "status": "PINNED_MIXED_HORIZON_REFERENCE_SET",
                "permitted_use": ["named_provider_assumption_sensitivity"],
                "prohibited_use": ["consensus_claim", "calibrated_probability", "automatic_portfolio_use"],
            },
            "MODEL_ENSEMBLE_RANGE": {
                "status": "NONE_ADMITTED_COMMON_TARGET_COMPARABILITY_ABSENT",
                "permitted_use": [],
                "prohibited_use": ["current_probability", "one_to_three_year_timing"],
            },
            "HISTORICAL_PROXY_STRESS_SCENARIO_SET": {
                "status": "ONE_SHOT_SCENARIO_SET_FINAL_REVIEW_PENDING",
                "permitted_use": ["named_historical_proxy_sensitivity_after_clean_review"],
                "prohibited_use": ["occurrence_probability", "current_expected_return", "claim_as_bounds"],
            },
            "STRESS_ENVELOPE": {
                "status": "NONE_ADMITTED",
                "permitted_use": [],
                "prohibited_use": ["occurrence_probability", "current_expected_return"],
            },
            "CALIBRATED_FORECAST": {
                "status": "NONE_ADMITTED",
                "permitted_use": [],
                "prohibited_use": ["probability_language", "portfolio_timing"],
            },
        },
        "horizon_maturities": {
            "12_month": "2027-08-21",
            "24_month": "2028-08-21",
            "36_month": "2029-08-21",
        },
        "method_dispositions": {
            "extended_F11": "DESCRIPTIVE_CHALLENGER_ONLY_CALIBRATION_REJECTED",
            "yield_aware_adaptive_policy": "RETIRED_PENDING_INDEPENDENT_CONFIRMATION",
            "static_frontier": "REMAINS_RESEARCH_DEFAULT_WITH_BAND_REBALANCING",
            "new_forecast_created_by_this_entry": False,
        },
        "bindings": {name: sha(path) for name, path in SOURCES.items()},
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    validate_entry(entry)
    OUTPUT.write_text(json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n", encoding="ascii")
    print(json.dumps({"path": str(OUTPUT.relative_to(ROOT)), "sha256": sha(OUTPUT)}, sort_keys=True))


if __name__ == "__main__":
    main()
