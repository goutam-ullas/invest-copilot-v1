"""Bounded, fail-closed intake validation for private Stage 1 broker evidence.

Intake validation proves file identity, schema, account scope, and declared
coverage. It does not prove that statement equations reconcile; that remains a
separate Stage 1 result requiring quantified exceptions and owner acceptance.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import stat
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Mapping, Sequence
from xml.etree import ElementTree as ET

from app.fund_policy.provider_identity import ProviderIdentityValidation
from app.integrations.ibkr.activity_csv import validate_activity_archive_csv


EVIDENCE_SCHEMA_VERSION = "1.1"
MAX_MANIFEST_BYTES = 1_000_000
MAX_EVIDENCE_FILE_BYTES = 50_000_000
MAX_CSV_ROWS = 1_000_000
MAX_CSV_FIELD_BYTES = 1_000_000

REQUIRED_COLUMN_GROUPS: dict[str, tuple[tuple[str, ...], ...]] = {
    "account_information": (
        ("accountid",), ("currency", "basecurrency"), ("dateopened",),
    ),
    "nav_summary": (
        ("accountid",), ("reportdate",), ("cash",), ("stock",), ("bonds",),
        ("options",), ("interestaccruals",), ("dividendaccruals",),
        ("total", "totalnav", "netassetvalue"),
    ),
    "cash_report": (
        ("accountid",), ("fromdate",), ("todate",), ("reportdate",),
        ("currency",), ("startingcash",),
        ("commissions",), ("deposits",), ("withdrawals",), ("dividends",),
        ("withholdingtax",), ("brokerinterestpaidandreceived",),
        ("bondinterestpaidandreceived",), ("otherfees",),
        ("endingcash",), ("endingsettledcash",),
    ),
    "statement_of_funds": (
        ("accountid",), ("reportdate",), ("currency",),
        ("activitydescription", "description"), ("debit",), ("credit",),
        ("balance",), ("transactionid",),
    ),
    "open_positions_lots": (
        ("accountid",), ("reportdate",), ("currency",), ("assetclass",),
        ("symbol",), ("conid",), ("isin", "securityid"), ("quantity",),
        ("multiplier",), ("markprice",), ("positionvalue",),
        ("costbasisprice",), ("costbasismoney",), ("fxratetobase",),
        ("side",), ("levelofdetail",), ("opendatetime",),
        ("originatingtransactionid",), ("accruedinterest",),
    ),
    "trades": (
        ("accountid",), ("currency",), ("assetclass",), ("symbol",),
        ("conid",), ("isin", "securityid"), ("tradeid",), ("tradedate",),
        ("settledatetarget",), ("quantity",), ("tradeprice",), ("multiplier",),
        ("proceeds",), ("ibcommission", "commission"), ("taxes", "tax"),
        ("netcash",), ("buysell",),
        ("opencloseindicator",), ("costbasis",), ("realizedpl", "realizedpnl"),
    ),
    "cash_transactions": (
        ("accountid",), ("currency",), ("reportdate",), ("type",),
        ("description",), ("amount",), ("transactionid",),
    ),
    "corporate_actions": (
        ("accountid",), ("currency",), ("reportdate",), ("description",),
        ("quantity",), ("proceeds",), ("value",),
        ("realizedpl", "realizedpnl"), ("transactionid",),
    ),
    "transfers": (
        ("accountid",), ("currency",), ("reportdate",), ("type",),
        ("direction",), ("symbol",), ("conid",), ("quantity",),
        ("cashtransfer", "amount"), ("transactionid",),
    ),
    "realized_performance": (
        ("accountid",), ("assetclass",), ("symbol",), ("conid",),
        ("realizedshorttermprofit",), ("realizedshorttermloss",),
        ("realizedlongtermprofit",), ("realizedlongtermloss",),
        ("totalrealizedpnl",), ("totalunrealizedpnl",), ("totalfifopnl",),
    ),
    "fx_rates": (
        ("datetime",), ("fromcurrency",),
        ("tocurrency",), ("rate",),
    ),
    "interest_accruals": (
        ("accountid",), ("currency",), ("fromdate",), ("todate",),
        ("startingaccrualbalance",), ("interestaccrual",),
        ("accrualreversal",), ("endingaccrualbalance",),
    ),
    "open_dividend_accruals": (
        ("accountid",), ("currency",), ("assetclass",), ("symbol",),
        ("conid",), ("exdate",), ("paydate",), ("quantity",), ("tax",),
        ("fee",), ("grossrate",), ("grossamount",), ("netamount",),
    ),
    "unbooked_trades": (
        ("accountid",), ("currency",), ("assetclass",), ("symbol",),
        ("conid",), ("datetime",), ("settledate",), ("quantity",),
        ("tradeprice",), ("tradeamount",), ("commission",), ("tax",),
        ("transactionid",),
    ),
    "unsettled_transfers": (
        ("accountid",), ("currency",), ("assetclass",), ("symbol",),
        ("conid",), ("stage",), ("tradedate",), ("targetsettlement",),
        ("direction",), ("quantity",), ("tradeprice",), ("tradeamount",),
        ("transactionid",),
    ),
}
REQUIRED_SECTIONS = set(REQUIRED_COLUMN_GROUPS)
ROW_REQUIRED_GROUPS: dict[str, tuple[tuple[str, ...], ...]] = {
    "account_information": REQUIRED_COLUMN_GROUPS["account_information"],
    "nav_summary": REQUIRED_COLUMN_GROUPS["nav_summary"],
    "cash_report": REQUIRED_COLUMN_GROUPS["cash_report"],
    "statement_of_funds": (
        ("accountid",), ("reportdate",), ("currency",),
        ("activitydescription", "description"), ("balance",),
    ),
    "open_positions_lots": (
        ("accountid",), ("reportdate",), ("currency",), ("assetclass",),
        ("symbol",), ("conid",), ("quantity",), ("multiplier",),
        ("markprice",), ("positionvalue",), ("costbasisprice",),
        ("costbasismoney",), ("fxratetobase",), ("side",),
        ("levelofdetail",), ("opendatetime",),
    ),
    "trades": (
        ("accountid",), ("currency",), ("assetclass",), ("symbol",),
        ("conid",), ("tradeid",), ("tradedate",), ("settledatetarget",),
        ("quantity",), ("tradeprice",), ("multiplier",), ("proceeds",),
        ("ibcommission", "commission"), ("taxes", "tax"), ("netcash",),
        ("buysell",), ("opencloseindicator",),
    ),
    "cash_transactions": REQUIRED_COLUMN_GROUPS["cash_transactions"],
    "corporate_actions": (
        ("accountid",), ("currency",), ("reportdate",), ("description",),
        ("transactionid",),
    ),
    "transfers": (
        ("accountid",), ("currency",), ("reportdate",), ("type",),
        ("direction",), ("transactionid",),
    ),
    "realized_performance": REQUIRED_COLUMN_GROUPS["realized_performance"],
    "fx_rates": REQUIRED_COLUMN_GROUPS["fx_rates"],
    "interest_accruals": REQUIRED_COLUMN_GROUPS["interest_accruals"],
    "open_dividend_accruals": REQUIRED_COLUMN_GROUPS["open_dividend_accruals"],
    "unbooked_trades": REQUIRED_COLUMN_GROUPS["unbooked_trades"],
    "unsettled_transfers": REQUIRED_COLUMN_GROUPS["unsettled_transfers"],
}
SNAPSHOT_SECTIONS = {
    "nav_summary", "cash_report", "open_positions_lots", "fx_rates",
    "interest_accruals",
}
DATE_COLUMNS = {
    "reportdate", "tradedate", "settledatetarget", "fromdate", "todate",
    "opendatetime", "datetime", "date", "settledate", "targetsettlement",
    "exdate", "paydate", "dateopened",
}
CURRENCY_COLUMNS = {"currency", "basecurrency", "fromcurrency", "tocurrency"}
NUMERIC_COLUMNS = {
    "cash", "stock", "bonds", "options", "interestaccruals", "dividendaccruals",
    "total", "totalnav", "netassetvalue", "startingcash", "commissions",
    "deposits", "withdrawals", "dividends", "withholdingtax",
    "brokerinterestpaidandreceived", "bondinterestpaidandreceived", "otherfees",
    "endingcash", "endingsettledcash", "debit", "credit", "balance",
    "quantity", "multiplier", "markprice", "positionvalue", "costbasisprice",
    "costbasismoney", "fxratetobase", "accruedinterest", "tradeprice", "proceeds",
    "commission", "ibcommission", "tax", "taxes", "netcash", "costbasis",
    "realizedpl", "realizedpnl", "realizedshorttermprofit",
    "realizedshorttermloss", "realizedlongtermprofit", "realizedlongtermloss",
    "totalrealizedpnl", "totalunrealizedpnl", "totalfifopnl",
    "amount", "value", "cashtransfer", "rate", "startingaccrualbalance",
    "interestaccrual", "accrualreversal", "endingaccrualbalance", "fee",
    "grossrate", "grossamount", "netamount", "tradeamount",
}
IDENTIFIER_COLUMNS = {"accountid", "conid", "tradeid", "transactionid", "symbol"}
STRICTLY_POSITIVE_COLUMNS = {
    "rate", "fxratetobase", "multiplier", "markprice", "costbasisprice",
    "tradeprice", "total", "totalnav", "netassetvalue",
}
FUTURE_EFFECTIVE_DATE_COLUMNS = {
    "paydate", "settledate", "settledatetarget", "targetsettlement",
}
CANONICAL_BROKERAGE_ID = "interactive_brokers"
LEGAL_CUSTODIAN_NAME = "Interactive Brokers Ireland Limited"
ENUMS = {
    "buysell": {"buy", "sell"},
    "opencloseindicator": {"open", "close", "o", "c"},
    "side": {"long", "short"},
    "levelofdetail": {"lot", "lots"},
    "direction": {"in", "out", "incoming", "outgoing", "from", "to"},
}
NO_ACTIVITY_XML_SECTIONS = {
    "transfers": ("Transfers", "Transfer"),
    "unbooked_trades": ("UnbookedTrades", "UnbookedTrade"),
    "unsettled_transfers": ("UnsettledTransfers", "UnsettledTransfer"),
}


def _normalized(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").strip().lower())


def _parse_date(value: Any) -> date | None:
    raw = str(value or "").strip()
    try:
        if re.fullmatch(r"\d{8}(?:[ T;]\d{6})?", raw):
            return date(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
        if re.fullmatch(
            r"\d{4}-\d{2}-\d{2}(?:[ T;]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?)?",
            raw,
        ):
            return date.fromisoformat(raw[:10])
    except ValueError:
        return None
    return None


def _safe_relative_parts(relative: Any) -> tuple[str, ...] | None:
    if not isinstance(relative, str) or not relative.strip():
        return None
    path = Path(relative)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        return None
    return path.parts


def _parse_timestamp(value: Any) -> datetime | None:
    raw = str(value or "").strip()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _read_bounded_regular_file(root: Path, relative: Any, limit: int) -> tuple[bytes | None, str | None]:
    parts = _safe_relative_parts(relative)
    if parts is None:
        return None, "unsafe_relative_path"
    no_follow = getattr(os, "O_NOFOLLOW", 0)
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | no_follow
    file_flags = os.O_RDONLY | no_follow
    descriptors: list[int] = []
    try:
        descriptors.append(os.open(root, directory_flags))
        for part in parts[:-1]:
            descriptors.append(os.open(part, directory_flags, dir_fd=descriptors[-1]))
        descriptor = os.open(parts[-1], file_flags, dir_fd=descriptors[-1])
        descriptors.append(descriptor)
    except OSError:
        for opened in reversed(descriptors):
            os.close(opened)
        return None, "file_missing_or_unsafe"
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            return None, "regular_file_required"
        if info.st_size > limit:
            return None, "file_size_limit_exceeded"
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            data = handle.read(limit + 1)
        if len(data) > limit:
            return None, "file_size_limit_exceeded"
        return data, None
    except OSError:
        return None, "file_read_failed"
    finally:
        for opened in reversed(descriptors):
            os.close(opened)


@dataclass(frozen=True)
class EvidenceValidation:
    status: str
    complete: bool
    blockers: tuple[str, ...]
    summary: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "intake_complete": self.complete,
            "account_reconciled": False,
            "blockers": list(self.blockers),
            "summary": dict(self.summary),
        }


def _required_columns(headers: set[str], section: str) -> tuple[dict[tuple[str, ...], str], list[str]]:
    selected: dict[tuple[str, ...], str] = {}
    blockers: list[str] = []
    for alternatives in REQUIRED_COLUMN_GROUPS[section]:
        match = next((column for column in alternatives if column in headers), None)
        if match is None:
            blockers.append(f"{section}_missing_column:" + "|".join(alternatives))
        else:
            selected[alternatives] = match
    return selected, blockers


def _validate_account_scope_evidence(
    root: Path,
    payload: Mapping[str, Any],
    *,
    expected_profile_id: str,
    expected_account_ids: set[str],
    expected_connection_pairs: set[tuple[str, str]],
    provider_identity: ProviderIdentityValidation,
    coverage_end: date | None,
    audit_as_of: datetime | None,
) -> tuple[list[str], set[str]]:
    blockers: list[str] = []
    scope = payload.get("account_scope_evidence")
    if not isinstance(scope, Mapping):
        return ["account_scope_evidence_required"], set()
    provider_path = scope.get("provider_path")
    owner_path = scope.get("owner_confirmation_path")
    if _safe_relative_parts(provider_path) == _safe_relative_parts(owner_path):
        blockers.append("account_scope_evidence_files_must_be_distinct")

    documents: dict[str, Mapping[str, Any]] = {}
    document_hashes: dict[str, str] = {}
    for label, path_key, hash_key in (
        ("provider", "provider_path", "provider_sha256"),
        ("owner", "owner_confirmation_path", "owner_confirmation_sha256"),
    ):
        data, error = _read_bounded_regular_file(root, scope.get(path_key), MAX_MANIFEST_BYTES)
        if error or data is None:
            blockers.append(f"account_scope_{label}_evidence_unreadable")
            continue
        digest = hashlib.sha256(data).hexdigest()
        expected_digest = str(scope.get(hash_key) or "").lower()
        if not re.fullmatch(r"[0-9a-f]{64}", expected_digest) or digest != expected_digest:
            blockers.append(f"account_scope_{label}_evidence_hash_mismatch")
        try:
            document = json.loads(data.decode("utf-8", errors="strict"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            blockers.append(f"account_scope_{label}_evidence_invalid_json")
            continue
        if not isinstance(document, Mapping):
            blockers.append(f"account_scope_{label}_evidence_object_required")
            continue
        documents[label] = document
        document_hashes[label] = digest

    provider = documents.get("provider")
    owner = documents.get("owner")
    if not provider_identity.verified:
        blockers.append("authenticated_snaptrade_ibkr_identity_required")
        blockers.extend(provider_identity.blockers)
    elif provider_identity.account_authorization_pairs != expected_connection_pairs:
        blockers.append("authenticated_snaptrade_connection_pairs_mismatch")
    if provider_identity.native_account_numbers != frozenset(expected_account_ids):
        blockers.append("authenticated_snaptrade_native_account_numbers_mismatch")
    if (
        provider_identity.retrieved_at is None
        or audit_as_of is None
        or provider_identity.retrieved_at > audit_as_of
    ):
        blockers.append("authenticated_snaptrade_identity_time_invalid")
    if provider is not None:
        if provider.get("schema_version") != "1.0" or provider.get("source_provider") != "SnapTrade":
            blockers.append("account_scope_provider_evidence_identity_invalid")
        brokerage_ids = {
            str(item).strip() for item in provider.get("canonical_brokerage_ids", [])
            if str(item).strip()
        } if isinstance(provider.get("canonical_brokerage_ids"), list) else set()
        if brokerage_ids != set(provider_identity.canonical_brokerage_ids):
            blockers.append("account_scope_provider_brokerage_mismatch")
        raw_pairs = provider.get("account_authorization_pairs")
        provider_pairs = {
            (
                str(item.get("provider_account_id") or "").strip(),
                str(item.get("authorization_id") or "").strip(),
            )
            for item in raw_pairs
            if isinstance(item, Mapping)
        } if isinstance(raw_pairs, list) else set()
        if provider_pairs != expected_connection_pairs:
            blockers.append("account_scope_provider_connection_pairs_mismatch")
        native_accounts = {
            str(item).strip() for item in provider.get("native_account_numbers", [])
            if str(item).strip()
        } if isinstance(provider.get("native_account_numbers"), list) else set()
        if native_accounts != expected_account_ids:
            blockers.append("account_scope_provider_native_accounts_mismatch")
        retrieved_at = _parse_timestamp(provider.get("retrieved_at"))
        if (
            retrieved_at is None
            or (coverage_end and retrieved_at.date() < coverage_end)
            or (audit_as_of and retrieved_at > audit_as_of)
        ):
            blockers.append("account_scope_provider_evidence_stale_or_undated")
    else:
        retrieved_at = None

    historical_aliases: set[str] = set()
    if owner is not None:
        if owner.get("schema_version") != "1.0":
            blockers.append("account_scope_owner_evidence_schema_invalid")
        if (
            owner.get("owner_profile_id") != expected_profile_id
            or owner.get("accepted_by_profile_id") != expected_profile_id
        ):
            blockers.append("account_scope_owner_identity_mismatch")
        if (
            owner.get("canonical_brokerage_id") != CANONICAL_BROKERAGE_ID
            or owner.get("legal_custodian") != LEGAL_CUSTODIAN_NAME
        ):
            blockers.append("account_scope_owner_custodian_mismatch")
        owner_accounts = {
            str(item).strip() for item in owner.get("account_ids", []) if str(item).strip()
        } if isinstance(owner.get("account_ids"), list) else set()
        if owner_accounts != expected_account_ids:
            blockers.append("account_scope_owner_accounts_mismatch")
        lineage = owner.get("account_identifier_lineage", [])
        if not isinstance(lineage, list):
            blockers.append("account_scope_owner_identifier_lineage_list_required")
        else:
            for entry in lineage:
                if not isinstance(entry, Mapping):
                    blockers.append("account_scope_owner_identifier_lineage_object_required")
                    continue
                current = str(entry.get("current_account_id") or "").strip()
                raw_historical = entry.get("historical_account_ids")
                aliases = {
                    str(value).strip() for value in raw_historical
                    if str(value).strip()
                } if isinstance(raw_historical, list) else set()
                if (
                    current not in expected_account_ids
                    or not aliases
                    or aliases & expected_account_ids
                    or entry.get("relationship") != "broker_technical_identifier_change"
                    or entry.get("owner_confirmed") is not True
                ):
                    blockers.append("account_scope_owner_identifier_lineage_invalid")
                    continue
                if historical_aliases & aliases:
                    blockers.append("account_scope_owner_identifier_lineage_duplicate")
                historical_aliases.update(aliases)
        if owner.get("provider_evidence_sha256") != document_hashes.get("provider"):
            blockers.append("account_scope_owner_provider_hash_mismatch")
        accepted_at = _parse_timestamp(owner.get("accepted_at"))
        if (
            accepted_at is None
            or (retrieved_at and accepted_at < retrieved_at)
            or (audit_as_of and accepted_at > audit_as_of)
        ):
            blockers.append("account_scope_owner_acceptance_invalid")
    return blockers, historical_aliases


def _validate_csv_bytes(
    data: bytes,
    section: str,
    expected_account_ids: set[str],
    coverage_start: date,
    coverage_end: date,
    expected_owner_email: str = "",
) -> tuple[dict[str, Any], set[str], list[str]]:
    blockers: list[str] = []
    try:
        text = data.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError:
        return {}, set(), [f"{section}_invalid_utf8"]
    previous_limit = csv.field_size_limit()
    csv.field_size_limit(MAX_CSV_FIELD_BYTES)
    row_count = 0
    account_ids: set[str] = set()
    observed_dates: list[date] = []
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""))
        normalized_headers = [_normalized(value) for value in (reader.fieldnames or [])]
        headers = set(normalized_headers)
        if len(headers) != len(normalized_headers):
            blockers.append(f"{section}_duplicate_normalized_header")
        selected, header_blockers = _required_columns(headers, section)
        blockers.extend(header_blockers)
        for row in reader:
            row_count += 1
            if row_count > MAX_CSV_ROWS:
                blockers.append(f"{section}_row_limit_exceeded")
                break
            normalized_row = {_normalized(key): value for key, value in row.items() if key is not None}
            for alternatives in ROW_REQUIRED_GROUPS[section]:
                if (
                    section == "trades"
                    and alternatives == ("opencloseindicator",)
                    and _normalized(normalized_row.get("assetclass")) == "cash"
                ):
                    continue
                column = next((name for name in alternatives if name in headers), alternatives[0])
                if not str(normalized_row.get(column) or "").strip():
                    blockers.append(f"{section}_required_value_missing:{'|'.join(alternatives)}")
            if section == "trades" and _normalized(normalized_row.get("opencloseindicator")) in {"close", "c"}:
                if not str(normalized_row.get("costbasis") or "").strip():
                    blockers.append("trades_close_costbasis_required")
                realized_column = "realizedpl" if "realizedpl" in headers else "realizedpnl"
                if not str(normalized_row.get(realized_column) or "").strip():
                    blockers.append("trades_close_realized_pnl_required")
            if section == "corporate_actions" and not any(
                str(normalized_row.get(column) or "").strip()
                for column in ("quantity", "proceeds", "value", "realizedpl", "realizedpnl")
            ):
                blockers.append("corporate_actions_economic_value_required")
            if section == "transfers":
                cash_value = str(
                    normalized_row.get("cashtransfer") or normalized_row.get("amount") or ""
                ).strip()
                security_values = all(
                    str(normalized_row.get(column) or "").strip()
                    for column in ("symbol", "conid", "quantity")
                )
                if not cash_value and not security_values:
                    blockers.append("transfers_cash_or_security_values_required")
            account_id = str(normalized_row.get("accountid") or "").strip()
            if account_id:
                account_ids.add(account_id)
            for column, value in normalized_row.items():
                raw = str(value or "").strip()
                if not raw:
                    continue
                if len(raw.encode("utf-8")) > MAX_CSV_FIELD_BYTES:
                    blockers.append(f"{section}_field_size_limit_exceeded")
                    continue
                if column in DATE_COLUMNS:
                    parsed = _parse_date(raw)
                    if parsed is None:
                        blockers.append(f"{section}_invalid_date:{column}")
                    else:
                        observed_dates.append(parsed)
                        if parsed < coverage_start or (
                            parsed > coverage_end and column not in FUTURE_EFFECTIVE_DATE_COLUMNS
                        ):
                            blockers.append(f"{section}_date_outside_manifest_coverage")
                if column in CURRENCY_COLUMNS and (len(raw) != 3 or not raw.isalpha()):
                    blockers.append(f"{section}_invalid_currency:{column}")
                if column in NUMERIC_COLUMNS:
                    try:
                        number = float(raw)
                    except ValueError:
                        blockers.append(f"{section}_invalid_number:{column}")
                    else:
                        if not math.isfinite(number):
                            blockers.append(f"{section}_invalid_number:{column}")
                        elif column in STRICTLY_POSITIVE_COLUMNS and number <= 0:
                            blockers.append(f"{section}_invalid_economic_range:{column}")
                if column in ENUMS and _normalized(raw) not in ENUMS[column]:
                    blockers.append(f"{section}_invalid_enum:{column}")
    except (csv.Error, UnicodeError, OverflowError):
        blockers.append(f"{section}_csv_parse_failed")
    finally:
        csv.field_size_limit(previous_limit)

    if row_count == 0:
        blockers.append(f"{section}_broker_rows_required_for_scope_or_no_activity_evidence")
    section_has_account_scope = any("accountid" in alternatives for alternatives in REQUIRED_COLUMN_GROUPS[section])
    if section_has_account_scope and account_ids != expected_account_ids:
        blockers.append(f"{section}_account_scope_mismatch")
    if section == "account_information" and observed_dates:
        if min(observed_dates) != coverage_start:
            blockers.append("account_information_coverage_mismatch")
    if section in SNAPSHOT_SECTIONS and coverage_end not in observed_dates:
        blockers.append(f"{section}_statement_end_date_missing")
    return {
        "row_count": row_count,
        "header_count": len(headers) if "headers" in locals() else 0,
        "account_scope_count": len(account_ids),
        "first_observed_date": min(observed_dates).isoformat() if observed_dates else None,
        "last_observed_date": max(observed_dates).isoformat() if observed_dates else None,
    }, account_ids, blockers


def _validate_native_no_activity_evidence(
    root: Path,
    payload: Mapping[str, Any],
    expected_account_ids: set[str],
    coverage_start: date | None,
    coverage_end: date | None,
    online_coverage_start: date | None = None,
) -> tuple[set[str], list[str]]:
    """Verify broker XML proves a section was explicitly empty for all coverage."""
    entries = payload.get("broker_native_no_activity_evidence", [])
    if not isinstance(entries, list):
        return set(), ["broker_native_no_activity_evidence_list_required"]
    valid: set[str] = set()
    blockers: list[str] = []
    seen_sections: set[str] = set()
    for entry in entries:
        if not isinstance(entry, Mapping):
            blockers.append("broker_native_no_activity_entry_object_required")
            continue
        section = str(entry.get("section") or "")
        if section not in NO_ACTIVITY_XML_SECTIONS:
            blockers.append(f"broker_native_no_activity_section_invalid:{section}")
            continue
        if section in seen_sections:
            blockers.append(f"broker_native_no_activity_section_duplicate:{section}")
            continue
        seen_sections.add(section)
        expected_container, expected_row = NO_ACTIVITY_XML_SECTIONS[section]
        evidence_start = _parse_date(entry.get("coverage_start")) or coverage_start
        evidence_end = _parse_date(entry.get("coverage_end")) or coverage_end
        required_start = online_coverage_start or coverage_start
        if evidence_start != required_start or evidence_end != coverage_end:
            blockers.append(f"{section}_broker_native_no_activity_declared_coverage_invalid")
            continue
        if (
            entry.get("container_tag") != expected_container
            or entry.get("row_tag") != expected_row
        ):
            blockers.append(f"{section}_broker_native_no_activity_tags_invalid")
            continue
        sources = entry.get("sources")
        if not isinstance(sources, list) or not sources:
            blockers.append(f"{section}_broker_native_no_activity_sources_required")
            continue
        windows: list[tuple[date, date]] = []
        accounts: set[str] = set()
        entry_valid = True
        seen_paths: set[tuple[str, ...]] = set()
        for source in sources:
            if not isinstance(source, Mapping):
                blockers.append(f"{section}_broker_native_no_activity_source_object_required")
                entry_valid = False
                continue
            parts = _safe_relative_parts(source.get("path"))
            if parts is None or parts in seen_paths:
                blockers.append(f"{section}_broker_native_no_activity_source_path_invalid")
                entry_valid = False
                continue
            seen_paths.add(parts)
            data, error = _read_bounded_regular_file(
                root, source.get("path"), MAX_EVIDENCE_FILE_BYTES
            )
            if error or data is None:
                blockers.append(f"{section}_broker_native_no_activity_source_{error}")
                entry_valid = False
                continue
            digest = hashlib.sha256(data).hexdigest()
            if digest != str(source.get("sha256") or "").lower():
                blockers.append(f"{section}_broker_native_no_activity_source_hash_mismatch")
                entry_valid = False
                continue
            try:
                xml_root = ET.fromstring(data)
            except ET.ParseError:
                blockers.append(f"{section}_broker_native_no_activity_source_invalid_xml")
                entry_valid = False
                continue
            statements = [
                element for element in xml_root.iter()
                if element.tag.rsplit("}", 1)[-1] == "FlexStatement"
            ]
            if not statements:
                blockers.append(f"{section}_broker_native_no_activity_statement_required")
                entry_valid = False
                continue
            for statement in statements:
                account_id = str(statement.attrib.get("accountId") or "").strip()
                if account_id:
                    accounts.add(account_id)
                start = _parse_date(statement.attrib.get("fromDate"))
                end = _parse_date(statement.attrib.get("toDate"))
                if not start or not end or start > end:
                    blockers.append(f"{section}_broker_native_no_activity_statement_dates_invalid")
                    entry_valid = False
                else:
                    windows.append((start, end))
                containers = [
                    element for element in statement.iter()
                    if element.tag.rsplit("}", 1)[-1] == expected_container
                ]
                if len(containers) != 1 or any(
                    child.tag.rsplit("}", 1)[-1] == expected_row
                    for container in containers for child in container.iter()
                    if child is not container
                ):
                    blockers.append(f"{section}_broker_native_no_activity_not_proven")
                    entry_valid = False
        ordered = sorted(set(windows))
        continuous = bool(ordered) and all(
            (current[0] - previous[1]).days == 1
            for previous, current in zip(ordered, ordered[1:])
        )
        if (
            not evidence_start or not evidence_end or not ordered
            or ordered[0][0] != evidence_start or ordered[-1][1] != evidence_end
            or not continuous
        ):
            blockers.append(f"{section}_broker_native_no_activity_coverage_incomplete")
            entry_valid = False
        if accounts != expected_account_ids:
            blockers.append(f"{section}_broker_native_no_activity_account_scope_mismatch")
            entry_valid = False
        if entry_valid:
            valid.add(section)
    return valid, blockers


def _validate_archive_bridge_evidence(
    root: Path,
    payload: Mapping[str, Any],
    expected_account_ids: set[str],
    historical_account_aliases: set[str],
    coverage_start: date | None,
) -> tuple[dict[str, Any] | None, list[str]]:
    online_start = _parse_date(payload.get("online_coverage_start"))
    if online_start is None or coverage_start is None or online_start <= coverage_start:
        return None, []
    entry = payload.get("broker_native_archive_evidence")
    if not isinstance(entry, Mapping):
        return None, ["broker_native_archive_evidence_required"]
    if entry.get("format") != "ibkr_activity_statement_csv":
        return None, ["broker_native_archive_format_invalid"]
    required_start = _parse_date(entry.get("required_start"))
    required_end = _parse_date(entry.get("required_end"))
    blockers: list[str] = []
    if not required_start or not required_end or required_start != coverage_start:
        blockers.append("broker_native_archive_required_window_invalid")
    elif required_end >= online_start:
        blockers.append("broker_native_archive_required_window_overlaps_online")
    else:
        uncovered = [
            required_end + timedelta(days=offset)
            for offset in range(1, (online_start - required_end).days)
        ]
        if any(day.weekday() < 5 for day in uncovered):
            blockers.append("broker_native_archive_business_day_gap")
    data, error = _read_bounded_regular_file(
        root, entry.get("path"), MAX_EVIDENCE_FILE_BYTES
    )
    if error or data is None:
        blockers.append(f"broker_native_archive_{error}")
        return None, blockers
    digest = hashlib.sha256(data).hexdigest()
    if digest != str(entry.get("sha256") or "").lower():
        blockers.append("broker_native_archive_hash_mismatch")
    if not required_start or not required_end:
        return None, blockers
    validation = validate_activity_archive_csv(
        data,
        expected_account_ids=expected_account_ids,
        historical_account_aliases=historical_account_aliases,
        required_start=required_start,
        required_end=required_end,
    )
    blockers.extend(validation.blockers)
    return {**validation.redacted_summary(), "sha256": digest}, blockers


def validate_evidence_manifest(
    manifest_path: str | Path,
    *,
    expected_profile_id: str,
    expected_owner_email: str,
    expected_account_ids: Sequence[str],
    expected_connection_pairs: Sequence[tuple[str, str]],
    provider_identity: ProviderIdentityValidation,
    audit_as_of: str | datetime,
) -> EvidenceValidation:
    """Validate private intake against authenticated account mappings."""
    source = Path(manifest_path).expanduser().absolute()
    root = source.parent
    manifest_data, manifest_error = _read_bounded_regular_file(
        root, source.name, MAX_MANIFEST_BYTES
    )
    if manifest_error or manifest_data is None:
        return EvidenceValidation("blocked", False, (f"evidence_manifest_{manifest_error}",), {})
    try:
        payload = json.loads(manifest_data.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return EvidenceValidation("blocked", False, ("evidence_manifest_invalid_json",), {})
    if not isinstance(payload, Mapping):
        return EvidenceValidation("blocked", False, ("evidence_manifest_object_required",), {})

    blockers: list[str] = []
    expected_accounts = {
        str(account).strip() for account in expected_account_ids if str(account).strip()
    }
    expected_pairs = {
        (str(account).strip(), str(authorization).strip())
        for account, authorization in expected_connection_pairs
        if str(account).strip() and str(authorization).strip()
    }
    parsed_audit_as_of = (
        audit_as_of if isinstance(audit_as_of, datetime) else _parse_timestamp(audit_as_of)
    )
    if not expected_accounts:
        blockers.append("authenticated_expected_account_scope_missing")
    if payload.get("schema_version") != EVIDENCE_SCHEMA_VERSION:
        blockers.append("unsupported_evidence_schema_version")
    if payload.get("owner_profile_id") != expected_profile_id:
        blockers.append("evidence_owner_profile_mismatch")
    if payload.get("source_provider") != "IBKR Ireland":
        blockers.append("unexpected_evidence_provider")
    if payload.get("complete_since_account_inception") is not True:
        blockers.append("complete_since_account_inception_not_confirmed")
    coverage_start = _parse_date(payload.get("coverage_start"))
    coverage_end = _parse_date(payload.get("coverage_end"))
    inception = _parse_date(payload.get("account_inception_date"))
    if not coverage_start or not coverage_end or coverage_start > coverage_end:
        blockers.append("invalid_manifest_coverage_dates")
    if not inception or (coverage_start and inception != coverage_start):
        blockers.append("coverage_must_start_at_account_inception")
    declared_count = payload.get("expected_account_count")
    if declared_count != len(expected_accounts):
        blockers.append("declared_account_count_mismatch")
    scope_blockers, historical_account_aliases = _validate_account_scope_evidence(
        root,
        payload,
        expected_profile_id=expected_profile_id,
        expected_account_ids=expected_accounts,
        expected_connection_pairs=expected_pairs,
        provider_identity=provider_identity,
        coverage_end=coverage_end,
        audit_as_of=parsed_audit_as_of,
    )
    blockers.extend(scope_blockers)
    archive_summary, archive_blockers = _validate_archive_bridge_evidence(
        root,
        payload,
        expected_accounts,
        historical_account_aliases,
        coverage_start,
    )
    blockers.extend(archive_blockers)
    no_activity_sections, no_activity_blockers = _validate_native_no_activity_evidence(
        root,
        payload,
        expected_accounts,
        coverage_start,
        coverage_end,
        _parse_date(payload.get("online_coverage_start")),
    )
    blockers.extend(no_activity_blockers)

    files = payload.get("files")
    if not isinstance(files, list):
        files = []
        blockers.append("evidence_files_list_required")
    section_entries: list[Mapping[str, Any]] = []
    for item in files:
        if not isinstance(item, Mapping):
            blockers.append("evidence_file_entry_object_required")
            continue
        if not isinstance(item.get("section"), str):
            blockers.append("evidence_section_string_required")
            continue
        section_entries.append(item)
    sections = [str(item["section"]) for item in section_entries]
    missing = REQUIRED_SECTIONS - set(sections)
    extra = set(sections) - REQUIRED_SECTIONS
    duplicate = {section for section in sections if sections.count(section) > 1}
    blockers.extend(f"missing_evidence_section:{section}" for section in sorted(missing))
    blockers.extend(f"unexpected_evidence_section:{section}" for section in sorted(extra))
    blockers.extend(f"duplicate_evidence_section:{section}" for section in sorted(duplicate))

    seen_paths: set[tuple[str, ...]] = set()
    seen_hashes: set[str] = set()
    summaries: dict[str, Any] = {}
    for item in section_entries:
        section = str(item["section"])
        if section not in REQUIRED_SECTIONS or section in summaries:
            continue
        parts = _safe_relative_parts(item.get("path"))
        if parts is None:
            blockers.append(f"{section}_unsafe_relative_path")
            continue
        if parts in seen_paths:
            blockers.append(f"{section}_duplicate_evidence_path")
            continue
        seen_paths.add(parts)
        data, read_error = _read_bounded_regular_file(root, item.get("path"), MAX_EVIDENCE_FILE_BYTES)
        if read_error or data is None:
            blockers.append(f"{section}_{read_error}")
            continue
        actual_hash = hashlib.sha256(data).hexdigest()
        expected_hash = str(item.get("sha256") or "").lower()
        if not re.fullmatch(r"[0-9a-f]{64}", expected_hash) or actual_hash != expected_hash:
            blockers.append(f"{section}_sha256_mismatch")
        if actual_hash in seen_hashes:
            blockers.append(f"{section}_duplicate_evidence_content")
        seen_hashes.add(actual_hash)
        if parts[-1].lower().endswith(".csv") is False:
            blockers.append(f"{section}_csv_required")
            continue
        if coverage_start and coverage_end and expected_accounts:
            summary, _accounts, csv_blockers = _validate_csv_bytes(
                data,
                section,
                expected_accounts,
                coverage_start,
                coverage_end,
                expected_owner_email,
            )
            if section in no_activity_sections:
                csv_blockers = [
                    blocker for blocker in csv_blockers
                    if blocker not in {
                        f"{section}_broker_rows_required_for_scope_or_no_activity_evidence",
                        f"{section}_account_scope_mismatch",
                    }
                ]
            blockers.extend(csv_blockers)
            summaries[section] = {**summary, "sha256": actual_hash}

    blockers = sorted(set(blockers))
    return EvidenceValidation(
        status="intake_validated" if not blockers else "blocked",
        complete=not blockers,
        blockers=tuple(blockers),
        summary={
            "schema_version": payload.get("schema_version"),
            "owner_profile_id": payload.get("owner_profile_id"),
            "source_provider": payload.get("source_provider"),
            "coverage_start": coverage_start.isoformat() if coverage_start else None,
            "coverage_end": coverage_end.isoformat() if coverage_end else None,
            "complete_since_account_inception": payload.get("complete_since_account_inception") is True,
            "section_count": len(summaries),
            "required_section_count": len(REQUIRED_SECTIONS),
            "authenticated_account_scope_count": len(expected_accounts),
            "sections": summaries,
            "archive_bridge": archive_summary,
            "raw_records_included": False,
            "account_ids_included": False,
            "filenames_included": False,
        },
    )
