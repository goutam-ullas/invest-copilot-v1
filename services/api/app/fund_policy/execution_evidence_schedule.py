"""Fail-closed scheduling policy for prospective execution evidence."""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping
from zoneinfo import ZoneInfo

from app.fund_policy.execution_evidence import (
    LEGACY_EXECUTION_IMPLEMENTATION_LINEAGES,
    STATIC_LINEAGE_KEYS,
    ibkr_liquid_session_or_none,
    session_target,
    validate_private_observation,
)
from app.fund_policy.market_data_rebind import (
    rebind_input_reference,
    validate_market_data_rebind_authorization,
)
from app.fund_policy.managed_futures_acceptance import (
    validate_managed_futures_refresh_acceptance,
)
from app.fund_policy.owner_config import load_owner_profile
from app.fund_policy.reconciliation_acceptance import (
    validate_methodology_development_acceptance,
)
from app.integrations.ibkr.market_data import (
    load_market_data_registry,
    validate_runtime_gateway_attestation,
)


SCHEMA_VERSION = "1.0"
SAMPLE_FRACTIONS = {"session_25": 0.25, "session_50": 0.50, "session_75": 0.75}
MAX_TARGET_DEVIATION_SECONDS = 300
MINIMUM_REGULAR_SESSIONS = 20
MINIMUM_CALENDAR_DAYS = 30
PROVISIONAL_RESEARCH_MINIMUM_REGULAR_SESSIONS = 5
PROVISIONAL_RESEARCH_MINIMUM_CALENDAR_DAYS = 7
ALLOWED_VENUES = {"SMART", "PRIMARY"}
COLLECTOR_RESULT_KEYS = {
    "ok", "instrument_id", "venue_scope", "sample_label", "private_output",
    "observation_sha256", "methodology_development_observation", "blockers",
    "database_mutation_performed", "orders_created", "trades_authorized",
}

_TOP_LEVEL_KEYS = {
    "schema_version", "artifact", "owner_profile_id", "as_of_date",
    "owner_config", "accepted_registry", "methodology_acceptance",
    "managed_futures_acceptance", "private_observation_root", "schedule",
    "roster", "controls",
}
_OPTIONAL_TOP_LEVEL_KEYS = {"market_data_rebind_authorization"}
_REFERENCE_KEYS = {"reference", "sha256"}
_SCHEDULE_KEYS = {
    "sample_fractions", "maximum_target_deviation_seconds",
    "minimum_regular_sessions", "minimum_calendar_days",
    "collector_timeout_seconds",
}
_ROSTER_KEYS = {
    "instrument_id", "isin", "con_id", "symbol", "venue_scope", "exchange",
    "primary_exchange", "depth_rows", "enabled",
}
_CONTROL_KEYS = {
    "dry_run_default", "private_storage_only", "account_requests_permitted",
    "portfolio_requests_permitted", "order_requests_permitted",
    "execution_requests_permitted", "candidate_admission_granted",
    "capital_deployment_authorized", "orders_authorized", "trades_authorized",
}
_GATE_STATUSES = {"eligible", "invalid"}
_ADAPTER_VERSION = "1.0"
_SUBSTITUTION_AUTHORIZATION_GLOB = (
    "d3-execution-evidence-substitution-owner-authorization-*.json"
)
_TIMING_ONLY_BLOCKERS = {
    "outside_preregistered_sampling_tolerance",
    "quote_outside_preregistered_sampling_tolerance",
    "depth_outside_preregistered_sampling_tolerance",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _safe_repo_file(repo_root: Path, reference: Any, label: str) -> Path:
    root = repo_root.resolve()
    if not isinstance(reference, str) or not reference:
        raise ValueError(f"{label} reference is invalid")
    target = (root / reference).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise ValueError(f"{label} must reference an existing repository file")
    return target


def _bound_reference(
    repo_root: Path, raw: Any, label: str,
) -> tuple[str, str, Path]:
    item = _exact_keys(raw, _REFERENCE_KEYS, label)
    reference = item["reference"]
    digest = item["sha256"]
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
    ):
        raise ValueError(f"{label} hash is invalid")
    path = _safe_repo_file(repo_root, reference, label)
    if _sha256(path) != digest:
        raise ValueError(f"{label} hash mismatch")
    return reference, digest, path


def _safe_private_root(repo_root: Path, owner_profile_id: str, reference: Any) -> Path:
    expected = (
        repo_root.resolve() / "services" / "api" / ".fund-account-truth"
        / owner_profile_id / "execution-evidence"
    ).resolve()
    actual = (repo_root.resolve() / str(reference or "")).resolve()
    if actual != expected:
        raise ValueError("private observation root must match the owner-private boundary")
    return actual


def _exact_keys(payload: Any, expected: set[str], label: str) -> Mapping[str, Any]:
    if not isinstance(payload, dict) or set(payload) != expected:
        raise ValueError(f"{label} schema is invalid")
    return payload


