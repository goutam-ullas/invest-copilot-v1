"""Strict semantic validation for the unpopulated cross-country grid v2."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-cross-country-required-coverage-grid-v2-2026-08-07.json"
CANONICAL_SHA256 = "bcc0f494fb01e42f76efa51d96695de3b5e1c4a720038f46245ae35a2ef1041f"

IDENTITY = {
    "schema_version": "2.0",
    "artifact": "stage3_cross_country_required_coverage_grid_v2",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "status": "results_blind_unpopulated_atomic_metadata_template_all_authorities_closed",
    "purpose": "replace_rejected_v1_with_an_atomic_requirements_template_before_any_metadata_population_provider_contact_or_value_access",
}
PRIMARY_KEY = ["country_or_global_scope", "concept", "series_candidate", "period"]
PREDICTORS = ["growth", "inflation", "credit_spreads", "real_yield"]
LOCAL_OUTCOMES = ["cash", "local_equity_total_return", "inflation_linked_government_bonds", "nominal_government_bonds"]
GLOBAL_OUTCOMES = ["broad_commodities", "gold", "managed_futures_research_only"]
OWNER_SLEEVES = ["cash", "broad_commodities", "global_equity", "gold", "inflation_linked_bonds", "nominal_government_bonds"]
SOURCE_CLASSES = ["official_release_archive", "provider_snapshot_archive", "release_sequence_archive", "reconstructed_dataset", "current_history", "unknown"]
KNOWN_BY_AUTHORITIES = ["observed_release_timestamp", "observed_release_date", "provider_asserted_timestamp", "conservative_imputed_cutoff", "unknown"]
CUTOFFS = ["exact_timestamp_not_after_origin", "date_granular_available_next_calendar_day", "feature_contract_specific_conservative_cutoff", "unresolved"]
SNAPSHOT_STATES = ["actual_historical_snapshot", "release_sequence_only", "reconstructed_snapshot", "not_applicable", "unknown"]
COMPLETENESS = ["complete", "partial", "none", "unknown"]
FEATURE_RULE_STATES = ["bound_accepted_feature_rule", "bound_rejected_feature_rule", "not_applicable_outcome", "unresolved"]
PIT_ADMISSION = ["admitted", "inadmissible", "unresolved"]
PERMISSIONS = ["permitted", "prohibited", "legal_clearance_required", "contract_confirmation_required", "unknown"]
ACTIVITIES = ["metadata_access", "value_extraction", "immutable_storage", "backup_and_recovery", "model_input", "AI_or_ML_processing", "cross_source_join", "derived_parameters_and_signals", "owner_reporting", "audit_reproduction", "post_termination_source_retention", "post_termination_derived_output_retention"]
SCOPE_FIELDS = ["owner_profile_id", "mandate_type", "jurisdiction", "authorized_user_count", "commercial_or_personal_scope", "legal_or_contract_evidence_reference"]
CELL_FIELDS = ["country_or_global_scope", "concept", "series_candidate", "period", "period_start", "period_end", "period_role", "topology", "provider_and_product", "provider_contract_id", "observation_frequency", "release_frequency", "publication_calendar", "publication_lag", "vintage_facets", "currency", "return_variant", "total_return_and_investability_semantics", "reconstruction_backtest_splice_and_successor_flags", "missingness_break_closure_default_and_restructuring_rules", "existing_entitlement_archive_and_storage_status", "license_permissions", "license_scope_clearance", "cross_license_join_compatibility", "source_document_path_hash_and_access_timestamp", "metadata_reviewer_and_independent_review_status", "coverage_verified", "gap_ids"]
GAP_IDS = [
    "country_universe_and_successions", "growth_strict_PIT", "inflation_strict_PIT",
    "credit_spreads_strict_PIT", "real_yield_strict_PIT", "publication_calendar_and_known_by",
    "local_cash_total_returns", "local_equity_total_returns", "local_inflation_linked_bond_total_returns",
    "local_nominal_government_bond_total_returns", "global_commodity_total_returns", "global_gold_history",
    "managed_futures_research_history", "survivorship_closure_successors", "bond_defaults_and_restructurings",
    "accepted_EUR_FX_and_real_return_policy", "country_and_global_time_cluster_sufficiency",
    "EUR_transferability_holdout", "activity_specific_licensing", "cross_license_join_compatibility",
    "sealed_lineage_feature_adapter", "holdout_isolated_fold_contract",
]
REQUIREMENT_GAPS = {
    "growth": ["country_universe_and_successions", "growth_strict_PIT", "publication_calendar_and_known_by", "sealed_lineage_feature_adapter"],
    "inflation": ["country_universe_and_successions", "inflation_strict_PIT", "publication_calendar_and_known_by", "sealed_lineage_feature_adapter"],
    "credit_spreads": ["country_universe_and_successions", "credit_spreads_strict_PIT", "publication_calendar_and_known_by", "sealed_lineage_feature_adapter"],
    "real_yield": ["country_universe_and_successions", "real_yield_strict_PIT", "publication_calendar_and_known_by", "sealed_lineage_feature_adapter"],
    "local:cash": ["country_universe_and_successions", "local_cash_total_returns", "survivorship_closure_successors"],
    "local:local_equity_total_return": ["country_universe_and_successions", "local_equity_total_returns", "survivorship_closure_successors"],
    "local:inflation_linked_government_bonds": ["country_universe_and_successions", "local_inflation_linked_bond_total_returns", "bond_defaults_and_restructurings"],
    "local:nominal_government_bonds": ["country_universe_and_successions", "local_nominal_government_bond_total_returns", "bond_defaults_and_restructurings"],
    "broad_commodities": ["global_commodity_total_returns", "country_and_global_time_cluster_sufficiency"],
    "gold": ["global_gold_history", "country_and_global_time_cluster_sufficiency"],
    "managed_futures_research_only": ["managed_futures_research_history", "country_and_global_time_cluster_sufficiency"],
}
OWNER_REQUIREMENT_GAPS = ["accepted_EUR_FX_and_real_return_policy", "EUR_transferability_holdout"]
GAP_SPECS = {
    "country_universe_and_successions": (["metadata_population", "cross_country_inference", "power_analysis"], "accepted_country_universe_currency_area_entry_exit_and_succession_contract"),
    "growth_strict_PIT": (["PIT_predictor_admission", "power_analysis"], "atomic_country_series_period_metadata_with_complete_known_by_and_revision_facets"),
    "inflation_strict_PIT": (["PIT_predictor_admission", "power_analysis"], "atomic_country_series_period_metadata_with_complete_known_by_and_revision_facets"),
    "credit_spreads_strict_PIT": (["PIT_predictor_admission", "power_analysis"], "atomic_country_credit_series_period_metadata_and_release_lineage"),
    "real_yield_strict_PIT": (["PIT_predictor_admission", "power_analysis"], "atomic_nominal_and_expectation_series_metadata_with_synchronized_known_by_rule"),
    "publication_calendar_and_known_by": (["PIT_predictor_admission", "value_access"], "series_period_release_calendar_timestamp_authority_and_conservative_cutoff"),
    "local_cash_total_returns": (["country_panel_outcome_admission", "power_analysis"], "investable_local_cash_or_bill_total_return_metadata_including_negative_rate_periods"),
    "local_equity_total_returns": (["country_panel_outcome_admission", "power_analysis"], "genuinely_local_total_return_series_metadata_without_global_process duplication"),
    "local_inflation_linked_bond_total_returns": (["country_panel_outcome_admission", "EUR_transferability"], "duration_matched_local_linked_sovereign_total_return_metadata"),
    "local_nominal_government_bond_total_returns": (["country_panel_outcome_admission", "EUR_transferability"], "duration_matched_local_nominal_sovereign_total_return_metadata"),
    "global_commodity_total_returns": (["global_time_series_admission", "owner_bridge"], "investable_total_return_collateral_roll_and_reconstruction_metadata"),
    "global_gold_history": (["global_time_series_admission", "owner_bridge"], "global_gold_return_currency_fixing_cost_and_reconstruction metadata"),
    "managed_futures_research_history": (["managed_futures_research_admission", "deployable_weight"], "implementable_cost_leverage_roll_and_backtest_lineage_metadata"),
    "survivorship_closure_successors": (["outcome_admission", "power_analysis"], "closure_delisting_constituent_and_successor_rules_per_series_period"),
    "bond_defaults_and_restructurings": (["bond_outcome_admission", "tail_claims"], "default_restructuring_exchange_and_missing_return treatment"),
    "accepted_EUR_FX_and_real_return_policy": (["owner_bridge", "real_return_measurement", "value_access"], "accepted_EUR_FX_inflation_and_compounding_contract"),
    "country_and_global_time_cluster_sufficiency": (["cross_country_inference", "power_analysis"], "accepted_country_and_global_episode_cluster_contract_with_minimum_counts"),
    "EUR_transferability_holdout": (["owner_transfer_claim", "allocation"], "named_EUR_geography_time_and_exact_owner_instrument_transfer_holdout"),
    "activity_specific_licensing": (["metadata_population", "value_access", "model_input", "reporting"], "scoped_permission_evidence_for_every_required_activity"),
    "cross_license_join_compatibility": (["cross_source_join", "model_input", "audit_reproduction"], "affirmative_cross_source_join_and_derived_output_compatibility"),
    "sealed_lineage_feature_adapter": (["PIT_predictor_admission", "model_input", "value_access"], "accepted_successor_to_rejected_PIT_v5_with_sealed_lineage_adapter"),
    "holdout_isolated_fold_contract": (["power_analysis", "calibration", "holdout_access"], "accepted_successor_to_rejected_fold_contract_with_return_cell_isolation"),
}
EXPECTED_BINDINGS = {
    "rejected_v1_grid": ("docs/fund/stage3-cross-country-required-coverage-grid-2026-08-07.json", "14caa23c60ba1b46519984bcc9478958b077a7714c4c0741a9dfff63c91130a2", "rejected_predecessor_preserved_as_history_not_authority"),
    "v1_independent_review": ("docs/fund/stage3-cross-country-required-coverage-grid-independent-review-2026-08-07.json", "0a9149ebdee251e655c2e4055f7b63574d30623f2419394d2566f536e8175fbf", "governing_v2_remediation_requirements"),
    "provider_shortlist": ("docs/fund/stage3-cross-country-history-coverage-matrix-2026-08-07.json", "9766e0058b19abaa6cbd0a28e4ff55fc6ab9afd005d6b12ca08662cbbd05e6ea", "provider_shortlist_only_not_series_coverage_evidence"),
    "provider_shortlist_review": ("docs/fund/stage3-cross-country-history-coverage-independent-review-2026-08-07.json", "d056ed31b433a6af5d5d3212188c8188b67b4f5ae1f9808145d0bebb6e2c4fb6", "provider_shortlist_limitations_and_panel_topology_requirements"),
    "market_lineage_inventory": ("docs/fund/stage3-existing-market-lineage-inventory-v3-2026-08-06.json", "d6c8001cc64aebd24f8064cbf9b863a8d2af586082fd470c1c93a9beaa8869e0", "existing_entitlement_and_archive_reconciliation_input"),
    "market_lineage_review": ("docs/fund/stage3-existing-market-lineage-inventory-independent-review-v3-2026-08-06.json", "7893f5d2f93376581422fc4cad4604f3f60ca4f395cfecec76193549d54bfaec", "clean_review_of_existing_lineage_inventory"),
    "owner_outcome_manifest": ("docs/fund/stage3-existing-outcome-source-manifest-2026-08-06.json", "18ea77633ddff8d2a6f8e0ea42ed0b4401900e8632b18b26c916ca6a141e55e9", "exact_owner_sleeve_bridge_metadata_input_without_value_authority"),
    "outcome_reconciliation_methodology": ("docs/fund/stage3-outcome-reconciliation-methodology-2026-08-06.json", "d359d731b2feef0c5e227fde55da291eab6b47c6f0f945aaf7c8d918f5bae0ea", "results_blind_owner_outcome_reconciliation_contract"),
    "outcome_methodology_review": ("docs/fund/stage3-outcome-source-and-methodology-independent-review-2026-08-06.json", "4065e7f2a6b83d7e5616118084ee0e919c50881a06e6669dc226f4043fd6d610", "independent_outcome_source_and_methodology_constraints"),
    "outcome_fx_policy_pending": ("docs/fund/stage3-outcome-FX-policy-proposal-2026-08-06.json", "baeee2a212ddb12effd749e80d8a3d0a7b3222bd99b4c962c4f0c4ab90c710a5", "pending_EUR_FX_proposal_not_accepted_authority"),
    "pit_v5_feature_contract": ("docs/fund/stage3-pit-v5-forecast-origin-feature-contract-2026-08-07.json", "94a97f15c009ff46cab19fbe421836d6dd38ae76e33d4d07a839e96f87adb81a", "rejected_current_feature_contract_and_forecast_origin_requirements"),
    "pit_v5_feature_review": ("docs/fund/stage3-pit-v5-feature-contract-independent-review-2026-08-07.json", "1659abf2821ef9e1f0208d10b6db03d2bc80578857bdebfa568754f9aaddde8a", "governing_sealed_lineage_adapter_and_feature_remediation_requirements"),
    "pit_v6_feature_adapter_candidate": ("docs/fund/stage3-pit-v6-sealed-feature-adapter-2026-08-07.json", "83c3aabe8cb4e5fdc3a8691426c4354f6b0176097638a4170d569ec44038bfc9", "current_withheld_sealed_lineage_feature_successor_candidate_not_accepted_authority"),
    "pit_v6_feature_adapter_implementation": ("services/api/app/fund_policy/pit_v6_feature_adapter.py", "38100fe110e9e86abde3c959df34326411c233d0ea4cc3426412d9668168f1db", "current_v6_candidate_execution_surface_pending_independent_review"),
    "calendar_fold_contract": ("docs/fund/stage3-stage4-calendar-fold-contract-2026-08-07.json", "7c33fbaa1ca3619e235e7f61d1e314756b5b987cd62e317435f2f311de308529", "rejected_current_metadata_only_fold_feasibility_contract"),
    "calendar_fold_review": ("docs/fund/stage3-stage4-calendar-fold-contract-independent-review-2026-08-07.json", "cbef234f407c532f24d6659ff9ddd12cb6a7fa61f16cf3a439800ce27f9ab45e", "governing_holdout_isolation_and_fold_successor_requirements"),
    "calendar_fold_contract_v2_candidate": ("docs/fund/stage3-stage4-calendar-fold-contract-v2-2026-08-07.json", "94e3d3b002a61bd42a8ed4dd31c65eda02f71ae23454cd8d9f602e850f51e2b0", "current_withheld_holdout_isolated_fold_successor_candidate_not_accepted_authority"),
    "calendar_fold_contract_v2_implementation": ("services/api/app/fund_policy/calendar_fold_contract_v2.py", "14a9224f7229073537dcb116b8e6cb5451e060e4b95b9e99038143e161f8bfc1", "current_fold_v2_candidate_execution_surface_pending_independent_review"),
}
EXPECTED_AUTHORITY_KEYS = ["template_accepted", "country_universe_authorized", "metadata_population_authorized", "provider_metadata_access_authorized", "vendor_contact_or_trial_authorized", "vendor_purchase_authorized", "series_value_fetch_authorized", "private_database_access_authorized", "predictor_value_access_authorized", "outcome_value_access_authorized", "power_analysis_authorized", "calibration_authorized", "factor_or_sleeve_admission_authorized", "holdout_access_authorized", "allocation_authorized", "capital_deployment_authorized", "orders_authorized", "trades_authorized"]


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def _strict_equal(actual: Any, expected: Any, label: str) -> None:
    if type(actual) is not type(expected):
        raise ValueError(f"grid v2 {label} differs")
    if isinstance(expected, dict):
        if set(actual) != set(expected):
            raise ValueError(f"grid v2 {label} differs")
        for key, value in expected.items():
            _strict_equal(actual[key], value, label)
    elif isinstance(expected, list):
        if len(actual) != len(expected):
            raise ValueError(f"grid v2 {label} differs")
        for left, right in zip(actual, expected):
            _strict_equal(left, right, label)
    elif actual != expected:
        raise ValueError(f"grid v2 {label} differs")


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("grid v2 bindings differ")
    root = repo_root.resolve()
    for name, (path_text, digest, role) in EXPECTED_BINDINGS.items():
        _strict_equal(bindings[name], {"path": path_text, "sha256": digest, "role": role}, f"binding {name}")
        relative = Path(path_text)
        candidate = repo_root / relative
        if relative.is_absolute() or ".." in relative.parts or candidate.is_symlink() or not candidate.is_file() or root not in candidate.resolve().parents:
            raise ValueError(f"grid v2 binding missing: {name}")
        if hashlib.sha256(candidate.read_bytes()).hexdigest() != digest:
            raise ValueError(f"grid v2 binding changed: {name}")


def _expected_requirement_tuples() -> set[tuple[str, str, str, str]]:
    rows = {("COUNTRY_UNIVERSE_UNRESOLVED", concept, "STRICT_PIT_PERIOD_UNRESOLVED", "country_local_panel") for concept in PREDICTORS}
    rows |= {("COUNTRY_UNIVERSE_UNRESOLVED", concept, "LOCAL_OUTCOME_PERIOD_UNRESOLVED", "country_local_panel") for concept in LOCAL_OUTCOMES}
    rows |= {("GLOBAL_SINGLE_PROCESS", concept, "GLOBAL_HISTORY_PERIOD_UNRESOLVED", "global_time_series") for concept in GLOBAL_OUTCOMES}
    rows |= {("OWNER_EUR_MANDATE", concept, "OWNER_BRIDGE_PERIOD_UNRESOLVED", "owner_instrument_bridge") for concept in OWNER_SLEEVES}
    return rows


def validate_cross_country_required_grid_v2(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_top = {*IDENTITY, "bindings", "research_boundary", "country_universe_and_succession_gate", "atomic_cell_schema", "concept_universe", "topology_contract", "vintage_contract", "license_contract", "required_atomic_requirements", "atomic_cells", "gap_taxonomy", "phase_zero_and_next_step", "completion_and_abstention", "authority"}
    if not isinstance(payload, Mapping) or set(payload) != expected_top:
        raise ValueError("grid v2 top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("grid v2 differs from frozen content")
    _strict_equal({key: payload[key] for key in IDENTITY}, IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)

    boundary = payload["research_boundary"]
    if set(boundary) != {"unpopulated_metadata_template_only", "bound_files_read_as_metadata_and_methodology_only", "web_access_performed", "provider_endpoints_queried", "provider_or_series_values_accessed", "private_database_queried", "coverage_or_entitlement_claim_made", "power_or_feasibility_claim_made", "calibration_allocation_or_trade_run"}:
        raise ValueError("grid v2 research boundary differs")
    if boundary["unpopulated_metadata_template_only"] is not True or boundary["bound_files_read_as_metadata_and_methodology_only"] is not True or any(boundary[key] is not False for key in set(boundary) - {"unpopulated_metadata_template_only", "bound_files_read_as_metadata_and_methodology_only"}):
        raise ValueError("grid v2 research boundary differs")

    country = payload["country_universe_and_succession_gate"]
    expected_country = {"status": "unresolved_blocks_population_and_inference", "country_universe_frozen": False, "currency_area_treatment_frozen": False, "country_entry_exit_rules_frozen": False, "country_succession_rules_frozen": False, "sovereign_break_and_union_rules_frozen": False, "required_resolution": "results_blind_country_universe_and_succession_contract_plus_independent_review_and_owner_acceptance"}
    _strict_equal(country, expected_country, "country universe gate")

    schema = payload["atomic_cell_schema"]
    _strict_equal(schema["primary_key"], PRIMARY_KEY, "primary key")
    if schema["key_fields_are_scalar_strings"] is not True or schema["unique_primary_keys_required"] is not True or schema["period_is_half_open"] != "[period_start,period_end)":
        raise ValueError("grid v2 atomic schema differs")
    _strict_equal(schema["required_cell_fields"], CELL_FIELDS, "required cell fields")
    if schema["default_cell_state"] != "unresolved_inadmissible_and_unverified" or schema["unresolved_tokens_are_not_coverage"] is not True or schema["zero_unresolved_cells_required_before_power_or_value_access"] is not True:
        raise ValueError("grid v2 unresolved cell gate weakened")

    universe = payload["concept_universe"]
    _strict_equal(universe, {"predictors": PREDICTORS, "country_local_outcomes": LOCAL_OUTCOMES, "global_time_series_outcomes": GLOBAL_OUTCOMES, "owner_bridge_sleeves": OWNER_SLEEVES}, "concept universe")
    if "global_equity" in LOCAL_OUTCOMES or "local_equity_total_return" in OWNER_SLEEVES:
        raise ValueError("grid v2 equity concepts not separated")

    topology = payload["topology_contract"]
    if set(topology) != {"country_local_panel", "global_time_series", "owner_instrument_bridge"}:
        raise ValueError("grid v2 topology fields differ")
    if set(topology["country_local_panel"]) != {"permitted_concepts", "global_equity_permitted", "genuinely_local_information_or_total_return_required", "duplicate_global_process_across_countries_permitted", "currency_translation_creates_independent_outcome"}:
        raise ValueError("grid v2 local topology fields differ")
    if set(topology["global_time_series"]) != {"permitted_concepts", "scope_must_equal", "country_replication_permitted", "inference_unit"}:
        raise ValueError("grid v2 global topology fields differ")
    if set(topology["owner_instrument_bridge"]) != {"permitted_concepts", "scope_must_equal", "exact_owner_vehicle_is_country_panel_observation", "proxy_to_owner_mapping_required", "accepted_EUR_FX_policy_required", "pending_FX_proposal_confers_authority"}:
        raise ValueError("grid v2 owner topology fields differ")
    _strict_equal(topology["country_local_panel"]["permitted_concepts"], PREDICTORS + LOCAL_OUTCOMES, "local topology concepts")
    if topology["country_local_panel"]["global_equity_permitted"] is not False or topology["country_local_panel"]["duplicate_global_process_across_countries_permitted"] is not False or topology["country_local_panel"]["currency_translation_creates_independent_outcome"] is not False or topology["country_local_panel"]["genuinely_local_information_or_total_return_required"] is not True:
        raise ValueError("grid v2 local topology weakened")
    _strict_equal(topology["global_time_series"]["permitted_concepts"], GLOBAL_OUTCOMES, "global topology concepts")
    if topology["global_time_series"]["scope_must_equal"] != "GLOBAL_SINGLE_PROCESS" or topology["global_time_series"]["country_replication_permitted"] is not False or topology["global_time_series"]["inference_unit"] != "independent_global_time_episode":
        raise ValueError("grid v2 global topology weakened")
    _strict_equal(topology["owner_instrument_bridge"]["permitted_concepts"], OWNER_SLEEVES, "owner topology concepts")
    if topology["owner_instrument_bridge"]["scope_must_equal"] != "OWNER_EUR_MANDATE" or topology["owner_instrument_bridge"]["exact_owner_vehicle_is_country_panel_observation"] is not False or topology["owner_instrument_bridge"]["proxy_to_owner_mapping_required"] is not True or topology["owner_instrument_bridge"]["accepted_EUR_FX_policy_required"] is not True or topology["owner_instrument_bridge"]["pending_FX_proposal_confers_authority"] is not False:
        raise ValueError("grid v2 owner topology weakened")

    vintage = payload["vintage_contract"]
    if set(vintage) != {"source_class_enum", "known_by_timestamp_authority_enum", "feature_origin_cutoff_enum", "snapshot_status_enum", "completeness_enum", "feature_rule_status_enum", "pit_admission_enum", "required_facets", "template_defaults", "provider_class_alone_confers_PIT_admission", "snapshot_status_alone_confers_PIT_admission", "future_or_reconstructed_information_permitted_in_strict_PIT_feature", "any_unresolved_required_facet_action"}:
        raise ValueError("grid v2 vintage fields differ")
    _strict_equal(vintage["source_class_enum"], SOURCE_CLASSES, "source classes")
    _strict_equal(vintage["known_by_timestamp_authority_enum"], KNOWN_BY_AUTHORITIES, "known-by authorities")
    _strict_equal(vintage["feature_origin_cutoff_enum"], CUTOFFS, "feature cutoffs")
    _strict_equal(vintage["snapshot_status_enum"], SNAPSHOT_STATES, "snapshot states")
    _strict_equal(vintage["completeness_enum"], COMPLETENESS, "completeness states")
    _strict_equal(vintage["feature_rule_status_enum"], FEATURE_RULE_STATES, "feature rule states")
    _strict_equal(vintage["pit_admission_enum"], PIT_ADMISSION, "PIT admission states")
    facets = ["source_class", "known_by_timestamp_authority", "feature_origin_cutoff", "snapshot_status", "release_sequence_completeness", "revision_sequence_completeness", "feature_rule_status", "pit_admission"]
    _strict_equal(vintage["required_facets"], facets, "vintage facets")
    defaults = {"source_class": "unknown", "known_by_timestamp_authority": "unknown", "feature_origin_cutoff": "unresolved", "snapshot_status": "unknown", "release_sequence_completeness": "unknown", "revision_sequence_completeness": "unknown", "feature_rule_status": "unresolved", "pit_admission": "unresolved"}
    _strict_equal(vintage["template_defaults"], defaults, "vintage defaults")
    if vintage["provider_class_alone_confers_PIT_admission"] is not False or vintage["snapshot_status_alone_confers_PIT_admission"] is not False or vintage["future_or_reconstructed_information_permitted_in_strict_PIT_feature"] is not False or vintage["any_unresolved_required_facet_action"] != "cell_inadmissible_and_abstain":
        raise ValueError("grid v2 vintage admission gate weakened")

    license_contract = payload["license_contract"]
    if set(license_contract) != {"permission_enum", "required_activities", "template_permissions", "required_scope_clearance_fields", "template_scope_clearance", "single_exclusive_license_state_sufficient", "public_availability_implies_permission", "all_required_activities_must_be_scoped_and_permitted_before_use", "any_nonpermitted_or_unresolved_required_activity_action"}:
        raise ValueError("grid v2 license fields differ")
    _strict_equal(license_contract["permission_enum"], PERMISSIONS, "license permissions")
    _strict_equal(license_contract["required_activities"], ACTIVITIES, "license activities")
    _strict_equal(license_contract["template_permissions"], {name: "unknown" for name in ACTIVITIES}, "license permission defaults")
    _strict_equal(license_contract["required_scope_clearance_fields"], SCOPE_FIELDS, "license scope fields")
    expected_scope = {"owner_profile_id": "pilot_project_owner_personal_fund", "mandate_type": "personal_individual_brokerage_mandate", "jurisdiction": "Netherlands_with_IBKR_Ireland_brokerage", "authorized_user_count": "UNRESOLVED", "commercial_or_personal_scope": "UNRESOLVED", "legal_or_contract_evidence_reference": "UNRESOLVED"}
    _strict_equal(license_contract["template_scope_clearance"], expected_scope, "license scope defaults")
    if license_contract["single_exclusive_license_state_sufficient"] is not False or license_contract["public_availability_implies_permission"] is not False or license_contract["all_required_activities_must_be_scoped_and_permitted_before_use"] is not True or license_contract["any_nonpermitted_or_unresolved_required_activity_action"] != "exclude_cell_and_abstain":
        raise ValueError("grid v2 license gate weakened")

    requirements = payload["required_atomic_requirements"]
    if not isinstance(requirements, list) or len(requirements) != 17:
        raise ValueError("grid v2 atomic requirements differ")
    keys: set[tuple[str, str, str, str]] = set()
    actual_tuples: set[tuple[str, str, str, str]] = set()
    gap_ids = set(GAP_IDS)
    for row in requirements:
        if set(row) != {*PRIMARY_KEY, "period_role", "topology", "status", "gap_ids"}:
            raise ValueError("grid v2 atomic requirement fields differ")
        if any(not isinstance(row[field], str) or not row[field] for field in PRIMARY_KEY):
            raise ValueError("grid v2 atomic keys must be scalar strings")
        key = tuple(row[field] for field in PRIMARY_KEY)
        if key in keys:
            raise ValueError("grid v2 atomic requirement keys not unique")
        keys.add(key)
        actual_tuples.add((row["country_or_global_scope"], row["concept"], row["period"], row["topology"]))
        if row["status"] != "required_unresolved" or not isinstance(row["gap_ids"], list) or not row["gap_ids"] or not set(row["gap_ids"]).issubset(gap_ids):
            raise ValueError("grid v2 atomic requirement gap coverage differs")
        if row["topology"] == "country_local_panel":
            expected_series, expected_role = "UNRESOLVED", "strict_point_in_time_primary" if row["concept"] in PREDICTORS else "long_history_robustness"
            map_key = row["concept"] if row["concept"] in PREDICTORS else f"local:{row['concept']}"
            expected_gaps = REQUIREMENT_GAPS.get(map_key)
        elif row["topology"] == "global_time_series":
            expected_series, expected_role, expected_gaps = "UNRESOLVED", "long_history_robustness", REQUIREMENT_GAPS.get(row["concept"])
        else:
            expected_series, expected_role, expected_gaps = "OWNER_MANIFEST_RECONCILIATION_PENDING", "EUR_owner_instrument_bridge", OWNER_REQUIREMENT_GAPS
        if row["series_candidate"] != expected_series or row["period_role"] != expected_role or row["gap_ids"] != expected_gaps:
            raise ValueError("grid v2 atomic requirement semantics differ")
        if row["topology"] == "global_time_series" and row["country_or_global_scope"] != "GLOBAL_SINGLE_PROCESS":
            raise ValueError("grid v2 requirement topology incompatible")
        if row["topology"] == "owner_instrument_bridge" and row["country_or_global_scope"] != "OWNER_EUR_MANDATE":
            raise ValueError("grid v2 requirement topology incompatible")
    if actual_tuples != _expected_requirement_tuples():
        raise ValueError("grid v2 required universe cross-product differs")
    if payload["atomic_cells"] != []:
        raise ValueError("grid v2 must remain an unpopulated template")

    gaps = payload["gap_taxonomy"]
    if not isinstance(gaps, list) or [gap.get("gap_id") for gap in gaps] != GAP_IDS:
        raise ValueError("grid v2 gap taxonomy differs")
    referenced = {gap for row in requirements for gap in row["gap_ids"]}
    for gap in gaps:
        if set(gap) != {"gap_id", "status", "blocked_authorities", "resolution_evidence_required"} or gap["status"] != "unresolved":
            raise ValueError("grid v2 gap semantics differ")
        blockers, evidence = GAP_SPECS[gap["gap_id"]]
        if gap["blocked_authorities"] != blockers or gap["resolution_evidence_required"] != evidence:
            raise ValueError("grid v2 gap semantics differ")
    if not referenced.issubset(set(GAP_IDS)) or not {"activity_specific_licensing", "cross_license_join_compatibility", "holdout_isolated_fold_contract"}.issubset(set(GAP_IDS)):
        raise ValueError("grid v2 gap coverage differs")

    next_step = payload["phase_zero_and_next_step"]
    expected_next = {"phase_zero_status": "not_authorized_not_executed", "must_reconcile_existing_entitlements_before_vendor_search": True, "population_requires_independent_review_and_owner_acceptance_of_v2": True, "next_permitted_step": "independent_semantic_review_of_this_unpopulated_v2_template_only", "metadata_population_authorized": False, "provider_metadata_fetch_authorized": False, "provider_value_fetch_authorized": False, "vendor_contact_or_trial_authorized": False, "no_fetch_or_value_access_in_next_step": True}
    _strict_equal(next_step, expected_next, "next step")

    completion = payload["completion_and_abstention"]
    if completion.get("template_structure_complete_claim") is not True or completion.get("any_unresolved_requirement_or_gap_action") != "abstain_from_value_access_power_model_and_allocation_claims":
        raise ValueError("grid v2 completion semantics differ")
    for key in set(completion) - {"template_structure_complete_claim", "any_unresolved_requirement_or_gap_action"}:
        if completion[key] is not False:
            raise ValueError("grid v2 completion claim opened")
    authority = payload["authority"]
    if list(authority) != EXPECTED_AUTHORITY_KEYS or any(value is not False for value in authority.values()):
        raise ValueError("grid v2 authority differs")
    return {"valid": True, "classification": "unpopulated_atomic_metadata_template", "atomic_requirements": 17, "atomic_cells": 0, "required_gaps": len(GAP_IDS), "country_universe_resolved": False, "value_access_authorized": False, "allocation_authorized": False, "trades_authorized": False}


def load_and_validate_cross_country_required_grid_v2(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_cross_country_required_grid_v2(json.loads(path.read_text(encoding="utf-8")))
