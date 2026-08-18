"""Pure validation for the owned-data and FMP regional QV bridge audit."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping


US_EXCHANGES = {"XNAS", "XNYS", "ARCX", "BATS", "XASE", "XBOS", "OTC Link", None}
AUTHORITY = {
    "research_only": True,
    "source_coverage_only": True,
    "historical_backtest": False,
    "candidate_admission": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}


def canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("ascii") + b"\n"


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def summarize_provider_response(status: int, payload: Any, raw: bytes) -> dict[str, Any]:
    if isinstance(payload, list):
        shape = "list"
        count = len(payload)
        keys = sorted(payload[0]) if payload and isinstance(payload[0], Mapping) else []
    elif isinstance(payload, Mapping):
        shape = "object"
        count = 1
        keys = sorted(payload)
    else:
        shape = "non_json"
        count = 0
        keys = []
    provider_error = status >= 400 or any(
        str(key).lower() in {"error", "error message", "message"} for key in keys
    )
    return {
        "http_status": status,
        "shape": shape,
        "row_count": count,
        "field_names": keys,
        "provider_or_entitlement_error": provider_error,
        "body_sha256": sha256_bytes(raw),
        "economic_values_retained": False,
    }


def build_assessment(
    market_regions: list[Mapping[str, Any]],
    reference_exchanges: list[Mapping[str, Any]],
    fmp_probes: list[Mapping[str, Any]],
) -> dict[str, Any]:
    regions = {row.get("region") for row in market_regions}
    exchanges = {row.get("exchange") for row in reference_exchanges}
    if regions != {"us"}:
        raise ValueError("owned daily-price region boundary differs")
    if not exchanges or not exchanges.issubset(US_EXCHANGES):
        raise ValueError("owned PIT security-master exchange boundary differs")
    if len(fmp_probes) != 8:
        raise ValueError("exact two-symbol four-endpoint FMP probe is required")
    for row in fmp_probes:
        if row.get("endpoint") == "profile":
            if row.get("provider_or_entitlement_error") or row.get("row_count") != 1:
                raise ValueError("FMP profile identity probe differs")
        elif not row.get("provider_or_entitlement_error"):
            raise ValueError("unexpected FMP non-US history entitlement")

    payload = {
        "schema_version": "1.0",
        "artifact": "d5_qv_existing_regional_bridge_audit",
        "as_of": "2026-08-18",
        "owned_neon": {
            "daily_price_region_source_counts": [dict(row) for row in market_regions],
            "pit_security_master_exchange_counts": [dict(row) for row in reference_exchanges],
            "disposition": "US_ONLY_NOT_REGIONAL_QV_BRIDGE",
        },
        "fmp_starter": {
            "probes": [dict(row) for row in fmp_probes],
            "disposition": "IDENTITY_AVAILABLE_NON_US_HISTORY_ACTIONS_NOT_ENTITLED",
        },
        "decision": {
            "existing_owned_bridge_sufficient": False,
            "exact_blocker": (
                "non-US historical active/inactive security identity, prices, "
                "corporate actions, market capitalization, returns and FX lineage"
            ),
            "edinet_still_required_for_japan_filings": True,
            "new_provider_purchase_authorized": False,
        },
        "economic_values_retained": False,
        "authority": AUTHORITY,
    }
    payload["content_sha256"] = sha256_bytes(canonical_bytes(payload))
    return payload
