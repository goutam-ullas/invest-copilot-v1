"""Strict validator for the additive exact-date eligibility review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy import exact_date_eligibility as candidate


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-stage4-exact-date-eligibility-independent-review-2026-08-08.json"
CANONICAL_SHA256 = "ccb2ff631a3f4d2161e040e653a2e6a28553bb2c22b91f872f1b1a4cddef1f8a"

EXPECTED_BINDINGS = {
    "preflight_json": ("docs/fund/stage3-stage4-exact-date-eligibility-preflight-2026-08-08.json", "720b8d70adb23d864fecdba501007e0875fb191a665fefb9d382006fee1823a6", "reviewed_preflight_record_exact_bytes"),
    "preflight_scanner": ("services/api/app/fund_policy/exact_date_eligibility.py", "85e9806d81b1b74066c63df3428f6d1155296db5d9907d5bb18ba7a3a7b9a80a", "reviewed_date_only_scanner_exact_bytes"),
    "preflight_tests": ("services/api/tests/test_exact_date_eligibility.py", "cdae106c678eeceeb7c7cce55bb7df449fbbd5402691051aba22a8f0137091af", "reviewed_preflight_tests_exact_bytes"),
    "outcome_manifest": ("docs/fund/stage3-existing-outcome-source-manifest-2026-08-06.json", "18ea77633ddff8d2a6f8e0ea42ed0b4401900e8632b18b26c916ca6a141e55e9", "six_sleeve_source_path_and_hash_manifest_exact_bytes"),
    "source_broad_commodities": ("services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/commodities-ishares-diversified-swap-de-history.csv", "46d9bc27e30b3669a20b3b8143a3e6a4c5800a05350eb312659567c7df4b245d", "bound_normalized_issuer_source_exact_bytes"),
    "source_cash": ("services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/cash-xtrackers-eur-overnight-1c-history.csv", "ad43e63a9fca1876026c0f589c9f248b96eb8cfbbe0f8f021899c4c905bbad2e", "bound_normalized_issuer_source_exact_bytes"),
    "source_global_equity": ("services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/global-equity-spdr-acwi-imi-acc-history.csv", "d2613992ae84ba58f586c1aa7182697cc4f290dc1136556b7c514e8439fe0f5b", "bound_normalized_issuer_source_exact_bytes"),
    "source_gold": ("services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/gold-ishares-physical-gold-etc-history.csv", "af8d7ec8a2cac3e8cf19d00cddede5dde59cb8c7b7d6b67362d659d95622c7d5", "bound_normalized_issuer_source_exact_bytes"),
    "source_inflation_linked_bonds": ("services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/inflation-bonds-ishares-eur-linked-history.csv", "57826ad350eab0e7bf3c73e5c8a77586665e279881667935aa23eed52f1f20b3", "bound_normalized_issuer_source_exact_bytes"),
    "source_nominal_government_bonds": ("services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/nominal-government-bonds-ishares-core-eur-history.csv", "df48adfd392e8036565220766b62a8336ee97454afb815a1c8120dfe5a825eed", "bound_normalized_issuer_source_exact_bytes"),
}

IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_stage4_exact_date_eligibility_independent_review",
    "as_of_date": "2026-08-08",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_exact_date_eligibility_reviewer",
    "status": "independent_review_complete_issuer_upper_bound_accepted_joint_eligibility_rejected",
    "purpose": "additively_close_and_review_the_exact_date_preflight_package_without_accessing_observation_values",
    "additive_review_only": True,
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _strict(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(_strict(actual[key], value) for key, value in expected.items())
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(_strict(a, b) for a, b in zip(actual, expected))
    return actual == expected


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("exact-date review binding registry differs")
    root = repo_root.resolve()
    for name, (relative_name, digest, role) in EXPECTED_BINDINGS.items():
        expected = {"path": relative_name, "sha256": digest, "role": role}
        if not _strict(bindings[name], expected):
            raise ValueError("exact-date review binding identity differs")
        relative = Path(relative_name)
        path = repo_root / relative
        if (relative.is_absolute() or ".." in relative.parts or path.is_symlink()
                or root not in path.resolve().parents or not path.is_file()
                or hashlib.sha256(path.read_bytes()).hexdigest() != digest):
            raise ValueError("exact-date review bound file is missing or changed")


def _validate_execution() -> None:
    result = candidate.execute_date_only_preflight()
    expected = {
        "anchor_count": 183,
        "first_anchor": "2011-05-31",
        "last_anchor": "2026-07-31",
        "potential_consecutive_return_months_before_FX_filter": 182,
        "classification": "verified_issuer_only_partial_result_not_joint_eligibility",
    }
    if result["issuer_only_common_anchor_summary"] != expected:
        raise ValueError("exact-date review issuer rerun differs")
    if result["joint_exact_preflight_completed"] is not False or result["exact_assessment"] is not None:
        raise ValueError("exact-date review joint gate differs")


def validate_exact_date_eligibility_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    fields = {"schema_version", "artifact", "as_of_date", "owner_profile_id", "reviewer", "status", "purpose", "additive_review_only", "bindings", "review_boundary", "severity_counts", "findings", "verified_execution", "verdict", "required_successor_controls", "preserved_authority"}
    if not isinstance(payload, Mapping) or set(payload) != fields:
        raise ValueError("exact-date review fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("exact-date review differs from canonical content")
    if not _strict({key: payload[key] for key in IDENTITY}, IDENTITY):
        raise ValueError("exact-date review identity differs")
    _validate_bindings(payload["bindings"], repo_root)
    if payload["review_boundary"] != {
        "observation_price_NAV_return_or_FX_values_accessed": False, "database_rows_accessed": False,
        "provider_endpoints_accessed": False, "quarantined_results_accessed": False,
        "issuer_date_columns_scanned": True, "source_hashes_verified": True,
        "reviewed_package_files_edited": False,
    }:
        raise ValueError("exact-date review boundary differs")
    if payload["severity_counts"] != {"P0": 0, "P1": 2, "P2": 3, "P3": 0}:
        raise ValueError("exact-date review severity differs")
    expected_ids = ["P1_DEXUSEU_PROVENANCE", "P1_ORIGINAL_PACKAGE_NOT_HASH_CLOSED", "P2_MULTILINE_CSV_VALUE", "P2_NORMALIZED_DUPLICATE_HEADER", "P2_HASH_OPEN_RACE"]
    if [finding.get("id") for finding in payload["findings"]] != expected_ids or [finding.get("severity") for finding in payload["findings"]] != ["P1", "P1", "P2", "P2", "P2"]:
        raise ValueError("exact-date review findings differ")
    execution = payload["verified_execution"]
    if execution != {"independent_date_only_rerun_completed": True, "six_source_hashes_matched": True, "issuer_anchor_count": 183, "first_anchor": "2011-05-31", "last_anchor": "2026-07-31", "issuer_return_month_upper_bound": 182, "joint_exact_eligible_months": None, "joint_fold_v4_counts": None, "classification": "reproducible_issuer_date_upper_bound_only"}:
        raise ValueError("exact-date review execution differs")
    verdict = payload["verdict"]
    if verdict != {"issuer_183_anchor_result_accepted_as_reproducible": True, "issuer_182_return_month_ceiling_accepted_as_upper_bound": True, "authoritative_joint_eligibility_accepted": False, "exact_joint_eligible_month_count_accepted": False, "fold_counts_from_joint_eligibility_accepted": False, "disposition": "accept_only_the_exact_bound_issuer_date_upper_bound_and_reject_joint_eligibility"}:
        raise ValueError("exact-date review verdict differs")
    controls = payload["required_successor_controls"]
    if set(controls) != {"DEXUSEU_export_attestation", "parser_fixes", "successor_hash_closure"}:
        raise ValueError("exact-date review successor controls differ")
    if controls["DEXUSEU_export_attestation"] != {"required": True, "must_bind": ["governed_source_manifest", "series_id_DEXUSEU", "extractor_code_hash", "vintage_and_revision_rule", "positive_finite_value_filter", "date_only_payload_hash", "row_count_and_date_range", "independent_verification"], "plain_caller_supplied_file_hash_is_sufficient": False}:
        raise ValueError("exact-date review DEXUSEU controls differ")
    if controls["parser_fixes"] != {"logical_CSV_records_with_multiline_opaque_fields_supported": True, "duplicate_headers_rejected_after_normalization": True, "same_open_file_descriptor_hashed_and_scanned": True, "value_columns_deserialized": False}:
        raise ValueError("exact-date review parser controls differ")
    if controls["successor_hash_closure"] != {"reviewed_preflight_package_closed_by_this_review": True, "changed_scanner_contract_or_tests_require_new_exact_bindings": True, "DEXUSEU_export_and_attestation_require_exact_bindings": True, "independent_successor_review_required": True}:
        raise ValueError("exact-date review closure controls differ")
    if set(payload["preserved_authority"]) != {"DEXUSEU_export_generation_authorized", "database_value_access_authorized", "provider_access_authorized", "outcome_value_access_authorized", "return_computation_authorized", "joint_eligibility_authorized", "model_or_calibration_authorized", "candidate_registry_authorized", "holdout_access_authorized", "winner_selection_authorized", "allocation_authorized", "capital_deployment_authorized", "orders_authorized", "trades_authorized"} or any(value is not False for value in payload["preserved_authority"].values()):
        raise ValueError("exact-date review authority differs")
    _validate_execution()
    return {"valid": True, "issuer_anchor_count": 183, "issuer_return_month_upper_bound": 182, "joint_eligibility_accepted": False, "open_P1_findings": 1, "outcome_access_authorized": False, "trades_authorized": False}


def load_and_validate_exact_date_eligibility_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_exact_date_eligibility_review(json.loads(path.read_text(encoding="utf-8")))
