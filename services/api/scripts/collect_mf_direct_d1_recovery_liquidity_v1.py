#!/usr/bin/env python3
"""Collect bounded historical quote/liquidity evidence for recovered contracts."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import statistics
import sys
from datetime import date, timedelta
from pathlib import Path

from dotenv import load_dotenv
from ib_insync import Contract


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))
load_dotenv(ROOT / "services/.env", override=False)

from app.core.config import settings
from app.integrations.ibkr.restricted_market_data import RestrictedHistoricalDataClient


CENSUS = ROOT / "docs/fund/mf-direct-d1-implementation-recovery-result-v1-2026-08-23.json"
PUBLIC = ROOT / "docs/fund/mf-direct-d1-recovery-liquidity-result-v1-2026-08-23.json"
PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/mf-direct-d1-recovery-liquidity-v1"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expiry_date(match: dict[str, object]) -> date:
    raw = str(match.get("real_expiration_date") or match["expiry"])
    return date.fromisoformat(f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}")


def choose_contract(matches: list[dict[str, object]]) -> dict[str, object]:
    cutoff = date(2026, 8, 23) + timedelta(days=14)
    eligible = [item for item in matches if expiry_date(item) >= cutoff]
    if not eligible:
        raise RuntimeError("no contract survives the 14-day expiry buffer")
    return min(eligible, key=expiry_date)


def main() -> int:
    census = json.loads(CENSUS.read_text(encoding="ascii"))
    if census["status"] != "COMPLETE_READ_ONLY_RECOVERY_CENSUS":
        raise RuntimeError("recovery census is incomplete")
    PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(PRIVATE, 0o700)
    client = RestrictedHistoricalDataClient(
        settings.IBKR_HOST,
        settings.IBKR_PORT,
        settings.IBKR_MARKET_DATA_CLIENT_ID + 46,
        timeout=30.0,
    )
    records = []
    try:
        for item in census["contracts"]:
            match = choose_contract(item["matches"])
            contract = Contract(
                secType="FUT",
                conId=int(match["con_id"]),
                exchange="CBOT",
                currency="USD",
            )
            bars = {}
            failures = {}
            for kind in ("ADJUSTED_LAST", "BID", "ASK"):
                try:
                    bars[kind] = client.reqHistoricalData(
                        contract, "", "1 Y", "1 day", kind, True, 2, False
                    )
                except Exception as exc:
                    bars[kind] = []
                    failures[kind] = {"failure_class": type(exc).__name__, "message": str(exc)[:500]}
            path = PRIVATE / f"{item['requested_symbol']}-{match['local_symbol']}.csv"
            by_kind = {kind: {str(bar.date): bar for bar in values} for kind, values in bars.items()}
            dates = sorted(set.intersection(*(set(values) for values in by_kind.values())))
            with path.open("w", encoding="ascii", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["date", "last_close", "volume", "bid_close", "ask_close"])
                for current in dates:
                    writer.writerow([
                        current,
                        float(by_kind["ADJUSTED_LAST"][current].close),
                        float(by_kind["ADJUSTED_LAST"][current].volume),
                        float(by_kind["BID"][current].close),
                        float(by_kind["ASK"][current].close),
                    ])
            os.chmod(path, 0o600)
            spreads = [
                (float(by_kind["ASK"][current].close) - float(by_kind["BID"][current].close))
                / float(match["min_tick"])
                for current in dates
            ]
            volumes = [float(bar.volume) for bar in bars["ADJUSTED_LAST"] if float(bar.volume) >= 0]
            records.append({
                "d0_root": item["d0_root"],
                "requested_symbol": item["requested_symbol"],
                "economic_relation": item["economic_relation"],
                "con_id": int(match["con_id"]),
                "local_symbol": match["local_symbol"],
                "expiry": match["real_expiration_date"],
                "min_tick": float(match["min_tick"]),
                "common_bid_ask_last_days": len(dates),
                "last_bar_days": len(bars["ADJUSTED_LAST"]),
                "mean_daily_volume": statistics.fmean(volumes) if volumes else None,
                "median_daily_volume": statistics.median(volumes) if volumes else None,
                "median_non_synchronous_bid_ask_close_gap_ticks": statistics.median(spreads) if spreads else None,
                "latest_non_synchronous_bid_ask_close_gap_ticks": spreads[-1] if spreads else None,
                "field_failures": failures,
                "complete_three_field_history": not failures and bool(dates),
                "private_bars_sha256": digest(path),
            })
    finally:
        client.disconnect()
    payload = {
        "artifact": "mf_direct_d1_recovery_liquidity_result_v1",
        "as_of_date": "2026-08-23",
        "status": "COMPLETE_READ_ONLY_HISTORICAL_LIQUIDITY_CHECK",
        "authority": {"research_only": True, "streaming_market_data": False, "account_requests": False, "orders": False, "trades": False},
        "lineage": {"recovery_census_sha256": digest(CENSUS)},
        "contracts": records,
        "adapter_controls": client.audit_controls(),
        "interpretation_boundary": "Historical IBKR daily last/bid/ask bars measure recent contract activity only. Bid and ask daily closes are not synchronized; their gap is a staleness diagnostic, not an executable spread. The result is not fill, margin or long-roll evidence.",
    }
    PUBLIC.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps({"status": payload["status"], "contracts": len(records), "orders": False, "trades": False}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
