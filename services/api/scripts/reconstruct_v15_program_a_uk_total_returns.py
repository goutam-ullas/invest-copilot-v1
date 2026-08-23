#!/usr/bin/env python3
"""Reconstruct UK quarterly total returns and validate against published indices."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile

import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v15_rates_score_power import estimate_power_curve  # noqa: E402
from app.fund_policy.v15_uk_raw_source import (  # noqa: E402
    month_index,
    numeric_sanity,
    reconstruct_total_return_index,
    return_sanity,
    splice_published_index,
)


SOURCE_RECEIPT = ROOT / "docs/fund/v15-program-a-uk-raw-source-acquisition-receipt-v1-2026-08-22.json"
SOURCE_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v15-program-a-uk-raw-sources-v1"
RPI_RECEIPT = ROOT / "docs/fund/v15-program-a-uk-rpi-acquisition-receipt-v2-2026-08-22.json"
RPI_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v15-program-a-uk-rpi-v2"
OUTPUT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v15-program-a-uk-quarterly-reconstruction-v5"
RECEIPT = ROOT / "docs/fund/v15-program-a-uk-quarterly-reconstruction-result-v5-2026-08-22.json"
WARMUP_QUARTERS = 20
TRIALS = 200_000
POWER_SEED = 20261650


def sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def verify_sources(receipt: dict[str, object]) -> Path:
    if receipt.get("status") != "SOURCE_CENSUS_COMPLETE_RECONSTRUCTION_PENDING":
        raise ValueError("source receipt is not reconstruction-ready")
    zip_path = SOURCE_ROOT / "BGSExcel.zip"
    if sha256(zip_path.read_bytes()) != receipt["bgs"]["zip_sha256"]:
        raise ValueError("BGS archive hash differs")
    indices = receipt["bgs"]["workbooks"]["BGSIndices"]
    path = SOURCE_ROOT / str(indices["file"])
    if sha256(path.read_bytes()) != indices["sha256"]:
        raise ValueError("BGS indices hash differs")
    return path


def load_rpi() -> tuple[Path, dict[int, tuple[object, float]]]:
    receipt = json.loads(RPI_RECEIPT.read_text())
    if receipt.get("status") != "ACQUIRED_LONG_RUN_OUTCOME_DEFLATOR_ONLY":
        raise ValueError("RPI receipt is not admitted as an outcome deflator")
    path = RPI_ROOT / "ons-consumer-price-inflation-detailed-reference-tables.xlsx"
    if sha256(path.read_bytes()) != receipt["sources"]["long_run_series"]["sha256"]:
        raise ValueError("ONS CDKO source hash differs")
    frame = pd.read_excel(path, sheet_name="Table 33", header=None)
    expected = {
        (2, 1): "Retail Prices Index: Long run series: 1947 to 2026 1, 2, 3",
        (4, 0): "January 1974 = 100",
        (6, 3): "Jan",
        (6, 14): "Dec",
        (8, 0): "CDKO",
    }
    for (row, column), value in expected.items():
        if str(frame.iat[row, column]).strip() != value:
            raise ValueError(f"unexpected ONS CDKO identity cell {(row, column)}")
    observations = {}
    for _, row in frame.iterrows():
        try:
            year = int(float(row.iloc[1]))
        except (TypeError, ValueError):
            continue
        if not 1947 <= year <= 2100:
            continue
        for month in range(1, 13):
            try:
                value = float(row.iloc[2 + month])
            except (TypeError, ValueError):
                continue
            when = pd.Timestamp(year=year, month=month, day=1).date()
            observations[month_index(when)] = (when, value)
    return path, observations


def series(frame: pd.DataFrame, value_column: int) -> dict[int, tuple[object, float]]:
    output = {}
    for raw_date, raw_value in zip(frame.iloc[2:, 1], frame.iloc[2:, value_column]):
        when = pd.to_datetime(raw_date, errors="coerce")
        value = pd.to_numeric(raw_value, errors="coerce")
        if pd.notna(when) and pd.notna(value):
            output[month_index(when.date())] = (when.date(), float(value))
    return output


def reconstruction_input(
    prices: dict[int, tuple[object, float]],
    adjustments: dict[int, tuple[object, float]],
    months: list[int],
) -> list[tuple[object, float, float]]:
    return [(prices[key][0], prices[key][1], adjustments[key][1]) for key in months]


def validation(
    dates: list[object],
    reconstructed: list[float],
    published: dict[int, tuple[object, float]],
) -> dict[str, object]:
    rec = {month_index(when): value for when, value in zip(dates, reconstructed)}
    common = sorted(set(rec) & set(published))
    quarter_ends = common[3::3]
    differences = []
    for end in quarter_ends:
        start = end - 3
        if start not in rec or start not in published:
            continue
        reconstructed_return = rec[end] / rec[start] - 1.0
        published_return = published[end][1] / published[start][1] - 1.0
        differences.append((published[end][0], reconstructed_return - published_return))
    if len(differences) < 20:
        raise ValueError("published overlap is too small for reconstruction validation")
    absolute_bp = sorted(abs(value) * 10_000 for _, value in differences)

    def percentile(values: list[float], probability: float) -> float:
        index = min(len(values) - 1, math.ceil(probability * len(values)) - 1)
        return values[index]

    return {
        "quarters": len(differences),
        "first": [differences[0][0].isoformat(), differences[0][1]],
        "last": [differences[-1][0].isoformat(), differences[-1][1]],
        "median_absolute_error_bp": percentile(absolute_bp, 0.50),
        "p95_absolute_error_bp": percentile(absolute_bp, 0.95),
        "maximum_absolute_error_bp": max(absolute_bp),
        "mean_signed_error_bp": sum(value for _, value in differences) / len(differences) * 10_000,
        "within_10bp_fraction": sum(value <= 10.0 for value in absolute_bp) / len(absolute_bp),
    }


def main() -> None:
    if OUTPUT.exists() or RECEIPT.exists():
        raise FileExistsError("governed reconstruction output or receipt already exists")
    source_receipt = json.loads(SOURCE_RECEIPT.read_text())
    workbook = verify_sources(source_receipt)
    rpi_path, rpi = load_rpi()
    frame = pd.read_excel(workbook, sheet_name="BGSIndices1975Onwards", header=None)
    nominal_price, nominal_adj = series(frame, 21), series(frame, 37)
    linker_price, linker_adj = series(frame, 129), series(frame, 141)
    nominal_published, linker_published = series(frame, 45), series(frame, 147)
    cash = series(frame, 196)
    reconstruction_months = sorted(set(nominal_price) & set(nominal_adj) & set(linker_price) & set(linker_adj) & set(cash))
    if any(right != left + 1 for left, right in zip(reconstruction_months, reconstruction_months[1:])):
        raise ValueError("common UK reconstruction months are not consecutive")

    nominal = reconstruct_total_return_index(reconstruction_input(nominal_price, nominal_adj, reconstruction_months))
    linker = reconstruct_total_return_index(reconstruction_input(linker_price, linker_adj, reconstruction_months))
    if [when for when, _ in nominal] != [when for when, _ in linker]:
        raise ValueError("nominal and linker reconstruction dates differ")
    dates = [when for when, _ in nominal]
    nominal_values = [value for _, value in nominal]
    linker_values = [value for _, value in linker]
    full_dates = dates
    reconstructed_nominal_values = nominal_values
    reconstructed_linker_values = linker_values
    reconstructed_nominal = {key: value for key, value in zip(reconstruction_months, reconstructed_nominal_values)}
    reconstructed_linker = {key: value for key, value in zip(reconstruction_months, reconstructed_linker_values)}
    full_nominal = splice_published_index(
        reconstructed_nominal, {key: value for key, (_, value) in nominal_published.items()}
    )
    full_linker = splice_published_index(
        reconstructed_linker, {key: value for key, (_, value) in linker_published.items()}
    )
    months = sorted(set(reconstruction_months) & set(rpi))
    if any(right != left + 1 for left, right in zip(months, months[1:])):
        raise ValueError("RPI-aligned UK outcome months are not consecutive")
    dates = [nominal_price[key][0] for key in months]
    nominal_values = [full_nominal[key] for key in months]
    linker_values = [full_linker[key] for key in months]
    cash_values = [cash[key][1] for key in months]
    rpi_values = [rpi[key][1] for key in months]

    quarter_indexes = list(range(0, len(months) - 3, 3))
    rows = []
    for index in quarter_indexes:
        end = index + 3
        rows.append(
            {
                "origin": dates[index].isoformat(),
                "endpoint": dates[end].isoformat(),
                "outcome_source": (
                    "published_bgs_tri"
                    if dates[index].isoformat() >= "1998-11-30"
                    else "aggregate_reconstruction_including_splice_boundary"
                ),
                "nominal_total_return": nominal_values[end] / nominal_values[index] - 1.0,
                "nominal_real_return": (nominal_values[end] / nominal_values[index]) / (rpi_values[end] / rpi_values[index]) - 1.0,
                "linker_total_return": linker_values[end] / linker_values[index] - 1.0,
                "linker_real_return": (linker_values[end] / linker_values[index]) / (rpi_values[end] / rpi_values[index]) - 1.0,
                "cash_total_return": cash_values[end] / cash_values[index] - 1.0,
                "cash_real_return": (cash_values[end] / cash_values[index]) / (rpi_values[end] / rpi_values[index]) - 1.0,
            }
        )
    evaluation_rows = rows[WARMUP_QUARTERS:]
    power = estimate_power_curve(
        blocks=len(evaluation_rows),
        standardized_effects=(0.25, 0.50, 0.75),
        trials=TRIALS,
        seed=POWER_SEED,
        distribution="ar1_rho_0_75",
    )

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix="uk-quarterly-", dir=OUTPUT.parent))
    try:
        csv_path = temp / "uk-quarterly-total-returns.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        csv_path.chmod(0o600)
        if OUTPUT.exists():
            raise FileExistsError(f"governed output already exists: {OUTPUT}")
        os.replace(temp, OUTPUT)
    except Exception:
        if temp.exists() and not any(temp.iterdir()):
            temp.rmdir()
        raise

    output_path = OUTPUT / "uk-quarterly-total-returns.csv"
    receipt = {
        "schema_version": "1.0",
        "artifact": "v15_program_a_uk_quarterly_reconstruction_result_v5",
        "status": "AGGREGATE_HYBRID_RECONSTRUCTION_APPROVED_FOR_ONE_FALSIFICATION",
        "authority": {
            "forecast_construction": False,
            "forecast_scoring": False,
            "candidate_admission": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
        "source_receipt_sha256": sha256(SOURCE_RECEIPT.read_bytes()),
        "source_workbook_sha256": sha256(workbook.read_bytes()),
        "rpi_receipt_sha256": sha256(RPI_RECEIPT.read_bytes()),
        "rpi_source_sha256": sha256(rpi_path.read_bytes()),
        "method": "before November 1998, monthly gross return is approximated as current aggregate price index divided by prior aggregate price index less the current-month ex-dividend adjustment; from November 1998 onward the published total-return indices replace the approximation; quarterly returns compound three consecutive months and all scoring outcomes are deflated by ONS CDKO RPI",
        "semantic_basis": {
            "ftse_ground_rules": "FTSE Actuaries UK Gilts Index Series v6.0, February 2026, rules 5.3, 8.6 and 8.7",
            "ftse_ground_rules_url": "https://www.lseg.com/content/dam/ftse-russell/en_us/documents/ground-rules/ftse-actuaries-uk-gilts-index-series-ground-rules.pdf",
            "ftse_ground_rules_sha256": "015e97626e54c0132967f8a58114c0480c12dca572ccad221024c0a11ede0f1b",
            "linker_return_convention": "nominal GBP total return: indexed nominal cash flows and dirty prices enter the common total-return formula; real yield is a separate analytic",
            "cross_sleeve_scoring_convention": "local real GBP after common ONS RPI deflation",
        },
        "content_sanity": {
            "nominal_reconstructed_index": numeric_sanity(nominal, unit="reconstructed_total_return_index"),
            "linker_reconstructed_index": numeric_sanity(linker, unit="reconstructed_total_return_index"),
            "cash_total_return_index": numeric_sanity(
                [(cash[key][0], cash[key][1]) for key in months], unit="published_total_return_index"
            ),
            "quarterly_returns": {
                name: return_sanity(
                    [(pd.Timestamp(row["endpoint"]).date(), float(row[name])) for row in rows],
                    unit="three_month_return",
                )
                for name in (
                    "nominal_total_return",
                    "nominal_real_return",
                    "linker_total_return",
                    "linker_real_return",
                    "cash_total_return",
                    "cash_real_return",
                )
            },
        },
        "validation_against_published_post_1998": {
            "nominal": validation(full_dates, reconstructed_nominal_values, nominal_published),
            "linker": validation(full_dates, reconstructed_linker_values, linker_published),
        },
        "geometry": {
            "first_input_month": dates[0].isoformat(),
            "last_input_month": dates[-1].isoformat(),
            "first_quarter_origin": rows[0]["origin"],
            "last_quarter_endpoint": rows[-1]["endpoint"],
            "quarterly_blocks": len(rows),
            "warmup_quarters": WARMUP_QUARTERS,
            "evaluation_blocks": len(evaluation_rows),
        },
        "power": {
            "distribution": power.distribution,
            "alpha": power.alpha,
            "trials": power.trials,
            "seed": POWER_SEED,
            "power_by_standardized_effect": power.power_by_standardized_effect,
            "mde_80": power.mde_80,
            "monte_carlo_standard_error_max": power.monte_carlo_standard_error_max,
        },
        "private_output": str(output_path.relative_to(ROOT)),
        "private_output_sha256": sha256(output_path.read_bytes()),
        "limitations": [
            "The pre-November-1998 chain is reconstruction-grade rather than a vendor-published total-return index.",
            "The pre-November-1998 chain uses aggregate month-end price and ex-dividend fields, not a security-level daily reconstruction.",
            "The BGS database records possible historical transcription and later-correction risk.",
            "ONS CDKO is current-vintage long-run RPI and used only as an ex-post outcome deflator, never as a predictor.",
            "ONS labels the long-run RPI table as non-accredited official statistics.",
            "Quarterly forecast scoring does not authorize quarterly portfolio turnover.",
        ],
        "next_gate": "Freeze one low-dimensional candidate and inference contract before any forecast-score calculation. Strict raw-source admission still requires security-level reconstruction.",
    }
    with RECEIPT.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": receipt["status"], "geometry": receipt["geometry"], "power": receipt["power"]}, sort_keys=True))


if __name__ == "__main__":
    main()
