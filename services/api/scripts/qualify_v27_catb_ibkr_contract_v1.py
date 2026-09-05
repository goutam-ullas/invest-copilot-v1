#!/usr/bin/env python3
"""Resolve the exact V27 CATB candidate through read-only IBKR contract details."""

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
OUTPUT = ROOT / "docs" / "fund" / "v27-catb-ibkr-contract-qualification-v1-2026-08-24.json"
sys.path.insert(0, str(API))

from app.integrations.ibkr.restricted_execution_evidence import (  # noqa: E402
    RestrictedExecutionEvidenceClient,
)


ISIN = "IE000UWJUW87"
ROUTES = (
    ("SMART", "EUR"),
    ("IBIS2", "EUR"),
    ("BVME.ETF", "EUR"),
    ("LSEETF", "USD"),
)


def _contract(exchange: str, currency: str) -> Contract:
    return Contract(
        symbol=ISIN,
        secType="STK",
        exchange=exchange,
        currency=currency,
        secIdType="ISIN",
        secId=ISIN,
    )


def main() -> int:
    load_dotenv(ROOT / "services" / ".env", override=False)
    if os.getenv("IBKR_ENABLED", "").lower() in {"1", "true", "yes", "on"}:
        raise RuntimeError("broad IBKR access must remain disabled")
    if os.getenv("IBKR_MARKET_DATA_READ_ONLY_ENABLED", "").lower() not in {
        "1", "true", "yes", "on",
    }:
        raise RuntimeError("read-only IBKR access must be enabled")
    client = RestrictedExecutionEvidenceClient(
        os.getenv("IBKR_HOST", "127.0.0.1"),
        int(os.getenv("IBKR_PORT", "4001")),
        int(os.getenv("IBKR_MARKET_DATA_CLIENT_ID", "72")) + 27,
        timeout=8.0,
    )
    attempts = []
    matches = {}
    try:
        for exchange, currency in ROUTES:
            route = f"STK:{exchange}:{currency}"
            try:
                resolved = client.qualifyContracts(_contract(exchange, currency))
            except (RuntimeError, TimeoutError) as exc:
                attempts.append({"route": route, "status": "ERROR", "detail": str(exc)[:240]})
                continue
            attempts.append({"route": route, "status": "RESOLVED" if resolved else "NO_MATCH"})
            for item in resolved:
                if str(getattr(item, "verifiedIsin", "") or "") != ISIN:
                    continue
                details = getattr(item, "executionEvidenceDetails", None)
                con_id = int(getattr(item, "conId", 0) or 0)
                matches[con_id] = {
                    "con_id": con_id,
                    "symbol": str(getattr(item, "symbol", "") or ""),
                    "local_symbol": str(getattr(item, "localSymbol", "") or ""),
                    "exchange": str(getattr(item, "exchange", "") or ""),
                    "primary_exchange": str(getattr(item, "primaryExchange", "") or ""),
                    "currency": str(getattr(item, "currency", "") or ""),
                    "verified_isin": ISIN,
                    "long_name": str(getattr(details, "longName", "") or ""),
                    "valid_exchanges": str(getattr(details, "validExchanges", "") or ""),
                    "order_types": str(getattr(details, "orderTypes", "") or ""),
                    "minimum_size": float(getattr(details, "minSize", 0) or 0),
                }
        controls = client.audit_controls()
    finally:
        client.disconnect()
    payload = {
        "artifact": "v27_catb_ibkr_contract_qualification_v1",
        "as_of": date.today().isoformat(),
        "candidate": "KRC Cat Bond UCITS ETF",
        "isin": ISIN,
        "status": (
            "CONTRACT_RESOLVED_ELIGIBILITY_AND_LIQUIDITY_NOT_VERIFIED"
            if matches else "NOT_RESOLVED_UNDER_TESTED_IBKR_ROUTES"
        ),
        "matches": list(matches.values()),
        "attempts": attempts,
        "controls": controls,
        "interpretation": (
            "Contract resolution proves identifier availability only. It does not prove "
            "Dutch retail eligibility, KID delivery, liquidity, cost, tax treatment or merit."
        ),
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
    raw = json.dumps(payload, indent=2, sort_keys=True).encode("ascii") + b"\n"
    OUTPUT.write_bytes(raw)
    print(json.dumps({
        "path": str(OUTPUT.relative_to(ROOT)),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "status": payload["status"],
        "matches": len(matches),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
