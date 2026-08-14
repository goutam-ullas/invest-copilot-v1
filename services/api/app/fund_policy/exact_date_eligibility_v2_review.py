"""Strict validator for the additive exact-date eligibility v2 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy import exact_date_eligibility_v2 as candidate


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage3-stage4-exact-date-eligibility-v2-independent-review-2026-08-08.json"
)
CANONICAL_SHA256 = "503cf1fdeec039f41358d25fa90388f39a259b74921c4c3279ac23a24f600b37"

EXPECTED_BINDINGS = {
    "DEXUSEU_attestation": ("docs/fund/stage3-dexuseu-date-export-attestation-2026-08-08.json", "2bfb4fa9b245697dc14c3d546106b51700da1ec45acf2cacaa766c467bb43a8c", "reviewed_DEXUSEU_export_attestation_exact_bytes"),
    "DEXUSEU_export_implementation": ("services/api/app/fund_policy/dexuseu_date_export.py", "504c6ceccd2aa7cc3674e812cd06ebb656b99a6213f70107760935b14e810196", "reviewed_date_only_SQL_export_exact_bytes"),
    "DEXUSEU_export_tests": ("services/api/tests/test_dexuseu_date_export.py", "bf9447a48e7f3f849a93a0a94d6d5b0840a75a73da8612557108c5a04331d44d", "reviewed_export_tests_exact_bytes"),
    "exact_eligibility_v2_result": ("docs/fund/stage3-stage4-exact-date-eligibility-v2-2026-08-08.json", "bd603a42af14350686f9aeaa47352754030986692c6d1c3578f5ce8fa766e5d5", "reviewed_execution_result_exact_bytes"),
    "exact_eligibility_v2_scanner": ("services/api/app/fund_policy/exact_date_eligibility_v2.py", "b282d9fc8ec98fb76e65a5fefe05f2b91da6665273228cf07942245d46717ec9", "reviewed_single_descriptor_RFC4180_scanner_exact_bytes"),
    "exact_eligibility_v2_tests": ("services/api/tests/test_exact_date_eligibility_v2.py", "a77d4a2f481472f442f786815d3822bbffe739860be9214d546dc4d00d47d415", "reviewed_scanner_and_execution_tests_exact_bytes"),
    "macro_vintage_status": ("docs/fund/stage3-pit-vintage-foundation-status-2026-08-06.json", "207b0fbd84a9190fa9cfbac717a18aa2dd7daedd496d5ee20ae5c10832dea34c", "reviewed_public_sealed_manifest_status_exact_bytes"),
    "macro_vintage_manifest_implementation": ("services/api/app/fund_policy/macro_vintage_manifest.py", "c0fc4f737e2660b9b097db0f5e249b3f3a52c2e4e1995111abb11c2c3d28bb5f", "reviewed_manifest_construction_and_verification_exact_bytes"),
    "macro_vintage_immutability_migration": ("services/api/app/migrations/versions/v20260806_0248_macro_vintage_manifests.py", "468258f5a4e67683f97b3e5319d6bc1c5861d4716b5b03bcc6fb48424b69dc7e", "reviewed_append_only_and_immutable_schema_exact_bytes"),
    "archived_source_registry": ("services/api/config/fund_research/source_registries/account_independent_v1-f6b0d170.json", "76338c1357c3b9a2965cff691947bf95f7dad4acc1d01be301774d6442ddc2d4", "reviewed_historical_source_registry_exact_bytes"),
    "outcome_manifest": ("docs/fund/stage3-existing-outcome-source-manifest-2026-08-06.json", "18ea77633ddff8d2a6f8e0ea42ed0b4401900e8632b18b26c916ca6a141e55e9", "reviewed_six_sleeve_source_manifest_exact_bytes"),
    "accepted_fold_v4_contract": ("docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json", "3ca7c93b016470ca47799e8728570ee1cb494fd7869e79e1547856692fa4bf5b", "accepted_date_only_fold_arithmetic_exact_bytes"),
    "accepted_fold_v4_review": ("docs/fund/stage3-stage4-calendar-fold-contract-v4-independent-review-2026-08-07.json", "f5f0bb67fb30c8ed88478ff0db1fb7a9916b9408d6580db6939250d776727f54", "independent_fold_v4_acceptance_exact_bytes"),
    "source_broad_commodities": ("services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/commodities-ishares-diversified-swap-de-history.csv", "46d9bc27e30b3669a20b3b8143a3e6a4c5800a05350eb312659567c7df4b245d", "bound_date_source_exact_bytes"),
    "source_cash": ("services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/cash-xtrackers-eur-overnight-1c-history.csv", "ad43e63a9fca1876026c0f589c9f248b96eb8cfbbe0f8f021899c4c905bbad2e", "bound_date_source_exact_bytes"),
    "source_global_equity": ("services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/global-equity-spdr-acwi-imi-acc-history.csv", "d2613992ae84ba58f586c1aa7182697cc4f290dc1136556b7c514e8439fe0f5b", "bound_date_source_exact_bytes"),
    "source_gold": ("services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/gold-ishares-physical-gold-etc-history.csv", "af8d7ec8a2cac3e8cf19d00cddede5dde59cb8c7b7d6b67362d659d95622c7d5", "bound_date_source_exact_bytes"),
    "source_inflation_linked_bonds": ("services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/inflation-bonds-ishares-eur-linked-history.csv", "57826ad350eab0e7bf3c73e5c8a77586665e279881667935aa23eed52f1f20b3", "bound_date_source_exact_bytes"),
    "source_nominal_government_bonds": ("services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/nominal-government-bonds-ishares-core-eur-history.csv", "df48adfd392e8036565220766b62a8336ee97454afb815a1c8120dfe5a825eed", "bound_date_source_exact_bytes"),
    "source_DEXUSEU_dates": ("services/api/.fund-account-truth/pilot_project_owner_personal_fund/market-data/dexuseu-observation-dates.csv", "f90e5a2b1bd382ce4bf8bb0f37caaa0210b381257fd026c96254a62a41a4515d", "bound_private_date_only_payload_exact_bytes"),
}

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_stage4_exact_date_eligibility_v2_independent_review",
    "as_of_date": "2026-08-08",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_exact_date_eligibility_v2_reviewer",
    "status": "independent_review_complete_current_sealed_execution_snapshot_accepted_reusable_foundation_rejected",
    "purpose": "additively_close_and_review_the_governed_DEXUSEU_export_and_exact_date_eligibility_v2_without_accessing_values",
    "additive_review_only": True,
}

EXPECTED_BOUNDARY = {
    "observation_price_NAV_return_or_FX_values_accessed": False,
    "database_value_columns_returned_or_deserialized": False,
    "database_identity_manifest_metadata_and_date_counts_accessed": True,
    "provider_endpoints_accessed": False,
    "quarantined_results_accessed": False,
    "private_date_columns_scanned": True,
    "reviewed_package_files_edited": False,
}

EXPECTED_FINDINGS = [
    {"id": "P1_EXACT_MANIFEST_MEMBERSHIP_NOT_ENFORCED", "severity": "P1", "disposition": "open_reusable_foundation_blocker", "finding": "the_export_query_filters_the_governed_scope_but_does_not_rebuild_or_authenticate_selected_row_membership_against_the_sealed_manifest_dataset_hash"},
    {"id": "P1_SEMANTIC_VALIDATION_INCOMPLETE", "severity": "P1", "disposition": "open_reusable_foundation_blocker", "finding": "attestation_and_result_validators_accept_materially_false_database_source_revision_finite_filter_row_count_anchor_and_access_claims_after_intentional_rebinding"},
    {"id": "P1_REVISION_RULE_CONTRADICTS_COUNT_GATE", "severity": "P1", "disposition": "open_reusable_foundation_blocker_current_execution_unaffected", "finding": "the_declared_rule_deduplicates_dates_across_revisions_but_the_one_to_one_count_gate_rejects_any_multiple_rows_for_one_observation_date"},
    {"id": "P2_CURRENT_SEALED_HISTORY_NOT_MAXIMUM_OBTAINABLE_HISTORY", "severity": "P2", "disposition": "scope_limitation", "finding": "the_148_month_result_measures_current_sealed_data_whose_DEXUSEU_dates_begin_in_2014_and_does_not_establish_the_maximum_history_obtainable_from_the_governed_source"},
]

EXPECTED_VERIFICATION = {
    "database_name": "neondb", "schema_name": "public",
    "database_identity_sha256": "80de4645eb408b08695f7a6e405ab93d2148870dea6bb0744c11c61730b03154",
    "manifest_hash": "a8bdcb6ad17735fce5242f3f69d77656782ead3a8c378e5750bdbcdeab8c0a96",
    "manifest_dataset_hash": "4b533e49327fe50f715c4de8e5d10d25abd915923c95ca7e4e4b932d70112da5",
    "manifest_scope_row_count": 27365, "current_matching_scope_row_count": 27365,
    "append_only_trigger_count": 1, "DEXUSEU_row_count": 3096,
    "DEXUSEU_distinct_date_count": 3096, "DEXUSEU_null_row_count": 0,
    "DEXUSEU_nonfinite_row_count": 0, "DEXUSEU_first_date": "2014-03-10",
    "DEXUSEU_last_date": "2026-07-31",
    "SQL_projected_observation_dates_and_aggregate_counts_only": True,
    "private_payload_sha256": "f90e5a2b1bd382ce4bf8bb0f37caaa0210b381257fd026c96254a62a41a4515d",
    "private_payload_mode": "0600", "private_rerun_completed": True,
    "joint_anchor_count": 149, "longest_contiguous_anchor_count": 149,
    "first_anchor": "2014-03-31", "last_anchor": "2026-07-31",
    "exact_eligible_return_months": 148, "strategic_v4_date_only_outer_folds": 3,
    "pit_v4_date_only_outer_folds": 0, "reviewed_hashes_unchanged_after_rerun": True,
}

EXPECTED_VERDICT = {
    "current_sealed_data_execution_snapshot_accepted": True,
    "joint_149_anchor_result_accepted_as_independently_reproduced": True,
    "joint_148_return_month_result_accepted_as_independently_reproduced": True,
    "strategic_three_fold_count_accepted_for_current_sealed_snapshot": True,
    "PIT_zero_fold_count_accepted_for_current_sealed_snapshot": True,
    "reusable_authoritative_exact_date_foundation_accepted": False,
    "maximum_obtainable_history_established": False,
    "empirical_or_outcome_authority_opened": False,
    "disposition": "accept_the_exact_bound_current_sealed_data_execution_snapshot_and_reject_reusable_authoritative_foundation_status",
}

EXPECTED_SUCCESSOR = {
    "manifest_membership": "authenticate_the_selected_export_rows_against_the_exact_sealed_manifest_dataset_or_an_equivalent_immutable_membership_attestation",
    "semantic_validation": "strictly_validate_database_identity_source_scope_revision_finite_filter_payload_metadata_anchor_method_access_boundary_and_interpretation_after_rebinding",
    "revision_policy": "freeze_and_implement_one_coherent_rule_for_multiple_revisions_per_observation_date",
    "history_scope": "distinguish_current_sealed_availability_from_maximum_obtainable_DEXUSEU_history_and_extend_or_explain_the_2014_start_before_concluding_proxy_extension_is_required",
    "new_independent_review_required": True,
}

AUTHORITY_FIELDS = {
    "database_value_access_authorized", "provider_access_authorized",
    "outcome_value_access_authorized", "return_computation_authorized",
    "model_or_calibration_authorized", "power_simulation_authorized",
    "candidate_registry_authorized", "holdout_access_authorized",
    "winner_selection_authorized", "allocation_authorized",
    "capital_deployment_authorized", "orders_authorized", "trades_authorized",
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _strict(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(
            _strict(actual[key], value) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _strict(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("exact-date v2 review binding registry differs")
    root = repo_root.resolve()
    for name, (relative_name, digest, role) in EXPECTED_BINDINGS.items():
        expected = {"path": relative_name, "sha256": digest, "role": role}
        if not _strict(bindings[name], expected):
            raise ValueError("exact-date v2 review binding identity differs")
        relative = Path(relative_name)
        path = repo_root / relative
        if (
            relative.is_absolute() or ".." in relative.parts or path.is_symlink()
            or root not in path.resolve().parents or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != digest
        ):
            raise ValueError("exact-date v2 review bound file is missing or changed")


def _validate_private_rerun() -> None:
    result = candidate.execute()
    expected = {
        "joint_anchor_count": 149,
        "longest_contiguous_anchor_count": 149,
        "first_anchor": "2014-03-31",
        "last_anchor": "2026-07-31",
        "exact_eligible_return_months": 148,
        "strategic_v4_date_only_outer_folds": 3,
        "pit_v4_date_only_outer_folds": 0,
    }
    if result != expected:
        raise ValueError("exact-date v2 review private date-only rerun differs")


def validate_exact_date_eligibility_v2_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT, reexecute: bool = True
) -> dict[str, Any]:
    fields = {
        *EXPECTED_IDENTITY, "bindings", "review_boundary", "severity_counts", "findings",
        "independent_verification", "verdict", "required_successor_controls",
        "preserved_authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != fields:
        raise ValueError("exact-date v2 review fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("exact-date v2 review differs from canonical content")
    if not _strict({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY):
        raise ValueError("exact-date v2 review identity differs")
    _validate_bindings(payload["bindings"], repo_root)
    checks = (
        ("review_boundary", EXPECTED_BOUNDARY, "review boundary"),
        ("severity_counts", {"P0": 0, "P1": 3, "P2": 1, "P3": 0}, "severity counts"),
        ("findings", EXPECTED_FINDINGS, "findings"),
        ("independent_verification", EXPECTED_VERIFICATION, "independent verification"),
        ("verdict", EXPECTED_VERDICT, "verdict"),
        ("required_successor_controls", EXPECTED_SUCCESSOR, "successor controls"),
    )
    for field, expected, message in checks:
        if not _strict(payload[field], expected):
            raise ValueError(f"exact-date v2 review {message} differs")
    authority = payload["preserved_authority"]
    if not isinstance(authority, Mapping) or set(authority) != AUTHORITY_FIELDS:
        raise ValueError("exact-date v2 review authority fields differ")
    if any(value is not False for value in authority.values()):
        raise ValueError("exact-date v2 review authority differs")
    if reexecute:
        _validate_private_rerun()
    return {
        "valid": True,
        "current_sealed_snapshot_accepted": True,
        "joint_anchor_count": 149,
        "exact_eligible_return_months": 148,
        "strategic_outer_folds": 3,
        "pit_outer_folds": 0,
        "reusable_authoritative_foundation_accepted": False,
        "open_P1_findings": 3,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_exact_date_eligibility_v2_review(
    path: Path = DEFAULT_PATH, *, reexecute: bool = True
) -> dict[str, Any]:
    return validate_exact_date_eligibility_v2_review(
        json.loads(path.read_text(encoding="ascii")), reexecute=reexecute
    )
