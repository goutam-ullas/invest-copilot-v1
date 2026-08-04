"""Materialize a private canonical activity ledger from broker-native evidence."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import pathlib
import sys
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Mapping
from xml.etree import ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


LEDGER_FIELDS = (
    "event_id", "event_date", "event_category", "event_subtype", "currency",
    "cash_amount", "proceeds", "commission", "quantity", "account_id",
    "symbol", "conid", "source_section", "source_period",
)

CASH_CATEGORY = {
    "Withholding Tax": "tax",
    "Dividends": "income",
    "Other Fees": "fee",
    "Deposits/Withdrawals": "capital_flow",
    "Broker Interest Received": "income",
}
ANNUAL_CATEGORY = {
    "Trades": "trade",
    "Deposits & Withdrawals": "capital_flow",
    "Dividends": "income",
    "Fees": "fee",
    "Withholding Tax": "tax",
    "Corporate Actions": "corporate_action",
    "Transfers": "transfer",
}


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _value(row: Mapping[str, Any], *names: str) -> str:
    return next((str(row[name]).strip() for name in names if row.get(name) not in (None, "")), "")


def _online_event(tag: str, row: Mapping[str, str], period: str) -> dict[str, str]:
    if tag == "Trade":
        event_id = _value(row, "tradeID")
        category = "trade"
        subtype = _value(row, "transactionType", "buySell")
        cash_amount = _value(row, "netCash")
        proceeds = _value(row, "proceeds")
        commission = _value(row, "ibCommission")
        event_date = _value(row, "tradeDate", "reportDate", "dateTime")
    elif tag == "CashTransaction":
        event_id = _value(row, "transactionID")
        subtype = _value(row, "type")
        category = CASH_CATEGORY.get(subtype, "other_cash")
        cash_amount = _value(row, "amount")
        proceeds = commission = ""
        event_date = _value(row, "reportDate", "dateTime")
    elif tag == "CorporateAction":
        event_id = _value(row, "transactionID")
        category = "corporate_action"
        subtype = _value(row, "type")
        cash_amount = _value(row, "amount")
        proceeds = _value(row, "proceeds")
        commission = ""
        event_date = _value(row, "reportDate", "dateTime")
    else:
        raise ValueError(f"unsupported online ledger tag: {tag}")
    return {
        "event_id": f"{tag}:{event_id}",
        "event_date": event_date,
        "event_category": category,
        "event_subtype": subtype,
        "currency": _value(row, "currency"),
        "cash_amount": cash_amount,
        "proceeds": proceeds,
        "commission": commission,
        "quantity": _value(row, "quantity"),
        "account_id": _value(row, "accountId"),
        "symbol": _value(row, "symbol"),
        "conid": _value(row, "conid"),
        "source_section": tag,
        "source_period": period,
    }


def _annual_events(data: bytes, source_digest: str) -> list[dict[str, str]]:
    headers: dict[str, list[str]] = {}
    events: list[dict[str, str]] = []
    for index, row in enumerate(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""))):
        if len(row) < 2:
            continue
        section, kind = row[0], row[1]
        if kind == "Header":
            headers[section] = row[2:]
            continue
        if kind != "Data" or section not in ANNUAL_CATEGORY:
            continue
        values = row[2:]
        fields = headers.get(section, [])
        account_index = next((i for i, name in enumerate(fields) if name == "Account"), None)
        if account_index is None or account_index >= len(values) or not values[account_index].strip():
            continue
        item = {name: values[i] for i, name in enumerate(fields) if name and i < len(values)}
        event_date = _value(item, "Date/Time", "Date", "Settle Date", "Report Date")
        amount = _value(item, "Amount", "Cash Amount")
        commission = _value(item, "Comm in EUR")
        events.append({
            "event_id": f"Annual:{source_digest[:16]}:{index}",
            "event_date": event_date,
            "event_category": ANNUAL_CATEGORY[section],
            "event_subtype": _value(item, "Type", "Direction", "Subtitle", "Asset Category"),
            "currency": _value(item, "Currency"),
            "cash_amount": amount,
            "proceeds": _value(item, "Proceeds"),
            "commission": commission,
            "quantity": _value(item, "Quantity", "Qty"),
            "account_id": values[account_index].strip(),
            "symbol": _value(item, "Symbol"),
            "conid": "",
            "source_section": section,
            "source_period": "2021",
        })
    return events


def _secure_write(path: pathlib.Path, data: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    descriptor = os.open(
        path,
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    try:
        written = 0
        while written < len(data):
            written += os.write(descriptor, data[written:])
        os.fchmod(descriptor, 0o600)
    finally:
        os.close(descriptor)


def materialize_ledger(private_root: pathlib.Path) -> tuple[bytes, dict[str, Any]]:
    source_root = private_root / "ibkr-flex"
    source_manifest = json.loads((source_root / "download-manifest.json").read_text())
    events: list[dict[str, str]] = []
    for partition in source_manifest["partitions"]:
        path = source_root / partition["filename"]
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != partition["sha256"]:
            raise ValueError("IBKR Flex source hash mismatch")
        period = f"{partition['requested_start']}:{partition['requested_end']}"
        for _event, element in ET.iterparse(path, events=("end",)):
            tag = _local_name(element.tag)
            if tag in {"Trade", "CashTransaction", "CorporateAction"}:
                event = _online_event(tag, element.attrib, period)
                if not event["event_id"].split(":", 1)[1]:
                    raise ValueError(f"broker identifier missing for {tag}")
                events.append(event)
            element.clear()
    annual_path = private_root / "archive/ibkr-activity-2021.csv"
    annual_data = annual_path.read_bytes()
    annual_digest = hashlib.sha256(annual_data).hexdigest()
    events.extend(_annual_events(annual_data, annual_digest))
    identifiers = [event["event_id"] for event in events]
    duplicates = [identifier for identifier, count in Counter(identifiers).items() if count > 1]
    if duplicates:
        raise ValueError("canonical ledger event identifiers are not unique")
    events.sort(key=lambda event: (event["event_date"], event["event_id"]))
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=LEDGER_FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(events)
    ledger_bytes = buffer.getvalue().encode("utf-8")
    category_counts = Counter(event["event_category"] for event in events)
    source_counts = Counter(event["source_section"] for event in events)
    lineage = {
        "schema_version": "1.0",
        "artifact": "stage_1_canonical_broker_ledger_lineage",
        "owner_profile_id": source_manifest.get("owner_profile_id"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "coverage_start": "2021-01-08",
        "coverage_end": source_manifest.get("requested_end"),
        "ledger_sha256": hashlib.sha256(ledger_bytes).hexdigest(),
        "ledger_row_count": len(events),
        "unique_event_id_count": len(set(identifiers)),
        "category_counts": dict(sorted(category_counts.items())),
        "source_section_counts": dict(sorted(source_counts.items())),
        "source_partition_count": len(source_manifest["partitions"]),
        "archive_source_sha256": annual_digest,
        "read_only": True,
        "database_mutation_performed": False,
        "orders_created": False,
        "raw_records_included": False,
        "account_ids_included": False,
        "symbols_included": False,
        "trade_execution_authorized": False,
    }
    return ledger_bytes, lineage


def main() -> int:
    parser = argparse.ArgumentParser(description="Materialize private canonical IBKR ledger")
    parser.add_argument("--private-root", type=pathlib.Path, required=True)
    parser.add_argument("--lineage-out", type=pathlib.Path, required=True)
    args = parser.parse_args()
    ledger_bytes, lineage = materialize_ledger(args.private_root)
    ledger_path = args.private_root / "canonical-ledger/activity-ledger.csv"
    _secure_write(ledger_path, ledger_bytes)
    private_lineage = args.private_root / "canonical-ledger/ledger-lineage.json"
    rendered = (json.dumps(lineage, indent=2, sort_keys=True) + "\n").encode()
    _secure_write(private_lineage, rendered)
    args.lineage_out.parent.mkdir(parents=True, exist_ok=True)
    args.lineage_out.write_bytes(rendered)
    print(json.dumps({
        "ledger_row_count": lineage["ledger_row_count"],
        "unique_event_id_count": lineage["unique_event_id_count"],
        "category_counts": lineage["category_counts"],
        "private_ledger_mode": oct(ledger_path.stat().st_mode & 0o777),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
