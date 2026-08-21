#!/usr/bin/env python3
"""Execute Program A's single authorized quarterly market-state falsification."""

from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v15_quarterly_market_state import (  # noqa: E402
    ForecastRow,
    evaluate_expanding,
)
from app.fund_policy.v15_uk_raw_source import month_index  # noqa: E402


PREREGISTRATION = ROOT / "docs/fund/v15-program-a-quarterly-market-state-falsification-preregistration-v2-2026-08-22.md"
PREREGISTRATION_SHA256 = "b3c66491da96dbc1fba1ee97e302efab953aada48b015f390ee735a60a0915df"
SOURCE_RECEIPT = ROOT / "docs/fund/v15-program-a-uk-raw-source-acquisition-receipt-v1-2026-08-22.json"
PANEL_RECEIPT = ROOT / "docs/fund/v15-program-a-uk-quarterly-reconstruction-result-v5-2026-08-22.json"
POWER_IMPLEMENTATION = ROOT / "services/api/app/fund_policy/v15_rates_score_power.py"
SCORER_IMPLEMENTATION = ROOT / "services/api/app/fund_policy/v15_quarterly_market_state.py"
SOURCE_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v15-program-a-uk-raw-sources-v1"
PANEL = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v15-program-a-uk-quarterly-reconstruction-v5/uk-quarterly-total-returns.csv"
OUTPUT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v15-program-a-quarterly-market-state-result-v1"
ATTEMPT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v15-program-a-quarterly-market-state-attempt-v1.json"
RECEIPT = ROOT / "docs/fund/v15-program-a-quarterly-market-state-falsification-result-v1-2026-08-22.json"
PANEL_SHA256 = "9b51abd6a4690931f93252c68ce791f6f9725b41651486f1db2ed2950289cd3a"
PANEL_RECEIPT_SHA256 = "d71bcf7b2701bdd2d56e86433ce86190b2fbf890197c8cf464d0e1b4b54ff5f0"
SOURCE_RECEIPT_SHA256 = "5ad8a0e046b8efc32351c016b054f63296160e61f6eb61ffcf1642840597d5b4"
POWER_IMPLEMENTATION_SHA256 = "ff34f658a521ef45cdf67f49ec458ae0c4c752397feb9bec7f0f374c16257b5c"
SCORER_IMPLEMENTATION_SHA256 = "ac3ec3df949bc6b29c97b4e222317fe63b253ac7fb11fb591acc5088294e7ad1"
CRITICAL_VALUE = 3.4681900208789416
EVALUATION_ORIGINAL_INDEX = 20
FIRST_COMPLETE_ORIGINAL_INDEX = 5
EXCLUDED_ORIGINS = {"1999-02-26", "1999-05-28", "1999-08-31", "1999-11-30"}
BOUNDARY = "1998-11-30"


def sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def consume_attempt(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "artifact": "v15_program_a_quarterly_market_state_attempt_v1",
                    "status": "ATTEMPT_AUTHORITY_CONSUMED_BEFORE_OUTCOME_ACCESS",
                    "preregistration_sha256": PREREGISTRATION_SHA256,
                },
                sort_keys=True,
            )
            + "\n"
        )
    path.chmod(0o600)


def series(frame: pd.DataFrame, column: int) -> dict[int, tuple[str, float]]:
    output = {}
    for raw_date, raw_value in zip(frame.iloc[2:, 1], frame.iloc[2:, column]):
        when = pd.to_datetime(raw_date, errors="coerce")
        value = pd.to_numeric(raw_value, errors="coerce")
        if pd.notna(when) and pd.notna(value):
            output[month_index(when.date())] = (when.date().isoformat(), float(value))
    return output