def _plain_int(value: Any, label: str, *, minimum: int, maximum: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not minimum <= value <= maximum:
        raise ValueError(f"{label} is invalid")
    return value


@dataclass(frozen=True)
class RosterEntry:
    instrument_id: str
    isin: str
    con_id: int
    symbol: str
    venue_scope: str
    exchange: str
    primary_exchange: str
    depth_rows: int
    enabled: bool

    @property
    def slot_id(self) -> str:
        return f"{self.instrument_id}|{self.venue_scope}"


@dataclass(frozen=True)
class ExecutionEvidenceSchedule:
    repo_root: Path
    owner_profile_id: str
    owner_config_reference: str
    owner_config_sha256: str
    registry_reference: str
    registry_sha256: str
    methodology_acceptance_reference: str
    methodology_acceptance_sha256: str
    methodology_not_before_date: str
    managed_futures_acceptance_reference: str
    managed_futures_acceptance_sha256: str
    market_data_rebind_authorization_reference: str | None
    market_data_rebind_authorization_sha256: str | None
    superseded_registry_sha256: str | None
    private_observation_root: Path
    collector_timeout_seconds: int
    roster: tuple[RosterEntry, ...]
    registry: Mapping[str, Any]
    registry_lineage: Mapping[str, Any]


@dataclass(frozen=True)
class SessionMetadata:
    timezone_id: str
    liquid_hours: str


@dataclass(frozen=True)
class ScheduledAction:
    entry: RosterEntry
    sample_label: str
    session_date: str
    session_open: datetime | None
    session_close: datetime | None
    target_at: datetime | None
    window_open: datetime | None
    window_close: datetime | None
    status: str
    retained_status: str = "absent"
    existing_path: str | None = None


@dataclass(frozen=True)
class RetainedObservation:
    path: Path
    status: str
    slot_id: str | None
    session_date: str | None
    sample_label: str | None
    observation_sha256: str | None
    reasons: tuple[str, ...]
    payload: Mapping[str, Any] | None = None
    eligibility_basis: str = "preregistered_window"
    authorization_reference: str | None = None


def _authorized_timing_substitution(
    config: ExecutionEvidenceSchedule,
    path: Path,
    payload: Mapping[str, Any],
    blockers: tuple[str, ...],
) -> str | None:
    """Accept an exact owner-bound record whose only defects are timing-related."""
    if not blockers or not set(blockers).issubset(_TIMING_ONLY_BLOCKERS):
        return None
    sample = payload.get("sample") or {}
    instrument = payload.get("instrument") or {}
    docs_root = config.repo_root / "docs/fund"
    for authorization_path in sorted(docs_root.glob(_SUBSTITUTION_AUTHORIZATION_GLOB)):
        try:
            authorization = json.loads(authorization_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if (
            authorization.get("schema_version") != "1.0"
            or authorization.get("artifact")
            != "d3_execution_evidence_substitution_owner_authorization"
            or authorization.get("owner_profile_id") != config.owner_profile_id
            or authorization.get("session_date")
            != datetime.fromisoformat(str(sample.get("session_open"))).date().isoformat()
            or authorization.get("sample_label") != sample.get("label")
            or set(authorization.get("waived_blockers") or ()) != _TIMING_ONLY_BLOCKERS
        ):
            continue
        controls = authorization.get("controls") or {}
        if (
            controls.get("one_date_one_slot_only") is not True
            or controls.get("allocation_authorized") is not False
            or controls.get("orders_authorized") is not False
            or controls.get("trades_authorized") is not False
        ):
            continue
        digest = _sha256(path)
        matches = [
            item for item in authorization.get("accepted_observations") or ()
            if item == {
                "instrument_id": instrument.get("instrument_id"),
                "venue_scope": payload.get("venue_scope"),
                "observation_file": path.name,
                "observation_sha256": digest,
            }
        ]
        if len(matches) == 1:
            return str(authorization_path.relative_to(config.repo_root))
    return None


def load_execution_evidence_schedule(
    path: Path, *, owner_profile_id: str, repo_root: Path,
) -> ExecutionEvidenceSchedule:
    """Load and semantically validate an owner-bound evidence schedule."""
    raw_payload = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(raw_payload, dict)
        or set(raw_payload) not in (
            _TOP_LEVEL_KEYS,
            _TOP_LEVEL_KEYS | _OPTIONAL_TOP_LEVEL_KEYS,
        )
    ):
        raise ValueError("schedule schema is invalid")
    payload = raw_payload
    if (
        payload["schema_version"] != SCHEMA_VERSION
        or payload["artifact"] != "fund_execution_evidence_schedule"
        or payload["owner_profile_id"] != owner_profile_id
    ):
        raise ValueError("schedule owner or version mismatch")

    owner_ref, owner_hash, owner_path = _bound_reference(
        repo_root, payload["owner_config"], "owner config",
    )
    profile = load_owner_profile(owner_path)
    if profile.profile_id != owner_profile_id:
        raise ValueError("owner config semantics do not match schedule owner")

    registry_ref, registry_hash, registry_path = _bound_reference(
        repo_root, payload["accepted_registry"], "accepted registry",
    )
    registry, registry_lineage = load_market_data_registry(
        registry_path, owner_profile_id=owner_profile_id, repo_root=repo_root,
    )
    if registry_lineage.get("registry_sha256") != registry_hash:
        raise ValueError("accepted registry lineage hash mismatch")

    rebind_ref: str | None = None
    rebind_hash: str | None = None
    rebind_authorization: dict[str, Any] | None = None
    superseded_registry_sha256: str | None = None
    if "market_data_rebind_authorization" in payload:
        rebind_ref, rebind_hash, rebind_path = _bound_reference(
            repo_root,
            payload["market_data_rebind_authorization"],
            "market-data rebind authorization",
        )
        rebind_authorization = validate_market_data_rebind_authorization(
            rebind_path,
            repo_root=repo_root,
            owner_profile_id=owner_profile_id,
            accepted_registry_reference=registry_ref,
            accepted_registry_sha256=registry_hash,
        )
        _, superseded_registry_sha256 = rebind_input_reference(
            rebind_authorization, "superseded_stage2_market_data_registry",
        )

    methodology_ref, methodology_hash, methodology_path = _bound_reference(
        repo_root, payload["methodology_acceptance"], "methodology acceptance",
    )
    methodology = validate_methodology_development_acceptance(
        methodology_path, repo_root=repo_root, owner_profile_id=owner_profile_id,
    )
    not_before = (methodology.get("temporal_boundary") or {}).get(
        "first_complete_session_not_before_date"
    )
    try:
        date.fromisoformat(not_before)
    except (TypeError, ValueError):
        raise ValueError("methodology not-before date is invalid") from None

    managed_ref, managed_hash, managed_path = _bound_reference(
        repo_root, payload["managed_futures_acceptance"],
        "managed-futures acceptance",
    )
    validate_managed_futures_refresh_acceptance(
        managed_path, repo_root=repo_root, owner_profile_id=owner_profile_id,
        market_data_rebind_authorization=rebind_authorization,
    )

    schedule = _exact_keys(payload["schedule"], _SCHEDULE_KEYS, "sampling schedule")
    fractions = schedule["sample_fractions"]
    if (
        not isinstance(fractions, dict)
        or set(fractions) != set(SAMPLE_FRACTIONS)
        or any(
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(value)
            or float(value) != SAMPLE_FRACTIONS[label]
            for label, value in fractions.items()
        )
        or schedule["maximum_target_deviation_seconds"] != MAX_TARGET_DEVIATION_SECONDS
        or schedule["minimum_regular_sessions"] != MINIMUM_REGULAR_SESSIONS
        or schedule["minimum_calendar_days"] != MINIMUM_CALENDAR_DAYS
    ):
        raise ValueError("preregistered sampling schedule cannot be changed")
    timeout = _plain_int(
        schedule["collector_timeout_seconds"], "collector timeout",
        minimum=5, maximum=300,
    )

    registry_instruments = {
        item.get("instrument_id"): item for item in registry.get("instruments") or []
    }
    if not registry_instruments or None in registry_instruments:
        raise ValueError("accepted registry instruments are invalid")
    roster_raw = payload["roster"]
    if not isinstance(roster_raw, list) or not roster_raw:
        raise ValueError("nonempty execution-evidence roster required")
    roster: list[RosterEntry] = []
    slot_ids: set[str] = set()
    for raw in roster_raw:
        item = _exact_keys(raw, _ROSTER_KEYS, "roster entry")
        if item["venue_scope"] not in ALLOWED_VENUES or type(item["enabled"]) is not bool:
            raise ValueError("roster venue or enabled state is invalid")
        con_id = _plain_int(item["con_id"], "roster con_id", minimum=1, maximum=2**63 - 1)
        depth_rows = _plain_int(item["depth_rows"], "depth rows", minimum=1, maximum=10)
        accepted = registry_instruments.get(item["instrument_id"])
        if not accepted or any(
            item[key] != accepted.get(key)
            for key in ("isin", "con_id", "symbol", "primary_exchange")
        ):
            raise ValueError("roster identity does not match accepted registry")
        expected_exchange = (
            "SMART" if item["venue_scope"] == "SMART" else accepted.get("primary_exchange")
        )
        if item["exchange"] != expected_exchange:
            raise ValueError("roster exchange does not match venue semantics")
        entry = RosterEntry(
            instrument_id=item["instrument_id"], isin=item["isin"], con_id=con_id,
            symbol=item["symbol"], venue_scope=item["venue_scope"],
            exchange=item["exchange"], primary_exchange=item["primary_exchange"],
            depth_rows=depth_rows, enabled=item["enabled"],
        )
        if entry.slot_id in slot_ids:
            raise ValueError("duplicate instrument and venue roster slot")
        slot_ids.add(entry.slot_id)
        roster.append(entry)
    if not any(entry.enabled for entry in roster):
        raise ValueError("at least one execution-evidence roster slot must be enabled")

    controls = _exact_keys(payload["controls"], _CONTROL_KEYS, "schedule controls")
    if controls["dry_run_default"] is not True or controls["private_storage_only"] is not True:
        raise ValueError("safe schedule defaults are required")
    if any(
        controls[key] is not False
        for key in _CONTROL_KEYS - {"dry_run_default", "private_storage_only"}
    ):
        raise ValueError("schedule cannot grant account, portfolio, order, or capital authority")

    return ExecutionEvidenceSchedule(
        repo_root=repo_root.resolve(), owner_profile_id=owner_profile_id,
        owner_config_reference=owner_ref, owner_config_sha256=owner_hash,
        registry_reference=registry_ref, registry_sha256=registry_hash,
        methodology_acceptance_reference=methodology_ref,
        methodology_acceptance_sha256=methodology_hash,
        methodology_not_before_date=not_before,
        managed_futures_acceptance_reference=managed_ref,
        managed_futures_acceptance_sha256=managed_hash,
        market_data_rebind_authorization_reference=rebind_ref,
        market_data_rebind_authorization_sha256=rebind_hash,
        superseded_registry_sha256=superseded_registry_sha256,
        private_observation_root=_safe_private_root(
            repo_root, owner_profile_id, payload["private_observation_root"],
        ),
        collector_timeout_seconds=timeout, roster=tuple(roster),
        registry=registry, registry_lineage=registry_lineage,
    )


def _expected_instrument(config: ExecutionEvidenceSchedule, entry: RosterEntry) -> dict[str, Any]:
    accepted = next(
        item for item in config.registry["instruments"]
        if item["instrument_id"] == entry.instrument_id
    )
    return {
        "instrument_id": entry.instrument_id,
        "sleeve": accepted["sleeve"],
        "isin": entry.isin,
        "con_id": entry.con_id,
        "symbol": entry.symbol,
        "exchange": entry.exchange,
        "primary_exchange": entry.primary_exchange,
        "currency": accepted["currency"],
    }


def _expected_lineage(
    config: ExecutionEvidenceSchedule,
    gateway_attestation: Mapping[str, Any],
    entry: RosterEntry | None = None,
) -> dict[str, Any]:
    if entry is None and len(config.roster) == 1:
        entry = config.roster[0]
    sleeve = None
    if entry is not None:
        sleeve = next(
            item["sleeve"] for item in config.registry["instruments"]
            if item["instrument_id"] == entry.instrument_id
        )
    values = {
        "registry_sha256": config.registry_sha256,
        "methodology_acceptance_reference": config.methodology_acceptance_reference,
        "methodology_acceptance_sha256": config.methodology_acceptance_sha256,
        "methodology_not_before_date": config.methodology_not_before_date,
        "managed_futures_acceptance_sha256": (
            config.managed_futures_acceptance_sha256
            if sleeve == "managed_futures" else None
        ),
        "adapter_version": _ADAPTER_VERSION,
        "adapter_sha256": _sha256(
            config.repo_root / "services/api/app/integrations/ibkr/restricted_execution_evidence.py"
        ),
        "execution_evidence_builder_sha256": _sha256(
            config.repo_root / "services/api/app/fund_policy/execution_evidence.py"
        ),
        "collector_sha256": _sha256(
            config.repo_root / "services/api/scripts/collect_ibkr_execution_evidence.py"
        ),
        "gateway_attestation": dict(gateway_attestation),
    }
    if set(values) != STATIC_LINEAGE_KEYS:
        raise ValueError("scheduler execution lineage schema is invalid")
    return values


def _candidate_expected_lineages(
    config: ExecutionEvidenceSchedule,
    gateway_attestation: Mapping[str, Any],
    entry: RosterEntry,
) -> list[dict[str, Any]]:
    current = _expected_lineage(config, gateway_attestation, entry)
    implementations = [current]
    for legacy in LEGACY_EXECUTION_IMPLEMENTATION_LINEAGES:
        candidate = dict(current)
        for key in (
            "execution_evidence_builder_sha256", "adapter_sha256", "collector_sha256",
        ):
            candidate[key] = legacy[key]
        if candidate not in implementations:
            implementations.append(candidate)
    registry_hashes = [config.registry_sha256]
    if config.superseded_registry_sha256:
        registry_hashes.append(config.superseded_registry_sha256)
    candidates: list[dict[str, Any]] = []
    for implementation in implementations:
        for registry_sha256 in registry_hashes:
            candidate = {**implementation, "registry_sha256": registry_sha256}
            if candidate not in candidates:
                candidates.append(candidate)
    return candidates


def _validate_gateway_attestation(
    config: ExecutionEvidenceSchedule, raw: Any,
) -> dict[str, Any]:
    expected_keys = {
        "owner_profile_id", "host", "port", "client_id", "platform", "mode",
        "read_only_enabled", "attested_at", "evidence_reference", "evidence_sha256",
    }
    gateway = dict(_exact_keys(raw, expected_keys, "runtime gateway attestation"))
    client_id = _plain_int(gateway["client_id"], "gateway client ID", minimum=1, maximum=2**31 - 1)
    if gateway["owner_profile_id"] != config.owner_profile_id:
        raise ValueError("runtime gateway owner mismatch")
    if gateway["read_only_enabled"] is not True:
        raise ValueError("runtime gateway is not read-only")
    validate_runtime_gateway_attestation(
        gateway, config.registry_lineage, client_id=client_id,
    )
    return gateway


def _entry_for_payload(
    config: ExecutionEvidenceSchedule, payload: Mapping[str, Any],
) -> RosterEntry:
    instrument = payload.get("instrument") or {}
    matches = [
        entry for entry in config.roster
        if entry.enabled
        and entry.instrument_id == instrument.get("instrument_id")
        and entry.venue_scope == payload.get("venue_scope")
    ]
    if len(matches) != 1:
        raise ValueError("observation does not identify one enabled roster slot")
    return matches[0]


def validate_retained_observation(
    config: ExecutionEvidenceSchedule,
    path: Path,
    *,
    expected_action: ScheduledAction | None = None,
) -> RetainedObservation:
    """Validate a retained record and classify only clean methodology records eligible."""
    resolved = path.resolve()
    root = config.private_observation_root.resolve()
    if resolved.parent != root or resolved.suffix != ".json" or resolved.name.endswith(".manifest.json"):
        raise ValueError("retained observation path is outside the private record root")
    try:
        raw = json.loads(resolved.read_text(encoding="utf-8"))
        gateway = _validate_gateway_attestation(
            config, (raw.get("lineage") or {}).get("gateway_attestation"),
        )
        entry = _entry_for_payload(config, raw)
        payload: Mapping[str, Any] | None = None
        first_error: ValueError | None = None
        for expected_lineage in _candidate_expected_lineages(config, gateway, entry):
            try:
                payload = validate_private_observation(
                    resolved,
                    expected_owner_profile_id=config.owner_profile_id,
                    expected_lineage=expected_lineage,
                )
                break
            except ValueError as exc:
                if first_error is None:
                    first_error = exc
        if payload is None:
            raise first_error or ValueError("private execution observation lineage invalid")
        if payload["instrument"] != _expected_instrument(config, entry):
            raise ValueError("retained observation instrument identity mismatch")
        sample = payload["sample"]
        opened = datetime.fromisoformat(sample["session_open"])
        closed = datetime.fromisoformat(sample["session_close"])
        target = datetime.fromisoformat(sample["target_at"])
        session_date = opened.date().isoformat()
        label = sample["label"]
        if expected_action and (
            entry != expected_action.entry
            or label != expected_action.sample_label
            or session_date != expected_action.session_date
            or opened != expected_action.session_open
            or closed != expected_action.session_close
            or target != expected_action.target_at
        ):
            raise ValueError("retained observation slot identity mismatch")
        methodology = payload["methodology_state"]
        blockers = tuple(methodology.get("blockers") or ())
        native_eligible = (
            methodology.get("development_observation") is True
            and not blockers
        )
        authorization_reference = None
        if not native_eligible:
            authorization_reference = _authorized_timing_substitution(
                config, resolved, payload, blockers,
            )
        eligible = native_eligible or authorization_reference is not None
        return RetainedObservation(
            path=resolved, status="eligible" if eligible else "invalid",
            slot_id=entry.slot_id, session_date=session_date, sample_label=label,
            observation_sha256=_sha256(resolved),
            reasons=() if eligible else blockers or ("not_development_observation",),
            payload=payload,
            eligibility_basis=(
                "owner_authorized_same_day_timing_substitution"
                if authorization_reference else "preregistered_window"
            ),
            authorization_reference=authorization_reference,
        )
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid retained observation {resolved.name}: {exc}") from None


def retained_observations(config: ExecutionEvidenceSchedule) -> list[RetainedObservation]:
    """Inventory records that purport to belong to this schedule's exact roster."""
    root = config.private_observation_root
    if not root.exists():
        return []
    records: list[RetainedObservation] = []
    for path in sorted(root.glob("*.json")):
        if path.name.endswith(".manifest.json"):
            continue
        raw: Mapping[str, Any] = {}
        try:
            candidate = json.loads(path.read_text(encoding="utf-8"))
            raw = candidate if isinstance(candidate, dict) else {}
        except (OSError, json.JSONDecodeError):
            pass
        instrument = raw.get("instrument")
        instrument = instrument if isinstance(instrument, Mapping) else {}
        instrument_id = str(instrument.get("instrument_id") or "")
        venue_scope = str(raw.get("venue_scope") or "")
        entry = next((
            item for item in config.roster
            if item.enabled
            and item.instrument_id == instrument_id
            and item.venue_scope == venue_scope
        ), None)
        filename_matches = [
            item for item in config.roster
            if item.enabled and f"-{item.instrument_id}-{item.venue_scope.lower()}.json" in path.name
        ]
        if entry is None and not filename_matches:
            continue
        try:
            records.append(validate_retained_observation(config, path))
        except ValueError as exc:
            sample = raw.get("sample")
            sample = sample if isinstance(sample, Mapping) else {}
            try:
                session_date = datetime.fromisoformat(str(sample.get("session_open"))).date().isoformat()
            except (TypeError, ValueError):
                session_date = None
            records.append(RetainedObservation(
                path=path.resolve(), status="invalid",
                slot_id=(entry or filename_matches[0]).slot_id,
                session_date=session_date,
                sample_label=(
                    str(sample.get("label")) if sample.get("label") in SAMPLE_FRACTIONS else None
                ),
                observation_sha256=None,
                reasons=(str(exc),), payload=None,
            ))
    return records


def execution_evidence_gate_status(config: ExecutionEvidenceSchedule) -> dict[str, Any]:
    """Return research-sufficiency and full execution-gate counts."""
    records = retained_observations(config)
    slots: list[dict[str, Any]] = []
    for entry in config.roster:
        if not entry.enabled:
            continue
        eligible = [item for item in records if item.status == "eligible" and item.slot_id == entry.slot_id]
        substitutions = [
            item for item in eligible
            if item.eligibility_basis == "owner_authorized_same_day_timing_substitution"
        ]
        by_date: dict[str, set[str]] = {}
        for item in eligible:
            by_date.setdefault(str(item.session_date), set()).add(str(item.sample_label))
        complete_dates = sorted(
            day for day, labels in by_date.items() if labels == set(SAMPLE_FRACTIONS)
        )
        span = 0
        if complete_dates:
            span = (date.fromisoformat(complete_dates[-1]) - date.fromisoformat(complete_dates[0])).days + 1
        sessions_met = len(complete_dates) >= MINIMUM_REGULAR_SESSIONS
        days_met = span >= MINIMUM_CALENDAR_DAYS
        provisional_sufficiency_date: str | None = None
        provisional_cohort_regular_sessions = 0
        for index, day in enumerate(complete_dates):
            candidate_sessions = index + 1
            candidate_span = (
                date.fromisoformat(day) - date.fromisoformat(complete_dates[0])
            ).days + 1
            if (
                candidate_sessions >= PROVISIONAL_RESEARCH_MINIMUM_REGULAR_SESSIONS
                and candidate_span >= PROVISIONAL_RESEARCH_MINIMUM_CALENDAR_DAYS
            ):
                provisional_sufficiency_date = day
                provisional_cohort_regular_sessions = candidate_sessions
                break
        slots.append({
            "slot_id": entry.slot_id,
            "eligible_observations": len(eligible),
            "authorized_timing_substitutions": len(substitutions),
            "complete_regular_sessions": len(complete_dates),
            "calendar_day_span": span,
            "remaining_regular_sessions": max(0, MINIMUM_REGULAR_SESSIONS - len(complete_dates)),
            "remaining_calendar_days": max(0, MINIMUM_CALENDAR_DAYS - span),
            "remaining_provisional_research_regular_sessions": max(
                0,
                PROVISIONAL_RESEARCH_MINIMUM_REGULAR_SESSIONS - len(complete_dates),
            ),
            "remaining_provisional_research_calendar_days": max(
                0, PROVISIONAL_RESEARCH_MINIMUM_CALENDAR_DAYS - span,
            ),
            "provisional_research_sufficiency_date": provisional_sufficiency_date,
            "provisional_research_cohort_regular_sessions": (
                provisional_cohort_regular_sessions
            ),
            "provisional_research_sufficiency_satisfied": (
                provisional_sufficiency_date is not None
            ),
            "gate_satisfied": sessions_met and days_met,
        })
    return {
        "eligible_observations": sum(item.status == "eligible" for item in records),
        "invalid_observations": sum(item.status == "invalid" for item in records),
        "slots": slots,
        "all_enabled_slots_provisional_research_sufficiency_satisfied": (
            bool(slots)
            and all(
                item["provisional_research_sufficiency_satisfied"] for item in slots
            )
        ),
        "all_enabled_slots_gate_satisfied": bool(slots) and all(item["gate_satisfied"] for item in slots),
    }


def _slot_records(
    config: ExecutionEvidenceSchedule, action: ScheduledAction,
) -> tuple[list[RetainedObservation], list[RetainedObservation]]:
    matching: list[RetainedObservation] = []
    invalid: list[RetainedObservation] = []
    for item in retained_observations(config):
        same_slot = item.slot_id == action.entry.slot_id
        same_sample = item.sample_label in {None, action.sample_label}
        same_date = item.session_date in {None, action.session_date}
        if item.status == "invalid" and same_slot and same_sample and same_date:
            invalid.append(item)
        elif (
            item.slot_id == action.entry.slot_id
            and item.session_date == action.session_date
            and item.sample_label == action.sample_label
        ):
            try:
                matching.append(validate_retained_observation(config, item.path, expected_action=action))
            except ValueError:
                invalid.append(item)
    if len(matching) > 1:
        invalid.extend(matching)
        matching = []
    return matching, invalid


def plan_scheduled_actions(
    config: ExecutionEvidenceSchedule,
    *,
    sessions: Mapping[str, SessionMetadata],
    now: datetime,
) -> list[ScheduledAction]:
    """Build deterministic actions from IBKR liquid hours and strict retained state."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("scheduler time must be timezone-aware")
    actions: list[ScheduledAction] = []
    tolerance = timedelta(seconds=MAX_TARGET_DEVIATION_SECONDS)
    for entry in config.roster:
        if not entry.enabled:
            continue
        metadata = sessions.get(entry.slot_id)
        if not isinstance(metadata, SessionMetadata):
            raise ValueError(f"IBKR liquid-hours metadata required for {entry.slot_id}")
        zone = ZoneInfo(metadata.timezone_id)
        session_date = now.astimezone(zone).date().isoformat()
        session = ibkr_liquid_session_or_none(
            metadata.liquid_hours, metadata.timezone_id, local_date=session_date,
        )
        if session is None:
            for label in SAMPLE_FRACTIONS:
                actions.append(ScheduledAction(
                    entry=entry, sample_label=label, session_date=session_date,
                    session_open=None, session_close=None, target_at=None,
                    window_open=None, window_close=None, status="closed",
                ))
            continue
        opened, closed = session
        for label in SAMPLE_FRACTIONS:
            target = session_target(opened, closed, label)
            provisional = ScheduledAction(
                entry=entry, sample_label=label, session_date=session_date,
                session_open=opened, session_close=closed, target_at=target,
                window_open=target - tolerance, window_close=target + tolerance,
                status="pending",
            )
            matching, invalid = _slot_records(config, provisional)
            if matching:
                status, retained_status = "existing", "eligible"
                existing_path = str(matching[0].path)
            elif invalid:
                corrupt = any(item.payload is None for item in invalid)
                status = "blocked_corrupt" if corrupt else "existing_invalid"
                retained_status = "corrupt" if corrupt else "retained_invalid"
                existing_path = str(invalid[0].path)
            else:
                retained_status = "absent"
                existing_path = None
                instant = now.astimezone(timezone.utc)
                if instant < provisional.window_open.astimezone(timezone.utc):
                    status = "pending"
                elif instant > provisional.window_close.astimezone(timezone.utc):
                    status = "missed"
                else:
                    status = "due"
            actions.append(ScheduledAction(
                **{**provisional.__dict__, "status": status,
                   "retained_status": retained_status, "existing_path": existing_path}
            ))
    return actions


@contextmanager
def _sample_slot_lock(root: Path, action: ScheduledAction) -> Iterator[bool]:
    """Use an OS-released advisory lock; process death cannot strand ownership."""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    safe_slot = action.entry.slot_id.replace("|", "-").lower()
    lock_path = root / f".{action.session_date}-{safe_slot}-{action.sample_label}.lock"
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        os.close(descriptor)


def _private_snapshot(root: Path) -> dict[Path, str]:
    if not root.exists():
        return {}
    return {
        path.resolve(): _sha256(path)
        for path in root.glob("*.json")
        if not path.name.endswith(".manifest.json")
    }


def _validate_collector_result(
    config: ExecutionEvidenceSchedule,
    action: ScheduledAction,
    raw: Mapping[str, Any],
    before: Mapping[Path, str],
) -> tuple[dict[str, Any], RetainedObservation]:
    result = dict(_exact_keys(raw, COLLECTOR_RESULT_KEYS, "collector result"))
    zero = ("database_mutation_performed", "orders_created", "trades_authorized")
    digest = result["observation_sha256"]
    if (
        result["ok"] is not True
        or result["private_output"] is not True
        or result["instrument_id"] != action.entry.instrument_id
        or result["venue_scope"] != action.entry.venue_scope
        or result["sample_label"] != action.sample_label
        or any(result[key] is not False for key in zero)
        or not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
        or type(result["methodology_development_observation"]) is not bool
        or not isinstance(result["blockers"], list)
        or any(not isinstance(item, str) for item in result["blockers"])
    ):
        raise ValueError("collector result semantics are invalid")
    after = _private_snapshot(config.private_observation_root)
    created = [path for path in after if path not in before]
    existing_changed_or_deleted = any(
        path not in after or after[path] != value for path, value in before.items()
    )
    if (
        len(created) != 1
        or after[created[0]] != digest
        or existing_changed_or_deleted
    ):
        raise ValueError("collector did not create exactly one immutable bound observation")
    retained = validate_retained_observation(config, created[0], expected_action=action)
    methodology = retained.payload["methodology_state"] if retained.payload else {}
    if (
        result["methodology_development_observation"]
        is not methodology.get("development_observation")
        or result["blockers"] != methodology.get("blockers")
        or (retained.status == "eligible")
        is not result["methodology_development_observation"]
    ):
        raise ValueError("collector result methodology classification mismatch")
    return result, retained


def execute_scheduled_actions(
    config: ExecutionEvidenceSchedule,
    actions: list[ScheduledAction],
    *,
    dry_run: bool,
    collector: Callable[[RosterEntry, str], Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Run due slots with a post-lock recheck and exact output validation."""
    results: list[dict[str, Any]] = []
    for action in actions:
        result: dict[str, Any] = {
            "instrument_id": action.entry.instrument_id,
            "venue_scope": action.entry.venue_scope,
            "sample_label": action.sample_label,
            "session_date": action.session_date,
            "target_at": action.target_at.isoformat() if action.target_at else None,
            "window_open": action.window_open.isoformat() if action.window_open else None,
            "window_close": action.window_close.isoformat() if action.window_close else None,
            "status": action.status,
            "status_reason_code": {
                "pending": "BEFORE_SAMPLING_WINDOW",
                "missed": "AFTER_SAMPLING_WINDOW_NO_BACKFILL",
                "due": "INSIDE_SAMPLING_WINDOW",
                "existing": "ELIGIBLE_OBSERVATION_RETAINED",
                "existing_invalid": "INVALID_OBSERVATION_RETAINED_NO_RETRY",
                "blocked_corrupt": "CORRUPT_OBSERVATION_REQUIRES_QUARANTINE",
                "closed": "CLOSED_NO_REGULAR_SESSION",
            }[action.status],
            "retained_status": action.retained_status,
        }
        if action.existing_path:
            result["existing_private_sample"] = True
        if action.status != "due" or dry_run:
            if action.status == "due" and dry_run:
                result["status"] = "due_dry_run"
                result["status_reason_code"] = "DRY_RUN_INSIDE_SAMPLING_WINDOW"
            results.append(result)
            continue
        with _sample_slot_lock(config.private_observation_root, action) as claimed:
            if not claimed:
                result["status"] = "in_progress"
                result["status_reason_code"] = "SLOT_LOCK_HELD"
                results.append(result)
                continue
            matching, invalid = _slot_records(config, action)
            if matching:
                result.update(
                    status="existing", retained_status="eligible",
                    status_reason_code="ELIGIBLE_OBSERVATION_RETAINED_AFTER_LOCK",
                    existing_private_sample=True,
                )
                results.append(result)
                continue
            if invalid:
                corrupt = any(item.payload is None for item in invalid)
                result.update(
                    status="blocked_corrupt" if corrupt else "existing_invalid",
                    retained_status="corrupt" if corrupt else "retained_invalid",
                    status_reason_code=(
                        "CORRUPT_OBSERVATION_REQUIRES_QUARANTINE"
                        if corrupt else "INVALID_OBSERVATION_RETAINED_NO_RETRY"
                    ),
                    existing_private_sample=True,
                )
                results.append(result)
                continue
            before = _private_snapshot(config.private_observation_root)
            collected, retained = _validate_collector_result(
                config, action, collector(action.entry, action.sample_label), before,
            )
            result.update(
                status="collected", retained_status=retained.status,
                status_reason_code=(
                    "COLLECTED_ELIGIBLE_OBSERVATION"
                    if retained.status == "eligible"
                    else "COLLECTED_INVALID_OBSERVATION_RETAINED_NO_RETRY"
                ),
                collector_result=collected,
            )
            results.append(result)
    return results


def schedule_summary(
    config: ExecutionEvidenceSchedule, results: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "artifact": "fund_execution_evidence_schedule_run",
        "owner_profile_id": config.owner_profile_id,
        "accepted_registry_sha256": config.registry_sha256,
        "minimum_regular_sessions": MINIMUM_REGULAR_SESSIONS,
        "minimum_calendar_days": MINIMUM_CALENDAR_DAYS,
        "provisional_research_minimum_regular_sessions": (
            PROVISIONAL_RESEARCH_MINIMUM_REGULAR_SESSIONS
        ),
        "provisional_research_minimum_calendar_days": (
            PROVISIONAL_RESEARCH_MINIMUM_CALENDAR_DAYS
        ),
        "gate_status": execution_evidence_gate_status(config),
        "results": results,
        "run_status_reason_code": (
            "NO_SCHEDULED_ACTIONS" if not results
            else "NO_REGULAR_SESSION" if all(item["status"] == "closed" for item in results)
            else "SCHEDULE_EVALUATED"
        ),
        "controls": {
            "candidate_admission_granted": False,
            "automatic_portfolio_use": False,
            "account_requests_permitted": False,
            "portfolio_requests_permitted": False,
            "order_requests_permitted": False,
            "execution_requests_permitted": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }
