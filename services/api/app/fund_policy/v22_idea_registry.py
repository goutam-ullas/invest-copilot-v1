"""V22 idea-registry validation.

The registry is intentionally document-first during the bridge. This module is
the deterministic guardrail around it: V22 can classify evidence immediately,
while capital authority remains outside the registry.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_REGISTRY_PATH = (
    REPO_ROOT / "docs/fund/v22-idea-registry-initial-2026-08-19.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_idea_registry_initial"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
REGISTRY_STATUS = "owner_approved_bridge_governance_registry"

REGISTRY_AUTHORITY = {
    "research_process_governance": True,
    "evidence_classification": True,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "risk_point_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

STATE_POLICY = {
    "historical_survival_grants_production_authority": False,
    "historical_survival_may_support_learning_pilot_review": True,
    "learning_pilot_requires_separate_owner_decision": True,
    "production_requires_mature_forward_evidence": True,
    "production_requires_separate_owner_decision": True,
    "retired_unresolved_and_quarantined_records_remain_visible": True,
}

IDEA_STATES = (
    "OBSERVATION",
    "MECHANISM_CANDIDATE",
    "TESTABLE_CANDIDATE",
    "HISTORICALLY_SURVIVED",
    "LEARNING_PILOT_ELIGIBLE",
    "FORWARD_EVIDENCE",
    "PILOT_ELIGIBLE",
    "PRODUCTION_ELIGIBLE",
    "RETIRED",
    "UNRESOLVED",
    "QUARANTINED",
)
NON_IDEA_STATES = ("BASELINE_SPINE_INPUT",)
ALL_STATES = IDEA_STATES + NON_IDEA_STATES
RECORD_KINDS = {"idea", "baseline_spine", "data_blocker"}
TERMINAL_OR_HELD_STATES = {"RETIRED", "UNRESOLVED", "QUARANTINED"}

ALLOWED_TRANSITIONS = {
    "OBSERVATION": {
        "MECHANISM_CANDIDATE",
        "UNRESOLVED",
        "QUARANTINED",
        "RETIRED",
    },
    "MECHANISM_CANDIDATE": {
        "TESTABLE_CANDIDATE",
        "UNRESOLVED",
        "QUARANTINED",
        "RETIRED",
    },
    "TESTABLE_CANDIDATE": {
        "HISTORICALLY_SURVIVED",
        "FORWARD_EVIDENCE",
        "UNRESOLVED",
        "QUARANTINED",
        "RETIRED",
    },
    "HISTORICALLY_SURVIVED": {
        "FORWARD_EVIDENCE",
        "LEARNING_PILOT_ELIGIBLE",
        "UNRESOLVED",
        "QUARANTINED",
        "RETIRED",
    },
    "LEARNING_PILOT_ELIGIBLE": {
        "FORWARD_EVIDENCE",
        "PILOT_ELIGIBLE",
        "UNRESOLVED",
        "QUARANTINED",
        "RETIRED",
    },
    "FORWARD_EVIDENCE": {
        "PILOT_ELIGIBLE",
        "PRODUCTION_ELIGIBLE",
        "UNRESOLVED",
        "QUARANTINED",
        "RETIRED",
    },
    "PILOT_ELIGIBLE": {
        "PRODUCTION_ELIGIBLE",
        "UNRESOLVED",
        "QUARANTINED",
        "RETIRED",
    },
    "PRODUCTION_ELIGIBLE": {
        "UNRESOLVED",
        "QUARANTINED",
        "RETIRED",
    },
    "RETIRED": set(),
    "UNRESOLVED": {
        "OBSERVATION",
        "MECHANISM_CANDIDATE",
        "TESTABLE_CANDIDATE",
        "QUARANTINED",
        "RETIRED",
    },
    "QUARANTINED": {
        "OBSERVATION",
        "MECHANISM_CANDIDATE",
        "TESTABLE_CANDIDATE",
        "UNRESOLVED",
        "RETIRED",
    },
    "BASELINE_SPINE_INPUT": {"BASELINE_SPINE_INPUT"},
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "status",
    "authority",
    "bridge",
    "state_policy",
    "entries",
}

BRIDGE_KEYS = {
    "bridge_reference",
    "legacy_closeout_scope",
    "v22_scope",
    "cutover_condition",
}

ENTRY_KEYS = {
    "idea_id",
    "record_kind",
    "owner_profile_id",
    "candidate_family",
    "thesis_action_pair",
    "intended_role",
    "baseline_or_benchmark",
    "evidence_state",
    "current_authority",
    "bridge_treatment",
    "v22_destination",
    "evidence_artifacts",
    "open_blockers",
    "next_required_event",
    "decision_owner",
    "pilot_authority",
    "production_authority",
    "allocation_authority",
    "reopen_rule",
    "notes",
}

EVIDENCE_KEYS = {"type", "status", "reference"}
CAPITAL_AUTHORITY_FIELDS = (
    "pilot_authority",
    "production_authority",
    "allocation_authority",
)
IDEA_ID_RE = re.compile(r"^v22-[a-z0-9]+(?:-[a-z0-9]+)*$")


def _is_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _validate_relative_reference(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    if not value:
        return True
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


def transition_allowed(source_state: str, target_state: str) -> bool:
    """Whether a V22 state transition is allowed by the bridge policy."""
    if source_state == target_state:
        return source_state in ALL_STATES
    return target_state in ALLOWED_TRANSITIONS.get(source_state, set())


def _append_schema_issues(
    issues: list[str],
    *,
    label: str,
    actual: set[str],
    required: set[str],
) -> None:
    missing = sorted(required - actual)
    extra = sorted(actual - required)
    if missing:
        issues.append(f"{label}_missing_keys:{','.join(missing)}")
    if extra:
        issues.append(f"{label}_unexpected_keys:{','.join(extra)}")


def validate_idea_registry(payload: Mapping[str, Any]) -> tuple[str, ...]:
    """Return structural and authority issues for a V22 registry document."""
    issues: list[str] = []
    if not isinstance(payload, Mapping):
        return ("registry_object_required",)

    _append_schema_issues(
        issues, label="registry", actual=set(payload), required=TOP_LEVEL_KEYS
    )
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("unsupported_schema_version")
    if payload.get("artifact") != ARTIFACT:
        issues.append("artifact_identity_differs")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("owner_profile_id_differs")
    if payload.get("status") != REGISTRY_STATUS:
        issues.append("registry_status_must_remain_owner_approved_bridge_governance")
    if payload.get("authority") != REGISTRY_AUTHORITY:
        issues.append("registry_authority_widened_or_changed")
    if payload.get("state_policy") != STATE_POLICY:
        issues.append("state_policy_widened_or_changed")

    bridge = payload.get("bridge")
    if not isinstance(bridge, Mapping):
        issues.append("bridge_object_required")
    else:
        _append_schema_issues(
            issues, label="bridge", actual=set(bridge), required=BRIDGE_KEYS
        )
        for key in BRIDGE_KEYS:
            if not _is_nonempty_text(bridge.get(key)):
                issues.append(f"bridge_{key}_required")
        if not _validate_relative_reference(bridge.get("bridge_reference")):
            issues.append("bridge_reference_must_be_safe_relative_path")

    entries = payload.get("entries")
    if not isinstance(entries, list) or not entries:
        issues.append("entries_nonempty_list_required")
        return tuple(issues)

    seen: set[str] = set()
    for index, entry in enumerate(entries):
        prefix = f"entry_{index}"
        if not isinstance(entry, Mapping):
            issues.append(f"{prefix}_object_required")
            continue
        _append_schema_issues(
            issues, label=prefix, actual=set(entry), required=ENTRY_KEYS
        )

        idea_id = entry.get("idea_id")
        if not IDEA_ID_RE.fullmatch(str(idea_id or "")):
            issues.append(f"{prefix}_invalid_idea_id")
        elif idea_id in seen:
            issues.append(f"duplicate_idea_id:{idea_id}")
        else:
            seen.add(str(idea_id))

        if entry.get("owner_profile_id") != payload.get("owner_profile_id"):
            issues.append(f"{prefix}_owner_profile_mismatch")

        record_kind = entry.get("record_kind")
        if record_kind not in RECORD_KINDS:
            issues.append(f"{prefix}_invalid_record_kind")

        state = entry.get("evidence_state")
        if state not in ALL_STATES:
            issues.append(f"{prefix}_invalid_evidence_state")
        if record_kind == "baseline_spine" and state not in NON_IDEA_STATES:
            issues.append(f"{prefix}_baseline_spine_requires_baseline_state")
        if record_kind != "baseline_spine" and state in NON_IDEA_STATES:
            issues.append(f"{prefix}_non_baseline_cannot_use_baseline_state")

        for field in CAPITAL_AUTHORITY_FIELDS:
            if entry.get(field) is not False:
                issues.append(
                    f"{prefix}_{field}_must_be_false_in_governance_registry"
                )

        for field in (
            "candidate_family",
            "thesis_action_pair",
            "intended_role",
            "baseline_or_benchmark",
            "current_authority",
            "bridge_treatment",
            "v22_destination",
            "next_required_event",
            "decision_owner",
            "reopen_rule",
            "notes",
        ):
            if not _is_nonempty_text(entry.get(field)):
                issues.append(f"{prefix}_{field}_required")

        if state in TERMINAL_OR_HELD_STATES and not _is_nonempty_text(
            entry.get("reopen_rule")
        ):
            issues.append(f"{prefix}_terminal_or_held_state_requires_reopen_rule")

        blockers = entry.get("open_blockers")
        if not isinstance(blockers, list) or any(
            not _is_nonempty_text(item) for item in blockers
        ):
            issues.append(f"{prefix}_open_blockers_must_be_string_list")

        artifacts = entry.get("evidence_artifacts")
        if not isinstance(artifacts, list) or not artifacts:
            issues.append(f"{prefix}_evidence_artifacts_nonempty_list_required")
            continue
        for artifact_index, artifact in enumerate(artifacts):
            artifact_prefix = f"{prefix}_artifact_{artifact_index}"
            if not isinstance(artifact, Mapping):
                issues.append(f"{artifact_prefix}_object_required")
                continue
            _append_schema_issues(
                issues,
                label=artifact_prefix,
                actual=set(artifact),
                required=EVIDENCE_KEYS,
            )
            for field in ("type", "status"):
                if not _is_nonempty_text(artifact.get(field)):
                    issues.append(f"{artifact_prefix}_{field}_required")
            if not _validate_relative_reference(artifact.get("reference")):
                issues.append(f"{artifact_prefix}_reference_must_be_safe_relative_path")

    return tuple(issues)


def registry_from_payload(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    """Validate and return a registry payload, raising on any issue."""
    issues = validate_idea_registry(payload)
    if issues:
        raise ValueError("; ".join(issues))
    return payload


def load_idea_registry(path: Path = DEFAULT_REGISTRY_PATH) -> Mapping[str, Any]:
    raw = path.read_text(encoding="utf-8")
    payload = json.loads(raw)
    return registry_from_payload(payload)


def summarize_registry(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    """Summarize state, blockers and authority without granting authority."""
    issues = validate_idea_registry(payload)
    entries = payload.get("entries") if isinstance(payload, Mapping) else []
    if not isinstance(entries, list):
        entries = []
    state_counts = Counter(
        entry.get("evidence_state")
        for entry in entries
        if isinstance(entry, Mapping) and entry.get("evidence_state") in ALL_STATES
    )
    record_kind_counts = Counter(
        entry.get("record_kind")
        for entry in entries
        if isinstance(entry, Mapping) and entry.get("record_kind") in RECORD_KINDS
    )
    open_blockers = [
        {
            "idea_id": entry["idea_id"],
            "state": entry["evidence_state"],
            "blockers": list(entry.get("open_blockers") or []),
            "next_required_event": entry["next_required_event"],
        }
        for entry in entries
        if isinstance(entry, Mapping)
        and isinstance(entry.get("open_blockers"), list)
        and entry.get("open_blockers")
        and _is_nonempty_text(entry.get("idea_id"))
        and _is_nonempty_text(entry.get("next_required_event"))
    ]
    any_capital_authority = any(
        bool(entry.get(field))
        for entry in entries
        if isinstance(entry, Mapping)
        for field in CAPITAL_AUTHORITY_FIELDS
    )
    return {
        "valid": not issues,
        "issues": list(issues),
        "entry_count": len(entries),
        "state_counts": dict(sorted(state_counts.items())),
        "record_kind_counts": dict(sorted(record_kind_counts.items())),
        "open_blocker_count": len(open_blockers),
        "open_blockers": open_blockers,
        "capital_authority_present": any_capital_authority,
        "authority": dict(payload.get("authority", {}))
        if isinstance(payload, Mapping)
        else {},
    }


__all__ = [
    "ALL_STATES",
    "ALLOWED_TRANSITIONS",
    "ARTIFACT",
    "DEFAULT_REGISTRY_PATH",
    "IDEA_STATES",
    "NON_IDEA_STATES",
    "OWNER_PROFILE_ID",
    "REGISTRY_AUTHORITY",
    "REGISTRY_STATUS",
    "STATE_POLICY",
    "load_idea_registry",
    "registry_from_payload",
    "summarize_registry",
    "transition_allowed",
    "validate_idea_registry",
]