def load_inputs() -> tuple[list[dict[str, str]], pd.DataFrame]:
    if sha256(PREREGISTRATION.read_bytes()) != PREREGISTRATION_SHA256:
        raise ValueError("preregistration hash differs")
    if sha256(PANEL.read_bytes()) != PANEL_SHA256:
        raise ValueError("V5 panel hash differs")
    if sha256(PANEL_RECEIPT.read_bytes()) != PANEL_RECEIPT_SHA256:
        raise ValueError("V5 receipt hash differs")
    if sha256(SOURCE_RECEIPT.read_bytes()) != SOURCE_RECEIPT_SHA256:
        raise ValueError("raw-source receipt hash differs")
    if sha256(POWER_IMPLEMENTATION.read_bytes()) != POWER_IMPLEMENTATION_SHA256:
        raise ValueError("power implementation hash differs")
    if sha256(SCORER_IMPLEMENTATION.read_bytes()) != SCORER_IMPLEMENTATION_SHA256:
        raise ValueError("scorer implementation hash differs")
    panel_receipt = json.loads(PANEL_RECEIPT.read_text())
    if panel_receipt.get("status") != "AGGREGATE_HYBRID_RECONSTRUCTION_APPROVED_FOR_ONE_FALSIFICATION":
        raise ValueError("V5 panel is not authorized for the falsification")
    source_receipt = json.loads(SOURCE_RECEIPT.read_text())
    workbook_info = source_receipt["bgs"]["workbooks"]["BGSIndices"]
    workbook = SOURCE_ROOT / workbook_info["file"]
    if sha256(workbook.read_bytes()) != workbook_info["sha256"]:
        raise ValueError("BGS source workbook hash differs")
    with PANEL.open(newline="", encoding="utf-8") as handle:
        panel = list(csv.DictReader(handle))
    if len(panel) != 170:
        raise ValueError("V5 panel geometry differs")
    return panel, pd.read_excel(workbook, sheet_name="BGSIndices1975Onwards", header=None)


def product_return(rows: list[dict[str, str]], *, start: int, field: str) -> float:
    gross = 1.0
    for row in rows[start : start + 4]:
        gross *= 1.0 + float(row[field])
    return gross - 1.0


def build_forecast_rows(panel: list[dict[str, str]], frame: pd.DataFrame) -> list[ForecastRow]:
    bank = series(frame, 195)
    old_yield = series(frame, 80)
    new_yield = series(frame, 74)
    rows = []
    for index in range(FIRST_COMPLETE_ORIGINAL_INDEX, len(panel)):
        source_date = panel[index - 1]["origin"]
        start_date = panel[index - 5]["origin"]
        source_key = month_index(pd.Timestamp(source_date).date())
        start_key = month_index(pd.Timestamp(start_date).date())
        source_yield = new_yield[source_key][1] if source_date >= BOUNDARY else old_yield[source_key][1]
        start_yield = new_yield[start_key][1] if start_date >= BOUNDARY else old_yield[start_key][1]
        method_indicator = 1.0 if source_date >= BOUNDARY else 0.0
        carry = (bank[source_key][1], source_yield, method_indicator)
        candidate = carry + (
            bank[source_key][1] - bank[start_key][1],
            source_yield - start_yield,
            product_return(panel, start=index - 5, field="nominal_total_return"),
            product_return(panel, start=index - 5, field="linker_total_return"),
        )
        rows.append(
            ForecastRow(
                origin=panel[index]["origin"],
                era=panel[index]["outcome_source"],
                carry_features=carry,
                candidate_features=candidate,
                outcomes=(
                    float(panel[index]["nominal_total_return"]),
                    float(panel[index]["linker_total_return"]),
                    float(panel[index]["cash_total_return"]),
                ),
            )
        )
    return rows


