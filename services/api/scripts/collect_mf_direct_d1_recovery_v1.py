#!/usr/bin/env python3
"""Collect the bounded MF-Direct smaller-expression recovery census."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from ib_insync import Contract


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))
load_dotenv(ROOT / "services/.env", override=False)

from app.core.config import settings
from app.fund_policy.mf_direct_d1_recovery_v1 import RECOVERY_CANDIDATES, validate_recovery_candidates
from app.integrations.ibkr.restricted_execution_evidence import RestrictedExecutionEvidenceClient


PUBLIC = ROOT / "docs/fund/mf-direct-d1-implementation-recovery-result-v1-2026-08-23.json"


def main() -> int:
    validate_recovery_candidates()
    payload: dict[str, object] = {
        "artifact": "mf_direct_d1_implementation_recovery_result_v1",
        "as_of_date": "2026-08-23",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "status": "PENDING",
        "authority": {"research_only": True, "market_data": False, "account_requests": False, "orders": False, "trades": False},
        "official_specification_sources": [
            "https://www.cmegroup.com/articles/2024/understanding-yield-futures.html",
            "https://www.cmegroup.com/markets/interest-rates/micro-treasury-futures.html",
        ],
        "contracts": [],
    }
    client = RestrictedExecutionEvidenceClient(
        settings.IBKR_HOST,
        settings.IBKR_PORT,
        settings.IBKR_MARKET_DATA_CLIENT_ID + 44,
        timeout=8.0,
    )
    try:
        records = []
        for d0_root, asset_class, symbol, exchange, trading_class, relation in RECOVERY_CANDIDATES:
            responses = client.qualifyContracts(
                Contract(secType="FUT", symbol=symbol, exchange=exchange, currency="USD")
            )
            matches = [item for item in responses if str(item.tradingClass) == trading_class]
            records.append({
                "d0_root": d0_root,
                "asset_class": asset_class,
                "requested_symbol": symbol,
                "expected_trading_class": trading_class,
                "economic_relation": relation,
                "status": "RESOLVED" if matches else "TRADING_CLASS_NOT_FOUND",
                "matches": [{
                    "con_id": int(item.conId),
                    "local_symbol": str(item.localSymbol),
                    "expiry": str(item.lastTradeDateOrContractMonth),
                    "multiplier": str(item.multiplier),
                    "min_tick": float(item.executionEvidenceDetails.minTick),
                    "long_name": str(item.executionEvidenceDetails.longName),
                    "real_expiration_date": str(item.executionEvidenceDetails.realExpirationDate),
                } for item in matches],
            })
        payload["contracts"] = records
        payload["status"] = "COMPLETE_READ_ONLY_RECOVERY_CENSUS" if all(
            item["status"] == "RESOLVED" for item in records
        ) else "COMPLETE_PARTIAL_RECOVERY_CENSUS"
        payload["adapter_controls"] = client.audit_controls()
        payload["interpretation"] = {
            "2YY_5YY_10Y_30Y": "Fixed-$10-DV01 yield contracts; require inverted direction and historical basis validation before substitution.",
            "MTN_MWN": "One-tenth-size price contracts tied to ultra-tenor futures; require basis validation against ZN/ZB.",
            "MZC": "One-tenth-size corn contract; identity and granularity recovery only, with roll/liquidity still untested.",
            "automatic_admission": False,
        }
    finally:
        client.disconnect()
    PUBLIC.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps({"status": payload["status"], "orders": False, "trades": False}, sort_keys=True))
    return 0 if payload["status"] == "COMPLETE_READ_ONLY_RECOVERY_CENSUS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
