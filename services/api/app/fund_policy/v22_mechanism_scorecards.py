"""V22 Layer 1 mechanism-scorecard validation.

These scorecards measure research readiness and source coverage. They cannot
turn a mechanism narrative into a capital decision or forecast-skill claim.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy import v22_mechanism_atlas as atlas


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_SCORECARD_PATH = (
    REPO_ROOT
    / "docs/fund/mechanism-atlas/v22-layer1-mechanism-scorecards-v1-2026-08-19.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_mechanism_scorecards"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
SCORECARD_STATUS = "coverage_readiness_scorecards_no_mechanism_effect_claim"

SCORECARD_AUTHORITY = {
    "mechanism_prior": True,
    "candidate_origination_input": True,
    "evidence_classification": True,
    "source_coverage_measurement": True,
    "mechanism_effect_claim": False,
    "forecast_skill_claim": False,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "risk_point_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

SCORECARD_POLICY = {
    "coverage_readiness_is_not_proof_of_returns": True,
    "current_vintage_data_cannot_prove_forecast_skill": True,
    "point_in_time_data_required_for_real_time_decision_rules": True,
    "mechanism_scorecards_cannot_grant_capital_authority": True,
    "all_mechanisms_remain_seed_prior_until_effect_tests_run": True,
    "missing_data_families_must_be_visible": True,
    "proxy_substitution_requires_preregistration": True,
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "status",
    "authority",
    "policy",
    "input_references",
    "installed_data_sources",
    "family_inventory",
    "panel_summaries",
    "scorecards",
    "aggregate_readiness",
    "next_actions",
}

INPUT_REFERENCE_KEYS = {
    "mechanism_atlas_manifest",
    "data_bed_manifest",
    "wdi_receipt",
    "imf_weo_receipt",
    "bis_selected_receipt",
}
INPUT_REFERENCE_VALUE_KEYS = {"path", "sha256"}

INSTALLED_SOURCE_KEYS = {
    "source_id",
    "provider",
    "tier",
    "primary_grain",
    "data_families",
    "local_reference",
    "materialized_panel_rows",
    "materialized_panel_non_null_values",
    "data_vintage_classification",
}

FAMILY_INVENTORY_KEYS = {
    "family_id",
    "covered_by_admitted_source",
    "admitted_source_ids",
    "current_vintage_panel_rows",
    "current_vintage_panel_non_null_values",
    "current_vintage_panel_source_ids",
    "point_in_time_ready",
    "known_gap",
}

PANEL_SUMMARY_KEYS = {
    "source_id",
    "receipt_path",
    "data_families",
    "row_count",
    "non_null_value_count",
    "entity_count_label",
    "entity_count",
    "period_coverage",
    "data_vintage_classification",
    "normalized_panel_sha256",
}

SCORECARD_KEYS = {
    "mechanism_id",
    "mechanism_grade",
    "readiness_state",
    "linked_v22_ideas",
    "required_data_families",
    "covered_data_families",
    "missing_data_families",
    "required_family_inventory",
    "installed_sources_by_family",
    "scores",
    "score_basis",
    "capital_authority",
    "limitations",
    "next_test_pack",
}

SCORE_KEYS = {
    "causal_record_completeness_0_to_5",
    "data_family_coverage_0_to_5",
    "current_vintage_panel_depth_0_to_5",
    "installed_source_diversity_0_to_5",
    "point_in_time_readiness_0_to_5",
    "mechanism_test_readiness_0_to_5",
}

AGGREGATE_READINESS_KEYS = {
    "mechanism_count",
    "ready_for_current_vintage_test_count",
    "partial_data_coverage_count",
    "all_mechanisms_remain_seed_prior",
    "capital_authority_present",
    "installed_source_count",
    "current_vintage_panel_source_count",
}

VALID_GRADES = {
    "SEED_PRIOR",
    "MEASURED_PRIOR_LOW",
    "MEASURED_PRIOR_MEDIUM",
    "MEASURED_PRIOR_HIGH",
    "PENALIZED",
    "RETIRED_MECHANISM",
}

VALID_READINESS_STATES = {
    "READY_FOR_FIRST_CURRENT_VINTAGE_MECHANISM_TEST",
    "PARTIAL_DATA_COVERAGE_NEEDS_SOURCE_COMPLETION",
}

CAPITAL_AUTHORITY_KEYS = {
    "mechanism_effect_claim",
    "forecast_skill_claim",
    "candidate_admission",
    "learning_pilot_authorization",
    "production_admission",
    "risk_point_selection",
    "allocation",
    "deployment",
    "orders",
    "trades",
}

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
MECHANISM_ID_RE = re.compile(r"^mech-[a-z0-9]+(?:-[a-z0-9]+)*$")
SOURCE_ID_RE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_text_list(value: Any, *, allow_empty: bool = False) -> bool:
    return isinstance(value, list) and (allow_empty or bool(value)) and all(
        _is_nonempty_text(item) for item in value
    )


def _is_score(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 5


def _is_nonnegative_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _safe_relative_path(value: Any, *, allow_empty: bool = False) -> bool:
    if allow_empty and value == "":
        return True
    if not isinstance(value, str) or not value:
        return False
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


def _valid_sha256(value: Any) -> bool:
    return isinstance(value, str) and bool(SHA256_RE.fullmatch(value))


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


def _validate_input_references(payload: Mapping[str, Any], issues: list[str]) -> None:
    references = payload.get("input_references")
    if not isinstance(references, Mapping):
        issues.append("input_references_object_required")
        return
    _append_schema_issues(
        issues,
        label="input_references",
        actual=set(references),
        required=INPUT_REFERENCE_KEYS,
    )
    for ref_id, reference in references.items():
        if not isinstance(reference, Mapping):
            issues.append(f"input_reference_{ref_id}_object_required")
            continue
        _append_schema_issues(
            issues,
            label=f"input_reference_{ref_id}",
            actual=set(reference),
            required=INPUT_REFERENCE_VALUE_KEYS,
        )
        path_value = reference.get("path")
        if not _safe_relative_path(path_value):
            issues.append(f"input_reference_{ref_id}_path_invalid")
            continue
        path = REPO_ROOT / str(path_value)
        if not path.is_file():
            issues.append(f"input_reference_{ref_id}_path_missing")
        elif file_sha256(path) != reference.get("sha256"):
            issues.append(f"input_reference_{ref_id}_hash_differs")
        if not _valid_sha256(reference.get("sha256")):
            issues.append(f"input_reference_{ref_id}_sha256_invalid")


def validate_mechanism_scorecards(payload: Mapping[str, Any]) -> tuple[str, ...]:
    """Return structural, authority and evidence-boundary issues."""
    issues: list[str] = []
    if not isinstance(payload, Mapping):
        return ("scorecards_payload_object_required",)

    _append_schema_issues(
        issues, label="scorecards", actual=set(payload), required=TOP_LEVEL_KEYS
    )
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("scorecards_schema_version_differs")
    if payload.get("artifact") != ARTIFACT:
        issues.append("scorecards_artifact_differs")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("scorecards_owner_profile_differs")
    if payload.get("status") != SCORECARD_STATUS:
        issues.append("scorecards_status_differs")
    if payload.get("authority") != SCORECARD_AUTHORITY:
        issues.append("scorecards_authority_widened_or_changed")
    if payload.get("policy") != SCORECARD_POLICY:
        issues.append("scorecards_policy_widened_or_changed")

    _validate_input_references(payload, issues)

    family_ids: set[str] = set()
    family_inventory = payload.get("family_inventory")
    if not isinstance(family_inventory, list) or not family_inventory:
        issues.append("family_inventory_nonempty_list_required")
    else:
        for index, item in enumerate(family_inventory):
            prefix = f"family_inventory_{index}"
            if not isinstance(item, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues,
                label=prefix,
                actual=set(item),
                required=FAMILY_INVENTORY_KEYS,
            )
            family_id = item.get("family_id")
            if not _is_nonempty_text(family_id):
                issues.append(f"{prefix}_family_id_required")
            elif family_id in family_ids:
                issues.append(f"duplicate_family_inventory:{family_id}")
            else:
                family_ids.add(str(family_id))
            if not isinstance(item.get("covered_by_admitted_source"), bool):
                issues.append(f"{prefix}_covered_by_admitted_source_must_be_bool")
            if item.get("point_in_time_ready") is not False:
                issues.append(f"{prefix}_point_in_time_ready_must_be_false")
            if not _is_text_list(item.get("admitted_source_ids"), allow_empty=True):
                issues.append(f"{prefix}_admitted_source_ids_list_required")
            if not _is_text_list(
                item.get("current_vintage_panel_source_ids"), allow_empty=True
            ):
                issues.append(f"{prefix}_panel_source_ids_list_required")
            for field in (
                "current_vintage_panel_rows",
                "current_vintage_panel_non_null_values",
            ):
                if not _is_nonnegative_int(item.get(field)):
                    issues.append(f"{prefix}_{field}_invalid")
            if not isinstance(item.get("known_gap"), str):
                issues.append(f"{prefix}_known_gap_string_required")

    installed_sources = payload.get("installed_data_sources")
    installed_source_ids: set[str] = set()
    if not isinstance(installed_sources, list) or not installed_sources:
        issues.append("installed_data_sources_nonempty_list_required")
    else:
        for index, source in enumerate(installed_sources):
            prefix = f"installed_source_{index}"
            if not isinstance(source, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues,
                label=prefix,
                actual=set(source),
                required=INSTALLED_SOURCE_KEYS,
            )
            source_id = source.get("source_id")
            if not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id):
                issues.append(f"{prefix}_source_id_invalid")
            elif source_id in installed_source_ids:
                issues.append(f"duplicate_installed_source:{source_id}")
            else:
                installed_source_ids.add(source_id)
            for field in ("provider", "tier", "primary_grain", "data_vintage_classification"):
                if not _is_nonempty_text(source.get(field)):
                    issues.append(f"{prefix}_{field}_required")
            if not _safe_relative_path(source.get("local_reference")):
                issues.append(f"{prefix}_local_reference_invalid")
            if not _is_text_list(source.get("data_families")):
                issues.append(f"{prefix}_data_families_nonempty_list_required")
            for field in ("materialized_panel_rows", "materialized_panel_non_null_values"):
                if not _is_nonnegative_int(source.get(field)):
                    issues.append(f"{prefix}_{field}_invalid")

    panel_summaries = payload.get("panel_summaries")
    panel_source_ids: set[str] = set()
    if not isinstance(panel_summaries, list) or len(panel_summaries) < 3:
        issues.append("panel_summaries_minimum_three_required")
    else:
        for index, summary in enumerate(panel_summaries):
            prefix = f"panel_summary_{index}"
            if not isinstance(summary, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues,
                label=prefix,
                actual=set(summary),
                required=PANEL_SUMMARY_KEYS,
            )
            source_id = summary.get("source_id")
            if not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id):
                issues.append(f"{prefix}_source_id_invalid")
            else:
                panel_source_ids.add(source_id)
            if not _safe_relative_path(summary.get("receipt_path")):
                issues.append(f"{prefix}_receipt_path_invalid")
            if not _is_text_list(summary.get("data_families")):
                issues.append(f"{prefix}_data_families_required")
            for field in ("entity_count_label", "period_coverage", "data_vintage_classification"):
                if not _is_nonempty_text(summary.get(field)):
                    issues.append(f"{prefix}_{field}_required")
            for field in ("row_count", "non_null_value_count", "entity_count"):
                if not _is_nonnegative_int(summary.get(field)):
                    issues.append(f"{prefix}_{field}_invalid")
            if not _valid_sha256(summary.get("normalized_panel_sha256")):
                issues.append(f"{prefix}_normalized_panel_sha256_invalid")
    if {"world_bank_wdi", "imf_weo_sdmx", "bis_data_portal"} - panel_source_ids:
        missing = ",".join(sorted({"world_bank_wdi", "imf_weo_sdmx", "bis_data_portal"} - panel_source_ids))
        issues.append(f"panel_summaries_missing_required_sources:{missing}")

    scorecards = payload.get("scorecards")
    scorecard_ids: set[str] = set()
    if not isinstance(scorecards, list) or not scorecards:
        issues.append("scorecards_nonempty_list_required")
    else:
        for index, card in enumerate(scorecards):
            prefix = f"scorecard_{index}"
            if not isinstance(card, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues, label=prefix, actual=set(card), required=SCORECARD_KEYS
            )
            mechanism_id = card.get("mechanism_id")
            if not isinstance(mechanism_id, str) or not MECHANISM_ID_RE.fullmatch(mechanism_id):
                issues.append(f"{prefix}_mechanism_id_invalid")
            elif mechanism_id in scorecard_ids:
                issues.append(f"duplicate_scorecard:{mechanism_id}")
            else:
                scorecard_ids.add(mechanism_id)
            if card.get("mechanism_grade") not in VALID_GRADES:
                issues.append(f"{prefix}_mechanism_grade_invalid")
            if card.get("mechanism_grade") != "SEED_PRIOR":
                issues.append(f"{prefix}_mechanism_grade_must_remain_seed_prior")
            if card.get("readiness_state") not in VALID_READINESS_STATES:
                issues.append(f"{prefix}_readiness_state_invalid")
            if card.get("capital_authority") is not False:
                issues.append(f"{prefix}_capital_authority_must_be_false")
            for field in (
                "linked_v22_ideas",
                "required_data_families",
                "covered_data_families",
                "limitations",
            ):
                if not _is_text_list(card.get(field)):
                    issues.append(f"{prefix}_{field}_nonempty_list_required")
            if not _is_text_list(card.get("missing_data_families"), allow_empty=True):
                issues.append(f"{prefix}_missing_data_families_list_required")
            if not _is_text_list(card.get("required_family_inventory")):
                issues.append(f"{prefix}_required_family_inventory_nonempty_list_required")
            sources_by_family = card.get("installed_sources_by_family")
            if not isinstance(sources_by_family, Mapping):
                issues.append(f"{prefix}_installed_sources_by_family_object_required")
            else:
                for family_id, source_ids in sources_by_family.items():
                    if not isinstance(family_id, str) or family_id not in family_ids:
                        issues.append(f"{prefix}_installed_sources_unknown_family:{family_id}")
                    if not _is_text_list(source_ids):
                        issues.append(f"{prefix}_installed_sources_{family_id}_list_required")
            required = set(card.get("required_data_families") or [])
            covered = set(card.get("covered_data_families") or [])
            missing = set(card.get("missing_data_families") or [])
            if missing != required - covered:
                issues.append(f"{prefix}_missing_data_families_must_equal_required_minus_covered")
            if not required <= family_ids:
                unknown = ",".join(sorted(required - family_ids))
                issues.append(f"{prefix}_required_data_families_unknown:{unknown}")
            if card.get("readiness_state") == "READY_FOR_FIRST_CURRENT_VINTAGE_MECHANISM_TEST" and missing:
                issues.append(f"{prefix}_ready_state_cannot_have_missing_families")
            scores = card.get("scores")
            if not isinstance(scores, Mapping):
                issues.append(f"{prefix}_scores_object_required")
            else:
                _append_schema_issues(
                    issues, label=f"{prefix}_scores", actual=set(scores), required=SCORE_KEYS
                )
                for key in SCORE_KEYS:
                    if not _is_score(scores.get(key)):
                        issues.append(f"{prefix}_{key}_invalid")
                if scores.get("point_in_time_readiness_0_to_5") != 0:
                    issues.append(f"{prefix}_point_in_time_score_must_be_zero")
            if card.get("score_basis") != "coverage_readiness_only_no_mechanism_effect_claim":
                issues.append(f"{prefix}_score_basis_invalid")
            if not _is_nonempty_text(card.get("next_test_pack")):
                issues.append(f"{prefix}_next_test_pack_required")

    missing_mechanisms = sorted(atlas.MINIMUM_MECHANISMS - scorecard_ids)
    if missing_mechanisms:
        issues.append(f"scorecards_missing_minimum_mechanisms:{','.join(missing_mechanisms)}")

    aggregate = payload.get("aggregate_readiness")
    if not isinstance(aggregate, Mapping):
        issues.append("aggregate_readiness_object_required")
    else:
        _append_schema_issues(
            issues,
            label="aggregate_readiness",
            actual=set(aggregate),
            required=AGGREGATE_READINESS_KEYS,
        )
        for field in (
            "mechanism_count",
            "ready_for_current_vintage_test_count",
            "partial_data_coverage_count",
            "installed_source_count",
            "current_vintage_panel_source_count",
        ):
            if not _is_nonnegative_int(aggregate.get(field)):
                issues.append(f"aggregate_readiness_{field}_invalid")
        if aggregate.get("all_mechanisms_remain_seed_prior") is not True:
            issues.append("aggregate_readiness_must_keep_seed_priors")
        if aggregate.get("capital_authority_present") is not False:
            issues.append("aggregate_readiness_capital_authority_must_be_false")
        if isinstance(scorecards, list) and aggregate.get("mechanism_count") != len(scorecards):
            issues.append("aggregate_readiness_mechanism_count_differs")

    if not _is_text_list(payload.get("next_actions")):
        issues.append("next_actions_nonempty_list_required")

    for key in CAPITAL_AUTHORITY_KEYS:
        if isinstance(payload.get("authority"), Mapping) and payload["authority"].get(key) is not False:
            issues.append(f"scorecards_{key}_must_be_false")

    return tuple(issues)


def load_mechanism_scorecards(path: Path = DEFAULT_SCORECARD_PATH) -> Mapping[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_mechanism_scorecards(payload)
    if issues:
        raise ValueError("; ".join(issues))
    return payload


def summarize_mechanism_scorecards(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    issues = validate_mechanism_scorecards(payload)
    cards = payload.get("scorecards") if isinstance(payload, Mapping) else []
    if not isinstance(cards, list):
        cards = []
    readiness_counts = Counter(
        card.get("readiness_state")
        for card in cards
        if isinstance(card, Mapping) and _is_nonempty_text(card.get("readiness_state"))
    )
    grade_counts = Counter(
        card.get("mechanism_grade")
        for card in cards
        if isinstance(card, Mapping) and _is_nonempty_text(card.get("mechanism_grade"))
    )
    return {
        "valid": not issues,
        "issues": list(issues),
        "mechanism_count": len(cards),
        "readiness_counts": dict(sorted(readiness_counts.items())),
        "grade_counts": dict(sorted(grade_counts.items())),
        "capital_authority_present": any(
            bool(payload.get("authority", {}).get(key))
            for key in CAPITAL_AUTHORITY_KEYS
        ),
        "all_mechanisms_remain_seed_prior": all(
            isinstance(card, Mapping) and card.get("mechanism_grade") == "SEED_PRIOR"
            for card in cards
        ),
    }


__all__ = [
    "ARTIFACT",
    "DEFAULT_SCORECARD_PATH",
    "OWNER_PROFILE_ID",
    "SCORECARD_AUTHORITY",
    "SCORECARD_POLICY",
    "SCORECARD_STATUS",
    "load_mechanism_scorecards",
    "summarize_mechanism_scorecards",
    "validate_mechanism_scorecards",
]
