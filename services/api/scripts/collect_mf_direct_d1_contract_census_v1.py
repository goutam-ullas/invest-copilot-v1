#!/usr/bin/env python3
"""Collect a read-only IBKR futures contract census; never request orders."""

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
from app.fund_policy.mf_direct_d1_contracts_v1 import CONTRACT_CANDIDATES, validate_candidates
from app.integrations.ibkr.restricted_execution_evidence import RestrictedExecutionEvidenceClient


PUBLIC = ROOT / "docs/fund/mf-direct-d1-contract-census-result-v2-2026-08-23.json"


def main() -> int:
    validate_candidates()
    started = datetime.now(timezone.utc)
    payload: dict[str, object] = {
        "artifact": "mf_direct_d1_contract_census_result_v2",
        "as_of_date": "2026-08-23",
        "started_at": started.isoformat(),
        "status": "PENDING",
        "contracts": [],
        "request_scope": "contract_details_only",
        "authority": {"research_only": True, "account_requests": False, "market_data": False, "derivatives_activation": False, "orders": False, "trades": False},
    }
    client = None
    try:
        client = RestrictedExecutionEvidenceClient(
            settings.IBKR_HOST,
            settings.IBKR_PORT,
            settings.IBKR_MARKET_DATA_CLIENT_ID + 41,
            timeout=8.0,
        )
        records = []
        for source, asset_class, root, exchange, expression, expected_trading_class in CONTRACT_CANDIDATES:
            record = {
                "d0_root": source,
                "asset_class": asset_class,
                "requested_root": root,
                "requested_exchange": exchange,
                "expression": expression,
                "expected_trading_class": expected_trading_class,
                "matches": [],
                "status": "PENDING",
            }
            try:
                responses = client.qualifyContracts(
                    Contract(secType="FUT", symbol=root, exchange=exchange, currency="USD")
                )
                matches = [
                    item for item in responses
                    if str(getattr(item, "tradingClass", "")) == expected_trading_class
                ]
                record["matches"] = [
                    {
                        "con_id": int(item.conId),
                        "symbol": str(item.symbol),
                        "trading_class": str(item.tradingClass),
                        "local_symbol": str(item.localSymbol),
                        "expiry": str(item.lastTradeDateOrContractMonth),
                        "multiplier": str(item.multiplier),
                        "exchange": str(item.exchange),
                        "currency": str(item.currency),
                        "min_tick": float(item.executionEvidenceDetails.minTick),
                        "long_name": str(item.executionEvidenceDetails.longName),
                        "real_expiration_date": str(item.executionEvidenceDetails.realExpirationDate),
                    }
                    for item in matches
                ]
                record["response_count"] = len(responses)
                record["status"] = "RESOLVED" if matches else "TRADING_CLASS_NOT_FOUND"
            except Exception as exc:
                record["status"] = "REQUEST_FAILED"
                record["failure_class"] = type(exc).__name__
                record["failure_message"] = str(exc)[:500]
            records.append(record)
        payload["contracts"] = records
        resolved = sum(record["status"] == "RESOLVED" for record in records)
        payload["status"] = (
            "COMPLETE_READ_ONLY_CONTRACT_DETAILS"
            if resolved == len(records)
            else "COMPLETE_PARTIAL_CONTRACT_DETAILS_WITH_ROOT_FAILURES"
        )
        payload["resolved_requests"] = resolved
        payload["failed_requests"] = len(records) - resolved
        payload["adapter_controls"] = client.audit_controls()
    except Exception as exc:
        payload["status"] = "BLOCKED_GATEWAY_UNAVAILABLE_OR_CONTRACT_REQUEST_FAILED"
        payload["failure_class"] = type(exc).__name__
        payload["failure_message"] = str(exc)[:500]
        payload["next_action"] = "Rerun unchanged after IB Gateway is logged in on the configured read-only API port."
    finally:
        if client is not None:
            client.disconnect()
    PUBLIC.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps({"status": payload["status"], "orders": False, "trades": False}, sort_keys=True))
    return 0 if str(payload["status"]).startswith("COMPLETE_") else 2


if __name__ == "__main__":
    raise SystemExit(main())
