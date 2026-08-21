#!/usr/bin/env python3
"""Assess F11 calibration power after joint-risk input construction."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
MODERN = ROOT / "docs/fund/f11-modern-joint-risk-panel-v1-2026-08-21.csv"
DEEP = ROOT / "docs/fund/f11-deep-global-risk-state-panel-v1-2026-08-21.csv"
MANIFEST = ROOT / "docs/fund/f11-joint-risk-inputs-manifest-v1-2026-08-21.json"
OUTPUT = ROOT / "docs/fund/f11-readiness-assessment-v1-2026-08-21.json"
OUTPUT_MD = ROOT / "docs/fund/f11-readiness-assessment-v1-2026-08-21.md"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    modern, deep = pd.read_csv(MODERN), pd.read_csv(DEEP)
    independent = {f"{years}y": len(modern) // (12 * years) for years in (1, 3, 5, 10)}
    result = {
        "artifact": "f11_readiness_assessment_v1",
        "status": "IMPLEMENTATION_READY_TEN_YEAR_CALIBRATION_BLOCKED",
        "bindings": {"modern": sha(MODERN), "deep": sha(DEEP), "manifest": sha(MANIFEST)},
        "modern_months": len(modern),
        "deep_years": len(deep),
        "maximum_non_overlapping_modern_outcomes": independent,
        "admitted_now": ["joint_return_inflation_sampling_plumbing", "policy_band_path_mechanics", "deep_history_risk_and_tail_sensitivity"],
        "not_admitted": ["ten_year_distribution_calibration", "hurdle_probability_calibration", "deep_history_six_sleeve_return_mapping", "equity_expected_return_model"],
        "next_actions": ["run_synthetic_and_descriptive_F11_candidate_only", "append_monthly_prospective_snapshots", "score_one_and_three_year_diagnostics_without_promoting_ten_year_claims", "seek_longer_EUR_joint_panel_only_if_conventions_and_instrument_fidelity_are_preserved"],
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    OUTPUT.write_text(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n")
    lines = ["# F11 Readiness Assessment v1", "", "**Status: implementation ready; ten-year calibration blocked.**", "", f"The modern joint panel contains {len(modern)} months and therefore only {independent['10y']} non-overlapping ten-year outcome. The deep panel contains {len(deep)} global risk years but only equity, bonds, bills, and inflation on non-EUR proxy conventions.", "", "F11 may now improve path mechanics and publish descriptive challengers. It may not represent ten-year ranges or hurdle frequencies as calibrated probabilities.", "", "No selection, allocation, deployment, orders, or trades are authorized."]
    OUTPUT_MD.write_text("\n".join(lines) + "\n")
    print(json.dumps({"status": result["status"], "independent": independent, "output_sha256": sha(OUTPUT)}, sort_keys=True))


if __name__ == "__main__":
    main()
