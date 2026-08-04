"""Fail-closed structural validation for archived IBKR Activity CSV statements."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Mapping


REQUIRED_ARCHIVE_SECTIONS = {
    "Account Information",
    "Cash Report",
    "Corporate Actions",
    "Deposits & Withdrawals",
    "Dividends",
    "Fees",
    "Financial Instrument Information",
    "Net Asset Value",
    "Open Positions",
    "Realized & Unrealized Performance Summary",
    "Statement",
    "Trades",
    "Transfers",
    "Withholding Tax",
}
NONEMPTY_ARCHIVE_SECTIONS = {
    "Account Information", "Cash Report", "Net Asset Value", "Statement",
}


@dataclass(frozen=True)
class ActivityArchiveValidation:
    valid: bool
    blockers: tuple[str, ...]
    period_start: date | None
    period_end: date | None
    account_ids: frozenset[str]
    section_row_counts: Mapping[str, int]

    def redacted_summary(self) -> dict:
        return {
            "valid": self.valid,
            "blockers": list(self.blockers),
            "period_start": self.period_start.isoformat() if self.period_start else None,
            "period_end": self.period_end.isoformat() if self.period_end else None,
            "account_scope_count": len(self.account_ids),
            "section_row_counts": dict(sorted(self.section_row_counts.items())),
            "account_ids_included": False,
            "raw_records_included": False,
        }


def _statement_period(value: str) -> tuple[date, date] | None:
    try:
        start_raw, end_raw = (part.strip() for part in value.split(" - ", 1))
        return (
            datetime.strptime(start_raw, "%B %d, %Y").date(),
            datetime.strptime(end_raw, "%B %d, %Y").date(),
        )
    except (ValueError, TypeError):
        return None


def _account_tokens(value: str) -> set[str]:
    return set(re.findall(r"\b[A-Z]\d{6,12}\b", value.upper()))


def validate_activity_archive_csv(
    data: bytes,
    *,
    expected_account_ids: set[str],
    historical_account_aliases: set[str] | None = None,
    required_start: date,
    required_end: date,
) -> ActivityArchiveValidation:
    blockers: list[str] = []
    try:
        text = data.decode("utf-8-sig", errors="strict")
        rows = list(csv.reader(io.StringIO(text, newline="")))
    except (UnicodeDecodeError, csv.Error):
        return ActivityArchiveValidation(
            False, ("archive_csv_invalid",), None, None, frozenset(), {}
        )

    headers: dict[str, list[str]] = {}
    section_row_counts: dict[str, int] = {}
    period: tuple[date, date] | None = None
    accounts: set[str] = set()
    for row in rows:
        if len(row) < 2:
            continue
        section, kind = row[0].strip(), row[1].strip()
        if kind == "Header":
            headers[section] = [value.strip() for value in row[2:]]
            continue
        if kind != "Data":
            continue
        section_row_counts[section] = section_row_counts.get(section, 0) + 1
        values = row[2:]
        if section == "Statement" and len(values) >= 2 and values[0].strip() == "Period":
            period = _statement_period(values[1].strip())
        if section == "Account Information" and len(values) >= 2:
            if values[0].strip() in {"Account", "Accounts Included"} and values[1].strip():
                accounts.update(_account_tokens(values[1].strip()))
        section_headers = headers.get(section, [])
        for index, header in enumerate(section_headers):
            if header == "Account" and index < len(values) and values[index].strip():
                accounts.update(_account_tokens(values[index].strip()))

    missing = REQUIRED_ARCHIVE_SECTIONS - set(headers)
    blockers.extend(f"archive_section_missing:{section}" for section in sorted(missing))
    blockers.extend(
        f"archive_section_empty:{section}"
        for section in sorted(NONEMPTY_ARCHIVE_SECTIONS)
        if section in headers and section_row_counts.get(section, 0) == 0
    )
    if period is None:
        blockers.append("archive_statement_period_missing_or_invalid")
        period_start = period_end = None
    else:
        period_start, period_end = period
        if period_start > required_start or period_end < required_end:
            blockers.append("archive_statement_period_does_not_cover_required_window")
    allowed_accounts = expected_account_ids | (historical_account_aliases or set())
    if accounts != allowed_accounts or not expected_account_ids.issubset(accounts):
        blockers.append("archive_statement_account_scope_mismatch")
    return ActivityArchiveValidation(
        valid=not blockers,
        blockers=tuple(sorted(set(blockers))),
        period_start=period_start,
        period_end=period_end,
        account_ids=frozenset(accounts),
        section_row_counts=section_row_counts,
    )
