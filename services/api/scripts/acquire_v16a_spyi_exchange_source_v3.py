#!/usr/bin/env python3
"""Acquire and admit the exact SPYI.DE EUR exchange history for V16A."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v16a-t1-v3"
RAW = PRIVATE / "spyi-de-adjusted-history.csv"
LINEAGE = PRIVATE / "spyi-de-adjusted-history-lineage.json"
OUT = ROOT / "docs/fund/v16a-spyi-exchange-source-admission-v3-2026-08-22.json"
AMENDMENT = ROOT / "docs/fund/v16a-spyi-daily-source-amendment-v3-2026-08-22.md"
ISSUER_EUR = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-measurement/global-equity-spdr-acwi-imi-acc-policy-eur.csv"
SPLIT_NOTICE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/global-equity-spdr-acwi-imi-acc-split-2026-02-23.pdf"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _issuer_monthly_returns() -> dict[str, float]:
    with ISSUER_EUR.open(newline="") as handle:
        rows = [(row["date"], float(row["value"])) for row in csv.DictReader(handle)]
    last = {}
    for day, value in rows:
        last[day[:7]] = value
    months = sorted(last)
    return {current: last[current] / last[previous] - 1 for previous, current in zip(months, months[1:])}


def main() -> int:
    if OUT.exists() or LINEAGE.exists():
        raise RuntimeError("V16A SPYI V3 source output already exists")
    import numpy as np
    import yfinance as yf

    frame = yf.download(
        "SPYI.DE", start="2011-01-01", end="2026-08-22",
        auto_adjust=False, actions=True, progress=False,
    )
    if frame.empty:
        raise RuntimeError("SPYI.DE exchange history is empty")
    frame.columns = [column[0] if isinstance(column, tuple) else column for column in frame.columns]
    required = {"Adj Close", "Close", "Stock Splits"}
    if not required.issubset(frame.columns):
        raise RuntimeError("SPYI.DE required adjusted fields are absent")
    PRIVATE.mkdir(parents=True, exist_ok=True)
    rows = []
    for timestamp, row in frame.iterrows():
        rows.append({
            "date": timestamp.date().isoformat(),
            "adjusted_close_eur": float(row["Adj Close"]),
            "unadjusted_close_eur": float(row["Close"]),
            "split_ratio": float(row["Stock Splits"]),
        })
    with RAW.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)
    levels = [row["adjusted_close_eur"] for row in rows]
    returns = [levels[index] / levels[index - 1] - 1 for index in range(1, len(levels))]
    splits = [row for row in rows if row["split_ratio"] != 0]
    split_index = next(index for index, row in enumerate(rows) if row["date"] == "2026-02-23")
    split_adjusted_return = levels[split_index] / levels[split_index - 1] - 1
    if abs(split_adjusted_return) >= 0.20:
        raise RuntimeError("SPYI adjusted series contains an artificial split return")
    exchange_last = {}
    for row in rows:
        exchange_last[row["date"][:7]] = row["adjusted_close_eur"]
    months = sorted(exchange_last)
    exchange_returns = {current: exchange_last[current] / exchange_last[previous] - 1
                        for previous, current in zip(months, months[1:])}
    issuer_returns = _issuer_monthly_returns()
    common = sorted(set(exchange_returns) & set(issuer_returns))
    correlation = float(np.corrcoef(
        [exchange_returns[month] for month in common],
        [issuer_returns[month] for month in common],
    )[0, 1])
    dates = [datetime.fromisoformat(row["date"]).date() for row in rows]
    gaps = [(dates[index] - dates[index - 1]).days for index in range(1, len(dates))]
    lineage = {
        "schema_version": "1.0",
        "artifact": "v16a_spyi_exchange_source_v3_private_lineage",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "provider": "Yahoo Finance via yfinance public research endpoint",
        "exact_identity": {
            "symbol": "SPYI.DE", "isin": "IE00B3YLTY66", "currency": "EUR",
            "venue": "IBIS2", "ibkr_contract_id": 89384965,
        },
        "series_semantics": "adjusted EUR exchange close including split adjustment for the accumulating share class",
        "legal_research_use_basis": "owner personal research; immutable local extract retained; no redistribution or commercial data product use",
        "raw_csv_sha256": _sha(RAW),
        "issuer_eur_comparator_sha256": _sha(ISSUER_EUR),
        "issuer_split_notice_sha256": _sha(SPLIT_NOTICE),
        "provider_split_event_field_status": "MISSING_ZERO_PROVIDER_FIELD_ISSUER_NOTICE_CONTROLS",
        "row_count": len(rows), "first_date": rows[0]["date"], "last_date": rows[-1]["date"],
    }
    LINEAGE.write_text(json.dumps(lineage, indent=2, sort_keys=True) + "\n")
    payload = {
        "schema_version": "3.0",
        "artifact": "v16a_spyi_exchange_source_admission_v3",
        "status": "READY_FOR_INDEPENDENT_CONTENT_REVIEW",
        "binding": {
            "amendment_sha256": _sha(AMENDMENT),
            "raw_csv_sha256": _sha(RAW),
            "private_lineage_sha256": _sha(LINEAGE),
            "issuer_eur_comparator_sha256": _sha(ISSUER_EUR),
            "issuer_split_notice_sha256": _sha(SPLIT_NOTICE),
            "implementation_sha256": _sha(Path(__file__)),
        },
        "identity": lineage["exact_identity"],
        "semantics": lineage["series_semantics"],
        "legal_research_use_basis": lineage["legal_research_use_basis"],
        "content_sanity": {
            "row_count": len(rows), "first_date": rows[0]["date"], "last_date": rows[-1]["date"],
            "first_ten": rows[:10], "last_ten": rows[-10:],
            "duplicate_dates": len(dates) - len(set(dates)),
            "missing_values": sum(not math.isfinite(value) for value in levels),
            "maximum_calendar_gap_days": max(gaps),
            "level_minimum": min(levels), "level_maximum": max(levels),
            "daily_return_minimum": min(returns), "daily_return_maximum": max(returns),
            "daily_return_sign_counts": {
                "negative": sum(value < 0 for value in returns),
                "zero": sum(value == 0 for value in returns),
                "positive": sum(value > 0 for value in returns),
            },
            "split_events": splits,
            "split_event_interpretation": "provider event field is zero; issuer notice hash binds the 25-for-1 event and adjusted return continuity is checked directly",
            "split_date_adjusted_return": split_adjusted_return,
            "issuer_monthly_return_overlap": len(common),
            "issuer_monthly_return_correlation": correlation,
            "units_interpretation": "EUR adjusted exchange-close level; daily returns are decimal",
            "reviewer_countersignature": "PENDING_INDEPENDENT_CONTENT_REVIEW",
        },
        "authority": {
            "research_source_admission": True, "tactical_outcome_access": False,
            "leveraged_outcome_access": False, "inverse_outcome_access": False,
            "selection": False, "allocation": False, "deployment": False,
            "orders": False, "trades": False,
        },
    }
    OUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"rows": len(rows), "correlation": correlation, "split_adjusted_return": split_adjusted_return}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
