#!/usr/bin/env python3
"""Run the results-blind Program A cross-market feasibility gate."""

from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v15_program_a_cross_market_feasibility import (  # noqa: E402
    MarketCoverage,
    cross_market_geometry,
)
from app.fund_policy.v15_rates_score_power import estimate_power_curve  # noqa: E402


PREREG = ROOT / "docs/fund/v15-program-a-cross-market-feasibility-preregistration-v1-2026-08-21.md"
SOURCE_RECEIPT = ROOT / "docs/fund/v15-program-a-cross-market-source-coverage-receipt-v1-2026-08-22.json"
OUT = ROOT / "docs/fund/v15-program-a-cross-market-feasibility-result-v1-2026-08-21.json"
MODULE = ROOT / "services/api/app/fund_policy/v15_program_a_cross_market_feasibility.py"
POWER_MODULE = ROOT / "services/api/app/fund_policy/v15_rates_score_power.py"
RUNNER = Path(__file__).resolve()
TEST = ROOT / "services/api/tests/test_v15_program_a_cross_market_feasibility.py"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    if OUT.exists():
        raise FileExistsError("cross-market feasibility result is write-once")
    coverages = (
        MarketCoverage(
            market="UK",
            first_feature_origin="1985-01",
            last_outcome_month="2026-07",
            feature_source="Bank of England monthly nominal, real and implied-inflation government liability curve archives",
            source_authority="public_official_reconstructed_history_not_strict_vintage",
            unresolved_contracts=(
                "archive revision sensitivity and historical-known-by treatment",
                "ONS RPI release-lag source",
                "Bank Rate or bill cash-return convention",
                "nominal and linker total-return reconstruction",
            ),
        ),
        MarketCoverage(
            market="US",
            first_feature_origin="2003-01",
            last_outcome_month="2026-07",
            feature_source="authenticated ALFRED DGS10 and T10YIE; DFII10 is an optional semantic cross-check",
            source_authority="feature_components_available_outcome_contract_unresolved",
            unresolved_contracts=(
                "nominal Treasury, TIPS and cash total-return labels on one convention",
                "DFII10 versus DGS10-minus-T10YIE feature declaration",
            ),
        ),
        MarketCoverage(
            market="EUR",
            first_feature_origin="2011-02",
            last_outcome_month="2026-07",
            feature_source="verified Bundesbank nearest-linker and matched nominal following-month-end panel",
            source_authority="official_proxy_panel_verified_variable_maturity",
            unresolved_contracts=(
                "variable-maturity linker sensitivity",
                "cross-market outcome convention reconciliation",
            ),
        ),
    )
    geometry = cross_market_geometry(coverages)
    blocks = int(geometry["conservative_power_block_count"])
    effects = (0.50, 0.75, 1.00)
    seeds = {
        "normal": 20260901,
        "student_t3": 20260902,
        "negative_contamination": 20260903,
        "ar1_rho_0_5": 20260904,
    }
    curves = {
        name: estimate_power_curve(
            blocks=blocks,
            standardized_effects=effects,
            trials=200_000,
            seed=seed,
            distribution=name,
        )
        for name, seed in seeds.items()
    }
    worst_power = {
        f"{effect:.2f}": min(
            curve.power_by_standardized_effect[f"{effect:.2f}"]
            for curve in curves.values()
        )
        for effect in effects
    }
    feasible_effect = next(
        (effect for effect in effects if worst_power[f"{effect:.2f}"] >= 0.80),
        None,
    )
    status = (
        "CROSS_MARKET_HISTORY_FEASIBLE_SOURCE_ADMISSION_PENDING"
        if feasible_effect is not None
        else "CROSS_MARKET_HISTORY_UNDERPOWERED_PROSPECTIVE_ONLY"
    )
    payload = {
        "schema_version": "1.0",
        "artifact": "v15_program_a_cross_market_feasibility_result_v1",
        "status": status,
        "bindings": {
            "preregistration_sha256": sha256(PREREG),
            "source_coverage_receipt_sha256": sha256(SOURCE_RECEIPT),
            "module_sha256": sha256(MODULE),
            "power_module_sha256": sha256(POWER_MODULE),
            "runner_sha256": sha256(RUNNER),
            "test_sha256": sha256(TEST),
        },
        "results_blind": {
            "economic_values_accessed": False,
            "candidate_constructed": False,
            "outcome_values_accessed": False,
            "portfolio_translation_constructed": False,
        },
        "geometry": geometry,
        "power": {
            "curves": {name: asdict(curve) for name, curve in curves.items()},
            "worst_sensitivity_power": worst_power,
            "smallest_effect_reaching_80_percent_on_every_sensitivity": feasible_effect,
            "alpha": 0.10,
            "trials": 200_000,
            "seeds": seeds,
        },
        "interpretation": {
            "raw_history_is_terminal_blocker": False,
            "strict_point_in_time_source_contract_complete": False,
            "historical_candidate_authorized": False,
            "next_step": (
                "Build and independently review one UK-first source-admission package: bind the official archives, "
                "cash and RPI series, total-return formulas, revision sensitivity, and a US/EUR external-validity bridge."
            ),
        },
        "authority": {
            "source_admission_construction": False,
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
    print(json.dumps({"status": status, "blocks": blocks, "worst_power": worst_power}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
