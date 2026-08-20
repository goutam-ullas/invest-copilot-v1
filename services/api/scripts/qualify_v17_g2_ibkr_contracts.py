#!/usr/bin/env python3
"""Resolve the frozen V17-G2 roster through IBKR contract details only."""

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
OUTPUT = ROOT / "docs" / "fund" / "v17-g2-ibkr-contract-qualification-v1-2026-08-18.json"
sys.path.insert(0, str(API))

from app.integrations.ibkr.restricted_execution_evidence import (  # noqa: E402
    RestrictedExecutionEvidenceClient,
)


ROSTER = (
    ("equity_market_neutral", "Fulcrum Thematic Equity Market Neutral F EUR", "LU2164659117"),
    ("diversified_absolute_return", "Fulcrum Diversified Absolute Return A EUR", "LU1561565588"),
)
ROUTES = (
    ("FUND", "SMART"),
    ("FUND", "ALLFUNDS"),
    ("FUND", "FUNDSERV"),
    ("FUND", ""),
    ("STK", "SMART"),
)


def _contract(isin: str, sec_type: str, exchange: str) -> Contract:
    return Contract(
        symbol=isin,
        secType=sec_type,
        exchange=exchange,
        currency="EUR",
        secIdType="ISIN",
        secId=isin,
    )


def _candidate(client: RestrictedExecutionEvidenceClient, role: str, name: str, isin: str) -> dict:
    attempts = []
    matches = {}
    for sec_type, exchange in ROUTES:
        route = f"{sec_type}:{exchange or 'blank'}:EUR"
        try:
            resolved = client.qualifyContracts(_contract(isin, sec_type, exchange))
        except (RuntimeError, TimeoutError) as exc:
            attempts.append({"route": route, "status": "ERROR", "detail": str(exc)[:240]})
            continue
        attempts.append({"route": route, "status": "RESOLVED" if resolved else "NO_MATCH"})
        for item in resolved:
            verified = str(getattr(item, "verifiedIsin", "") or "")
            if verified != isin:
                continue
            details = getattr(item, "executionEvidenceDetails", None)
            key = int(getattr(item, "conId", 0) or 0)
            matches[key] = {
                "con_id": key,
                "symbol": str(getattr(item, "symbol", "") or ""),
                "local_symbol": str(getattr(item, "localSymbol", "") or ""),
                "security_type": str(getattr(item, "secType", "") or ""),
                "exchange": str(getattr(item, "exchange", "") or ""),
                "primary_exchange": str(getattr(item, "primaryExchange", "") or ""),
                "currency": str(getattr(item, "currency", "") or ""),
                "verified_isin": verified,
                "long_name": str(getattr(details, "longName", "") or ""),
                "fund_family": str(getattr(details, "fundFamily", "") or ""),
                "fund_type": str(getattr(details, "fundType", "") or ""),
                "valid_exchanges": str(getattr(details, "validExchanges", "") or ""),
                "order_types": str(getattr(details, "orderTypes", "") or ""),
                "minimum_size": float(getattr(details, "minSize", 0) or 0),
            }
    return {
        "role": role,
        "candidate": name,
        "isin": isin,
        "status": "CONTRACT_RESOLVED_ELIGIBILITY_NOT_VERIFIED" if matches else "NOT_RESOLVED_UNDER_TESTED_IBKR_ROUTES",
        "matches": list(matches.values()),
        "attempts": attempts,
    }


def main() -> int:
    load_dotenv(ROOT / "services" / ".env", override=False)
    if os.getenv("IBKR_ENABLED", "").lower() in {"1", "true", "yes", "on"}:
        raise RuntimeError("broad IBKR access must remain disabled")
    if os.getenv("IBKR_MARKET_DATA_READ_ONLY_ENABLED", "").lower() not in {"1", "true", "yes", "on"}:
        raise RuntimeError("read-only IBKR access must be enabled")
    client = RestrictedExecutionEvidenceClient(
        os.getenv("IBKR_HOST", "127.0.0.1"),
        int(os.getenv("IBKR_PORT", "4001")),
        int(os.getenv("IBKR_MARKET_DATA_CLIENT_ID", "72")) + 25,
        timeout=8.0,
    )
    try:
        results = [_candidate(client, *item) for item in ROSTER]
        controls = client.audit_controls()
    finally:
        client.disconnect()
    payload = {
        "artifact": "v17_g2_ibkr_contract_qualification_v1",
        "as_of": date.today().isoformat(),
        "mode": "read_only_contract_details_only",
        "results": results,
        "controls": controls,
        "interpretation": "Contract resolution proves identifier availability only, not owner eligibility, dealing access, minimum size, liquidity, cost, tax treatment, or investment merit.",
        "authority": {
            "research": True,
            "market_data": False,
            "account_access": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    raw = json.dumps(payload, indent=2, sort_keys=True).encode() + b"\n"
    OUTPUT.write_bytes(raw)
    print(json.dumps({"path": str(OUTPUT), "sha256": hashlib.sha256(raw).hexdigest(), "statuses": [item["status"] for item in results]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
