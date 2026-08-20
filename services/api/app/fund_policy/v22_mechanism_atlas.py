"""V22 mechanism-atlas validation.

Layer 1 records are evidence inputs, not capital authority. This validator keeps
the seed atlas reproducible enough to feed candidate origination without letting
mechanism narratives become admission decisions.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_MANIFEST_PATH = (
    REPO_ROOT
    / "docs/fund/mechanism-atlas/v22-mechanism-atlas-manifest-2026-08-19.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_mechanism_atlas_manifest"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
MANIFEST_STATUS = "layer_1_seed_atlas_installed"

ATLAS_AUTHORITY = {
    "mechanism_prior": True,
    "candidate_origination_input": True,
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

ATLAS_POLICY = {
    "mechanism_prior_can_admit_capital": False,
    "mechanism_prior_can_select_expression": False,
    "mechanism_prior_must_name_failure_regimes": True,
    "records_feed_candidate_origination": True,
    "records_must_preserve_known_failures": True,
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "status",
    "authority",
    "policy",
    "index_path",
    "records",
}

RECORD_KEYS = {
    "mechanism_id",
    "record_path",
    "mechanism_family",
    "primary_channels",
    "expected_primary_role",
    "linked_v22_ideas",
    "maturity",
    "open_questions",
}

REQUIRED_RECORD_HEADINGS = (
    "## Mechanism",
    "## Conditions",
    "## Evidence",
    "## Open Questions",
    "## Linked Ideas",
    "## V22 Use",
)

MINIMUM_MECHANISMS = {
    "mech-global-equity-risk-premium",
    "mech-duration-real-rate",
    "mech-inflation-real-assets",
    "mech-quality-value-profitability",
    "mech-trend-following-managed-futures",
    "mech-liquidity-forced-selling-crowding",
}

MECHANISM_ID_RE = re.compile(r"^mech-[a-z0-9]+(?:-[a-z0-9]+)*$")
V22_ID_RE = re.compile(r"^v22-[a-z0-9]+(?:-[a-z0-9]+)*$")


def _is_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_nonempty_text_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(
        _is_nonempty_text(item) for item in value
    )


def _validate_relative_reference(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    if not value:
        return False
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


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


def _record_text_issues(
    mechanism_id: str,
    record_path: str,
    *,
    prefix: str,
) -> tuple[str, ...]:
    issues: list[str] = []
    full_path = REPO_ROOT / record_path
    if not full_path.exists():
        return (f"{prefix}_record_path_missing",)
    text = full_path.read_text(encoding="utf-8")

    if f"**Mechanism ID:** `{mechanism_id}`" not in text:
        issues.append(f"{prefix}_record_mechanism_id_mismatch")
    if "**Authority:**" not in text or "cannot admit capital" not in text:
        issues.append(f"{prefix}_record_authority_boundary_missing")
    for heading in REQUIRED_RECORD_HEADINGS:
        if heading not in text:
            issues.append(f"{prefix}_record_heading_missing:{heading}")
    return tuple(issues)


def validate_mechanism_atlas_manifest(
    payload: Mapping[str, Any],
) -> tuple[str, ...]:
    """Return structural and authority issues for a V22 mechanism atlas."""
    issues: list[str] = []
    if not isinstance(payload, Mapping):
        return ("manifest_object_required",)

    _append_schema_issues(
        issues, label="manifest", actual=set(payload), required=TOP_LEVEL_KEYS
    )
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("unsupported_schema_version")
    if payload.get("artifact") != ARTIFACT:
        issues.append("artifact_identity_differs")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("owner_profile_id_differs")
    if payload.get("status") != MANIFEST_STATUS:
        issues.append("manifest_status_must_remain_layer_1_seed_atlas")
    if payload.get("authority") != ATLAS_AUTHORITY:
        issues.append("atlas_authority_widened_or_changed")
    if payload.get("policy") != ATLAS_POLICY:
        issues.append("atlas_policy_widened_or_changed")

    index_path = payload.get("index_path")
    if not _validate_relative_reference(index_path):
        issues.append("index_path_must_be_safe_relative_path")
    elif not (REPO_ROOT / str(index_path)).exists():
        issues.append("index_path_missing")

    records = payload.get("records")
    if not isinstance(records, list) or not records:
        issues.append("records_nonempty_list_required")
        return tuple(issues)

    seen: set[str] = set()
    record_ids: set[str] = set()
    for index, record in enumerate(records):
        prefix = f"record_{index}"
        if not isinstance(record, Mapping):
            issues.append(f"{prefix}_object_required")
            continue
        _append_schema_issues(
            issues, label=prefix, actual=set(record), required=RECORD_KEYS
        )

        mechanism_id = record.get("mechanism_id")
        if not MECHANISM_ID_RE.fullmatch(str(mechanism_id or "")):
            issues.append(f"{prefix}_invalid_mechanism_id")
        elif mechanism_id in seen:
            issues.append(f"duplicate_mechanism_id:{mechanism_id}")
        else:
            seen.add(str(mechanism_id))
            record_ids.add(str(mechanism_id))

        record_path = record.get("record_path")
        if not _validate_relative_reference(record_path):
            issues.append(f"{prefix}_record_path_must_be_safe_relative_path")
        elif MECHANISM_ID_RE.fullmatch(str(mechanism_id or "")):
            issues.extend(
                _record_text_issues(
                    str(mechanism_id),
                    str(record_path),
                    prefix=prefix,
                )
            )

        for field in ("mechanism_family", "expected_primary_role", "maturity"):
            if not _is_nonempty_text(record.get(field)):
                issues.append(f"{prefix}_{field}_required")

        if not _is_nonempty_text_list(record.get("primary_channels")):
            issues.append(f"{prefix}_primary_channels_nonempty_list_required")
        if not _is_nonempty_text_list(record.get("open_questions")):
            issues.append(f"{prefix}_open_questions_nonempty_list_required")

        linked_v22_ideas = record.get("linked_v22_ideas")
        if not _is_nonempty_text_list(linked_v22_ideas):
            issues.append(f"{prefix}_linked_v22_ideas_nonempty_list_required")
        elif any(not V22_ID_RE.fullmatch(item) for item in linked_v22_ideas):
            issues.append(f"{prefix}_linked_v22_ideas_invalid_id")

    missing_minimum = sorted(MINIMUM_MECHANISMS - record_ids)
    if missing_minimum:
        issues.append(f"minimum_mechanisms_missing:{','.join(missing_minimum)}")

    return tuple(issues)


def manifest_from_payload(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    """Validate and return a manifest payload, raising on any issue."""
    issues = validate_mechanism_atlas_manifest(payload)
    if issues:
        raise ValueError("; ".join(issues))
    return payload


def load_mechanism_atlas_manifest(
    path: Path = DEFAULT_MANIFEST_PATH,
) -> Mapping[str, Any]:
    raw = path.read_text(encoding="utf-8")
    payload = json.loads(raw)
    return manifest_from_payload(payload)


def summarize_mechanism_atlas(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    """Summarize Layer 1 records without granting authority."""
    issues = validate_mechanism_atlas_manifest(payload)
    records = payload.get("records") if isinstance(payload, Mapping) else []
    if not isinstance(records, list):
        records = []
    maturity_counts = Counter(
        record.get("maturity")
        for record in records
        if isinstance(record, Mapping) and _is_nonempty_text(record.get("maturity"))
    )
    linked_idea_counts = Counter(
        idea_id
        for record in records
        if isinstance(record, Mapping)
        for idea_id in record.get("linked_v22_ideas", [])
        if isinstance(idea_id, str)
    )
    any_capital_authority = any(
        bool(value)
        for key, value in payload.get("authority", {}).items()
        if key
        in {
            "candidate_admission",
            "learning_pilot_authorization",
            "production_admission",
            "risk_point_selection",
            "allocation",
            "deployment",
            "orders",
            "trades",
        }
    )
    return {
        "valid": not issues,
        "issues": list(issues),
        "record_count": len(records),
        "maturity_counts": dict(sorted(maturity_counts.items())),
        "linked_idea_counts": dict(sorted(linked_idea_counts.items())),
        "capital_authority_present": any_capital_authority,
        "minimum_mechanisms_present": MINIMUM_MECHANISMS <= {
            str(record.get("mechanism_id"))
            for record in records
            if isinstance(record, Mapping)
        },
    }


__all__ = [
    "ARTIFACT",
    "ATLAS_AUTHORITY",
    "ATLAS_POLICY",
    "DEFAULT_MANIFEST_PATH",
    "MANIFEST_STATUS",
    "MINIMUM_MECHANISMS",
    "OWNER_PROFILE_ID",
    "load_mechanism_atlas_manifest",
    "manifest_from_payload",
    "summarize_mechanism_atlas",
    "validate_mechanism_atlas_manifest",
]
