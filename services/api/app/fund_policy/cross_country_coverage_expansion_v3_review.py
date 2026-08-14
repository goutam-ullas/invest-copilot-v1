"""Strict validation for the additive cross-country expansion v3 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-cross-country-coverage-expansion-v3-independent-review-2026-08-07.json"
CANONICAL_SHA256 = "0bc39c931367c01b72b26ff5192cae4be2f66667f771e53a4fffbeb34f0b0564"

IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_cross_country_coverage_expansion_v3_independent_review",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "status": "independent_review_complete_v3_rejected_as_unpopulated_requirements_and_expansion_foundation",
    "purpose": "preserve_v3_unchanged_while_recording_results_blind_adversarial_rejection_preserved_strengths_and_successor_requirements",
    "additive_review_only": True,
}
EXPECTED_BINDINGS = {
    "reviewed_v3_json": ("docs/fund/stage3-cross-country-coverage-expansion-contract-v3-2026-08-07.json", "38c7f2b98cc46ac3f838a278ae7e522950d7f735a4e9fd133dcb9c8d9e21fb9f", "reviewed_unpopulated_v3_candidate_preserved_unchanged"),
    "reviewed_v3_validator": ("services/api/app/fund_policy/cross_country_coverage_expansion_v3.py", "78f3df35d73c837d859c30f1a157ec97454f33db4329d1b906bb37178a471f8a", "reviewed_v3_expansion_and_completion_surface"),
    "reviewed_v3_tests": ("services/api/tests/test_cross_country_coverage_expansion_v3.py", "17e3d0c383a0dae5180b318527d472ac87c890c1ce24d4059d834f452d1cf685", "reviewed_v3_mutation_and_diagnostic_tests"),
    "grid_v2_review": ("docs/fund/stage3-cross-country-required-coverage-grid-v2-independent-review-2026-08-07.json", "73317e7317cb44a081385caa3558c72ba9d7e706dfb58115647c36af6967534c", "governing_predecessor_rejection_and_v3_requirements"),
    "provider_shortlist_review": ("docs/fund/stage3-cross-country-history-coverage-independent-review-2026-08-07.json", "d056ed31b433a6af5d5d3212188c8188b67b4f5ae1f9808145d0bebb6e2c4fb6", "provider_shortlist_limits_scope_and_nonindependence_requirements"),
    "pit_v6_review": ("docs/fund/stage3-pit-v6-sealed-feature-adapter-independent-review-2026-08-07.json", "f677d6ef1aeabf52b9060b0ef51dcb2ea6b83abfb33f38cc8a7e4fc84b33d471", "bound_v3_feature_candidate_rejection"),
    "fold_v2_review": ("docs/fund/stage3-stage4-calendar-fold-contract-v2-independent-review-2026-08-07.json", "1b025d47aa62f744594a6b1288a011c9eae5a55305a07b57d3c8400306a897e2", "bound_v3_fold_candidate_rejection"),
    "pit_v7_candidate": ("docs/fund/stage3-pit-v7-trusted-manifest-feature-foundation-2026-08-07.json", "8ba781310a1cd2aa26cc61bb1cf16b209c1c45e3ff18b1e854b9a8cf8ea6f326", "newer_feature_candidate_pending_independent_acceptance_not_authority"),
    "pit_v7_implementation": ("services/api/app/fund_policy/pit_v7_feature_foundation.py", "69bdb42327ef63943776ec67a8532832320b6d9bb0085e3bf0baef599575a382", "newer_feature_execution_surface_pending_review"),
    "pit_v7_tests": ("services/api/tests/test_pit_v7_feature_foundation.py", "1a42ecf0ba6a60ec2bff7e1e37b5ec84cfe9a82461fb6232bdc1c1fe23064510", "newer_feature_test_surface_pending_review"),
    "fold_v3_candidate": ("docs/fund/stage3-stage4-calendar-fold-contract-v3-2026-08-07.json", "0a7aa597081eba66d48d8baafd66c719cdde33b8b7616c93b7e84c4d5a635fe5", "newer_fold_candidate_pending_independent_acceptance_not_authority"),
    "fold_v3_implementation": ("services/api/app/fund_policy/calendar_fold_contract_v3.py", "c41357c07fff0b20405f60a8f9ea2354a50194c45087ea65c75175c1db213bc5", "newer_fold_execution_surface_pending_review"),
    "fold_v3_tests": ("services/api/tests/test_calendar_fold_contract_v3.py", "fe9f030481dbb8f7f60c219b84927f6ce8e81ec4dedf4bb987811e89c2e696b4", "newer_fold_test_surface_pending_review"),
}
EXPECTED_BOUNDARY = {
    "source_scope": "bound_local_repository_artifacts_only",
    "reviewed_v3_modified": False,
    "web_or_external_access_performed": False,
    "provider_metadata_or_endpoints_accessed": False,
    "provider_or_series_values_accessed": False,
    "private_database_queried": False,
    "predictor_or_outcome_values_accessed": False,
    "quarantined_results_accessed": False,
    "vendor_contact_trial_or_purchase_performed": False,
    "calibration_allocation_order_or_trade_run": False,
    "files_outside_this_review_validator_and_tests_modified": False,
}
SECTION_HASHES = {
    "verdict": "90db1c0ec0ee481d2ed4006f8623ec0501473c545a91d7d2537efc8cc4f094b9",
    "preserved_strengths": "0790562f6d74e507b4147811624b17351368161219eec497355bbbfe2ecdafc4",
    "ranked_findings": "d4f29312924f5744f20e929ca5311c23656681651669001725ac74611fbc855e",
    "observed_adversarial_evidence": "386f27d0d56f797c938373a89f3c99dbb59934581520c950383e7e1c054e857a",
    "required_successor_contract": "3b8b7a32bd67aff2111fc3f2ee3360df85ddc6c8fc0f06f04e47924e38af30b5",
    "completion_sequence": "c5a9a123d349d96d09cf6fe6659120d25a06d859e7d60eb221557222b004e94b",
    "authority": "4f4b18057864b35cf5f573814d9884fb69a41b43d2e2970d4ff27cd5822282cc",
}
FINDING_IDS = [
    "P1-CCEV3-001", "P1-CCEV3-002", "P1-CCEV3-003", "P1-CCEV3-004",
    "P1-CCEV3-005", "P2-CCEV3-006", "P2-CCEV3-007",
]
AUTHORITY_KEYS = [
    "this_review_owner_accepted", "v3_requirements_and_expansion_foundation_accepted",
    "successor_foundation_accepted", "metadata_population_authorized",
    "provider_metadata_access_authorized", "vendor_contact_or_trial_authorized",
    "vendor_purchase_authorized", "series_value_fetch_authorized",
    "private_database_access_authorized", "predictor_value_access_authorized",
    "outcome_value_access_authorized", "power_analysis_authorized", "calibration_authorized",
    "factor_or_sleeve_admission_authorized", "holdout_access_authorized",
    "allocation_authorized", "capital_deployment_authorized", "orders_authorized", "trades_authorized",
]


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def _strict_equal(actual: Any, expected: Any, label: str) -> None:
    if type(actual) is not type(expected):
        raise ValueError(f"expansion v3 review {label} differs")
    if isinstance(expected, dict):
        if set(actual) != set(expected):
            raise ValueError(f"expansion v3 review {label} differs")
        for key, value in expected.items():
            _strict_equal(actual[key], value, label)
    elif isinstance(expected, list):
        if len(actual) != len(expected):
            raise ValueError(f"expansion v3 review {label} differs")
        for left, right in zip(actual, expected):
            _strict_equal(left, right, label)
    elif actual != expected:
        raise ValueError(f"expansion v3 review {label} differs")


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("expansion v3 review bindings differ")
    root = repo_root.resolve()
    for name, (path_text, digest, role) in EXPECTED_BINDINGS.items():
        _strict_equal(bindings[name], {"path": path_text, "sha256": digest, "role": role}, f"binding {name}")
        relative = Path(path_text)
        candidate = repo_root / relative
        if relative.is_absolute() or ".." in relative.parts or candidate.is_symlink() or not candidate.is_file() or root not in candidate.resolve().parents:
            raise ValueError(f"expansion v3 review binding missing: {name}")
        if hashlib.sha256(candidate.read_bytes()).hexdigest() != digest:
            raise ValueError(f"expansion v3 review binding changed: {name}")


def validate_cross_country_coverage_expansion_v3_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_top = {*IDENTITY, "bindings", "review_boundary", *SECTION_HASHES}
    if not isinstance(payload, Mapping) or set(payload) != expected_top:
        raise ValueError("expansion v3 review top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("expansion v3 review differs from frozen content")
    _strict_equal({key: payload[key] for key in IDENTITY}, IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)
    _strict_equal(payload["review_boundary"], EXPECTED_BOUNDARY, "review boundary")
    for section, digest in SECTION_HASHES.items():
        if canonical_hash(payload[section]) != digest:
            raise ValueError(f"expansion v3 review {section} semantics differ")

    verdict = payload["verdict"]
    if verdict["accepted_as_unpopulated_requirements_and_expansion_foundation"] is not False:
        raise ValueError("expansion v3 review rejection weakened")
    if verdict["deterministic_175_key_expansion_accepted"] is not True or verdict["metadata_population_may_start"] is not False:
        raise ValueError("expansion v3 review disposition weakened")
    strengths = payload["preserved_strengths"]
    if strengths["expected_key_count"] != 175 or sum(strengths[key] for key in ("predictor_key_count", "country_local_outcome_key_count", "global_outcome_key_count", "owner_bridge_key_count")) != 175:
        raise ValueError("expansion v3 review preserved arithmetic differs")
    if any(strengths[key] is not True for key in strengths if key.endswith(("bound", "expansion", "separated", "prohibited", "closed"))):
        raise ValueError("expansion v3 review preserved strengths weakened")

    findings = payload["ranked_findings"]
    if [row.get("finding_id") for row in findings] != FINDING_IDS or [row.get("rank") for row in findings] != list(range(1, 8)):
        raise ValueError("expansion v3 review findings differ")
    if [row.get("severity") for row in findings] != ["P1"] * 5 + ["P2"] * 2:
        raise ValueError("expansion v3 review severities differ")
    attacks = payload["observed_adversarial_evidence"]
    if attacks["bogus_175_cell_grid_reported_complete"] is not True or attacks["bogus_grid_unresolved_key_count"] != 0:
        raise ValueError("expansion v3 review attack evidence differs")
    if attacks["canonical_hash_recomputed_for_each_synthetic_mutation"] is not True or attacks["candidate_files_changed_for_attacks"] is not False or attacks["synthetic_payloads_only"] is not True:
        raise ValueError("expansion v3 review attack boundary differs")
    if len(attacks["accepted_rebound_mutations"]) != 6:
        raise ValueError("expansion v3 review attack inventory differs")

    successor = payload["required_successor_contract"]
    if len(successor) != 11 or any(value is not True for value in successor.values()):
        raise ValueError("expansion v3 review successor requirements weakened")
    sequence = payload["completion_sequence"]
    if sequence[0] != "preserve_v3_as_rejected_fail_closed_scaffold" or sequence[-1] != "only_then_consider_power_provider_value_model_or_allocation_authority":
        raise ValueError("expansion v3 review completion sequence differs")
    authority = payload["authority"]
    if list(authority) != AUTHORITY_KEYS or any(value is not False for value in authority.values()):
        raise ValueError("expansion v3 review authority differs")
    return {
        "valid": True,
        "classification": "additive_independent_review",
        "reviewed_candidate": "rejected_as_unpopulated_requirements_and_expansion_foundation",
        "reviewed_v3_preserved": True,
        "deterministic_expected_keys": 175,
        "findings": 7,
        "external_access_performed": False,
        "metadata_population_authorized": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_cross_country_coverage_expansion_v3_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_cross_country_coverage_expansion_v3_review(json.loads(path.read_text(encoding="ascii")))
