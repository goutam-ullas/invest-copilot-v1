#!/usr/bin/env python3
"""Build the current outcome-blind 200-stock QV direct-index research target."""

from __future__ import annotations

import hashlib
import json
import math
import sys
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))
OWNER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
PRIVATE = OWNER / "qv-direct-index-v2/current-200-stock-target-2026-08-22.json"
PUBLIC = ROOT / "docs/fund/qv-direct-index-current-candidate-receipt-v1-2026-08-22.json"


def main() -> int:
    if PRIVATE.exists() or PUBLIC.exists():
        raise FileExistsError("current direct-index candidate already exists")
    from dotenv import load_dotenv
    load_dotenv(ROOT / "services/.env", override=False)
    from app.db import get_engine
    from app.fund_policy.qv_direct_index_v2 import construct_compressed_arms
    from app.fund_policy.v20_qv_confidence_data import build_domestic_chunk

    anchor = date.today().isoformat()
    with get_engine().connect() as connection:
        raw = build_domestic_chunk(connection, [anchor])[anchor]
    arms = construct_compressed_arms(raw, (200,))
    if arms is None:
        raise RuntimeError("current PIT universe cannot construct the 200-stock target")
    weights = arms["qv_direct_200"]
    canonical = json.dumps(weights, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    digest = hashlib.sha256(canonical).hexdigest()
    ordered = sorted(weights.items(), key=lambda item: (-item[1], item[0]))
    private_payload = {
        "artifact": "qv_direct_index_current_200_stock_target_v1",
        "as_of_date": anchor,
        "construction": "V2_POST_RESULT_STRUCTURAL_SENSITIVITY",
        "weights": dict(ordered),
        "weights_sha256": digest,
        "authority": {"research_only": True, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    PRIVATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    PRIVATE.write_text(json.dumps(private_payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    quantiles = sorted(weights.values())
    public_payload = {
        "artifact": "qv_direct_index_current_candidate_receipt_v1",
        "as_of_date": anchor,
        "status": "RESEARCH_TARGET_MATERIALIZED_NOT_ADMITTED",
        "private_weights_sha256": digest,
        "holding_count": len(weights),
        "weight_summary": {
            "minimum": min(weights.values()),
            "median": quantiles[len(quantiles) // 2],
            "maximum": max(weights.values()),
            "hhi": sum(value * value for value in weights.values()),
            "effective_holdings": 1.0 / sum(value * value for value in weights.values()),
            "weights_above_1pct": sum(value > 0.01 for value in weights.values()),
            "weights_above_2pct": sum(value > 0.02 for value in weights.values()),
        },
        "initial_entry_planning": {
            "orders_if_every_name_is_fractional_eligible": len(weights),
            "minimum_commission_usd_at_0_35_per_order": len(weights) * 0.35,
            "commission_fraction_at_100k_eur_and_1_17_usd_per_eur": len(weights) * 0.35 / 1.17 / 100_000,
            "five_bp_spread_sensitivity_eur_at_100k_sleeve": 50.0,
        },
        "next_checks": [
            "exact IBKR contract resolution and fractional-share eligibility for all 200 names",
            "live spread and minimum-order economics using read-only quotes",
            "corporate-action dividend tax-lot and cash-buffer operating design",
            "independent or prospective confirmation because V2 followed V1 results",
        ],
        "authority": {"research_only": True, "candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    PUBLIC.write_text(json.dumps(public_payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(public_payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
