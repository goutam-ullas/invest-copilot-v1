"""V22 Layer 1 L1D7 source-expansion register validation.

The register turns the current Layer 1 gaps into an actionable source queue.
It authorizes source research and acquisition design only; it cannot admit
candidates, authorize pilots, allocate capital, place orders, or trade.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_REGISTER_PATH = (
    REPO_ROOT
    / "docs/fund/mechanism-atlas/"
    / "v22-layer1-l1d7-source-expansion-register-v1-2026-08-19.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_l1d7_source_expansion_register"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "installed_source_expansion_register_no_capital_authority"

AUTHORITY = {
    "source_gap_classification": True,
    "source_acquisition_design": True,
    "research_priority_scoring": True,
    "mechanism_prior_input": True,
    "candidate_origination_input": True,
    "network_acquisition_authorized": False,
    "vendor_purchase_authorized": False,
    "account_mutation_authorized": False,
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

POLICY = {
    "source_register_is_not_data_admission": True,
    "public_source_candidates_require_separate_acquisition_receipt": True,
    "paid_or_registration_sources_require_owner_decision": True,
    "account_or_broker_steps_must_remain_read_only": True,
    "source_roles_must_be_reviewed_before_use": True,
    "no_candidate_backtest_or_allocation_computed": True,
    "capital_authority_forbidden": True,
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
    "source_gap_register",
    "acquisition_work_queue",
    "owner_decision_queue",
    "candidate_blocker_map",
    "regime_blocker_map",
    "aggregate_results",
    "quality_controls",
    "next_actions",
}

REFERENCE_KEYS = {"path", "sha256", "role"}
SOURCE_GAP_KEYS = {
    "gap_id",
    "priority_rank",
    "gap_type",
    "status",
    "blocked_mechanisms",
    "blocked_regime_labels",
    "blocked_candidate_ids",
    "data_families",
    "source_candidates",
    "minimum_next_artifact",
    "admitted_role_if_completed",
    "prohibited_use",
    "owner_decision_required",
    "blocker_summary",
}
SOURCE_CANDIDATE_KEYS = {
    "source_id",
    "provider",
    "source_url",
    "access_class",
    "expected_grain",
    "role",
    "current_handling",
}
WORK_QUEUE_KEYS = {
    "queue_id",
    "priority_rank",
    "gap_id",
    "next_action",
    "can_start_without_owner_purchase",
    "requires_account_access",
    "expected_output_artifact",
}
OWNER_DECISION_KEYS = {
    "decision_id",
    "gap_id",
    "decision_needed",
    "why_owner_needed",
    "default_without_approval",
}
BLOCKER_MAP_KEYS = {
    "id",
    "open_gap_ids",
    "effect",
}
AGGREGATE_KEYS = {
    "gap_count",
    "open_public_next_count",
    "owner_decision_required_count",
    "broker_or_account_required_count",
    "paid_or_vendor_required_count",
    "network_acquisition_authorized",
    "capital_authority_present",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "all_gaps_have_candidate_sources",
    "all_gaps_have_minimum_next_artifact",
    "owner_purchase_authority_absent",
    "account_mutation_authority_absent",
    "no_network_acquisition_performed",
    "no_candidate_backtest_or_allocation_computed",
    "capital_authority_absent",
}

REQUIRED_INPUT_REFERENCES = {
    "data_bed_manifest",
    "integrated_quality_regime_map_v1",
    "candidate_slate_v1",
    "ucits_census_result_v1",
    "avwc_spyi_fidelity_refresh_v1",
    "bnp_next_gate_status_v1",
}

REQUIRED_GAP_IDS = {
    "l1d7_imf_ifs_rates_fx_financial",
    "l1d7_war_disaster_event_panel",
    "l1d7_commodity_scarcity_panel",
    "l1d7_country_market_returns_valuation",
    "l1d7_managed_futures_direct_trend_panel",
    "l1d7_avwc_direct_factor_fidelity",
    "l1d7_ucits_contract_nav_liquidity_binding",
}

GAP_TYPES = {
    "open_public_macro_financial",
    "open_or_registration_event_data",
    "open_public_commodity_data",
    "paid_specialist_market_data",
    "specialist_index_or_research_dataset",
    "issuer_or_vendor_security_fields",
    "broker_account_and_issuer_binding",
}

STATUSES = {
    "PUBLIC_ACQUISITION_NEXT_REQUIRES_SEPARATE_RECEIPT",
    "SOURCE_REVIEW_REQUIRED_BEFORE_ACQUISITION",
    "OWNER_DATA_BUDGET_DECISION_REQUIRED",
    "ISSUER_OR_VENDOR_FIELD_ACCESS_REQUIRED",
    "BROKER_READ_ONLY_AND_RETURN_SOURCE_BINDING_REQUIRED",
}

ACCESS_CLASSES = {
    "open_public",
    "free_registration_or_terms_review",
    "paid_or_specialist_vendor",
    "issuer_public_or_issuer_request",
    "broker_read_only_account",
}

CAPITAL_AUTHORITY_KEYS = {
    "network_acquisition_authorized",
    "vendor_purchase_authorized",
    "account_mutation_authorized",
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


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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


def _is_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_text_list(value: Any, *, allow_empty: bool = False) -> bool:
    if not isinstance(value, list):
        return False
    if not allow_empty and not value:
        return False
    return all(_is_nonempty_text(item) for item in value)


def _is_positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _safe_relative_path(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


def _valid_url(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("https://")


def _validate_reference(issues: list[str], name: str, ref: Any) -> None:
    if not isinstance(ref, Mapping):
        issues.append(f"input_reference_{name}_object_required")
        return
    _append_schema_issues(
        issues,
        label=f"input_reference_{name}",
        actual=set(ref),
        required=REFERENCE_KEYS,
    )
    if not _is_nonempty_text(ref.get("role")):
        issues.append(f"input_reference_{name}_role_required")
    path_value = ref.get("path")
    if not _safe_relative_path(path_value):
        issues.append(f"input_reference_{name}_path_must_be_safe_relative")
        return
    path = REPO_ROOT / str(path_value)
    if not path.exists():
        issues.append(f"input_reference_{name}_path_missing")
        return
    digest = ref.get("sha256")
    if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
        issues.append(f"input_reference_{name}_sha256_invalid")
        return
    if _sha256(path) != digest:
        issues.append(f"input_reference_{name}_sha256_mismatch")


def _validate_source_candidate(
    issues: list[str], prefix: str, candidate: Any
) -> None:
    if not isinstance(candidate, Mapping):
        issues.append(f"{prefix}_object_required")
        return
    _append_schema_issues(
        issues,
        label=prefix,
        actual=set(candidate),
        required=SOURCE_CANDIDATE_KEYS,
    )
    for field in ("source_id", "provider", "expected_grain", "role", "current_handling"):
        if not _is_nonempty_text(candidate.get(field)):
            issues.append(f"{prefix}_{field}_required")
    if not _valid_url(candidate.get("source_url")):
        issues.append(f"{prefix}_source_url_must_be_https")
    if candidate.get("access_class") not in ACCESS_CLASSES:
        issues.append(f"{prefix}_invalid_access_class")


def validate_source_expansion_register(payload: Mapping[str, Any]) -> tuple[str, ...]:
    """Return structural and authority issues for an L1D7 register."""
    issues: list[str] = []
    if not isinstance(payload, Mapping):
        return ("source_expansion_register_object_required",)

    _append_schema_issues(
        issues, label="artifact", actual=set(payload), required=TOP_LEVEL_KEYS
    )
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("unsupported_schema_version")
    if payload.get("artifact") != ARTIFACT:
        issues.append("artifact_identity_differs")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("owner_profile_id_differs")
    if payload.get("status") != STATUS:
        issues.append("status_differs")
    if payload.get("authority") != AUTHORITY:
        issues.append("authority_widened_or_changed")
    if payload.get("policy") != POLICY:
        issues.append("policy_widened_or_changed")
    if any(bool(payload.get("authority", {}).get(key)) for key in CAPITAL_AUTHORITY_KEYS):
        issues.append("capital_or_external_authority_present")

    references = payload.get("input_references")
    if not isinstance(references, Mapping):
        issues.append("input_references_object_required")
    else:
        missing_refs = sorted(REQUIRED_INPUT_REFERENCES - set(references))
        if missing_refs:
            issues.append(f"input_references_missing:{','.join(missing_refs)}")
        for name, ref in references.items():
            _validate_reference(issues, str(name), ref)

    gaps = payload.get("source_gap_register")
    gap_ids: set[str] = set()
    gap_status_counts: Counter[str] = Counter()
    owner_decision_gap_ids: set[str] = set()
    broker_gap_ids: set[str] = set()
    paid_gap_ids: set[str] = set()
    if not isinstance(gaps, list) or not gaps:
        issues.append("source_gap_register_nonempty_list_required")
    else:
        ranks: list[int] = []
        for index, gap in enumerate(gaps):
            prefix = f"source_gap_{index}"
            if not isinstance(gap, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues, label=prefix, actual=set(gap), required=SOURCE_GAP_KEYS
            )
            gap_id = gap.get("gap_id")
            if not _is_nonempty_text(gap_id):
                issues.append(f"{prefix}_gap_id_required")
            elif gap_id in gap_ids:
                issues.append(f"duplicate_gap_id:{gap_id}")
            else:
                gap_ids.add(str(gap_id))
            if not _is_positive_int(gap.get("priority_rank")):
                issues.append(f"{prefix}_priority_rank_invalid")
            else:
                ranks.append(int(gap["priority_rank"]))
            if gap.get("gap_type") not in GAP_TYPES:
                issues.append(f"{prefix}_invalid_gap_type")
            status = gap.get("status")
            if status not in STATUSES:
                issues.append(f"{prefix}_invalid_status")
            else:
                gap_status_counts[str(status)] += 1
            for field in (
                "blocked_mechanisms",
                "data_families",
                "prohibited_use",
            ):
                if not _is_text_list(gap.get(field)):
                    issues.append(f"{prefix}_{field}_nonempty_text_list_required")
            if not _is_text_list(gap.get("blocked_regime_labels"), allow_empty=True):
                issues.append(f"{prefix}_blocked_regime_labels_text_list_required")
            if not _is_text_list(gap.get("blocked_candidate_ids"), allow_empty=True):
                issues.append(f"{prefix}_blocked_candidate_ids_text_list_required")
            for field in (
                "minimum_next_artifact",
                "admitted_role_if_completed",
                "blocker_summary",
            ):
                if not _is_nonempty_text(gap.get(field)):
                    issues.append(f"{prefix}_{field}_required")
            if not isinstance(gap.get("owner_decision_required"), bool):
                issues.append(f"{prefix}_owner_decision_required_must_be_bool")
            elif gap.get("owner_decision_required"):
                owner_decision_gap_ids.add(str(gap_id))
            candidates = gap.get("source_candidates")
            if not isinstance(candidates, list) or not candidates:
                issues.append(f"{prefix}_source_candidates_nonempty_list_required")
            else:
                for candidate_index, candidate in enumerate(candidates):
                    _validate_source_candidate(
                        issues,
                        f"{prefix}_source_candidate_{candidate_index}",
                        candidate,
                    )
                    if isinstance(candidate, Mapping):
                        access_class = candidate.get("access_class")
                        if access_class == "broker_read_only_account":
                            broker_gap_ids.add(str(gap_id))
                        if access_class in {
                            "paid_or_specialist_vendor",
                            "issuer_public_or_issuer_request",
                        }:
                            paid_gap_ids.add(str(gap_id))
        if ranks != sorted(ranks) or sorted(ranks) != list(range(1, len(ranks) + 1)):
            issues.append("source_gap_priority_ranks_must_be_dense_and_sorted")

    missing_gap_ids = sorted(REQUIRED_GAP_IDS - gap_ids)
    if missing_gap_ids:
        issues.append(f"required_gap_ids_missing:{','.join(missing_gap_ids)}")

    work_queue = payload.get("acquisition_work_queue")
    queue_gap_ids: set[str] = set()
    if not isinstance(work_queue, list) or not work_queue:
        issues.append("acquisition_work_queue_nonempty_list_required")
    else:
        ranks = []
        for index, item in enumerate(work_queue):
            prefix = f"work_queue_{index}"
            if not isinstance(item, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues, label=prefix, actual=set(item), required=WORK_QUEUE_KEYS
            )
            if not _is_nonempty_text(item.get("queue_id")):
                issues.append(f"{prefix}_queue_id_required")
            if not _is_positive_int(item.get("priority_rank")):
                issues.append(f"{prefix}_priority_rank_invalid")
            else:
                ranks.append(int(item["priority_rank"]))
            gap_id = item.get("gap_id")
            if gap_id not in gap_ids:
                issues.append(f"{prefix}_unknown_gap_id")
            else:
                queue_gap_ids.add(str(gap_id))
            if not _is_nonempty_text(item.get("next_action")):
                issues.append(f"{prefix}_next_action_required")
            if not _is_nonempty_text(item.get("expected_output_artifact")):
                issues.append(f"{prefix}_expected_output_artifact_required")
            for field in ("can_start_without_owner_purchase", "requires_account_access"):
                if not isinstance(item.get(field), bool):
                    issues.append(f"{prefix}_{field}_must_be_bool")
        if ranks != sorted(ranks):
            issues.append("work_queue_priority_ranks_must_be_sorted")
    if gap_ids and not queue_gap_ids:
        issues.append("work_queue_must_reference_at_least_one_gap")

    owner_queue = payload.get("owner_decision_queue")
    owner_queue_gap_ids: set[str] = set()
    if not isinstance(owner_queue, list):
        issues.append("owner_decision_queue_list_required")
    else:
        for index, item in enumerate(owner_queue):
            prefix = f"owner_decision_{index}"
            if not isinstance(item, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues, label=prefix, actual=set(item), required=OWNER_DECISION_KEYS
            )
            gap_id = item.get("gap_id")
            if gap_id not in gap_ids:
                issues.append(f"{prefix}_unknown_gap_id")
            else:
                owner_queue_gap_ids.add(str(gap_id))
            for field in ("decision_id", "decision_needed", "why_owner_needed", "default_without_approval"):
                if not _is_nonempty_text(item.get(field)):
                    issues.append(f"{prefix}_{field}_required")
    if owner_decision_gap_ids - owner_queue_gap_ids:
        issues.append(
            "owner_decision_queue_missing_gap_ids:"
            + ",".join(sorted(owner_decision_gap_ids - owner_queue_gap_ids))
        )

    for map_name in ("candidate_blocker_map", "regime_blocker_map"):
        rows = payload.get(map_name)
        if not isinstance(rows, list) or not rows:
            issues.append(f"{map_name}_nonempty_list_required")
            continue
        for index, row in enumerate(rows):
            prefix = f"{map_name}_{index}"
            if not isinstance(row, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues, label=prefix, actual=set(row), required=BLOCKER_MAP_KEYS
            )
            if not _is_nonempty_text(row.get("id")):
                issues.append(f"{prefix}_id_required")
            open_gap_ids = row.get("open_gap_ids")
            if not isinstance(open_gap_ids, list) or not open_gap_ids:
                issues.append(f"{prefix}_open_gap_ids_nonempty_list_required")
            elif set(open_gap_ids) - gap_ids:
                issues.append(f"{prefix}_unknown_open_gap_ids")
            if not _is_nonempty_text(row.get("effect")):
                issues.append(f"{prefix}_effect_required")

    aggregate = payload.get("aggregate_results")
    if not isinstance(aggregate, Mapping):
        issues.append("aggregate_results_object_required")
    else:
        _append_schema_issues(
            issues,
            label="aggregate_results",
            actual=set(aggregate),
            required=AGGREGATE_KEYS,
        )
        expected = {
            "gap_count": len(gap_ids),
            "open_public_next_count": gap_status_counts[
                "PUBLIC_ACQUISITION_NEXT_REQUIRES_SEPARATE_RECEIPT"
            ],
            "owner_decision_required_count": len(owner_decision_gap_ids),
            "broker_or_account_required_count": len(broker_gap_ids),
            "paid_or_vendor_required_count": len(paid_gap_ids),
            "network_acquisition_authorized": False,
            "capital_authority_present": False,
        }
        for key, expected_value in expected.items():
            if aggregate.get(key) != expected_value:
                issues.append(f"aggregate_results_{key}_differs")

    controls = payload.get("quality_controls")
    if not isinstance(controls, Mapping) or set(controls) != QUALITY_CONTROL_KEYS:
        issues.append("quality_controls_mismatch")
    elif any(value is not True for value in controls.values()):
        issues.append("quality_controls_must_all_be_true")

    if not _is_text_list(payload.get("next_actions")):
        issues.append("next_actions_nonempty_text_list_required")

    return tuple(issues)


def load_source_expansion_register(
    path: Path = DEFAULT_REGISTER_PATH,
) -> Mapping[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_source_expansion_register(payload)
    if issues:
        raise ValueError("; ".join(issues))
    return payload


def validate_source_expansion_register_file(
    path: Path = DEFAULT_REGISTER_PATH,
) -> list[str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ["source_expansion_register_file_missing"]
    if not isinstance(payload, Mapping):
        return ["source_expansion_register_object_required"]
    return list(validate_source_expansion_register(payload))


def summarize_source_expansion_register(
    path: Path = DEFAULT_REGISTER_PATH,
) -> Mapping[str, Any]:
    payload = load_source_expansion_register(path)
    statuses = Counter(gap["status"] for gap in payload["source_gap_register"])
    access_classes = Counter(
        source["access_class"]
        for gap in payload["source_gap_register"]
        for source in gap["source_candidates"]
    )
    return {
        "status": payload["status"],
        "gap_count": payload["aggregate_results"]["gap_count"],
        "status_counts": dict(sorted(statuses.items())),
        "access_class_counts": dict(sorted(access_classes.items())),
        "owner_decision_required_count": payload["aggregate_results"][
            "owner_decision_required_count"
        ],
        "broker_or_account_required_count": payload["aggregate_results"][
            "broker_or_account_required_count"
        ],
        "capital_authority_present": payload["aggregate_results"][
            "capital_authority_present"
        ],
        "next_actions": payload["next_actions"],
    }


__all__ = [
    "ARTIFACT",
    "AUTHORITY",
    "DEFAULT_REGISTER_PATH",
    "OWNER_PROFILE_ID",
    "POLICY",
    "REQUIRED_GAP_IDS",
    "REQUIRED_INPUT_REFERENCES",
    "SCHEMA_VERSION",
    "STATUS",
    "load_source_expansion_register",
    "summarize_source_expansion_register",
    "validate_source_expansion_register",
    "validate_source_expansion_register_file",
]
