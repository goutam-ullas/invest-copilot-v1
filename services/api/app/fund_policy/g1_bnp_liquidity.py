"""Frozen prospective liquidity gate for the G1 BNP managed-futures ETF."""

from __future__ import annotations

import json
import math
from datetime import datetime, time
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo


def load_registry(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    authority = payload.get("authority", {})
    if (
        payload.get("schema_version") != "1.0"
        or payload.get("candidate_id") != "G1_BNP_MANAGED_FUTURES"
        or payload.get("instrument", {}).get("isin") != "LU3307218399"
        or payload.get("instrument", {}).get("con_id") != 895175677
        or payload.get("sampling", {}).get("backfill_allowed") is not False
        or authority.get("research_only") is not True
        or any(authority.get(key) is not False for key in (
            "account_access", "allocation", "deployment", "orders", "trades",
        ))
    ):
        raise ValueError("G1 BNP liquidity registry differs")
    return payload


def collection_window(registry: Mapping[str, Any], now: datetime) -> tuple[datetime, datetime]:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("collection time must be timezone-aware")
    sampling = registry["sampling"]
    zone = ZoneInfo(sampling["timezone"])
    local = now.astimezone(zone)
    opened = datetime.combine(local.date(), time.fromisoformat(sampling["window_open_local"]), zone)
    closed = datetime.combine(local.date(), time.fromisoformat(sampling["window_close_local"]), zone)
    return opened, closed


def classify_observation(
    registry: Mapping[str, Any],
    observation: Mapping[str, Any],
    controls: Mapping[str, Any],
    *,
    now: datetime,
) -> dict[str, Any]:
    blockers: list[str] = []
    expected_counts = {
        "contract_details": 1,
        "tick_by_tick_bid_ask": 1,
        "market_depth": 1,
        "account_portfolio": 0,
        "orders_executions": 0,
    }
    if controls.get("request_counts") != expected_counts:
        blockers.append("restricted_request_counts_differ")
    if (
        controls.get("restricted_request_surface_observed") is not True
        or controls.get("orders_or_executions_requested") is not False
        or controls.get("account_order_methods_exposed_by_adapter") is not False
    ):
        blockers.append("restricted_adapter_controls_failed")
    if observation.get("errors") != []:
        blockers.append("request_errors")

    opened, closed = collection_window(registry, now)
    local_now = now.astimezone(opened.tzinfo)
    if local_now.weekday() >= 5 or not opened <= local_now <= closed:
        blockers.append("outside_frozen_window")
    quote = observation.get("quote")
    bid = ask = None
    if not isinstance(quote, Mapping):
        blockers.append("quote_missing")
    else:
        bid, ask = quote.get("bid"), quote.get("ask")
        if not all(
            isinstance(value, (int, float)) and math.isfinite(value) and value > 0
            for value in (bid, ask)
        ) or ask < bid:
            blockers.append("quote_invalid")
        try:
            received = datetime.fromisoformat(str(quote.get("received_at")))
            if received.tzinfo is None or not opened <= received.astimezone(opened.tzinfo) <= closed:
                blockers.append("quote_outside_frozen_window")
        except ValueError:
            blockers.append("quote_receipt_invalid")

    depth = observation.get("depth")
    if not isinstance(depth, list):
        blockers.append("depth_missing")
        depth = []
    for side in ("bid", "ask"):
        rows = sorted(
            (row for row in depth if isinstance(row, Mapping) and row.get("side") == side),
            key=lambda row: row.get("position", -1),
        )
        if [row.get("position") for row in rows] != list(range(5)):
            blockers.append(f"{side}_depth_incomplete")
            continue
        if not all(
            isinstance(row.get(key), (int, float))
            and math.isfinite(row[key]) and row[key] > 0
            for row in rows for key in ("price", "size")
        ):
            blockers.append(f"{side}_depth_invalid")
            continue
        top = bid if side == "bid" else ask
        if not isinstance(top, (int, float)) or not math.isclose(
            float(rows[0]["price"]), float(top), rel_tol=0, abs_tol=1e-9,
        ):
            blockers.append(f"{side}_depth_top_differs")

    midpoint = (float(bid) + float(ask)) / 2 if isinstance(bid, (int, float)) and isinstance(ask, (int, float)) and ask >= bid > 0 else None
    return {
        "status": "eligible" if not blockers else "invalid",
        "blockers": blockers,
        "midpoint": midpoint,
        "relative_spread_bps": ((float(ask) - float(bid)) / midpoint * 10_000) if midpoint else None,
    }
