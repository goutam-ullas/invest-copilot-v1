#!/usr/bin/env python3
"""Reconfirm exact V17 product routes through IBKR contract details only."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from ib_insync import Contract


ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services" / "api"
OUTPUT = ROOT / "docs" / "fund" / "v17-g1-g2-product-route-evidence-v1-2026-08-18.json"
sys.path.insert(0, str(API))

from app.integrations.ibkr.restricted_execution_evidence import (  # noqa: E402
    RestrictedExecutionEvidenceClient,
)


PRODUCTS = (
    {
        "program": "V17-G1",
        "candidate": "Man Trend Alternative DNY H EUR Acc",
        "isin": "LU0424370004",
        "con_id": 542136220,
        "security_type": "FUND",
        "exchange": "ALLFUNDS",
        "currency": "EUR",
        "expected_returned_exchange": "ALLFUNDS",
        "expected_primary_exchange": "",
        "expected_valid_exchanges": ["ALLFUNDS"],
    },
    {
        "program": "V17-G1",
        "candidate": "BNP Paribas Easy Managed Futures UCITS ETF C",
        "isin": "LU3307218399",
        "con_id": 895175677,
        "security_type": "STK",
        "exchange": "SMART",
        "currency": "EUR",
        "expected_returned_exchange": "SMART",
        "expected_primary_exchange": "SBF",
        "expected_valid_exchanges": ["EBS", "FWB", "GETTEX", "IBIS", "SBF", "SMART"],
    },
    {
        "program": "V17-G2",
        "candidate": "Fulcrum Diversified Absolute Return A EUR",
        "isin": "LU1561565588",
        "con_id": 807651120,
        "security_type": "FUND",
        "exchange": "ALLFUNDS",
        "currency": "EUR",
        "expected_returned_exchange": "ALLFUNDS",
        "expected_primary_exchange": "",
        "expected_valid_exchanges": ["ALLFUNDS"],
    },
)


def _contract(product: dict) -> Contract:
    return Contract(
        conId=product["con_id"],
        secType=product["security_type"],
        exchange=product["exchange"],
        currency=product["currency"],
    )


def _string(value: object) -> str:
    return str(value or "")


def _detail_record(item: object) -> dict:
    details = getattr(item, "executionEvidenceDetails", None)
    return {
        "con_id": int(getattr(item, "conId", 0) or 0),
        "verified_isin": _string(getattr(item, "verifiedIsin", "")),
        "symbol": _string(getattr(item, "symbol", "")),
        "local_symbol": _string(getattr(item, "localSymbol", "")),
        "security_type": _string(getattr(item, "secType", "")),
        "exchange": _string(getattr(item, "exchange", "")),
        "primary_exchange": _string(getattr(item, "primaryExchange", "")),
        "currency": _string(getattr(item, "currency", "")),
        "long_name": _string(getattr(details, "longName", "")),
        "valid_exchanges": _string(getattr(details, "validExchanges", "")),
        "order_types_metadata": _string(getattr(details, "orderTypes", "")),
        "market_rule_ids": _string(getattr(details, "marketRuleIds", "")),
        "time_zone_id": _string(getattr(details, "timeZoneId", "")),
        "trading_hours": _string(getattr(details, "tradingHours", "")),
        "liquid_hours": _string(getattr(details, "liquidHours", "")),
        "minimum_tick": float(getattr(details, "minTick", 0) or 0),
        "minimum_size_metadata": float(getattr(details, "minSize", 0) or 0),
        "size_increment_metadata": float(getattr(details, "sizeIncrement", 0) or 0),
        "suggested_size_increment_metadata": float(
            getattr(details, "suggestedSizeIncrement", 0) or 0
        ),
    }


def _qualify_product(client: RestrictedExecutionEvidenceClient, product: dict) -> dict:
    try:
        resolved = client.qualifyContracts(_contract(product))
    except (RuntimeError, TimeoutError) as exc:
        return {
            **product,
            "status": "CONTRACT_DETAILS_ERROR_ACCOUNT_ELIGIBILITY_UNRESOLVED",
            "error": str(exc)[:300],
            "matches": [],
        }
    records = [_detail_record(item) for item in resolved]
    expected_valid_exchanges = set(product["expected_valid_exchanges"])
    exact = []
    for item in records:
        returned_valid_exchanges = {
            value.strip() for value in item["valid_exchanges"].split(",") if value.strip()
        }
        if (
            item["con_id"] == product["con_id"]
            and item["verified_isin"] == product["isin"]
            and item["security_type"] == product["security_type"]
            and item["currency"] == product["currency"]
            and item["exchange"] == product["expected_returned_exchange"]
            and item["primary_exchange"] == product["expected_primary_exchange"]
            and returned_valid_exchanges == expected_valid_exchanges
        ):
            exact.append(item)
    status = (
        "EXACT_PRODUCT_ROUTE_METADATA_VERIFIED_ACCOUNT_ELIGIBILITY_UNRESOLVED"
        if len(exact) == 1
        else "EXACT_PRODUCT_METADATA_NOT_UNIQUELY_VERIFIED_ACCOUNT_ELIGIBILITY_UNRESOLVED"
    )
    return {**product, "status": status, "matches": records}


def main() -> int:
    load_dotenv(ROOT / "services" / ".env", override=False)
    if os.getenv("IBKR_ENABLED", "").lower() in {"1", "true", "yes", "on"}:
        raise RuntimeError("broad IBKR access must remain disabled")
    if os.getenv("IBKR_MARKET_DATA_READ_ONLY_ENABLED", "").lower() not in {
        "1", "true", "yes", "on"
    }:
        raise RuntimeError("read-only IBKR access must be enabled")
    client = RestrictedExecutionEvidenceClient(
        os.getenv("IBKR_HOST", "127.0.0.1"),
        int(os.getenv("IBKR_PORT", "4001")),
        int(os.getenv("IBKR_MARKET_DATA_CLIENT_ID", "72")) + 26,
        timeout=8.0,
    )
    try:
        results = [_qualify_product(client, product) for product in PRODUCTS]
        controls = client.audit_controls()
    finally:
        client.disconnect()
    payload = {
        "artifact": "v17_g1_g2_product_route_evidence_v1",
        "as_of": date.today().isoformat(),
        "mode": "read_only_exact_contract_details_only",
        "results": results,
        "controls": controls,
        "interpretation": (
            "An exact match verifies product identity and an IBKR contract route only. "
            "Order-type and size fields are descriptive contract metadata, not an account "
            "permission, subscription minimum, executable quote, or dealing authorization. "
            "Exact owner-account eligibility remains unresolved. No account or portfolio "
            "request was made and no account data was retained; the connection handshake "
            "did emit a managed-account callback, which the restricted adapter discarded. "
            "No order, what-if, execution, holding, or position request was made."
        ),
        "authority": {
            "research": True,
            "contract_details": True,
            "market_data": False,
            "account_or_portfolio_requests": False,
            "account_data_retained": False,
            "managed_account_handshake_callback_discarded": bool(
                controls["handshake_managed_account_callbacks_discarded"]
            ),
            "holdings_or_positions": False,
            "orders_or_what_if": False,
            "executions": False,
            "allocation": False,
            "deployment": False,
            "trades": False,
        },
    }
    raw = json.dumps(payload, indent=2, sort_keys=True).encode() + b"\n"
    OUTPUT.write_bytes(raw)
    print(json.dumps({
        "path": str(OUTPUT),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "statuses": [item["status"] for item in results],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
