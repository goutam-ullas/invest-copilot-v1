"""Normalize private IBKR Flex XML into canonical Stage 1 CSV sections.

The output remains inside the ignored owner-private evidence workspace. The
normalizer records source hashes and explicit gaps, but does not claim that an
online-only export is complete since account inception.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import pathlib
import sys
from collections import defaultdict
from datetime import datetime, timezone
from typing import Iterable, Mapping
from xml.etree import ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.account_evidence import (  # noqa: E402
    REQUIRED_COLUMN_GROUPS,
    _safe_relative_parts,
)
from app.fund_policy.owner_config import DEFAULT_OWNER_PROFILE_PATH, load_owner_profile  # noqa: E402
from scripts.fetch_ibkr_flex_history import _owner_output_dir  # noqa: E402


TAG_TO_SECTION = {
    "AccountInformation": "account_information",
    "EquitySummaryByReportDateInBase": "nav_summary",
    "CashReportCurrency": "cash_report",
    "StatementOfFundsLine": "statement_of_funds",
    "OpenPosition": "open_positions_lots",
    "Trade": "trades",
    "CashTransaction": "cash_transactions",
    "CorporateAction": "corporate_actions",
    "Transfer": "transfers",
    "FIFOPerformanceSummaryUnderlying": "realized_performance",
    "ConversionRate": "fx_rates",
    "InterestAccrualsCurrency": "interest_accruals",
    "OpenDividendAccrual": "open_dividend_accruals",
    "UnbookedTrade": "unbooked_trades",
    "UnsettledTransfer": "unsettled_transfers",
}

EMPTY_CONTAINER_TO_SECTION = {
    "Transfers": "transfers",
    "UnbookedTrades": "unbooked_trades",
    "UnsettledTransfers": "unsettled_transfers",
}

FIELD_ALIASES = {
    "assetclass": ("assetCategory",),
    "quantity": ("quantity", "position"),
    "accruedinterest": ("accruedInt",),
    "brokerinterestpaidandreceived": ("brokerInterest",),
    "bondinterestpaidandreceived": ("bondInterest",),
    "costbasis": ("costBasis", "cost"),
    "realizedpl": ("fifoPnlRealized",),
    "realizedshorttermprofit": ("realizedSTProfit",),
    "realizedshorttermloss": ("realizedSTLoss",),
    "realizedlongtermprofit": ("realizedLTProfit",),
    "realizedlongtermloss": ("realizedLTLoss",),
    "activitydescription": ("activityDescription", "description"),
    "datetime": ("dateTime", "reportDate"),
    "interestaccrual": ("interestAccrued",),
    "targetsettlement": ("targetSettlement",),
    "settledate": ("settleDate",),
    "cashtransfer": ("cashTransfer", "amount"),
    "transactionid": ("transactionID", "actionID"),
    "tradeid": ("tradeID",),
    "conid": ("conid", "underlyingConid"),
    "securityid": ("securityID", "isin"),
    "reportdate": ("reportDate", "toDate"),
}


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _canonical_headers(section: str) -> list[str]:
    return [alternatives[0] for alternatives in REQUIRED_COLUMN_GROUPS[section]]


def _source_names(header: str) -> tuple[str, ...]:
    aliases = FIELD_ALIASES.get(header, ())
    camel = header[:1].lower() + header[1:]
    return tuple(dict.fromkeys((*aliases, camel, header)))


def _normalize_row(attributes: Mapping[str, str], section: str) -> dict[str, str]:
    lowered = {name.lower(): value for name, value in attributes.items()}
    row: dict[str, str] = {}
    for header in _canonical_headers(section):
        row[header] = next(
            (
                str(lowered[name.lower()])
                for name in _source_names(header)
                if lowered.get(name.lower()) not in (None, "")
            ),
            "",
        )
    return row


def _secure_write(path: pathlib.Path, data: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb", closefd=False) as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.fchmod(descriptor, 0o600)
    finally:
        os.close(descriptor)


def _render_csv(headers: list[str], rows: Iterable[Mapping[str, str]]) -> bytes:
    import io

    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=headers, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _is_unavailable_fx_rate(row: Mapping[str, str]) -> bool:
    try:
        return float(row.get("rate") or "") <= 0
    except ValueError:
        return False


def normalize_flex_archive(source_dir: pathlib.Path, output_dir: pathlib.Path) -> dict:
    manifest = json.loads((source_dir / "download-manifest.json").read_text(encoding="utf-8"))
    rows: dict[str, list[dict[str, str]]] = defaultdict(list)
    source_fields: dict[str, set[str]] = defaultdict(set)
    container_counts: dict[str, int] = defaultdict(int)
    sources: list[dict[str, object]] = []
    no_activity_sources: list[dict[str, str]] = []

    for item in manifest.get("partitions", []):
        parts = _safe_relative_parts(item.get("filename"))
        if parts is None or len(parts) != 1:
            raise ValueError("unsafe source filename")
        path = source_dir / parts[0]
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != item.get("sha256"):
            raise ValueError(f"source hash mismatch: {path.name}")
        sources.append({
            "requested_start": item.get("requested_start"),
            "requested_end": item.get("requested_end"),
            "sha256": digest,
            "bytes": len(data),
        })
        no_activity_sources.append({
            "path": f"{source_dir.name}/{path.name}",
            "sha256": digest,
        })
        for _event, element in ET.iterparse(path, events=("end",)):
            tag = _local_name(element.tag)
            section = TAG_TO_SECTION.get(tag)
            if section:
                source_fields[section].update(name.lower() for name in element.attrib)
                rows[section].append(_normalize_row(element.attrib, section))
            if tag in EMPTY_CONTAINER_TO_SECTION:
                container_counts[EMPTY_CONTAINER_TO_SECTION[tag]] += 1
            element.clear()

    files = []
    missing_fields: dict[str, list[str]] = {}
    empty_sections: list[str] = []
    filtered_row_counts: dict[str, int] = {}
    base_currencies = {
        row.get("currency", "") for row in rows["account_information"]
        if row.get("currency")
    }
    base_currency = next(iter(base_currencies)) if len(base_currencies) == 1 else None
    for section in sorted(REQUIRED_COLUMN_GROUPS):
        headers = _canonical_headers(section)
        section_rows = rows[section]
        if base_currency and section in {"cash_report", "interest_accruals"}:
            section_rows = [
                {**row, "currency": base_currency}
                if row.get("currency") == "BASE_SUMMARY" else row
                for row in section_rows
            ]
        if section == "fx_rates":
            before = len(section_rows)
            section_rows = [
                row for row in section_rows
                if not _is_unavailable_fx_rate(row)
            ]
            filtered_row_counts[section] = before - len(section_rows)
        if section == "realized_performance":
            before = len(section_rows)
            section_rows = [
                row for row in section_rows
                if row.get("assetclass") and row.get("symbol") and row.get("conid")
            ]
            filtered_row_counts[section] = before - len(section_rows)
        unique_rows = list(
            dict.fromkeys(tuple(row[name] for name in headers) for row in section_rows)
        )
        rendered_rows = [dict(zip(headers, values)) for values in unique_rows]
        data = _render_csv(headers, rendered_rows)
        target = output_dir / f"{section}.csv"
        _secure_write(target, data)
        absent = [
            header for header in headers
            if rendered_rows and not any(
                name.lower() in source_fields[section] for name in _source_names(header)
            )
        ]
        if absent:
            missing_fields[section] = absent
        if not rendered_rows:
            empty_sections.append(section)
        files.append({
            "section": section,
            "path": target.name,
            "sha256": hashlib.sha256(data).hexdigest(),
            "row_count": len(rendered_rows),
        })

    archive_gap = manifest.get("archive_gap")
    blockers = []
    if archive_gap:
        blockers.append("archive_statement_required_for_account_inception_gap")
    unproven_empty_sections = [
        section for section in empty_sections
        if section not in EMPTY_CONTAINER_TO_SECTION.values()
        or container_counts[section] != len(sources)
    ]
    if unproven_empty_sections:
        blockers.append("broker_native_no_activity_evidence_incomplete")
    if missing_fields:
        blockers.append("required_ibkr_fields_missing_from_online_export")
    result = {
        "schema_version": "1.0",
        "artifact_type": "ibkr_flex_normalization_lineage",
        "owner_profile_id": manifest.get("owner_profile_id"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_manifest_sha256": hashlib.sha256(
            (source_dir / "download-manifest.json").read_bytes()
        ).hexdigest(),
        "sources": sources,
        "coverage_start": manifest.get("requested_start"),
        "coverage_end": manifest.get("requested_end"),
        "archive_gap": archive_gap,
        "files": files,
        "empty_sections": empty_sections,
        "unproven_empty_sections": unproven_empty_sections,
        "broker_section_container_counts": dict(sorted(container_counts.items())),
        "broker_native_no_activity_evidence": [
            {
                "section": section,
                "container_tag": next(
                    tag for tag, mapped in EMPTY_CONTAINER_TO_SECTION.items()
                    if mapped == section
                ),
                "row_tag": next(
                    tag for tag, mapped in TAG_TO_SECTION.items()
                    if mapped == section
                ),
                "coverage_start": manifest.get("requested_start"),
                "coverage_end": manifest.get("requested_end"),
                "sources": no_activity_sources,
            }
            for section in empty_sections
            if section in EMPTY_CONTAINER_TO_SECTION.values()
        ],
        "missing_required_fields": missing_fields,
        "filtered_noncanonical_row_counts": {
            section: count for section, count in sorted(filtered_row_counts.items()) if count
        },
        "normalization_complete": not blockers,
        "stage1_acceptance_complete": False,
        "blockers": blockers,
        "raw_records_included": False,
        "account_ids_included": False,
        "trade_execution_authorized": False,
    }
    rendered = (json.dumps(result, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _secure_write(output_dir / "normalization-lineage.json", rendered)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Normalize private IBKR Flex evidence")
    parser.add_argument("--owner-config", type=pathlib.Path, default=DEFAULT_OWNER_PROFILE_PATH)
    args = parser.parse_args()
    profile = load_owner_profile(args.owner_config)
    source = _owner_output_dir(profile.profile_id)
    output = source.parent / "normalized-online"
    result = normalize_flex_archive(source, output)
    print(json.dumps({
        "output_dir": str(output),
        "section_count": len(result["files"]),
        "normalization_complete": result["normalization_complete"],
        "blockers": result["blockers"],
        "empty_sections": result["empty_sections"],
    }, indent=2))
    return 0 if result["normalization_complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
