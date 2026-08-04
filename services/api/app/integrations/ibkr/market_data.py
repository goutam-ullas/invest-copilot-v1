"""Read-only IBKR historical market-data acquisition for fund research."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Protocol


ALLOWED_SERIES = {"ADJUSTED_LAST", "BID", "ASK"}
_SAFE_ID = re.compile(r"[a-z0-9][a-z0-9_-]{1,63}")


class HistoricalDataAPI(Protocol):
    def qualifyContracts(self, *contracts: Any) -> list[Any]: ...

    def reqHistoricalData(
        self,
        contract: Any,
        endDateTime: str,
        durationStr: str,
        barSizeSetting: str,
        whatToShow: str,
        useRTH: bool,
        formatDate: int,
        keepUpToDate: bool,
    ) -> Iterable[Any]: ...


@dataclass(frozen=True)
class InstrumentRequest:
    instrument_id: str
    sleeve: str
    isin: str
    symbol: str
    security_type: str
    exchange: str
    primary_exchange: str
    currency: str


def validate_request(request: InstrumentRequest) -> None:
    if not _SAFE_ID.fullmatch(request.instrument_id):
        raise ValueError("instrument_id must be a safe lowercase identifier")
    if not _SAFE_ID.fullmatch(request.sleeve):
        raise ValueError("sleeve must be a safe lowercase identifier")
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", request.isin):
        raise ValueError("valid ISIN required")
    if request.security_type not in {"STK", "FUND"}:
        raise ValueError("only listed funds, ETFs, and ETCs are supported")
    for value in (
        request.symbol,
        request.exchange,
        request.primary_exchange,
        request.currency,
    ):
        if not str(value or "").strip():
            raise ValueError("complete IBKR contract identity required")


def fetch_history(
    ib: HistoricalDataAPI,
    contract: Any,
    *,
    series: str,
    duration: str = "10 Y",
) -> list[dict[str, Any]]:
    if series not in ALLOWED_SERIES:
        raise ValueError(f"unsupported read-only market-data series: {series}")
    if not re.fullmatch(r"(?:[1-9]|1[0-5]) Y", duration):
        raise ValueError("duration must be between 1 Y and 15 Y")
    qualified = list(ib.qualifyContracts(contract))
    if len(qualified) != 1 or not int(getattr(qualified[0], "conId", 0) or 0):
        raise ValueError("IBKR contract must qualify uniquely")
    bars = ib.reqHistoricalData(
        qualified[0],
        endDateTime="",
        durationStr=duration,
        barSizeSetting="1 day",
        whatToShow=series,
        useRTH=True,
        formatDate=2,
        keepUpToDate=False,
    )
    rows = []
    for bar in bars:
        bar_date = getattr(bar, "date", None)
        if isinstance(bar_date, (date, datetime)):
            bar_date = bar_date.isoformat()
        row = {
            "date": str(bar_date or ""),
            "open": float(getattr(bar, "open")),
            "high": float(getattr(bar, "high")),
            "low": float(getattr(bar, "low")),
            "close": float(getattr(bar, "close")),
            "volume": float(getattr(bar, "volume", 0.0) or 0.0),
        }
        if not row["date"]:
            raise ValueError("IBKR historical bar date required")
        rows.append(row)
    if not rows:
        raise ValueError("IBKR returned no historical bars")
    if len({row["date"] for row in rows}) != len(rows):
        raise ValueError("duplicate IBKR historical bar dates")
    return sorted(rows, key=lambda row: row["date"])


def write_private_history(
    private_root: Path,
    request: InstrumentRequest,
    series_rows: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    validate_request(request)
    private_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(private_root, 0o700)
    outputs: dict[str, Any] = {}
    for series, rows in sorted(series_rows.items()):
        if series not in ALLOWED_SERIES or not rows:
            raise ValueError("only non-empty approved series may be written")
        target = private_root / f"{request.instrument_id}-{series.lower()}.csv"
        with target.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=("date", "open", "high", "low", "close", "volume")
            )
            writer.writeheader()
            writer.writerows(rows)
        os.chmod(target, 0o600)
        data = target.read_bytes()
        outputs[series] = {
            "path": target.name,
            "sha256": hashlib.sha256(data).hexdigest(),
            "row_count": len(rows),
            "first_date": rows[0]["date"],
            "last_date": rows[-1]["date"],
        }
    manifest = {
        "schema_version": "1.0",
        "artifact": "ibkr_personal_market_data_lineage",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "instrument": asdict(request),
        "series": outputs,
        "controls": {
            "personal_noncommercial_use_only": True,
            "database_mutation_performed": False,
            "orders_created": False,
            "trades_authorized": False,
            "capital_deployment_authorized": False,
        },
    }
    manifest_path = private_root / f"{request.instrument_id}-lineage.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    os.chmod(manifest_path, 0o600)
    return manifest
