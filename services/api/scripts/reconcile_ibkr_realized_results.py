"""Reconcile archived and online IBKR realized results in EUR."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import pathlib
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping

import requests
from dotenv import load_dotenv


FRED_SERIES_ID = "DEXUSEU"


def _number(value: Any) -> float:
    try:
        return float(str(value or "0").replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def _rate_on_or_before(rates: Mapping[date, float], target: date) -> float:
    for offset in range(8):
        value = rates.get(target - timedelta(days=offset))
        if value and value > 0:
            return value
    raise ValueError(f"no reference FX rate on or before {target.isoformat()}")


def _fred_rates(start: str, end: str) -> tuple[dict[date, float], str]:
    load_dotenv(pathlib.Path(__file__).resolve().parents[2] / ".env")
    api_key = os.getenv("FRED_API_KEY")
    if not api_key:
        raise ValueError("FRED_API_KEY is required")
    response = requests.get(
        "https://api.stlouisfed.org/fred/series/observations",
        params={
            "series_id": FRED_SERIES_ID,
            "api_key": api_key,
            "file_type": "json",
            "observation_start": start,
            "observation_end": end,
        },
        timeout=30,
    )
    response.raise_for_status()
    observations = response.json().get("observations", [])
    rates = {
        datetime.strptime(item["date"], "%Y-%m-%d").date(): float(item["value"])
        for item in observations if item.get("value") not in {None, "."}
    }
    public_payload = json.dumps(
        sorted((key.isoformat(), value) for key, value in rates.items()),
        separators=(",", ":"),
    ).encode()
    return rates, hashlib.sha256(public_payload).hexdigest()


def _archive_realized(data: bytes, rates: Mapping[date, float]) -> dict[str, Any]:
    headers: dict[str, list[str]] = {}
    converted_realized = 0.0
    converted_commissions = 0.0
    realized_trade_count = 0
    realized_trade_with_basis_count = 0
    summary_realized = 0.0
    summary_security_count = 0
    summary_with_holding_buckets_count = 0
    for row in csv.reader(data.decode("utf-8-sig").splitlines()):
        if len(row) < 2:
            continue
        section, kind = row[:2]
        if kind == "Header":
            headers[section] = row[2:]
            continue
        if kind != "Data" or section not in headers:
            continue
        item = dict(zip(headers[section], row[2:]))
        if section == "Trades" and item.get("Asset Category") == "Stocks":
            trade_date = datetime.strptime(
                str(item.get("Date/Time")).split(",", 1)[0], "%Y-%m-%d"
            ).date()
            usd_per_eur = _rate_on_or_before(rates, trade_date)
            realized = _number(item.get("Realized P/L"))
            converted_commissions += _number(item.get("Comm/Fee")) / usd_per_eur
            if realized:
                converted_realized += realized / usd_per_eur
                realized_trade_count += 1
                realized_trade_with_basis_count += bool(str(item.get("Basis") or "").strip())
        elif (
            section == "Realized & Unrealized Performance Summary"
            and item.get("Asset Category") == "Stocks"
            and item.get("Symbol")
        ):
            summary_security_count += 1
            summary_realized += _number(item.get("Realized Total"))
            summary_with_holding_buckets_count += all(
                field in item for field in (
                    "Realized S/T Profit", "Realized S/T Loss",
                    "Realized L/T Profit", "Realized L/T Loss",
                )
            )
    difference = converted_realized - summary_realized
    tolerance = max(1.0, abs(summary_realized) * 0.0005)
    return {
        "realized_trade_count": realized_trade_count,
        "realized_trade_with_basis_count": realized_trade_with_basis_count,
        "summary_security_count": summary_security_count,
        "summary_with_holding_period_buckets_count": summary_with_holding_buckets_count,
        "fred_converted_realized_eur": round(converted_realized, 2),
        "broker_summary_realized_eur": round(summary_realized, 2),
        "difference_eur": round(difference, 2),
        "tolerance_eur": round(tolerance, 2),
        "within_tolerance": abs(difference) <= tolerance,
        "fred_converted_commissions_eur": round(converted_commissions, 2),
    }


def build_realized_reconciliation(
    private_root: pathlib.Path,
    reconciliation_path: pathlib.Path,
) -> dict[str, Any]:
    reconciliation_data = reconciliation_path.read_bytes()
    reconciliation = json.loads(reconciliation_data.decode("utf-8"))
    online = reconciliation.get("tax_lots_and_realized_results", {})
    if online.get("online_security_realized_max_abs_difference_eur") != 0.0:
        raise ValueError("online security realized results are not reconciled")
    archive_path = private_root / "archive/ibkr-activity-2021.csv"
    archive_data = archive_path.read_bytes()
    rates, rates_digest = _fred_rates("2020-12-20", "2021-12-31")
    archive = _archive_realized(archive_data, rates)
    complete = bool(
        archive["within_tolerance"]
        and archive["realized_trade_count"]
        == archive["realized_trade_with_basis_count"]
        and archive["summary_security_count"]
        == archive["summary_with_holding_period_buckets_count"]
    )
    return {
        "schema_version": "1.0",
        "artifact": "stage_1_ibkr_realized_results_reconciliation",
        "owner_profile_id": reconciliation.get("owner_profile_id"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "coverage_start": "2021-01-08",
        "coverage_end": reconciliation.get("statement_end_date"),
        "status": "reconciled" if complete else "blocked",
        "archive_2021": archive,
        "online_2022_current": {
            "status": "reconciled",
            "security_realized_max_abs_difference_eur": online.get(
                "online_security_realized_max_abs_difference_eur"
            ),
            "current_open_lot_count": online.get("current_open_lot_count"),
            "current_lots_with_cost_basis_count": online.get(
                "current_lots_with_cost_basis_count"
            ),
            "current_lots_with_open_date_count": online.get(
                "current_lots_with_open_date_count"
            ),
        },
        "fx_reference": {
            "provider": "Federal Reserve Bank of St. Louis FRED",
            "series_id": FRED_SERIES_ID,
            "units": "USD_per_EUR",
            "observation_count": len(rates),
            "observation_set_sha256": rates_digest,
            "weekend_policy": "latest_observation_on_or_before_trade_date",
        },
        "dependencies": {
            "stage1_reconciliation_sha256": hashlib.sha256(reconciliation_data).hexdigest(),
            "archive_source_sha256": hashlib.sha256(archive_data).hexdigest(),
        },
        "controls": {
            "read_only": True,
            "database_mutation_performed": False,
            "orders_created": False,
            "raw_records_included": False,
            "account_ids_included": False,
            "symbols_included": False,
            "trade_execution_authorized": False,
            "qualified_tax_review_required": True,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconcile IBKR realized results")
    parser.add_argument("--private-root", type=pathlib.Path, required=True)
    parser.add_argument("--reconciliation", type=pathlib.Path, required=True)
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    args = parser.parse_args()
    result = build_realized_reconciliation(args.private_root, args.reconciliation)
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": result["status"],
        "archive_difference_eur": result["archive_2021"]["difference_eur"],
        "archive_tolerance_eur": result["archive_2021"]["tolerance_eur"],
        "online_difference_eur": result["online_2022_current"]["security_realized_max_abs_difference_eur"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
