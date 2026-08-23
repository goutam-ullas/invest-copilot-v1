#!/usr/bin/env python3
"""Build the pre-outcome exact-source admission for V16A T1 V2."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from datetime import date, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-measurement"
OUT = ROOT / "docs/fund/v16a-exact-source-admission-v2-2026-08-22.json"
SOURCES = {
    "GLOBAL_EQUITY_SPYI_EXACT": {
        "csv": "global-equity-spdr-acwi-imi-acc-policy-eur.csv",
        "lineage": "global-equity-spdr-acwi-imi-acc-policy-lineage.json",
        "isin": "IE00B3YLTY66",
        "semantics": "official accumulating share-class NAV translated to EUR and split adjusted",
        "corporate_actions": "2026-02-23 25-for-1 split normalized in issuer lineage",
    },
    "NOMINAL_GOVERNMENT_BONDS_EUNH_EXACT": {
        "csv": "nominal-government-bonds-ishares-core-eur-policy-eur.csv",
        "lineage": "nominal-government-bonds-ishares-core-eur-policy-lineage.json",
        "isin": "IE00B4WXJJ64",
        "semantics": "official growth-of-10000 total-return history in EUR",
        "corporate_actions": "embedded in official issuer total-return series",
    },
    "CASH_XEON_EXACT": {
        "csv": "cash-xtrackers-eur-overnight-1c-policy-eur.csv",
        "lineage": "cash-xtrackers-eur-overnight-1c-policy-lineage.json",
        "isin": "LU0290358497",
        "semantics": "official capitalizing share-class NAV net of fund fees in EUR",
        "corporate_actions": "embedded in official capitalizing NAV series",
    },
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read(path: Path) -> list[tuple[date, float]]:
    with path.open(newline="") as handle:
        rows = [(date.fromisoformat(row["date"]), float(row["value"])) for row in csv.DictReader(handle)]
    return rows


def _missing_weekdays(first: date, last: date, observed: set[date]) -> int:
    current, count = first, 0
    while current <= last:
        if current.weekday() < 5 and current not in observed:
            count += 1
        current += timedelta(days=1)
    return count


def main() -> int:
    if OUT.exists():
        raise RuntimeError("V16A exact-source admission already exists")
    admitted = {}
    for source_id, specification in SOURCES.items():
        csv_path = BASE / specification["csv"]
        lineage_path = BASE / specification["lineage"]
        lineage = json.loads(lineage_path.read_text())
        rows = _read(csv_path)
        dates = [row[0] for row in rows]
        levels = [row[1] for row in rows]
        returns = [levels[index] / levels[index - 1] - 1 for index in range(1, len(levels))]
        issues = []
        if len(rows) != lineage.get("row_count"):
            issues.append("ROW_COUNT_DIFFERS_FROM_LINEAGE")
        if dates[0].isoformat() != lineage.get("first_date") or dates[-1].isoformat() != lineage.get("last_date"):
            issues.append("DATE_RANGE_DIFFERS_FROM_LINEAGE")
        if lineage.get("policy_currency") != "EUR":
            issues.append("POLICY_CURRENCY_NOT_EUR")
        if lineage.get("value_type") != "total_return_index_candidate":
            issues.append("VALUE_TYPE_NOT_TOTAL_RETURN_CANDIDATE")
        if dates != sorted(dates) or len(dates) != len(set(dates)):
            issues.append("DATES_NOT_STRICTLY_UNIQUE_AND_SORTED")
        if any(not math.isfinite(value) or value <= 0 for value in levels):
            issues.append("LEVEL_NOT_FINITE_POSITIVE")
        admitted[source_id] = {
            "status": "ACCEPTED_FOR_V16A_RESEARCH_ONLY" if not issues else "REJECTED_SOURCE_FITNESS",
            "issues": issues,
            "instrument_id": lineage.get("instrument_id"),
            "isin": specification["isin"],
            "legal_research_use_basis": "owner-controlled official issuer history used for the owner's personal research",
            "series_semantics": specification["semantics"],
            "corporate_action_and_distribution_treatment": specification["corporate_actions"],
            "policy_currency": lineage.get("policy_currency"),
            "first_date": dates[0].isoformat(),
            "last_date": dates[-1].isoformat(),
            "row_count": len(rows),
            "weekday_dates_absent_inclusive": _missing_weekdays(dates[0], dates[-1], set(dates)),
            "weekday_absence_interpretation": "exchange_or_issuer_calendar_gaps_not_synthetic_missing_returns",
            "duplicate_dates": len(dates) - len(set(dates)),
            "missing_values": sum(not math.isfinite(value) for value in levels),
            "first_ten": [{"date": day.isoformat(), "level": value} for day, value in rows[:10]],
            "last_ten": [{"date": day.isoformat(), "level": value} for day, value in rows[-10:]],
            "level_minimum": min(levels),
            "level_maximum": max(levels),
            "daily_return_minimum": min(returns),
            "daily_return_maximum": max(returns),
            "daily_return_sign_counts": {
                "negative": sum(value < 0 for value in returns),
                "zero": sum(value == 0 for value in returns),
                "positive": sum(value > 0 for value in returns),
            },
            "units_interpretation": "positive EUR total-return level; daily returns are decimal ratios of consecutive eligible observations",
            "csv_sha256": _sha(csv_path),
            "lineage_sha256": _sha(lineage_path),
            "lineage_normalized_sha256": lineage.get("normalized_sha256"),
            "reviewer_countersignature": "PENDING_INDEPENDENT_CONTENT_REVIEW",
        }
    payload = {
        "schema_version": "2.0",
        "artifact": "v16a_exact_source_admission_v2",
        "status": "READY_FOR_INDEPENDENT_CONTENT_REVIEW" if all(
            row["status"] == "ACCEPTED_FOR_V16A_RESEARCH_ONLY" for row in admitted.values()
        ) else "SOURCE_FITNESS_FAILED",
        "sources": admitted,
        "authority": {
            "research_source_admission": True,
            "historical_outcome_access": False,
            "leveraged_outcome_access": False,
            "inverse_outcome_access": False,
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    OUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(json.dumps({key: value["status"] for key, value in admitted.items()}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

