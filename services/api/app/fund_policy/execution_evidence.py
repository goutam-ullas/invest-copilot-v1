"""Prospective execution-evidence records that remain in methodology development."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


SCHEMA_VERSION = "1.0"
SAMPLE_FRACTIONS = {"session_25": 0.25, "session_50": 0.50, "session_75": 0.75}
MAX_TARGET_DEVIATION_SECONDS = 300
MAX_QUOTE_FUTURE_SKEW_SECONDS = 2
MAX_COMPONENT_SKEW_SECONDS = 2
INFORMATIONAL_IBKR_CODES = {2104, 2106, 2107, 2108, 2119, 2157, 2158}
LEGACY_EXECUTION_IMPLEMENTATION_LINEAGES = (
    {
        "execution_evidence_builder_sha256": "b235bb942af2cb7cbc11c3beda9a37c0790cf994b3c996bdffc446ec27ac1f70",
        "adapter_sha256": "4c6a2bf1754ed8639ea0e8cc7d99ea2e5957908d1710d2b8f6161ce77f72863d",
        "collector_sha256": "4a66138861742ea824797707d48d12a2bb5c6719c35a9323b8657d4cdde1e9a8",
        "quote_age_semantics": "legacy_transport_age_gate",
    },
    {
        "execution_evidence_builder_sha256": "4f3357715b78a381e770069f59d4bdd9308c900dc4565836648330979a49b6a8",
        "adapter_sha256": "4c6a2bf1754ed8639ea0e8cc7d99ea2e5957908d1710d2b8f6161ce77f72863d",
        "collector_sha256": "4a66138861742ea824797707d48d12a2bb5c6719c35a9323b8657d4cdde1e9a8",
        "quote_age_semantics": "legacy_transport_age_gate",
    },
    {
        "execution_evidence_builder_sha256": "ffac2f4c620a59c3f5e1af3e6fb3a53b582592289c3b8e42448df2dc9d44d5e7",
        "adapter_sha256": "40730266ddf3dddee34cc50e43f6df90eeef87cea7e16c7e9b71f482992d03dd",
        "collector_sha256": "4a66138861742ea824797707d48d12a2bb5c6719c35a9323b8657d4cdde1e9a8",
        "quote_age_semantics": "last_state_change_diagnostic",
    },
)
STATIC_LINEAGE_KEYS = {
    "registry_sha256",
    "methodology_acceptance_reference",
    "methodology_acceptance_sha256",
    "methodology_not_before_date",
    "managed_futures_acceptance_sha256",
    "adapter_version",
    "adapter_sha256",
    "execution_evidence_builder_sha256",
    "collector_sha256",
    "gateway_attestation",
}


def _aware(value: datetime, label: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")
    return value


def parse_ibkr_liquid_session(
    liquid_hours: str, timezone_id: str, *, local_date: str
) -> tuple[datetime, datetime]:
    """Return the single regular session for a local calendar date."""
    zone = ZoneInfo(timezone_id)
    matches: list[tuple[datetime, datetime]] = []
    for segment in liquid_hours.split(";"):
        if not segment or segment.endswith(":CLOSED") or "-" not in segment:
            continue
        start_raw, end_raw = segment.split("-", 1)
        if ":" not in start_raw:
            continue
        start_date, start_time = start_raw.split(":", 1)
        if start_date != local_date.replace("-", ""):
            continue
        if ":" in end_raw:
            end_date, end_time = end_raw.split(":", 1)
        else:
            end_date, end_time = start_date, end_raw
        start = datetime.strptime(start_date + start_time, "%Y%m%d%H%M").replace(tzinfo=zone)
        end = datetime.strptime(end_date + end_time, "%Y%m%d%H%M").replace(tzinfo=zone)
        if end <= start:
            raise ValueError("IBKR liquid session end must follow start")
        matches.append((start, end))
    if len(matches) != 1:
        raise ValueError("exactly one IBKR liquid session is required for the local date")
    return matches[0]


def ibkr_liquid_session_or_none(
    liquid_hours: str, timezone_id: str, *, local_date: str
) -> tuple[datetime, datetime] | None:
    """Return no session only when IBKR explicitly marks the date closed."""

    compact_date = local_date.replace("-", "")
    if f"{compact_date}:CLOSED" in liquid_hours.split(";"):
        return None
    return parse_ibkr_liquid_session(
        liquid_hours, timezone_id, local_date=local_date,
    )


def session_target(open_at: datetime, close_at: datetime, sample_label: str) -> datetime:
    open_at, close_at = _aware(open_at, "session open"), _aware(close_at, "session close")
    if close_at <= open_at or sample_label not in SAMPLE_FRACTIONS:
        raise ValueError("invalid regular session or sample label")
    return open_at + (close_at - open_at) * SAMPLE_FRACTIONS[sample_label]


def build_execution_observation(
    *,
    owner_profile_id: str,
    instrument: dict[str, Any],
    venue_scope: str,
    sample_label: str,
    session_open: datetime,
    session_close: datetime,
    collected_at: datetime,
    quote: dict[str, Any] | None,
    depth: list[dict[str, Any]],
    depth_rows_requested: int,
    request_errors: list[dict[str, Any]],
    connection_events: list[dict[str, Any]],
    lineage: dict[str, Any],
) -> dict[str, Any]:
    if venue_scope not in {"SMART", "PRIMARY"}:
        raise ValueError("venue scope must be SMART or PRIMARY")
    if not 1 <= depth_rows_requested <= 10:
        raise ValueError("depth rows requested must be between 1 and 10")
    expected_exchange = (
        "SMART" if venue_scope == "SMART" else instrument.get("primary_exchange")
    )
    if instrument.get("exchange") != expected_exchange:
        raise ValueError("instrument exchange does not match the declared venue scope")
    collected_at = _aware(collected_at, "collection timestamp")
    target = session_target(session_open, session_close, sample_label)
    deviation = abs((collected_at.astimezone(timezone.utc) - target.astimezone(timezone.utc)).total_seconds())
    blockers: list[str] = []
    not_before = datetime.fromisoformat(str(lineage.get("methodology_not_before_date")))
    if not_before.tzinfo is not None:
        raise ValueError("methodology not-before boundary must be a calendar date")
    if collected_at.astimezone(session_open.tzinfo).date() < not_before.date():
        blockers.append("before_accepted_methodology_development_window")
    if not (session_open <= collected_at.astimezone(session_open.tzinfo) <= session_close):
        blockers.append("outside_regular_session")
    if deviation > MAX_TARGET_DEVIATION_SECONDS:
        blockers.append("outside_preregistered_sampling_tolerance")

    normalized_quote = None
    quote_received_at = None
    if quote is None:
        blockers.append("simultaneous_bid_ask_missing")
    else:
        exchange_at = datetime.fromisoformat(str(quote.get("exchange_at")))
        received_at = datetime.fromisoformat(str(quote.get("received_at")))
        _aware(exchange_at, "quote exchange timestamp")
        _aware(received_at, "quote receipt timestamp")
        bid, ask = float(quote.get("bid", math.nan)), float(quote.get("ask", math.nan))
        bid_size = float(quote.get("bid_size", math.nan))
        ask_size = float(quote.get("ask_size", math.nan))
        age = (received_at - exchange_at).total_seconds()
        quote_received_at = received_at
        if not all(math.isfinite(value) and value > 0 for value in (bid, ask, bid_size, ask_size)):
            blockers.append("invalid_bid_ask_or_size")
        if math.isfinite(bid) and math.isfinite(ask) and bid >= ask:
            blockers.append("locked_or_crossed_quote")
        # IBKR's tick-by-tick event time is the last time the displayed quote
        # state changed, not a transport timestamp. A live callback can validly
        # carry an older event time when the current book is unchanged.
        if age < -MAX_QUOTE_FUTURE_SKEW_SECONDS:
            blockers.append("quote_exchange_timestamp_after_receipt")
        if abs((received_at.astimezone(timezone.utc) - target.astimezone(timezone.utc)).total_seconds()) > MAX_TARGET_DEVIATION_SECONDS:
            blockers.append("quote_outside_preregistered_sampling_tolerance")
        if not (
            session_open
            <= received_at.astimezone(session_open.tzinfo)
            <= session_close
        ):
            blockers.append("quote_outside_regular_session")
        normalized_quote = {
            "exchange_at": exchange_at.isoformat(),
            "received_at": received_at.isoformat(),
            "bid": bid,
            "ask": ask,
            "bid_size": bid_size,
            "ask_size": ask_size,
            "quote_age_seconds": age,
            "quote_age_semantics": "last_bid_ask_state_change_to_local_receipt",
            "bid_ask_timestamp_skew_seconds": 0,
            "spread_bps": 10000 * (ask - bid) / ((ask + bid) / 2) if bid > 0 and ask > bid else None,
        }

    depth_sides: set[str] = set()
    depth_counts = {"bid": 0, "ask": 0}
    depth_positions = {"bid": set(), "ask": set()}
    depth_prices: dict[str, dict[int, float]] = {"bid": {}, "ask": {}}
    depth_times: list[datetime] = []
    normalized_depth: list[dict[str, Any]] = []
    expected_smart_depth = venue_scope == "SMART"
    for item in depth:
        try:
            side = str(item["side"])
            position = int(item["position"])
            price = float(item["price"])
            size = float(item["size"])
            received_at = datetime.fromisoformat(str(item["received_at"]))
            _aware(received_at, "depth receipt timestamp")
        except (KeyError, TypeError, ValueError):
            blockers.append("invalid_depth_row")
            continue
        depth_times.append(received_at)
        if abs((received_at.astimezone(timezone.utc) - target.astimezone(timezone.utc)).total_seconds()) > MAX_TARGET_DEVIATION_SECONDS:
            blockers.append("depth_outside_preregistered_sampling_tolerance")
        if not (
            session_open
            <= received_at.astimezone(session_open.tzinfo)
            <= session_close
        ):
            blockers.append("depth_outside_regular_session")
        if (
            side not in {"bid", "ask"}
            or position < 0
            or not math.isfinite(price)
            or price <= 0
            or not math.isfinite(size)
            or size <= 0
            or item.get("is_smart_depth") is not expected_smart_depth
        ):
            blockers.append("invalid_depth_row")
            continue
        depth_sides.add(side)
        depth_counts[side] += 1
        if position in depth_positions[side]:
            blockers.append("duplicate_depth_position")
        depth_positions[side].add(position)
        depth_prices[side][position] = price
        normalized_depth.append({
            "side": side,
            "position": position,
            "price": price,
            "size": size,
            "market_maker": (
                None if item.get("market_maker") is None else str(item.get("market_maker"))
            ),
            "is_smart_depth": expected_smart_depth,
            "received_at": received_at.isoformat(),
        })
    if depth_sides != {"bid", "ask"}:
        blockers.append("two_sided_depth_missing")
    if any(depth_counts[side] < depth_rows_requested for side in ("bid", "ask")):
        blockers.append("requested_depth_incomplete")
    expected_positions = set(range(depth_rows_requested))
    if any(depth_positions[side] != expected_positions for side in ("bid", "ask")):
        blockers.append("depth_positions_not_exact_and_contiguous")
    ordered_bids = [depth_prices["bid"][item] for item in sorted(depth_prices["bid"])]
    ordered_asks = [depth_prices["ask"][item] for item in sorted(depth_prices["ask"])]
    if any(left < right for left, right in zip(ordered_bids, ordered_bids[1:])):
        blockers.append("bid_depth_prices_not_monotonic")
    if any(left > right for left, right in zip(ordered_asks, ordered_asks[1:])):
        blockers.append("ask_depth_prices_not_monotonic")
    if ordered_bids and ordered_asks and ordered_bids[0] >= ordered_asks[0]:
        blockers.append("depth_book_locked_or_crossed")
    component_times = depth_times + ([quote_received_at] if quote_received_at else [])
    if component_times:
        component_span = (
            max(item.astimezone(timezone.utc) for item in component_times)
            - min(item.astimezone(timezone.utc) for item in component_times)
        ).total_seconds()
        if component_span > MAX_COMPONENT_SKEW_SECONDS:
            blockers.append("quote_depth_component_skew_exceeds_limit")
    else:
        component_span = None
    if normalized_quote and ordered_bids and ordered_asks and (
        not math.isclose(ordered_bids[0], normalized_quote["bid"], rel_tol=0, abs_tol=1e-9)
        or not math.isclose(ordered_asks[0], normalized_quote["ask"], rel_tol=0, abs_tol=1e-9)
    ):
        blockers.append("quote_depth_top_of_book_mismatch")
    if request_errors:
        blockers.append("ibkr_request_errors_present")
    if any(item.get("code") not in INFORMATIONAL_IBKR_CODES for item in connection_events):
        blockers.append("fatal_ibkr_connection_event_present")
    adapter_controls = lineage.get("adapter_controls") or {}
    request_counts = adapter_controls.get("request_counts") or {}
    if (
        adapter_controls.get("restricted_request_surface_observed") is not True
        or adapter_controls.get("account_order_methods_exposed_by_adapter") is not False
        or adapter_controls.get("orders_or_executions_requested") is not False
        or int(adapter_controls.get("unsolicited_account_or_order_callbacks_discarded", -1)) != 0
        or int(request_counts.get("account_portfolio", -1)) != 0
        or int(request_counts.get("orders_executions", -1)) != 0
    ):
        blockers.append("adapter_read_only_audit_failed")

    return {
        "schema_version": SCHEMA_VERSION,
        "artifact": "stage2_ibkr_prospective_execution_observation",
        "owner_profile_id": owner_profile_id,
        "instrument": instrument,
        "venue_scope": venue_scope,
        "sample": {
            "label": sample_label,
            "fraction": SAMPLE_FRACTIONS[sample_label],
            "session_open": session_open.isoformat(),
            "session_close": session_close.isoformat(),
            "target_at": target.isoformat(),
            "collected_at": collected_at.isoformat(),
            "absolute_target_deviation_seconds": deviation,
            "maximum_target_deviation_seconds": MAX_TARGET_DEVIATION_SECONDS,
        },
        "simultaneous_quote": normalized_quote,
        "depth": normalized_depth,
        "depth_collection": {
            "rows_requested_per_side": depth_rows_requested,
            "rows_observed": depth_counts,
            "maximum_component_skew_seconds": MAX_COMPONENT_SKEW_SECONDS,
            "observed_component_span_seconds": component_span,
        },
        "request_errors": request_errors,
        "connection_events": connection_events,
        "lineage": lineage,
        "methodology_state": {
            "development_observation": not blockers,
            "blockers": sorted(set(blockers)),
            "historical_bar_spread_proxy_used": False,
            "planned_tranche_defined": False,
            "depth_capacity_gate_eligible": False,
            "premium_discount_gate_eligible": False,
            "admission_gate_eligible": False,
        },
        "controls": {
            "private_storage_only": True,
            "database_mutation_performed": False,
            "candidate_admission_granted": False,
            "allocation_approved": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }


def write_private_observation(root: Path, payload: dict[str, Any]) -> tuple[Path, str]:
    instrument_id = str(payload["instrument"]["instrument_id"])
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,127}", instrument_id):
        raise ValueError("instrument ID is unsafe for private observation storage")
    root = root.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    venue = str(payload["venue_scope"]).lower()
    collected = datetime.fromisoformat(payload["sample"]["collected_at"])
    filename = f"{collected.astimezone(timezone.utc):%Y%m%dT%H%M%S.%fZ}-{instrument_id}-{venue}.json"
    path = (root / filename).resolve()
    if path.parent != root:
        raise ValueError("private observation path escapes its root")
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode()
    digest = hashlib.sha256(encoded).hexdigest()
    manifest_path = path.with_suffix(".manifest.json")
    manifest = {
        "schema_version": "1.0",
        "artifact": "stage2_ibkr_private_execution_observation_manifest",
        "observation_file": path.name,
        "observation_sha256": digest,
        "owner_profile_id": payload["owner_profile_id"],
        "instrument_id": instrument_id,
        "collected_at": payload["sample"]["collected_at"],
        "builder_sha256": payload["lineage"]["execution_evidence_builder_sha256"],
    }
    try:
        with path.open("xb") as handle:
            os.chmod(path, 0o600)
            handle.write(encoded)
        with manifest_path.open("x", encoding="utf-8") as handle:
            os.chmod(manifest_path, 0o600)
            json.dump(manifest, handle, indent=2, sort_keys=True)
            handle.write("\n")
    except Exception:
        path.unlink(missing_ok=True)
        manifest_path.unlink(missing_ok=True)
        raise
    return path, digest


def validate_private_observation(
    path: Path, *, expected_owner_profile_id: str, expected_lineage: dict[str, Any]
) -> dict[str, Any]:
    path = path.resolve()
    manifest_path = path.with_suffix(".manifest.json")
    if not path.is_file() or not manifest_path.is_file() or path.parent != manifest_path.parent:
        raise ValueError("private observation and sidecar manifest are required")
    payload = json.loads(path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if set(manifest) != {
        "schema_version", "artifact", "observation_file", "observation_sha256",
        "owner_profile_id", "instrument_id", "collected_at", "builder_sha256",
    }:
        raise ValueError("private observation manifest schema is invalid")
    if (
        manifest.get("schema_version") != "1.0"
        or manifest.get("artifact")
        != "stage2_ibkr_private_execution_observation_manifest"
        or manifest.get("observation_file") != path.name
        or manifest.get("observation_sha256") != hashlib.sha256(path.read_bytes()).hexdigest()
        or manifest.get("owner_profile_id") != expected_owner_profile_id
    ):
        raise ValueError("private observation manifest binding is invalid")
    if set(payload) != {
        "schema_version", "artifact", "owner_profile_id", "instrument", "venue_scope",
        "sample", "simultaneous_quote", "depth", "depth_collection", "request_errors",
        "connection_events", "lineage", "methodology_state", "controls",
    }:
        raise ValueError("private execution observation schema is invalid")
    sample = payload.get("sample") or {}
    depth_collection = payload.get("depth_collection") or {}
    try:
        rebuilt = build_execution_observation(
            owner_profile_id=str(payload.get("owner_profile_id")),
            instrument=dict(payload.get("instrument") or {}),
            venue_scope=str(payload.get("venue_scope")),
            sample_label=str(sample.get("label")),
            session_open=datetime.fromisoformat(str(sample.get("session_open"))),
            session_close=datetime.fromisoformat(str(sample.get("session_close"))),
            collected_at=datetime.fromisoformat(str(sample.get("collected_at"))),
            quote=payload.get("simultaneous_quote"),
            depth=list(payload.get("depth") or []),
            depth_rows_requested=int(depth_collection.get("rows_requested_per_side")),
            request_errors=list(payload.get("request_errors") or []),
            connection_events=list(payload.get("connection_events") or []),
            lineage=dict(payload.get("lineage") or {}),
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"private execution observation cannot be rebuilt: {exc}") from None
    payload_lineage = payload.get("lineage") or {}
    implementation = next((
        item for item in LEGACY_EXECUTION_IMPLEMENTATION_LINEAGES
        if all(payload_lineage.get(key) == item[key] for key in (
            "execution_evidence_builder_sha256", "adapter_sha256", "collector_sha256",
        ))
    ), None)
    if implementation and implementation["quote_age_semantics"] == "legacy_transport_age_gate":
        quote = rebuilt.get("simultaneous_quote")
        if quote is not None:
            quote.pop("quote_age_semantics", None)
            age = quote.get("quote_age_seconds")
            if isinstance(age, (int, float)) and not isinstance(age, bool) and (
                age < 0 or age > 2
            ):
                blockers = set((rebuilt.get("methodology_state") or {}).get("blockers") or ())
                blockers.discard("quote_exchange_timestamp_after_receipt")
                blockers.add("quote_age_exceeds_methodology_limit")
                rebuilt["methodology_state"]["blockers"] = sorted(blockers)
                rebuilt["methodology_state"]["development_observation"] = not blockers
    if rebuilt != payload:
        raise ValueError("private execution observation derived fields do not reproduce")
    controls = payload.get("controls") or {}
    if set(controls) != {
        "private_storage_only", "database_mutation_performed",
        "candidate_admission_granted", "allocation_approved",
        "capital_deployment_authorized", "orders_authorized", "trades_authorized",
    }:
        raise ValueError("private execution observation controls schema is invalid")
    methodology = payload.get("methodology_state") or {}
    lineage = payload.get("lineage") or {}
    if set(expected_lineage) != STATIC_LINEAGE_KEYS:
        raise ValueError("external expected execution lineage schema is invalid")
    if set(lineage) != STATIC_LINEAGE_KEYS | {"adapter_controls"}:
        raise ValueError("private execution observation lineage schema is invalid")
    if {key: lineage.get(key) for key in STATIC_LINEAGE_KEYS} != expected_lineage:
        raise ValueError("private execution observation external lineage mismatch")
    adapter_controls = lineage.get("adapter_controls") or {}
    if set(adapter_controls) != {
        "request_counts", "handshake_managed_account_callbacks_discarded",
        "unsolicited_account_or_order_callbacks_discarded",
        "global_ibkr_errors_observed", "restricted_request_surface_observed",
        "account_order_methods_exposed_by_adapter", "orders_or_executions_requested",
    } or set(adapter_controls.get("request_counts") or {}) != {
        "contract_details", "tick_by_tick_bid_ask", "market_depth",
        "account_portfolio", "orders_executions",
    }:
        raise ValueError("private execution observation adapter audit schema is invalid")
    if (
        payload.get("schema_version") != SCHEMA_VERSION
        or payload.get("artifact") != "stage2_ibkr_prospective_execution_observation"
        or payload.get("owner_profile_id") != expected_owner_profile_id
        or manifest.get("instrument_id") != (payload.get("instrument") or {}).get("instrument_id")
        or manifest.get("collected_at") != (payload.get("sample") or {}).get("collected_at")
        or manifest.get("builder_sha256")
        != lineage.get("execution_evidence_builder_sha256")
        or manifest.get("builder_sha256")
        != expected_lineage.get("execution_evidence_builder_sha256")
        or controls.get("private_storage_only") is not True
        or any(controls.get(key) is not False for key in (
            "database_mutation_performed", "candidate_admission_granted",
            "allocation_approved", "capital_deployment_authorized", "orders_authorized",
            "trades_authorized",
        ))
        or methodology.get("development_observation")
        is not (not bool(methodology.get("blockers")))
        or any(methodology.get(key) is not False for key in (
            "historical_bar_spread_proxy_used", "planned_tranche_defined",
            "depth_capacity_gate_eligible", "premium_discount_gate_eligible",
            "admission_gate_eligible",
        ))
    ):
        raise ValueError("private execution observation controls or lineage are invalid")
    return payload
