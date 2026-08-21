#!/usr/bin/env python3
"""Collect one research-only live liquidity observation for the frozen G1 ETF."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from ib_insync import Contract


ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services" / "api"
OUTPUT = ROOT / "docs" / "fund" / "v17-g1-bnp-liquidity-observation-v1-2026-08-18.json"
sys.path.insert(0, str(API))

from app.integrations.ibkr.restricted_execution_evidence import (  # noqa: E402
    RestrictedExecutionEvidenceClient,
)


ISIN = "LU3307218399"
CON_ID = 895175677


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
        timeout=12.0,
    )
    try:
        request = Contract(
            conId=CON_ID,
            secType="STK",
            exchange="SBF",
            primaryExchange="SBF",
            currency="EUR",
        )
        resolved = client.qualifyContracts(request)
        exact = [item for item in resolved if getattr(item, "verifiedIsin", None) == ISIN]
        if len(exact) != 1 or int(getattr(exact[0], "conId", 0) or 0) != CON_ID:
            raise RuntimeError("exact frozen BNP contract did not qualify uniquely")
        observation = client.collect_quote_and_depth(
            exact[0], depth_rows=5, smart_depth=False
        )
        controls = client.audit_controls()
    finally:
        client.disconnect()

    quote = observation.get("quote") or {}
    bid = float(quote.get("bid") or 0)
    ask = float(quote.get("ask") or 0)
    midpoint = (bid + ask) / 2 if bid > 0 and ask >= bid else None
    relative_spread_bps = ((ask - bid) / midpoint * 10_000) if midpoint else None
    payload = {
        "artifact": "v17_g1_bnp_liquidity_observation_v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "instrument": {"isin": ISIN, "con_id": CON_ID, "route": "SBF", "currency": "EUR"},
        "observation": observation,
        "derived": {
            "midpoint": midpoint,
            "relative_spread_bps": relative_spread_bps,
            "two_sided_depth_levels": {
                side: sum(1 for row in observation.get("depth", []) if row.get("side") == side)
                for side in ("bid", "ask")
            },
        },
        "controls": controls,
        "interpretation": "One observation tests data and implementation plausibility only. It is not a stable liquidity estimate or investment evidence.",
        "authority": {
            "research": True,
            "account_access": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    raw = json.dumps(payload, indent=2, sort_keys=True).encode() + b"\n"
    OUTPUT.write_bytes(raw)
    print(json.dumps({
        "path": str(OUTPUT),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "has_quote": bool(quote),
        "depth_rows": len(observation.get("depth", [])),
        "error_count": len(observation.get("errors", [])),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
