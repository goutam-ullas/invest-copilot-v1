#!/usr/bin/env python3
"""Acquire a dated official iShares MCHI valuation snapshot for CNE1."""

from __future__ import annotations

import hashlib
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = (
    ROOT
    / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
    / "china-equity-v1/ishares-valuation-forward"
)
SOURCE_URL = (
    "https://www.blackrock.com/varnish-api/blk-one01-product-data/"
    "product-data/api/v2/get-product-data?appType=PRODUCT_PAGE&"
    "appSubType=ISHARES&targetSite=us-ishares&locale=en_US&"
    "portfolioId=239619&component=fundamentalsAndRisk&userType=individual"
)


def parse_snapshot(payload: bytes) -> dict:
    document = json.loads(payload)
    if document.get("productId") != 239619:
        raise ValueError("unexpected productId")
    points = document["componentsByNameMap"]["fundamentalsAndRisk"][
        "containersByNameMap"
    ]["default"]["dataPointsByNameMap"]
    pe = points["priceEarnings"]
    pb = points["priceBook"]
    if pe.get("asOfDate") != pb.get("asOfDate"):
        raise ValueError("P/E and P/B dates differ")
    as_of = str(pe["asOfDate"])
    if len(as_of) != 8 or not as_of.isdigit():
        raise ValueError("invalid valuation as-of date")
    pe_value = float(pe["value"])
    pb_value = float(pb["value"])
    if not (0 < pe_value < 100 and 0 < pb_value < 20):
        raise ValueError("valuation failed content-sanity bounds")
    return {
        "as_of_date": f"{as_of[:4]}-{as_of[4:6]}-{as_of[6:]}",
        "fund": "iShares MSCI China ETF",
        "portfolio_id": 239619,
        "ticker": "MCHI",
        "benchmark": "MSCI China Index (Net)",
        "price_to_earnings": pe_value,
        "price_to_book": pb_value,
        "method_note": (
            "Issuer portfolio characteristics; negative P/E and negative book "
            "values are excluded under the issuer definitions."
        ),
    }


def main() -> int:
    request = urllib.request.Request(
        SOURCE_URL, headers={"User-Agent": "Mozilla/5.0 CNE1 research"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = response.read()
    snapshot = parse_snapshot(payload)
    snapshot.update(
        {
            "acquired_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_url": SOURCE_URL,
            "source_payload_sha256": hashlib.sha256(payload).hexdigest(),
            "evidence_role": "prospective valuation observation only",
            "historical_pit_authority": False,
            "authority": {
                key: False
                for key in ("selection", "allocation", "deployment", "orders", "trades")
            },
        }
    )
    OUT.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = OUT / f"mchi-{snapshot['as_of_date']}.json"
    encoded = (json.dumps(snapshot, indent=2, sort_keys=True) + "\n").encode("ascii")
    if target.exists() and target.read_bytes() != encoded:
        raise ValueError(f"existing snapshot differs: {target}")
    target.write_bytes(encoded)
    print(json.dumps({"path": str(target), **snapshot}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
