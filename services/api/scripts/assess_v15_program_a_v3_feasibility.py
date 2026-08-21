#!/usr/bin/env python3
"""Run the bounded Program A V3.0 source-and-power gate."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v15_conditional_diversifier_feasibility_v3 import (  # noqa: E402
    assess_v3_feasibility,
)


PANEL = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v15-program-a-era-outcomes-v2/era-outcome-panels.csv"
OUT = ROOT / "docs/fund/v15-program-a-v3-stage0-feasibility-result-v2-2026-08-21.json"

SOURCES = {
    "ecb_spf": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v15-program-a-era-sources-v2/ecb-spf.zip",
    "euro_nominal_10y": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v15-program-a-era-sources-v2/euro-nominal-10y.csv",
    "eonia_estr": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/cash-benchmark/ecb-eonia-estr-85-cash-benchmark.csv",
    "dexuseu": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv",
    "alfred_manifest": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-alfred-successor-replay-v2/materialization-manifest.json",
    "alfred_breakeven": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-alfred-successor-replay-v2/T10YIE.jsonl",
    "alfred_credit": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-alfred-successor-replay-v2/BAMLH0A0HYM2.jsonl",
    "source_readiness": ROOT / "docs/fund/v15-program-a-era-source-readiness-v2-2026-08-21.md",
}

SOURCE_STATUS = {
    "inflation_level_uncertainty": "READY",
    "breakevens": "PARTIAL",
    "real_yields": "BLOCKED",
    "nominal_curve": "PARTIAL",
    "stock_bond_dependence": "READY",
    "credit_liquidity": "PARTIAL",
    "eur_currency": "READY",
    "defensive_outcomes": "READY",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    rows = []
    with PANEL.open(newline="") as handle:
        for row in csv.DictReader(handle):
            if row["panel"] != "preferred_where_available":
                continue
            rows.append(
                {
                    key.removeprefix("return_"): float(value)
                    for key, value in row.items()
                    if key.startswith("return_")
                }
            )
    result = assess_v3_feasibility(rows, SOURCE_STATUS)
    payload = {
        "schema_version": "1.0",
        "artifact": "v15_program_a_v3_stage0_feasibility_result_v2",
        "status": result["verdict"],
        "bindings": {
            "design_basis_commit": "b246b38295e7ac7080954f790257da2899a56439",
            "outcome_panel_sha256": sha256(PANEL),
            **{f"{name}_sha256": sha256(path) for name, path in SOURCES.items()},
        },
        "source_inventory": {
            "inflation_level_uncertainty": "ECB SPF individual forecasts from 1999; median and disagreement are origin-observable.",
            "breakevens": "US ALFRED T10YIE is strict-vintage only from 2014 and is not a EUR measure; euro market history requires a separate admitted source.",
            "real_yields": "No admitted genuine euro inflation-linked market real-yield history. The existing ECB real benchmark is ex-post inflation-adjusted nominal yield and the V2 linker series is an outcome proxy.",
            "nominal_curve": "A euro-area 10-year benchmark yield plus EONIA/ESTR supports a 10-year-minus-cash slope proxy; a full curve and independent term-premium input are not bound.",
            "stock_bond_dependence": "Can be computed only from lagged admitted return observations.",
            "credit_liquidity": "ALFRED high-yield vintage coverage begins in 2023; usable only as a short-window supplement.",
            "eur_currency": "DEXUSEU market observations begin in 1999; discovery-grade date-stamped history is available.",
            "defensive_outcomes": "Preferred and conservative monthly outcome panels run from 2002-02 through 2026-07; conventions remain proxy/stress grade.",
        },
        "assessment": result,
        "interpretation": {
            "pair_return_spread_sizing": "At a 10% switch, the unconditional 12-month pair-return-spread MDE is about 20-29 bp/year for nominal bonds, linkers and cash, and roughly 84-107 bp/year for pairs involving gold or commodities. Alignment ranges are emitted. These are portfolio-spread sizing estimates, not forecast-skill power.",
            "forecast_skill": "Not estimated. Proper-score power depends on the frozen forecast family, score and paired score-difference variance; claiming forecast underpower before those are preregistered would be invalid.",
            "long_horizons": "Only nine independent 24-month and six independent 36-month blocks remain after calibration. This establishes weak generic power, but not an economic forecast-skill threshold.",
        },
        "terminal_action": {
            "v3_1_model_construction": "NOT_STARTED",
            "resolution_path": "Admit complete origin-observable sources, beginning with genuine euro linker real-yield/breakeven history. Any narrower successor must separately preregister its forecast score and estimate paired score-difference power; this result does not reject gold or commodity forecastability.",
            "automatic_retry": False,
        },
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    OUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": payload["status"], "output": str(OUT)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
