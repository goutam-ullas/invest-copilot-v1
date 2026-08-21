"""Validation and cost measurements for the frozen E3 execution registry."""

from __future__ import annotations

import json
import math
from datetime import datetime, time, timezone
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo


REQUIRED = {"SPYI", "US_QUALITY", "US_VALUE"}
MAX_RECEIPT_SKEW_SECONDS = 15


def load_registry(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if (
        payload.get("schema_version") != "1.0"
        or payload.get("candidate_id") != "E3_US_QV_EQUAL"
        or set(payload.get("instruments", {})) != REQUIRED
        or payload.get("sampling", {}).get("backfill_allowed") is not False
        or any(value for key, value in payload.get("authority", {}).items() if key != "research_only")
    ):
        raise ValueError("E3 execution registry differs")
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


def measure_snapshot(
    registry: Mapping[str, Any], marks: Mapping[str, Mapping[str, Any]], *, now: datetime | None = None,
) -> dict[str, Any]:
    if set(marks) != REQUIRED:
        raise ValueError("exact E3 mark set required")
    rows, receipts = {}, []
    opened = closed = None
    if now is not None:
        opened, closed = collection_window(registry, now)
        if now.astimezone(opened.tzinfo).weekday() >= 5 or not opened <= now.astimezone(opened.tzinfo) <= closed:
            raise ValueError("E3 collection is outside its frozen Xetra window")
    for role in REQUIRED:
        expected, mark = registry["instruments"][role], marks[role]
        if any(mark.get(key) != expected[key] for key in expected):
            raise ValueError("E3 mark identity differs")
        bid, ask = mark.get("bid"), mark.get("ask")
        if not all(isinstance(value, (int, float)) and math.isfinite(value) and value > 0 for value in (bid, ask)) or ask < bid:
            raise ValueError("E3 quote is invalid")
        mid = (bid + ask) / 2
        rows[role] = {"bid": float(bid), "ask": float(ask), "mid": mid, "spread_bps": (ask - bid) / mid * 10_000}
        if now is not None:
            received = datetime.fromisoformat(str(mark.get("received_at")))
            if received.tzinfo is None or received.utcoffset() is None or not opened <= received.astimezone(opened.tzinfo) <= closed:
                raise ValueError("E3 quote receipt is outside its frozen window")
            receipts.append(received.astimezone(timezone.utc))
    if receipts and (max(receipts) - min(receipts)).total_seconds() > MAX_RECEIPT_SKEW_SECONDS:
        raise ValueError("E3 cross-instrument receipt skew exceeds limit")
    candidate_spread = 0.5 * rows["US_QUALITY"]["spread_bps"] + 0.5 * rows["US_VALUE"]["spread_bps"]
    return {
        "instruments": rows,
        "candidate_weighted_spread_bps": candidate_spread,
        "incremental_spread_vs_spyi_bps": candidate_spread - rows["SPYI"]["spread_bps"],
        "orders_created": False,
        "trades_authorized": False,
    }


def validate_collection_bundle(
    registry: Mapping[str, Any],
    observations: Mapping[str, Mapping[str, Any]],
    controls: Mapping[str, Any],
    *,
    now: datetime,
) -> dict[str, Any]:
    """Classify a retained E3 bundle without discarding invalid observations."""
    blockers: list[str] = []
    if set(observations) != REQUIRED:
        blockers.append("exact_observation_set_missing")
    expected_counts = {
        "contract_details": 3,
        "tick_by_tick_bid_ask": 3,
        "market_depth": 3,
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

    marks: dict[str, dict[str, Any]] = {}
    for role in sorted(REQUIRED):
        raw = observations.get(role)
        if not isinstance(raw, Mapping):
            continue
        if raw.get("errors") != []:
            blockers.append(f"{role}:request_errors")
        quote = raw.get("quote")
        if not isinstance(quote, Mapping):
            blockers.append(f"{role}:quote_missing")
            continue
        marks[role] = {**registry["instruments"][role], **quote}
        depth = raw.get("depth")
        if not isinstance(depth, list):
            blockers.append(f"{role}:depth_missing")
            continue
        for side in ("bid", "ask"):
            rows = sorted(
                (item for item in depth if isinstance(item, Mapping) and item.get("side") == side),
                key=lambda item: item.get("position", -1),
            )
            if [item.get("position") for item in rows] != list(range(5)):
                blockers.append(f"{role}:{side}_depth_incomplete")
                continue
            values = [(item.get("price"), item.get("size")) for item in rows]
            if not all(
                isinstance(value, (int, float)) and math.isfinite(value) and value > 0
                for pair in values for value in pair
            ):
                blockers.append(f"{role}:{side}_depth_invalid")
                continue
            expected_top = quote.get(side)
            if not isinstance(expected_top, (int, float)) or not math.isclose(
                float(rows[0]["price"]), float(expected_top), rel_tol=0, abs_tol=1e-9,
            ):
                blockers.append(f"{role}:{side}_depth_top_differs")

    measurement = None
    if not blockers:
        try:
            measurement = measure_snapshot(registry, marks, now=now)
        except (KeyError, TypeError, ValueError) as exc:
            blockers.append(f"measurement:{exc}")
    return {
        "status": "eligible" if not blockers else "invalid",
        "blockers": blockers,
        "measurement": measurement,
    }
