#!/usr/bin/env python3
"""Resolve V18 E2/E3 ETF identities through read-only IBKR contract details."""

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
sys.path.insert(0, str(ROOT / "services/api"))

from app.integrations.ibkr.restricted_execution_evidence import (  # noqa: E402
    RestrictedExecutionEvidenceClient,
)
from app.fund_policy.d5_qv_equity_etf_fidelity import PRODUCTS  # noqa: E402


OUTPUT = ROOT / "docs/fund/d5-qv-equity-etf-ibkr-qualification-v1-2026-08-18.json"
ROUTES = ("SMART", "IBIS2", "LSEETF")


def _contract(isin: str, exchange: str) -> Contract:
    return Contract(
        symbol=isin, secType="STK", exchange=exchange, currency="EUR",
        secIdType="ISIN", secId=isin,
    )


def _qualify(client: RestrictedExecutionEvidenceClient, role: str, product: dict) -> dict:
    matches = {}
    attempts = []
    for exchange in ROUTES:
        try:
            resolved = client.qualifyContracts(_contract(product["isin"], exchange))
        except (RuntimeError, TimeoutError) as exc:
            attempts.append({"exchange": exchange, "status": "ERROR", "detail": str(exc)[:240]})
            continue
        attempts.append({"exchange": exchange, "status": "RESOLVED" if resolved else "NO_MATCH"})
        for item in resolved:
            if str(getattr(item, "verifiedIsin", "") or "") != product["isin"]:
                continue
            details = getattr(item, "executionEvidenceDetails", None)
            con_id = int(getattr(item, "conId", 0) or 0)
            matches[con_id] = {
                "con_id": con_id,
                "verified_isin": product["isin"],
                "symbol": str(getattr(item, "symbol", "") or ""),
                "local_symbol": str(getattr(item, "localSymbol", "") or ""),
                "exchange": str(getattr(item, "exchange", "") or ""),
                "primary_exchange": str(getattr(item, "primaryExchange", "") or ""),
                "currency": str(getattr(item, "currency", "") or ""),
                "long_name": str(getattr(details, "longName", "") or ""),
                "valid_exchanges": str(getattr(details, "validExchanges", "") or ""),
                "minimum_tick": float(getattr(details, "minTick", 0) or 0),
                "minimum_size_metadata": float(getattr(details, "minSize", 0) or 0),
            }
    return {
        "role": role, "fund_name": product["name"], "isin": product["isin"],
        "status": "CONTRACTS_RESOLVED_ACCOUNT_ELIGIBILITY_UNRESOLVED" if matches else "NOT_RESOLVED",
        "matches": list(matches.values()), "attempts": attempts,
    }


def main() -> int:
    load_dotenv(ROOT / "services/.env", override=False)
    if os.getenv("IBKR_ENABLED", "").lower() in {"1", "true", "yes", "on"}:
        raise RuntimeError("broad IBKR access must remain disabled")
    if os.getenv("IBKR_MARKET_DATA_READ_ONLY_ENABLED", "").lower() not in {"1", "true", "yes", "on"}:
        raise RuntimeError("read-only IBKR access must be enabled")
    client = RestrictedExecutionEvidenceClient(
        os.getenv("IBKR_HOST", "127.0.0.1"), int(os.getenv("IBKR_PORT", "4001")),
        int(os.getenv("IBKR_MARKET_DATA_CLIENT_ID", "72")) + 28, timeout=8.0,
    )
    try:
        results = [_qualify(client, role, product) for role, product in PRODUCTS.items()]
        controls = client.audit_controls()
    finally:
        client.disconnect()
    payload = {
        "schema_version": "1.0", "artifact": "d5_qv_equity_etf_ibkr_qualification",
        "as_of": date.today().isoformat(), "mode": "read_only_contract_details_only",
        "results": results, "controls": controls,
        "interpretation": "Contract resolution establishes identifiers and routes only, not retail eligibility, executable liquidity, investment merit, admission or dealing authority.",
        "authority": {"market_data": False, "account_access": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    body = json.dumps(payload, indent=2, sort_keys=True).encode("ascii") + b"\n"
    OUTPUT.write_bytes(body)
    print(json.dumps({
        "output": str(OUTPUT), "sha256": hashlib.sha256(body).hexdigest(),
        "statuses": [row["status"] for row in results], "trades": False,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
