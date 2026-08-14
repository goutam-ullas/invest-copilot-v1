"""Strict validation for the additive cross-country grid v2 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-cross-country-required-coverage-grid-v2-independent-review-2026-08-07.json"
CANONICAL_SHA256 = "d63de6711a29844587ef7238c15082d15ca0e1bf73ddc8232ea576b892e44e7a"

IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_cross_country_required_coverage_grid_v2_independent_review",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "status": "independent_review_complete_v2_rejected_as_unpopulated_requirements_foundation",
    "purpose": "preserve_v2_unchanged_while_recording_results_blind_adversarial_rejection_and_successor_requirements",
    "additive_review_only": True,
}
EXPECTED_BINDINGS = {
    "reviewed_v2_json": ("docs/fund/stage3-cross-country-required-coverage-grid-v2-2026-08-07.json", "471c3fbf0c60299118367aab0b8f138ff184d662f8c2fe63a92d5d9b33d4370a", "reviewed_unpopulated_v2_candidate_preserved_unchanged"),
    "reviewed_v2_validator": ("services/api/app/fund_policy/cross_country_required_grid_v2.py", "7521b1ef4cfec9e4b6018eb07d1ef104f217b3d82d86bcef5bef17839ffe0174", "reviewed_v2_semantic_validation_surface"),
    "reviewed_v2_tests": ("services/api/tests/test_cross_country_required_grid_v2.py", "db96617e7d4ea727a8df35b2b30791e53232338ff23c2ee96b87901496682eb6", "reviewed_v2_mutation_and_binding_tests"),
    "v1_grid_review": ("docs/fund/stage3-cross-country-required-coverage-grid-independent-review-2026-08-07.json", "0a9149ebdee251e655c2e4055f7b63574d30623f2419394d2566f536e8175fbf", "governing_predecessor_review_and_v2_requirements"),
    "provider_shortlist_review": ("docs/fund/stage3-cross-country-history-coverage-independent-review-2026-08-07.json", "d056ed31b433a6af5d5d3212188c8188b67b4f5ae1f9808145d0bebb6e2c4fb6", "provider_shortlist_limitations_and_panel_topology_requirements"),
    "pit_v5_review": ("docs/fund/stage3-pit-v5-feature-contract-independent-review-2026-08-07.json", "1659abf2821ef9e1f0208d10b6db03d2bc80578857bdebfa568754f9aaddde8a", "sealed_lineage_and_multi_input_feature_requirements"),
    "pit_v6_candidate": ("docs/fund/stage3-pit-v6-sealed-feature-adapter-2026-08-07.json", "83c3aabe8cb4e5fdc3a8691426c4354f6b0176097638a4170d569ec44038bfc9", "pending_feature_foundation_not_accepted_authority"),
    "fold_v1_review": ("docs/fund/stage3-stage4-calendar-fold-contract-independent-review-2026-08-07.json", "cbef234f407c532f24d6659ff9ddd12cb6a7fa61f16cf3a439800ce27f9ab45e", "holdout_isolation_and_calendar_successor_requirements"),
    "fold_v2_candidate": ("docs/fund/stage3-stage4-calendar-fold-contract-v2-2026-08-07.json", "94e3d3b002a61bd42a8ed4dd31c65eda02f71ae23454cd8d9f602e850f51e2b0", "finalized_bytes_pending_independent_acceptance_not_authority"),
    "strategic_v2_review": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v2-independent-review-2026-08-07.json", "ef0192b026f4b73cbee23b9f23e2e8081978422b710239125fbed83b01ce88e5", "strategic_history_multiplicity_and_execution_requirements"),
    "pit_v4_review": ("docs/fund/stage3-pit-v4-continuous-forecast-independent-review-2026-08-07.json", "01076044090f0d921c607c24fe390ab0f4878f7bc083f62a1ed79f9d75a8ca86", "regime_design_feature_fold_inference_and_outcome_requirements"),
}
EXPECTED_BOUNDARY = {
    "source_scope": "bound_local_repository_artifacts_only",
    "reviewed_v2_modified": False,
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
    "verdict": "97473b22416e10ff0d8d55098d7a8bbc78d7daae88dcbd7892290df67dc02b68",
    "ranked_findings": "5b84e66f496d7a52f20d9fa77e13b9ad7fcd108219b0958bfedd157a7a7e2906",
    "observed_rebind_attacks": "fa8f782312f4a94615c9216ad0908d49a39cdaeb364b4336cd9ba57c435d47fb",
    "required_successor_contract": "d241ccbc1464b71400bbe6a5720b554749658d5dc09413e93c2af9c2b5c08382",
    "completion_sequence": "13fc0925fb13376fddd7b554da20795513d61c792591189dea0f460f7cabefcb",
    "authority": "22f3bab7dc10f36ba25066d721f364695906565761120342bea4bba5a22d7e70",
}
FINDING_IDS = [
    "P1-CCRGV2-001", "P1-CCRGV2-002", "P1-CCRGV2-003", "P1-CCRGV2-004",
    "P1-CCRGV2-005", "P2-CCRGV2-006", "P2-CCRGV2-007",
]
EXPECTED_AUTHORITY_KEYS = [
    "this_review_owner_accepted", "v2_requirements_foundation_accepted",
    "successor_requirements_foundation_accepted", "phase_zero_reconciliation_authorized",
    "metadata_population_authorized", "provider_metadata_access_authorized",
    "vendor_contact_or_trial_authorized", "vendor_purchase_authorized",
    "series_value_fetch_authorized", "private_database_access_authorized",
    "predictor_value_access_authorized", "outcome_value_access_authorized",
    "power_analysis_authorized", "calibration_authorized",
    "factor_or_sleeve_admission_authorized", "holdout_access_authorized",
    "allocation_authorized", "capital_deployment_authorized", "orders_authorized",
    "trades_authorized",
]


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def _strict_equal(actual: Any, expected: Any, label: str) -> None:
    if type(actual) is not type(expected):
        raise ValueError(f"grid v2 review {label} differs")
    if isinstance(expected, dict):
        if set(actual) != set(expected):
            raise ValueError(f"grid v2 review {label} differs")
        for key, value in expected.items():
            _strict_equal(actual[key], value, label)
    elif isinstance(expected, list):
        if len(actual) != len(expected):
            raise ValueError(f"grid v2 review {label} differs")
        for left, right in zip(actual, expected):
            _strict_equal(left, right, label)
    elif actual != expected:
        raise ValueError(f"grid v2 review {label} differs")


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("grid v2 review bindings differ")
    root = repo_root.resolve()
    for name, (path_text, digest, role) in EXPECTED_BINDINGS.items():
        _strict_equal(bindings[name], {"path": path_text, "sha256": digest, "role": role}, f"binding {name}")
        relative = Path(path_text)
        candidate = repo_root / relative
        if relative.is_absolute() or ".." in relative.parts or candidate.is_symlink() or not candidate.is_file() or root not in candidate.resolve().parents:
            raise ValueError(f"grid v2 review binding missing: {name}")
        if hashlib.sha256(candidate.read_bytes()).hexdigest() != digest:
            raise ValueError(f"grid v2 review binding changed: {name}")


def validate_cross_country_required_grid_v2_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_top = {*IDENTITY, "bindings", "review_boundary", *SECTION_HASHES}
    if not isinstance(payload, Mapping) or set(payload) != expected_top:
        raise ValueError("grid v2 review top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("grid v2 review differs from frozen content")
    _strict_equal({key: payload[key] for key in IDENTITY}, IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)
    _strict_equal(payload["review_boundary"], EXPECTED_BOUNDARY, "review boundary")
    for section, digest in SECTION_HASHES.items():
        if canonical_hash(payload[section]) != digest:
            raise ValueError(f"grid v2 review {section} semantics differ")

    verdict = payload["verdict"]
    if verdict["accepted_as_unpopulated_requirements_foundation"] is not False or verdict["template_structure_complete_claim_accepted"] is not False:
        raise ValueError("grid v2 review rejection weakened")
    if verdict["successor_required_before_owner_acceptance"] is not True or verdict["phase_zero_or_metadata_population_may_start"] is not False:
        raise ValueError("grid v2 review successor gate weakened")

    findings = payload["ranked_findings"]
    if [finding.get("finding_id") for finding in findings] != FINDING_IDS or [finding.get("rank") for finding in findings] != list(range(1, 8)):
        raise ValueError("grid v2 review findings differ")
    if [finding.get("severity") for finding in findings] != ["P1"] * 5 + ["P2"] * 2:
        raise ValueError("grid v2 review severities differ")

    attacks = payload["observed_rebind_attacks"]
    if attacks["canonical_hash_recomputed_for_each_synthetic_mutation"] is not True or attacks["candidate_files_changed_for_attacks"] is not False or attacks["synthetic_payloads_only"] is not True:
        raise ValueError("grid v2 review attack evidence differs")
    if len(attacks["accepted_schema_contradictions"]) != 2 or len(attacks["accepted_completion_gate_omissions"]) != 2:
        raise ValueError("grid v2 review attack evidence differs")

    successor = payload["required_successor_contract"]
    if set(successor) != {
        "deterministic_atomic_expansion_and_expected_cardinality", "populated_cell_validator_with_missing_extra_duplicate_and_unresolved_reports",
        "exact_schema_and_completion_key_sets", "country_regional_global_and_owner_topologies", "no_shared_process_pseudo_replication",
        "component_series_feature_dependency_graph", "component_level_vintage_availability_and_lineage", "bidirectional_gap_applicability_and_coverage",
        "time_territory_activity_and_pairwise_license_evidence", "accepted_or_explicitly_rejected_foundation_bindings",
        "one_hash_rebound_mutation_test_per_authority_relevant_gate", "zero_unresolved_required_cells_and_gaps_before_power_or_value_access",
    } or any(value is not True for value in successor.values()):
        raise ValueError("grid v2 review successor contract weakened")

    if payload["completion_sequence"][0] != "preserve_v2_as_rejected_fail_closed_draft" or payload["completion_sequence"][-1] != "only_then_consider_separate_metadata_vendor_or_value_authority":
        raise ValueError("grid v2 review completion sequence differs")
    authority = payload["authority"]
    if list(authority) != EXPECTED_AUTHORITY_KEYS or any(value is not False for value in authority.values()):
        raise ValueError("grid v2 review authority differs")
    return {
        "valid": True,
        "classification": "additive_independent_review",
        "reviewed_candidate": "rejected_as_unpopulated_requirements_foundation",
        "reviewed_v2_preserved": True,
        "findings": 7,
        "external_access_performed": False,
        "metadata_population_authorized": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_cross_country_required_grid_v2_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_cross_country_required_grid_v2_review(json.loads(path.read_text(encoding="utf-8")))
