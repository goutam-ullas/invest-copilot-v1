from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from app.fund_policy.strategic_long_history_source_contract_v3 import (
    STATE_RANK,
    validate_contract as validate_v3,
)


REQUIRED_FIELDS = (
    "sleeve_id", "role", "exact_owner_instrument_id",
    "exact_product_benchmark_name_and_version_chain", "provider_and_identifier",
    "native_currency", "return_type_and_distribution_reinvestment", "first_live_date",
    "backtested_or_calculated_pre_live_start_date", "frequency_and_calendar",
    "methodology_versions_and_effective_dates", "revision_and_restated_history_policy",
    "terminated_index_and_successor_policy",
    "constituent_survivorship_default_and_restructuring_policy",
    "historical_fee_and_structural_drag_metadata", "withholding_tax_and_tax_leakage_semantics",
    "duration_or_exposure_metadata", "FX_and_hedging_semantics",
    "license_for_internal_research_storage_reproduction_and_derived_results",
    "source_payload_retention_rights", "coverage_end_and_update_lag", "admissibility_state",
)
TRANSITIONS = {
    "ABSENT": "evidence_ids_must_be_empty",
    "DOCUMENTED_UNVERIFIED": "every_evidence_id_must_support_the_exact_field_and_at_least_one_must_support_DOCUMENTED_UNVERIFIED",
    "SOURCE_BOUND": "every_evidence_id_must_support_the_exact_field_and_at_least_one_exact_repository_source_must_support_SOURCE_BOUND",
    "INDEPENDENTLY_REVIEWED": "an_exact_repository_source_and_its_exact_process_separated_review_must_both_support_the_exact_field",
    "unknown_evidence_or_field": "reject",
    "state_or_claim_above_evidence_scope": "reject",
    "caller_supplied_required_fields": "prohibited",
    "authority_key_addition_deletion_or_true_value": "reject",
}
AUTHORITY_KEYS = (
    "public_metadata_reconciliation", "provider_contact", "series_download_or_API_call",
    "sample_trial_or_economic_value_access", "new_data_purchase_or_subscription",
    "proxy_or_splice_admission", "SP2b_results_blind_design",
    "SP2b_empirical_transferability_testing", "historical_PIT_admission",
    "candidate_ranking_or_selection", "owner_option_generation",
    "policy_or_mandate_conclusion", "allocation_deployment_orders_or_trades",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _validate_bindings(payload: Mapping[str, Any], repo_root: Path) -> None:
    expected = {
        "SP2_v3": ("docs/fund/strategic-policy-long-history-source-contract-v3-2026-08-09.json", "cb2c8b34c4458066d8ee386ea3fd133776095d492baca3693e81752942f7873d"),
        "SP2_v3_independent_review": ("docs/fund/strategic-policy-long-history-source-contract-v3-independent-review-2026-08-09.json", "cd40f15f506764728afa65f98069e32b95ccfcb6bb151082b818603e45fbf5bd"),
    }
    observed = {key: (value["path"], value["sha256"]) for key, value in payload["bindings"].items()}
    if observed != expected:
        raise ValueError("binding identity changed")
    for path, expected_hash in expected.values():
        if _sha256(repo_root / path) != expected_hash:
            raise ValueError("binding hash mismatch")


def _validate_claim_scoped_field(
    field: str, state_payload: Mapping[str, Any], registry: Mapping[str, Any]
) -> None:
    state = state_payload["state"]
    evidence_ids = state_payload["evidence_ids"]
    if state == "ABSENT":
        if evidence_ids:
            raise ValueError("absent evidence")
        return
    if not evidence_ids:
        raise ValueError("missing evidence")
    evidence = []
    for evidence_id in evidence_ids:
        if evidence_id not in registry or field not in registry[evidence_id]["supported_fields"]:
            raise ValueError("evidence does not support field")
        if state != "INDEPENDENTLY_REVIEWED" and (
            STATE_RANK[registry[evidence_id]["maximum_supported_state"]] < STATE_RANK[state]
        ):
            raise ValueError("state exceeds scoped evidence")
        evidence.append(registry[evidence_id])
    if state == "SOURCE_BOUND" and not any(item["kind"] == "exact_repository_artifact" for item in evidence):
        raise ValueError("source binding absent")
    if state == "INDEPENDENTLY_REVIEWED":
        source_ids = {
            evidence_id for evidence_id in evidence_ids
            if registry[evidence_id]["kind"] == "exact_repository_artifact"
        }
        reviews = [item for item in evidence if item["kind"] == "process_separated_independent_review"]
        if not source_ids or not any(item.get("reviews_evidence_id") in source_ids for item in reviews):
            raise ValueError("exact source-review pair absent")


def validate_contract(payload: Mapping[str, Any], repo_root: Path) -> None:
    if payload.get("artifact") != "strategic_policy_long_history_source_contract_v4":
        raise ValueError("unexpected artifact")
    _validate_bindings(payload, repo_root)
    if tuple(payload["required_fields"]) != REQUIRED_FIELDS:
        raise ValueError("required fields changed")
    if payload["transition_enforcement"] != TRANSITIONS:
        raise ValueError("transition semantics changed")
    if tuple(payload["authority"]) != AUTHORITY_KEYS or any(payload["authority"].values()):
        raise ValueError("authority schema changed or opened")

    registry = payload["claim_scoped_evidence_registry"]
    v3_path = repo_root / payload["bindings"]["SP2_v3"]["path"]
    v3 = json.loads(v3_path.read_text(encoding="utf-8"))
    validate_v3(v3, REQUIRED_FIELDS, repo_root)
    for evidence_id, evidence in registry.items():
        source = v3["evidence_registry"].get(evidence_id)
        if source is None:
            raise ValueError("substituted evidence")
        common = {key: value for key, value in evidence.items() if key != "supported_fields"}
        if _canonical(common) != _canonical(source):
            raise ValueError("evidence identity changed")
        if not evidence["supported_fields"] or set(evidence["supported_fields"]) - set(REQUIRED_FIELDS):
            raise ValueError("invalid supported field scope")

    for state_map in v3["authenticated_field_states"].values():
        _validate_claim_scoped_field("__default__", state_map["default"], registry)
        for field in REQUIRED_FIELDS:
            state_payload = state_map["overrides"].get(field, state_map["default"])
            _validate_claim_scoped_field(field, state_payload, registry)