def main() -> None:
    if ATTEMPT.exists() or OUTPUT.exists() or RECEIPT.exists():
        raise FileExistsError("the one-shot attempt, result, or receipt already exists")
    consume_attempt(ATTEMPT)
    panel, frame = load_inputs()
    forecast_rows = build_forecast_rows(panel, frame)
    result = evaluate_expanding(
        forecast_rows,
        evaluation_start=EVALUATION_ORIGINAL_INDEX - FIRST_COMPLETE_ORIGINAL_INDEX,
        excluded_origins=EXCLUDED_ORIGINS,
        critical_value=CRITICAL_VALUE,
    )
    summary = result["summary"]
    if summary["evaluation_rows"] != 146:
        raise ValueError("frozen evaluation mask does not contain 146 rows")

    private_result = {
        "schema_version": "1.0",
        "artifact": "v15_program_a_quarterly_market_state_private_result_v1",
        "bindings": {
            "preregistration_sha256": PREREGISTRATION_SHA256,
            "panel_sha256": PANEL_SHA256,
            "runner_sha256": sha256(Path(__file__).read_bytes()),
            "scorer_sha256": SCORER_IMPLEMENTATION_SHA256,
            "attempt_marker_sha256": sha256(ATTEMPT.read_bytes()),
        },
        "excluded_origins": sorted(EXCLUDED_ORIGINS),
        "result": result,
    }
    body = (json.dumps(private_result, indent=2, sort_keys=True) + "\n").encode()

    temp = Path(tempfile.mkdtemp(prefix="quarterly-market-state-", dir=OUTPUT.parent))
    path = temp / "private-result.json"
    path.write_bytes(body)
    path.chmod(0o600)
    public = {
        "schema_version": "1.0",
        "artifact": "v15_program_a_quarterly_market_state_falsification_result_v1",
        "status": "PASSED_TO_TRANSPORT_AND_FORWARD_EVIDENCE" if summary["passed"] else "FAILED_CANDIDATE_RETIRED",
        "authority": {
            "portfolio_translator": False,
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
        "bindings": {
            "preregistration_sha256": PREREGISTRATION_SHA256,
            "panel_sha256": PANEL_SHA256,
            "panel_receipt_sha256": PANEL_RECEIPT_SHA256,
            "source_receipt_sha256": SOURCE_RECEIPT_SHA256,
            "power_implementation_sha256": POWER_IMPLEMENTATION_SHA256,
            "scorer_implementation_sha256": SCORER_IMPLEMENTATION_SHA256,
            "runner_sha256": sha256(Path(__file__).read_bytes()),
            "attempt_marker_sha256": sha256(ATTEMPT.read_bytes()),
            "private_result_sha256": sha256(body),
        },
        "evaluation": {
            **summary,
            "excluded_origins": sorted(EXCLUDED_ORIGINS),
        },
        "interpretation": (
            "The reconstruction-grade market-state forecast cleared every frozen historical score guard. It may proceed only to cross-market transport and a prospective ledger."
            if summary["passed"]
            else "The reconstruction-grade market-state forecast did not clear every frozen historical score guard and is retired without tuning."
        ),
        "limitations": [
            "This is reconstruction-grade pseudo-out-of-sample evidence, not strict historical PIT evidence.",
            "The pre-November-1998 outcome chain uses an aggregate monthly reconstruction.",
            "The test can detect a medium standardized edge but remains underpowered for a small edge.",
            "Quarterly scoring does not authorize quarterly portfolio action.",
        ],
        "next_gate": (
            "Cross-market directional transport plus a sealed prospective ledger; no portfolio translation is authorized."
            if summary["passed"]
            else "None. Preserve the negative result and retain the static frontier."
        ),
    }
    public_body = (json.dumps(public, indent=2, sort_keys=True) + "\n").encode()
    recoverable_receipt = temp / "public-receipt.json"
    recoverable_receipt.write_bytes(public_body)
    recoverable_receipt.chmod(0o600)
    os.replace(temp, OUTPUT)
    with RECEIPT.open("x", encoding="utf-8") as handle:
        handle.write(public_body.decode())
    print(json.dumps({"status": public["status"], "evaluation": public["evaluation"]}, sort_keys=True))


if __name__ == "__main__":
    main()
