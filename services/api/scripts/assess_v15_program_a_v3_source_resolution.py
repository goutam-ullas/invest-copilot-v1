#!/usr/bin/env python3
"""Publish the refreshed V3.0 gate after official-source resolution."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v15_conditional_diversifier_feasibility_v3 import (  # noqa: E402
    independent_block_count,
    optimistic_standardized_mde,
)


OWNER_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
SOURCE_ROOT = OWNER_ROOT / "v15-program-a-v3-official-sources-v1"
PANEL = OWNER_ROOT / "v15-program-a-era-outcomes-v2/era-outcome-panels.csv"
MONTHLY_LINKER = SOURCE_ROOT / "bundesbank-linker-benchmark-monthly.csv"
ACQUISITION = ROOT / "docs/fund/v15-program-a-v3-official-source-acquisition-receipt-v1-2026-08-21.json"
PRIOR_PIT = ROOT / "docs/fund/account-independent-stage2a-stage3a-2026-08-04.json"
SOURCE_PLAN = ROOT / "docs/fund/v15-program-a-v3-official-source-resolution-plan-v1-2026-08-21.md"
OUT = ROOT / "docs/fund/v15-program-a-v3-source-resolution-result-v1-2026-08-21.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    if OUT.exists():
        raise FileExistsError("source-resolution result is write-once")
    acquisition = json.loads(ACQUISITION.read_text())
    if acquisition["status"] != "COMPLETE":
        raise ValueError("official acquisition is incomplete")
    expected_linker_hash = acquisition["bundesbank"]["derived_artifacts"][
        "bundesbank-linker-benchmark-monthly.csv"
    ]["sha256"]
    if sha256(MONTHLY_LINKER) != expected_linker_hash:
        raise ValueError("monthly linker evidence does not match acquisition receipt")
    linker_rows = list(csv.DictReader(MONTHLY_LINKER.open()))
    if len(linker_rows) != 188 or linker_rows[0]["observation_date"] != "2011-01-31":
        raise ValueError("official linker monthly coverage differs")
    if linker_rows[-1]["observation_date"] != "2026-08-21":
        raise ValueError("official linker terminal date differs")

    source_start = "2011-01"
    outcome_months = 0
    with PANEL.open(newline="") as handle:
        for row in csv.DictReader(handle):
            if row["panel"] != "preferred_where_available" or row["month"] < source_start:
                continue
            outcome_months += 1
    horizon_power = {
        str(horizon): {
            "independent_blocks": independent_block_count(
                outcome_months, horizon, calibration_months=60
            ),
        }
        for horizon in (12, 24, 36)
    }
    for values in horizon_power.values():
        values["optimistic_standardized_mde"] = optimistic_standardized_mde(
            values["independent_blocks"]
        )

    switches = 0
    previous = None
    for row in linker_rows:
        if previous is not None and row["linker_isin"] != previous:
            switches += 1
        previous = row["linker_isin"]
    identity_error = max(
        abs(
            float(row["matched_nominal_yield_percent"])
            - float(row["real_yield_percent"])
            - float(row["derived_breakeven_percent"])
        )
        for row in linker_rows
    )
    payload = {
        "schema_version": "1.0",
        "artifact": "v15_program_a_v3_source_resolution_result_v1",
        "status": "OFFICIAL_SOURCES_ACQUIRED_PIT_TRANSFORMATION_PENDING",
        "bindings": {
            "source_plan_sha256": sha256(SOURCE_PLAN),
            "acquisition_receipt_sha256": sha256(ACQUISITION),
            "prior_pit_stage_sha256": sha256(PRIOR_PIT),
            "outcome_panel_sha256": sha256(PANEL),
            "monthly_linker_sha256": sha256(MONTHLY_LINKER),
        },
        "joint_window": {
            "start": "2011-01",
            "end": "2026-07",
            "outcome_months": outcome_months,
            "reason": "latest admitted required-source start is the Bundesbank linker archive",
        },
        "admission": {
            "real_yields": {
                "status": "ACQUIRED_TRANSFORMATION_PENDING",
                "role": "nearest-linker German Federal inflation-linked secondary-market real-yield proxy; residual maturity and switches must remain explicit",
                "coverage": ["2011-01-31", "2026-08-21"],
                "benchmark_switches": switches,
            },
            "breakevens": {
                "status": "ACQUIRED_DERIVED_TRANSFORMATION_PENDING",
                "role": "same-day maturity-matched nominal-real yield spread; contains inflation-risk, liquidity, bond-specific and indexation premia",
                "identity_max_abs_error": identity_error,
            },
            "nominal_curve": {
                "status": "ACQUIRED_TRANSFORMATION_PENDING",
                "role": "ECB AAA spot curve at 3m, 1y, 2y, 5y, 7y, 10y, 15y, 20y and 30y from 2004-09",
            },
            "credit_liquidity": {
                "status": "ACQUIRED_PRIOR_PIT_PROXY_LAG_PENDING",
                "role": "previously admitted PIT Italy-minus-Germany ten-year sovereign-spread changes",
                "coverage": ["2009-10", "2026-06"],
                "sample_count": 199,
                "source_content_hash": "8537cd1f482febccadb82a262bbc04c1553df38b6afdb83ca97b0f87c40e5ffa",
            },
            "ecb_ciss": {
                "status": "DISCOVERY_ONLY",
                "reason": "current established history is largely valid-from 2024/2025 and New CISS is a later backcast",
            },
            "aft": {
                "status": "NOT_SUPPLIED_NOT_REQUIRED",
                "role": "future external cross-check only",
            },
        },
        "sample_geometry_only": {
            "calibration_months": 60,
            "horizon_power": horizon_power,
            "proper_forecast_score_power_estimated": False,
            "source_admission_verdict": False,
        },
        "interpretation": {
            "source_acquisition_blocker": "RESOLVED",
            "pit_feature_admission_blocker": "AS_OF_TRANSFORMATION_AND_LAG_NOT_YET_BUILT",
            "subsequent_blocker": "PROPER_FORECAST_SCORE_POWER_NOT_DESIGNED",
            "why": "The official files exist, but the forecast-origin panel must preserve publication availability, apply a next-month lag and carry linker maturity and switch controls. The joint window would then leave at most 10, 5 and 3 independent 12-, 24- and 36-month blocks after calibration.",
            "next_allowed_step": "Construct and review the as-of source panel. Only then preregister a narrow 12-month rates forecast family and paired proper-score power calculation. Do not open portfolio outcomes.",
        },
        "authority": {"model_construction": False, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    OUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": payload["status"], "months": outcome_months, "blocks": horizon_power}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
