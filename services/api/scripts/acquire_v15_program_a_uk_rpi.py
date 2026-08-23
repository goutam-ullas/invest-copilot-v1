#!/usr/bin/env python3
"""Acquire the official ONS CHAW RPI outcome deflator for Program A."""

from __future__ import annotations

import csv
from datetime import date
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from urllib.request import Request, urlopen

import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v15_uk_raw_source import numeric_sanity, parse_ons_month  # noqa: E402


CHAW_URL = "https://www.ons.gov.uk/generator?format=csv&uri=/economy/inflationandpriceindices/timeseries/chaw/mm23"
WORKBOOK_URL = "https://www.ons.gov.uk/file?uri=/economy/inflationandpriceindices/datasets/consumerpriceinflation/current/consumerpriceinflationdetailedreferencetables.xlsx"
OUTPUT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v15-program-a-uk-rpi-v2"
RECEIPT = ROOT / "docs/fund/v15-program-a-uk-rpi-acquisition-receipt-v2-2026-08-22.json"


def sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def parse_chaw(body: bytes) -> tuple[dict[str, str], list[tuple[date, float]]]:
    rows = list(csv.reader(io.StringIO(body.decode("utf-8-sig"))))
    metadata = {row[0]: row[1] for row in rows[:8] if len(row) >= 2}
    observations = []
    for row in rows[8:]:
        if len(row) < 2:
            continue
        try:
            when = parse_ons_month(row[0])
            value = float(row[1])
        except ValueError:
            continue
        observations.append((when, value))
    if metadata.get("CDID") != "CHAW" or metadata.get("Source dataset ID") != "MM23":
        raise ValueError("unexpected ONS series identity")
    if len(observations) < 400:
        raise ValueError("ONS CHAW monthly history is unexpectedly short")
    if any(right != left + 1 for left, right in zip(
        [d.year * 12 + d.month for d, _ in observations],
        [d.year * 12 + d.month for d, _ in observations][1:],
    )):
        raise ValueError("ONS CHAW monthly observations are not consecutive")
    return metadata, observations


def parse_cdko(body: bytes) -> list[tuple[date, float]]:
    frame = pd.read_excel(io.BytesIO(body), sheet_name="Table 33", header=None)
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
    observations = []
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
            observations.append((date(year, month, 1), value))
    if len(observations) < 900 or observations[0][0] > date(1947, 7, 1):
        raise ValueError("ONS CDKO long-run monthly history is unexpectedly short")
    indexes = [when.year * 12 + when.month for when, _ in observations]
    if any(right != left + 1 for left, right in zip(indexes, indexes[1:])):
        raise ValueError("ONS CDKO monthly observations are not consecutive")
    return observations


def overlap_check(
    chaw: list[tuple[date, float]], cdko: list[tuple[date, float]]
) -> dict[str, float | int]:
    left = {when: value for when, value in chaw}
    right = {when: value for when, value in cdko}
    common = sorted(set(left) & set(right))
    if len(common) < 400:
        raise ValueError("ONS RPI overlap is unexpectedly short")
    errors = []
    for previous, current in zip(common, common[1:]):
        chaw_return = left[current] / left[previous] - 1.0
        cdko_return = right[current] / right[previous] - 1.0
        errors.append((chaw_return - cdko_return) * 10_000)
    absolute = sorted(abs(value) for value in errors)
    return {
        "months": len(common),
        "median_absolute_monthly_return_difference_bp": absolute[len(absolute) // 2],
        "maximum_absolute_monthly_return_difference_bp": max(absolute),
    }


def main() -> None:
    if OUTPUT.exists() or RECEIPT.exists():
        raise FileExistsError("governed RPI output or receipt already exists")
    def fetch(url: str) -> bytes:
        request = Request(url, headers={"User-Agent": "invest-copilot-research/1.0"})
        with urlopen(request, timeout=30) as response:
            return response.read()

    chaw_body = fetch(CHAW_URL)
    workbook_body = fetch(WORKBOOK_URL)
    metadata, chaw = parse_chaw(chaw_body)
    cdko = parse_cdko(workbook_body)

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix="uk-rpi-", dir=OUTPUT.parent))
    try:
        chaw_path = temp / "ons-chaw.csv"
        workbook_path = temp / "ons-consumer-price-inflation-detailed-reference-tables.xlsx"
        chaw_path.write_bytes(chaw_body)
        workbook_path.write_bytes(workbook_body)
        chaw_path.chmod(0o600)
        workbook_path.chmod(0o600)
        os.replace(temp, OUTPUT)
    except Exception:
        if temp.exists() and not any(temp.iterdir()):
            temp.rmdir()
        raise

    chaw_path = OUTPUT / "ons-chaw.csv"
    workbook_path = OUTPUT / "ons-consumer-price-inflation-detailed-reference-tables.xlsx"
    receipt = {
        "schema_version": "1.0",
        "artifact": "v15_program_a_uk_rpi_acquisition_receipt_v2",
        "status": "ACQUIRED_LONG_RUN_OUTCOME_DEFLATOR_ONLY",
        "authority": {
            "predictor_use": False,
            "forecast_construction": False,
            "forecast_scoring": False,
            "candidate_admission": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
        "sources": {
            "modern_series": {
                "provider": "Office for National Statistics",
                "url": CHAW_URL,
                "cdid": metadata["CDID"],
                "dataset": metadata["Source dataset ID"],
                "title": metadata.get("Title"),
                "unit": metadata.get("Unit"),
                "release_date": metadata.get("Release date"),
                "sha256": sha256(chaw_body),
            },
            "long_run_series": {
                "provider": "Office for National Statistics",
                "url": WORKBOOK_URL,
                "table": "Table 33",
                "cdid": "CDKO",
                "title": "Retail Prices Index: Long run series",
                "unit": "January 1974 equals 100",
                "sha256": sha256(workbook_body),
            },
        },
        "content_sanity": {
            "modern_chaw": numeric_sanity(chaw, unit="RPI_index_January_1987_equals_100"),
            "long_run_cdko": numeric_sanity(cdko, unit="RPI_index_January_1974_equals_100"),
            "overlap": overlap_check(chaw, cdko),
        },
        "private_outputs": {
            "modern_chaw": str(chaw_path.relative_to(ROOT)),
            "long_run_workbook": str(workbook_path.relative_to(ROOT)),
        },
        "limitations": [
            "These are the current official history and long-run reference table, not vintage archives.",
            "It is admitted only as an ex-post outcome deflator; predictor use requires a separate lagged vintage rule.",
            "ONS labels the RPI table as non-accredited official statistics.",
        ],
    }
    with RECEIPT.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": receipt["status"], "content_sanity": receipt["content_sanity"]}, sort_keys=True))


if __name__ == "__main__":
    main()
