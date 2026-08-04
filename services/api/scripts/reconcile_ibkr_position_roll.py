"""Reconcile inception activity to successive IBKR security position snapshots."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import pathlib
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Mapping
from xml.etree import ElementTree as ET


def _number(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _roll_metrics(
    start: Mapping[str, float],
    delta: Mapping[str, float],
    end: Mapping[str, float],
    tolerance: float = 1e-8,
) -> dict[str, Any]:
    residuals = [
        _number(start.get(key)) + _number(delta.get(key)) - _number(end.get(key))
        for key in set(start) | set(delta) | set(end)
    ]
    return {
        "identity_count": len(set(start) | set(delta) | set(end)),
        "mismatch_count": sum(abs(value) > tolerance for value in residuals),
        "max_abs_quantity_residual": round(max(map(abs, residuals), default=0.0), 8),
    }


def _annual_positions(data: bytes) -> dict[str, float]:
    headers: list[str] = []
    positions: dict[str, float] = defaultdict(float)
    for row in csv.reader(data.decode("utf-8-sig").splitlines()):
        if len(row) < 2 or row[0] != "Open Positions":
            continue
        if row[1] == "Header":
            headers = row[2:]
        elif row[1] == "Data" and headers:
            item = dict(zip(headers, row[2:]))
            symbol = str(item.get("Symbol") or "").upper().strip()
            if symbol and item.get("Asset Category") != "Forex":
                positions[symbol] += _number(str(item.get("Quantity") or "").replace(",", ""))
    return dict(positions)


def build_position_roll(
    private_root: pathlib.Path,
    reconciliation_path: pathlib.Path,
    ledger_lineage_path: pathlib.Path,
) -> dict[str, Any]:
    reconciliation_data = reconciliation_path.read_bytes()
    reconciliation = json.loads(reconciliation_data.decode("utf-8"))
    lineage_data = ledger_lineage_path.read_bytes()
    lineage = json.loads(lineage_data.decode("utf-8"))
    ledger_path = private_root / "canonical-ledger/activity-ledger.csv"
    if hashlib.sha256(ledger_path.read_bytes()).hexdigest() != lineage.get("ledger_sha256"):
        raise ValueError("canonical ledger lineage hash mismatch")
    if reconciliation.get("cash", {}).get("status") != "reconciled":
        raise ValueError("cash reconciliation must be complete before position roll")
    if reconciliation.get("transactions_and_activity", {}).get("status") != "canonical_ledger_materialized":
        raise ValueError("canonical ledger must be materialized before position roll")

    source_root = private_root / "ibkr-flex"
    manifest = json.loads((source_root / "download-manifest.json").read_text(encoding="utf-8"))
    archive_data = (private_root / "archive/ibkr-activity-2021.csv").read_bytes()
    previous_by_conid: dict[str, float] | None = None
    annual_by_symbol = _annual_positions(archive_data)
    partition_results: list[dict[str, Any]] = []
    activity_counts = {"trade": 0, "corporate_action": 0}

    for index, partition in enumerate(manifest["partitions"]):
        path = source_root / partition["filename"]
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != partition["sha256"]:
            raise ValueError("IBKR Flex source hash mismatch")
        delta_by_conid: dict[str, float] = defaultdict(float)
        end_by_conid: dict[str, float] = defaultdict(float)
        delta_by_symbol: dict[str, float] = defaultdict(float)
        end_by_symbol: dict[str, float] = defaultdict(float)
        for _event, element in ET.iterparse(path, events=("end",)):
            tag = element.tag.rsplit("}", 1)[-1]
            attributes = element.attrib
            asset = attributes.get("assetCategory")
            conid = str(attributes.get("conid") or "")
            symbol = str(attributes.get("symbol") or "").upper().strip()
            if tag in {"Trade", "CorporateAction"} and asset != "CASH":
                quantity = _number(attributes.get("quantity"))
                delta_by_conid[conid] += quantity
                delta_by_symbol[symbol] += quantity
                activity_counts["trade" if tag == "Trade" else "corporate_action"] += 1
            elif tag == "OpenPosition" and asset != "CASH":
                quantity = _number(attributes.get("position"))
                end_by_conid[conid] += quantity
                end_by_symbol[symbol] += quantity
            element.clear()
        if index == 0:
            metrics = _roll_metrics(annual_by_symbol, delta_by_symbol, end_by_symbol)
            identity_basis = "broker_symbol_for_archive_bridge"
        else:
            metrics = _roll_metrics(previous_by_conid or {}, delta_by_conid, end_by_conid)
            identity_basis = "ibkr_contract_id"
        partition_results.append({
            "period_start": partition["requested_start"],
            "period_end": partition["requested_end"],
            "identity_basis": identity_basis,
            **metrics,
        })
        previous_by_conid = dict(end_by_conid)

    mismatch_count = sum(item["mismatch_count"] for item in partition_results)
    return {
        "schema_version": "1.0",
        "artifact": "stage_1_ibkr_activity_position_roll",
        "owner_profile_id": reconciliation.get("owner_profile_id"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "coverage_start": lineage.get("coverage_start"),
        "coverage_end": lineage.get("coverage_end"),
        "status": "reconciled_from_archive_closing_snapshot" if mismatch_count == 0 else "blocked",
        "position_roll_start": "2021-12-31",
        "archive_inception_activity_used_as_broker_closing_anchor": True,
        "partition_roll_count": len(partition_results),
        "partition_mismatch_count": sum(item["mismatch_count"] > 0 for item in partition_results),
        "identity_mismatch_count": mismatch_count,
        "max_abs_quantity_residual": round(
            max((item["max_abs_quantity_residual"] for item in partition_results), default=0.0), 8
        ),
        "partition_results": partition_results,
        "activity_counts": activity_counts,
        "cash_activity_reconciled_separately": True,
        "dependencies": {
            "stage1_reconciliation_sha256": hashlib.sha256(reconciliation_data).hexdigest(),
            "ledger_lineage_sha256": hashlib.sha256(lineage_data).hexdigest(),
            "canonical_ledger_sha256": lineage.get("ledger_sha256"),
        },
        "controls": {
            "read_only": True,
            "database_mutation_performed": False,
            "orders_created": False,
            "raw_records_included": False,
            "account_ids_included": False,
            "symbols_included": False,
            "trade_execution_authorized": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconcile IBKR activity to position snapshots")
    parser.add_argument("--private-root", type=pathlib.Path, required=True)
    parser.add_argument("--reconciliation", type=pathlib.Path, required=True)
    parser.add_argument("--ledger-lineage", type=pathlib.Path, required=True)
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    args = parser.parse_args()
    result = build_position_roll(
        args.private_root, args.reconciliation, args.ledger_lineage
    )
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": result["status"],
        "partition_roll_count": result["partition_roll_count"],
        "identity_mismatch_count": result["identity_mismatch_count"],
        "max_abs_quantity_residual": result["max_abs_quantity_residual"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
