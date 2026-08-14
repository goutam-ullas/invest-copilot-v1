from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Sequence


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-cross-country-coverage-expansion-contract-v3-2026-08-07.json"
CANONICAL_SHA256 = "ab38c30425bd35f011e527c1932ed15f1c1a7a731417cd264070fbb01f6f287a"

IDENTITY = {
    "artifact_id": "stage3_cross_country_coverage_expansion_contract_v3",
    "version": 3,
    "as_of": "2026-08-07",
    "status": "results_blind_unpopulated_expansion_contract_all_authorities_closed",
    "purpose": "Freeze a transparent candidate research scope and deterministic expected-key expansion before any metadata or value access.",
}
TOP_LEVEL_KEYS = [
    *IDENTITY, "bindings", "research_boundary", "candidate_research_scope", "required_period_buckets",
    "feature_component_graph", "feature_synchronization", "concept_catalog", "topology_contract",
    "candidate_series_multiplicity", "atomic_key_schema", "populated_cell_schema", "vintage_contract",
    "licensing_contract", "deterministic_expansion_contract", "populated_cells", "gap_taxonomy",
    "gap_attachment_contract", "completion", "authority",
]
KEY_FIELDS = ["scope_id", "concept", "component_id", "period_id", "topology", "candidate_slot"]
CELL_FIELDS = KEY_FIELDS + [
    "series_id", "provider_id", "metadata_status", "period_coverage_status", "frequency", "definition_version",
    "known_by_authority", "release_completeness", "revision_completeness", "staleness_rule_status",
    "license_evidence_id", "cross_source_compatibility_evidence_id", "gap_ids", "gap_resolution_evidence", "unresolved",
]
COUNTRIES = ["country:AU", "country:CA", "country:CH", "country:DE", "country:FR", "country:GB", "country:JP", "country:NL", "country:SE", "country:US"]
REGIONS = ["region:EA"]
GLOBALS = ["global:WORLD"]
OWNERS = ["owner:PILOT_EUR"]
PREDICTOR_COMPONENTS = {
    "growth": ["industrial_production_index"],
    "inflation": ["consumer_price_index"],
    "credit_spreads": ["corporate_credit_spread"],
    "real_yield": ["nominal_government_yield_10y", "inflation_expectation_10y"],
}
LOCAL_OUTCOMES = ["cash", "local_equity_total_return", "inflation_linked_government_bonds", "nominal_government_bonds"]
GLOBAL_OUTCOMES = ["broad_commodities", "gold", "managed_futures_research_only"]
OWNER_SLEEVES = ["cash", "broad_commodities", "global_equity", "gold", "inflation_linked_bonds", "nominal_government_bonds"]
PREDICTOR_SLOTS = ["primary", "alternate"]
OWNER_SLOTS = ["owner_exact", "proxy_primary"]
PERIODS = {
    "pit": "pit_modern_1990_2026m07",
    "long": "long_history_1970_2026m07",
    "owner": "owner_bridge_2011m06_2026m07",
}
AUTHORITY_KEYS = [
    "contract_accepted", "metadata_population_authorized", "web_or_provider_metadata_access_authorized",
    "vendor_contact_trial_or_purchase_authorized", "series_value_access_authorized", "private_database_access_authorized",
    "power_analysis_authorized", "model_or_calibration_authorized", "factor_or_sleeve_admission_authorized",
    "holdout_access_authorized", "allocation_authorized", "capital_deployment_authorized", "orders_authorized", "trades_authorized",
]
COMPLETION = {
    "expected_expansion_computable": True, "expected_key_count": 175, "populated_cell_count": 0,
    "missing_key_count": 175, "duplicate_key_count": 0, "extra_key_count": 0, "unresolved_key_count": 0,
    "coverage_complete": False, "populated_coverage_claimed": False,
    "completion_rule": "coverage_complete_only_when_missing_duplicate_extra_and_unresolved_counts_are_zero_and_all_cell_gap_vintage_license_and_review_gates_are_resolved",
    "current_action": "abstain_from_metadata_coverage_value_power_model_allocation_and_trade_claims",
}
UNIVERSAL_GAPS = {
    "definition_drift", "frequency_alignment", "staleness_tolerances", "metadata_quality_disputes",
    "activity_specific_licensing", "license_effective_dates_territory_and_obligations",
    "api_caching_storage_and_derived_database_rights", "cross_license_join_compatibility",
    "candidate_series_multiplicity_and_equivalence", "populated_grid_independent_review",
    "holdout_isolated_fold_contract_acceptance",
}
EXPECTED_BINDINGS = {
    "provider_shortlist": ("docs/fund/stage3-cross-country-history-coverage-matrix-2026-08-07.json", "9766e0058b19abaa6cbd0a28e4ff55fc6ab9afd005d6b12ca08662cbbd05e6ea", "provider_shortlist_only_not_coverage_evidence"),
    "provider_shortlist_review": ("docs/fund/stage3-cross-country-history-coverage-independent-review-2026-08-07.json", "d056ed31b433a6af5d5d3212188c8188b67b4f5ae1f9808145d0bebb6e2c4fb6", "panel_topology_and_licensing_requirements"),
    "rejected_grid_v2": ("docs/fund/stage3-cross-country-required-coverage-grid-v2-2026-08-07.json", "471c3fbf0c60299118367aab0b8f138ff184d662f8c2fe63a92d5d9b33d4370a", "rejected_predecessor_not_authority"),
    "rejected_grid_v2_implementation": ("services/api/app/fund_policy/cross_country_required_grid_v2.py", "7521b1ef4cfec9e4b6018eb07d1ef104f217b3d82d86bcef5bef17839ffe0174", "rejected_predecessor_execution_surface"),
    "rejected_grid_v2_tests": ("services/api/tests/test_cross_country_required_grid_v2.py", "db96617e7d4ea727a8df35b2b30791e53232338ff23c2ee96b87901496682eb6", "rejected_predecessor_test_surface"),
    "grid_v2_review": ("docs/fund/stage3-cross-country-required-coverage-grid-v2-independent-review-2026-08-07.json", "73317e7317cb44a081385caa3558c72ba9d7e706dfb58115647c36af6967534c", "governing_v3_remediation_requirements"),
    "pit_v6_candidate": ("docs/fund/stage3-pit-v6-sealed-feature-adapter-2026-08-07.json", "83c3aabe8cb4e5fdc3a8691426c4354f6b0176097638a4170d569ec44038bfc9", "withheld_feature_candidate_not_authority"),
    "pit_v6_implementation": ("services/api/app/fund_policy/pit_v6_feature_adapter.py", "38100fe110e9e86abde3c959df34326411c233d0ea4cc3426412d9668168f1db", "withheld_feature_execution_surface"),
    "pit_v6_tests": ("services/api/tests/test_pit_v6_feature_adapter.py", "fc32631d9fb803eab38e9f12337cbd093a8d1dd2131d714c6ef8051f3865c61a", "withheld_feature_test_surface"),
    "pit_v6_review": ("docs/fund/stage3-pit-v6-sealed-feature-adapter-independent-review-2026-08-07.json", "f677d6ef1aeabf52b9060b0ef51dcb2ea6b83abfb33f38cc8a7e4fc84b33d471", "feature_candidate_rejection_and_successor_requirements"),
    "fold_v2_candidate": ("docs/fund/stage3-stage4-calendar-fold-contract-v2-2026-08-07.json", "94e3d3b002a61bd42a8ed4dd31c65eda02f71ae23454cd8d9f602e850f51e2b0", "withheld_fold_candidate_not_authority"),
    "fold_v2_implementation": ("services/api/app/fund_policy/calendar_fold_contract_v2.py", "14a9224f7229073537dcb116b8e6cb5451e060e4b95b9e99038143e161f8bfc1", "withheld_fold_execution_surface"),
    "fold_v2_tests": ("services/api/tests/test_calendar_fold_contract_v2.py", "27ab99001c0430f319652497bc7211eccda6b356c228600a5b5a7b0134a15384", "withheld_fold_test_surface"),
    "fold_v2_review": ("docs/fund/stage3-stage4-calendar-fold-contract-v2-independent-review-2026-08-07.json", "1b025d47aa62f744594a6b1288a011c9eae5a55305a07b57d3c8400306a897e2", "fold_candidate_rejection_and_boundary_requirements"),
}
EXPECTED_GAP_SCOPES = {
    "country_region_and_succession_acceptance": "all_country_and_regional_cells",
    "definition_drift": "all_cells", "frequency_alignment": "all_cells", "staleness_tolerances": "all_cells",
    "metadata_quality_disputes": "all_cells", "activity_specific_licensing": "all_cells",
    "license_effective_dates_territory_and_obligations": "all_cells",
    "api_caching_storage_and_derived_database_rights": "all_cells", "cross_license_join_compatibility": "all_cells",
    "candidate_series_multiplicity_and_equivalence": "all_cells", "populated_grid_independent_review": "all_cells",
    "publication_calendar_and_known_by": "all_predictor_cells", "revision_and_release_completeness": "all_predictor_cells",
    "sealed_lineage_feature_adapter_acceptance": "all_predictor_cells", "feature_component_synchronization": "real_yield_cells",
    "regional_global_predictor_nonindependence": "regional_and_global_predictor_cells",
    "local_outcome_investability_and_total_return": "country_local_outcome_cells",
    "survivorship_closure_successors": "all_outcome_and_owner_cells",
    "bond_defaults_restructurings_and_duration_match": "bond_outcome_and_owner_bond_cells",
    "global_process_episode_sufficiency": "global_predictor_and_outcome_cells", "proxy_to_owner_mapping": "owner_bridge_cells",
    "accepted_EUR_FX_and_real_return_policy": "owner_bridge_cells", "EUR_transferability_holdout": "owner_bridge_cells",
    "country_and_global_time_cluster_sufficiency": "all_non_owner_cells",
    "holdout_isolated_fold_contract_acceptance": "all_cells",
}
EXPANSION_ALGORITHM = "for each predictor topology expand every allowed scope by every predictor component by pit_modern period by predictor slots; expand each country by each local outcome by long_history period by local slots; expand each global scope by each global outcome by long_history period by global slots; expand each owner scope by each owner sleeve by owner_bridge period by owner slots; sort lexicographically by exact atomic key"


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _key(row: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(row[field] for field in KEY_FIELDS)


def expand_expected_keys(payload: Mapping[str, Any]) -> list[dict[str, str]]:
    scope = payload["candidate_research_scope"]
    components = payload["feature_component_graph"]
    slots = payload["candidate_series_multiplicity"]
    rows: list[dict[str, str]] = []

    def add(scope_id: str, concept: str, component_id: str, period_id: str, topology: str, candidate_slot: str) -> None:
        rows.append(dict(zip(KEY_FIELDS, (scope_id, concept, component_id, period_id, topology, candidate_slot))))

    predictor_scopes = [
        (scope["countries"], "country_local_predictor"),
        (scope["regions"], "regional_shared_predictor"),
        (scope["globals"], "global_shared_predictor"),
    ]
    for scopes, topology in predictor_scopes:
        for item in scopes:
            for concept, graph in components.items():
                for component in graph["components"]:
                    for slot in slots["predictor_component_slots"]:
                        add(item["scope_id"], concept, component, PERIODS["pit"], topology, slot)
    for item in scope["countries"]:
        for concept in LOCAL_OUTCOMES:
            for slot in slots["country_local_outcome_slots"]:
                add(item["scope_id"], concept, "total_return", PERIODS["long"], "country_local_outcome", slot)
    for item in scope["globals"]:
        for concept in GLOBAL_OUTCOMES:
            for slot in slots["global_outcome_slots"]:
                add(item["scope_id"], concept, "total_return", PERIODS["long"], "global_outcome", slot)
    for item in scope["owner_bridges"]:
        for concept in OWNER_SLEEVES:
            for slot in slots["owner_bridge_slots"]:
                add(item["scope_id"], concept, "total_return", PERIODS["owner"], "owner_instrument_bridge", slot)
    return sorted(rows, key=_key)


def expected_gap_ids(row: Mapping[str, str]) -> list[str]:
    gaps = set(UNIVERSAL_GAPS)
    topology = row["topology"]
    concept = row["concept"]
    if topology.startswith("country_") or topology == "regional_shared_predictor":
        gaps.add("country_region_and_succession_acceptance")
    if topology.endswith("predictor"):
        gaps.update({"publication_calendar_and_known_by", "revision_and_release_completeness", "sealed_lineage_feature_adapter_acceptance"})
    if concept == "real_yield":
        gaps.add("feature_component_synchronization")
    if topology in {"regional_shared_predictor", "global_shared_predictor"}:
        gaps.add("regional_global_predictor_nonindependence")
    if topology == "country_local_outcome":
        gaps.add("local_outcome_investability_and_total_return")
    if topology in {"country_local_outcome", "global_outcome", "owner_instrument_bridge"}:
        gaps.add("survivorship_closure_successors")
    if "bond" in concept:
        gaps.add("bond_defaults_restructurings_and_duration_match")
    if topology in {"global_shared_predictor", "global_outcome"}:
        gaps.add("global_process_episode_sufficiency")
    if topology == "owner_instrument_bridge":
        gaps.update({"proxy_to_owner_mapping", "accepted_EUR_FX_and_real_return_policy", "EUR_transferability_holdout"})
    else:
        gaps.add("country_and_global_time_cluster_sufficiency")
    return sorted(gaps)


def assess_populated_cells(payload: Mapping[str, Any], cells: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    expected_rows = expand_expected_keys(payload)
    expected = {_key(row) for row in expected_rows}
    population = list(payload["populated_cells"] if cells is None else cells)
    keys = [_key(row) for row in population]
    counts = Counter(keys)
    actual = set(keys)
    unresolved = {
        key for key, row in zip(keys, population)
        if row.get("unresolved") is not False
        or row.get("metadata_status") != "verified"
        or row.get("period_coverage_status") != "full"
        or sorted(row.get("gap_ids", [])) != expected_gap_ids(row)
        or set(row.get("gap_resolution_evidence", {})) != set(expected_gap_ids(row))
        or any(not isinstance(value, str) or not value or value == "UNRESOLVED" for value in row.get("gap_resolution_evidence", {}).values())
    }
    return {
        "expected_key_count": len(expected),
        "populated_cell_count": len(population),
        "missing_keys": [list(key) for key in sorted(expected - actual)],
        "duplicate_keys": [list(key) for key, count in sorted(counts.items()) if count > 1],
        "extra_keys": [list(key) for key in sorted(actual - expected)],
        "unresolved_keys": [list(key) for key in sorted(unresolved & expected)],
        "coverage_complete": bool(expected) and actual == expected and not unresolved and all(count == 1 for count in counts.values()),
    }


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("v3 bindings differ")
    root = repo_root.resolve()
    for name, (expected_path, expected_hash, expected_role) in EXPECTED_BINDINGS.items():
        binding = bindings[name]
        if binding != {"path": expected_path, "sha256": expected_hash, "role": expected_role}:
            raise ValueError(f"v3 binding differs: {name}")
        relative = Path(binding["path"])
        candidate = repo_root / relative
        if relative.is_absolute() or ".." in relative.parts or candidate.is_symlink() or not candidate.is_file() or root not in candidate.resolve().parents:
            raise ValueError(f"v3 binding missing: {name}")
        if _file_hash(candidate) != binding["sha256"]:
            raise ValueError(f"v3 binding changed: {name}")


def validate_cross_country_coverage_expansion_v3(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or list(payload) != TOP_LEVEL_KEYS:
        raise ValueError("v3 top-level schema differs")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("v3 canonical content differs")
    if {key: payload[key] for key in IDENTITY} != IDENTITY:
        raise ValueError("v3 identity differs")
    _validate_bindings(payload["bindings"], repo_root)

    boundary = payload["research_boundary"]
    if set(boundary) != {"scope_freeze_only", "bound_files_read_only", "web_access_performed", "metadata_access_performed", "provider_endpoint_accessed", "series_or_outcome_values_accessed", "private_database_accessed", "populated_coverage_claimed", "power_calibration_allocation_or_trade_run"}:
        raise ValueError("v3 research boundary schema differs")
    if boundary["scope_freeze_only"] is not True or boundary["bound_files_read_only"] is not True or any(boundary[k] is not False for k in boundary if k not in {"scope_freeze_only", "bound_files_read_only"}):
        raise ValueError("v3 research boundary weakened")

    scope = payload["candidate_research_scope"]
    if set(scope) != {"scope_is_candidate_not_coverage_claim", "countries", "regions", "globals", "owner_bridges", "no_scope_is_an_independent_observation_merely_by_enumeration"}:
        raise ValueError("v3 scope schema differs")
    if scope["scope_is_candidate_not_coverage_claim"] is not True or scope["no_scope_is_an_independent_observation_merely_by_enumeration"] is not True:
        raise ValueError("v3 scope semantics weakened")
    if [row["scope_id"] for row in scope["countries"]] != COUNTRIES or [row["scope_id"] for row in scope["regions"]] != REGIONS or [row["scope_id"] for row in scope["globals"]] != GLOBALS or [row["scope_id"] for row in scope["owner_bridges"]] != OWNERS:
        raise ValueError("v3 frozen scopes differ")
    for group in ("countries", "regions", "globals", "owner_bridges"):
        if any(not row.get("succession_id") for row in scope[group]):
            raise ValueError("v3 succession identifier missing")

    periods = payload["required_period_buckets"]
    if periods != [
        {"period_id": PERIODS["pit"], "start_inclusive": "1990-01-01", "end_exclusive": "2026-08-01", "role": "strict_point_in_time_predictor_metadata"},
        {"period_id": PERIODS["long"], "start_inclusive": "1970-01-01", "end_exclusive": "2026-08-01", "role": "outcome_and_robustness_metadata"},
        {"period_id": PERIODS["owner"], "start_inclusive": "2011-06-01", "end_exclusive": "2026-08-01", "role": "exact_owner_instrument_bridge_metadata"},
    ]:
        raise ValueError("v3 periods differ")

    graph = payload["feature_component_graph"]
    expected_formulas = {"growth": "log_level_change_12m_and_trailing_acceleration_candidate", "inflation": "log_level_change_12m_and_trailing_acceleration_candidate", "credit_spreads": "spread_level_and_trailing_change_candidate", "real_yield": "nominal_government_yield_10y_minus_inflation_expectation_10y"}
    if set(graph) != set(PREDICTOR_COMPONENTS) or any(graph[name] != {"components": components, "formula": expected_formulas[name], "all_components_required": True} for name, components in PREDICTOR_COMPONENTS.items()):
        raise ValueError("v3 component graph differs")
    sync = payload["feature_synchronization"]
    if set(sync) != {"known_by_cutoff", "real_yield_maturity_match", "maximum_reference_date_divergence_days", "one_leg_fallback_permitted", "cross_vintage_or_future_leg_permitted", "component_lineage_must_be_independently_verified"} or sync["maximum_reference_date_divergence_days"] != 31 or sync["one_leg_fallback_permitted"] is not False or sync["cross_vintage_or_future_leg_permitted"] is not False or sync["component_lineage_must_be_independently_verified"] is not True:
        raise ValueError("v3 synchronization weakened")

    topology = payload["topology_contract"]
    required_topologies = {"country_local_predictor", "regional_shared_predictor", "global_shared_predictor", "country_local_outcome", "global_outcome", "owner_instrument_bridge"}
    if set(topology) != required_topologies:
        raise ValueError("v3 topologies differ")
    for name, rule in topology.items():
        if not rule.get("required_dependence_controls") or any(value is True for key, value in rule.items() if "replication_permitted" in key or key == "global_or_currency_translated_series_permitted_as_local" or key == "proxy_is_exact_owner_vehicle_permitted"):
            raise ValueError(f"v3 topology weakened: {name}")

    multiplicity = payload["candidate_series_multiplicity"]
    if multiplicity != {
        "predictor_component_slots": PREDICTOR_SLOTS, "country_local_outcome_slots": ["primary"], "global_outcome_slots": ["primary"],
        "owner_bridge_slots": OWNER_SLOTS, "slots_are_required_metadata_candidates_not_ensemble_members": True,
        "zero_or_more_than_declared_slots_per_expected_key_permitted": False, "selection_after_value_access_permitted": False,
        "candidate_equivalence_and_definition_drift_review_required": True,
    }:
        raise ValueError("v3 multiplicity differs")
    if payload["atomic_key_schema"] != {"exact_keys": KEY_FIELDS, "all_key_values_are_nonempty_scalar_strings": True, "primary_keys_unique": True, "expected_keys_are_generated_only_by_frozen_expansion": True}:
        raise ValueError("v3 atomic key schema differs")
    cell_schema = payload["populated_cell_schema"]
    if set(cell_schema) != {"exact_keys", "metadata_status_enum", "period_coverage_status_enum", "unresolved_cells_count_as_coverage", "partial_period_cells_count_as_complete", "cell_is_complete_only_if"} or cell_schema["exact_keys"] != CELL_FIELDS or cell_schema["metadata_status_enum"] != ["verified", "disputed", "unresolved"] or cell_schema["period_coverage_status_enum"] != ["full", "partial", "none", "unresolved"] or cell_schema["unresolved_cells_count_as_coverage"] is not False or cell_schema["partial_period_cells_count_as_complete"] is not False:
        raise ValueError("v3 populated schema differs")

    vintage = payload["vintage_contract"]
    if set(vintage) != {"required_fields", "admissible_known_by_authorities", "unknown_reconstructed_or_current_history_is_strict_PIT_admissible", "provider_label_alone_confers_admission", "each_feature_component_requires_its_own_vintage_evidence"} or vintage["unknown_reconstructed_or_current_history_is_strict_PIT_admissible"] is not False or vintage["provider_label_alone_confers_admission"] is not False or vintage["each_feature_component_requires_its_own_vintage_evidence"] is not True:
        raise ValueError("v3 vintage semantics weakened")
    license_contract = payload["licensing_contract"]
    required_license_keys = {"permission_enum", "required_activity_permissions", "required_evidence_fields", "all_activity_permissions_default", "all_evidence_fields_default", "public_availability_implies_permission", "missing_expired_or_incompatible_evidence_action", "pairwise_cross_source_compatibility_required_before_join"}
    required_evidence = ["evidence_id", "effective_date", "expiry_or_termination_date", "territory", "authorized_users", "personal_or_commercial_scope", "attribution_obligations", "display_obligations", "api_caching_and_storage_rights", "derived_database_rights", "post_termination_rights", "cross_source_compatibility_evidence_ids"]
    required_activities = ["metadata_access", "value_extraction", "immutable_storage", "backup_and_recovery", "model_input", "AI_or_ML_processing", "cross_source_join", "derived_parameters_and_signals", "owner_reporting", "audit_reproduction", "post_termination_source_retention", "post_termination_derived_output_retention"]
    if set(license_contract) != required_license_keys or license_contract["permission_enum"] != ["permitted", "prohibited", "legal_clearance_required", "contract_confirmation_required", "unknown"] or license_contract["required_activity_permissions"] != required_activities or license_contract["required_evidence_fields"] != required_evidence or license_contract["all_activity_permissions_default"] != "unknown" or license_contract["all_evidence_fields_default"] != "UNRESOLVED" or license_contract["public_availability_implies_permission"] is not False or license_contract["missing_expired_or_incompatible_evidence_action"] != "cell_unresolved_and_excluded" or license_contract["pairwise_cross_source_compatibility_required_before_join"] is not True:
        raise ValueError("v3 licensing semantics weakened")

    expected = expand_expected_keys(payload)
    expansion = payload["deterministic_expansion_contract"]
    if set(expansion) != {"algorithm", "predictor_topologies", "expected_key_count", "expected_key_sha256", "population_is_separate_from_expected_expansion"} or expansion["algorithm"] != EXPANSION_ALGORITHM or expansion["predictor_topologies"] != ["country_local_predictor", "regional_shared_predictor", "global_shared_predictor"] or expansion["expected_key_count"] != 175 or len(expected) != 175 or expansion["expected_key_sha256"] != canonical_hash(expected) or expansion["population_is_separate_from_expected_expansion"] is not True:
        raise ValueError("v3 deterministic expansion differs")

    gaps = payload["gap_taxonomy"]
    gap_ids = {row["gap_id"] for row in gaps}
    if len(gaps) != 25 or len(gap_ids) != 25 or any(set(row) != {"gap_id", "applies_to"} for row in gaps) or {row["gap_id"]: row["applies_to"] for row in gaps} != EXPECTED_GAP_SCOPES:
        raise ValueError("v3 gap taxonomy differs")
    for row in expected:
        if not set(expected_gap_ids(row)).issubset(gap_ids):
            raise ValueError("v3 applicable gap absent from taxonomy")
    if payload["gap_attachment_contract"] != {"every_expected_key_must_have_all_applicable_gap_ids": True, "unknown_gap_ids_permitted": False, "omitted_applicable_gap_permitted": False, "resolved_gap_requires_bound_evidence_and_independent_review": True, "artifact_gap_state": "all_gaps_unresolved"}:
        raise ValueError("v3 gap attachment semantics weakened")

    cells = payload["populated_cells"]
    if cells != []:
        for row in cells:
            if not isinstance(row, Mapping) or list(row) != CELL_FIELDS or any(not isinstance(row[field], str) or not row[field] for field in KEY_FIELDS):
                raise ValueError("v3 populated cell schema differs")
    assessment = assess_populated_cells(payload)
    if payload["completion"] != COMPLETION or assessment["expected_key_count"] != 175 or len(assessment["missing_keys"]) != 175 or assessment["coverage_complete"] is not False:
        raise ValueError("v3 completion claim differs")
    authority = payload["authority"]
    if list(authority) != AUTHORITY_KEYS or any(authority[key] is not False for key in AUTHORITY_KEYS):
        raise ValueError("v3 authority must remain closed")
    return assessment


def load_and_validate_cross_country_coverage_expansion_v3(path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="ascii"))
    return validate_cross_country_coverage_expansion_v3(payload, repo_root=repo_root)
