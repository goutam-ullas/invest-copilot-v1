from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-cross-country-coverage-expansion-contract-v4-2026-08-07.json"
CANONICAL_SHA256 = "b0d2dfcfd772806ae6c3592387005ff77fc2b12eaa859278bcb39b28dcb5073a"
AS_OF = date(2026, 8, 7)

IDENTITY = {
    "artifact_id": "stage3_cross_country_coverage_expansion_contract_v4",
    "version": 4,
    "as_of": "2026-08-07",
    "status": "results_blind_unpopulated_authenticated_expansion_candidate_all_authorities_closed",
    "purpose": "Preserve the deterministic 175-key expansion while requiring typed authenticated evidence for every populated-cell completion claim.",
}
KEY_FIELDS = ["scope_id", "concept", "component_id", "period_id", "topology", "candidate_slot"]
CELL_FIELDS = KEY_FIELDS + [
    "series_id", "provider_id", "metadata_status", "period_coverage_status", "frequency", "definition_version",
    "feature_cutoff_rule", "snapshot_or_reconstruction_status", "publication_evidence_handle",
    "known_by_authority", "release_completeness", "revision_completeness", "staleness_rule_status",
    "vintage_evidence_handle", "license_activity_permissions", "license_evidence_handle",
    "cross_source_compatibility_evidence_handles", "gap_ids", "gap_resolution_handles",
    "independent_review_handle", "unresolved",
]
REGISTRY_TYPES = ["vintage", "license", "compatibility", "gap_resolution", "independent_review"]
REGISTRY_FIELDS = ["registry_id", "registry_type", "version", "immutable", "records", "records_sha256"]
RECORD_FIELDS = ["evidence_id", "evidence_type", "applicable_key_sha256", "disposition", "effective_date", "expires_on", "payload", "payload_sha256"]
LICENSE_ACTIVITIES = [
    "metadata_access", "value_extraction", "immutable_storage", "backup_and_recovery", "model_input",
    "AI_or_ML_processing", "cross_source_join", "derived_parameters_and_signals", "owner_reporting",
    "audit_reproduction", "post_termination_source_retention", "post_termination_derived_output_retention",
]
COUNTRY_ROWS = [
    ("country:AU", "AU", "AU_CONTINUOUS_1901", "never_member"),
    ("country:CA", "CA", "CA_CONTINUOUS_1867", "never_member"),
    ("country:CH", "CH", "CH_CONTINUOUS_1848", "never_member"),
    ("country:DE", "DE", "DE_FEDERAL_SUCCESSION_1990", "member_from_1999_01_01"),
    ("country:FR", "FR", "FR_FIFTH_REPUBLIC_1958", "member_from_1999_01_01"),
    ("country:GB", "GB", "GB_UK_CONTINUOUS_1922", "never_member"),
    ("country:JP", "JP", "JP_POSTWAR_1947", "never_member"),
    ("country:NL", "NL", "NL_KINGDOM_CONTINUOUS_1954", "member_from_1999_01_01"),
    ("country:SE", "SE", "SE_CONTINUOUS_1905", "never_member"),
    ("country:US", "US", "US_CONTINUOUS_1789", "never_member"),
]
COUNTRY_RULES = [
    "Commonwealth of Australia from 1901; no predecessor splice without separate evidence.",
    "Dominion and Canada series from 1867; no predecessor splice without separate evidence.",
    "Swiss federal state from 1848; no predecessor splice without separate evidence.",
    "Federal Republic series; pre-1990 West Germany may be linked only with an authenticated definition-break record.",
    "Metropolitan France Fifth Republic scope; predecessor links require authenticated definition evidence.",
    "United Kingdom current territorial scope from 1922; historical boundary changes require explicit evidence.",
    "Postwar Japan from 1947; prewar links prohibited in this candidate scope.",
    "European Netherlands within the Kingdom from 1954; overseas territories excluded.",
    "Sweden after dissolution of union in 1905; no predecessor splice without evidence.",
    "United States federal scope from 1789; territorial definition changes require evidence.",
]
SCOPE_TEXT = {
    "inclusion_rationale": "Ten developed markets span monetary, inflation and fiscal episodes while retaining plausible metadata depth; the euro area represents shared regional releases; WORLD represents non-replicable global processes; PILOT_EUR is the exact owner bridge.",
    "exclusion_rule": "Exclude scopes lacking stable identifiers, executable succession rules, required minimum history, admissible known-by evidence, or genuine local outcomes; exclusion does not imply negative investment merit.",
    "candidate_multiplicity_rationale": "Two predictor candidates permit a preregistered fallback without outcome-selected substitution; outcomes use one research series and owner bridges separately require exact and proxy candidates.",
}
PREDICTORS = {
    "growth": ["industrial_production_index"],
    "inflation": ["consumer_price_index"],
    "credit_spreads": ["corporate_credit_spread"],
    "real_yield": ["nominal_government_yield_10y", "inflation_expectation_10y"],
}
FORMULAS = {
    "growth": "log_level_change_12m_and_trailing_acceleration_candidate",
    "inflation": "log_level_change_12m_and_trailing_acceleration_candidate",
    "credit_spreads": "spread_level_and_trailing_change_candidate",
    "real_yield": "nominal_government_yield_10y_minus_inflation_expectation_10y",
}
LOCAL_OUTCOMES = ["cash", "local_equity_total_return", "inflation_linked_government_bonds", "nominal_government_bonds"]
GLOBAL_OUTCOMES = ["broad_commodities", "gold", "managed_futures_research_only"]
OWNER_SLEEVES = ["cash", "broad_commodities", "global_equity", "gold", "inflation_linked_bonds", "nominal_government_bonds"]
PERIODS = {"pit": "pit_modern_1990_2026m07", "long": "long_history_1970_2026m07", "owner": "owner_bridge_2011m06_2026m07"}
KNOWN_BY = ["observed_release_timestamp", "observed_release_date_with_conservative_next_day_cutoff", "source_specific_conservative_rule_independently_accepted"]
SNAPSHOTS = ["actual_snapshot", "release_sequence_with_complete_known_by_evidence", "reconstructed_not_PIT", "current_history_not_PIT", "unknown"]
AUTHORITY_KEYS = [
    "contract_accepted", "metadata_population_authorized", "web_or_provider_metadata_access_authorized",
    "vendor_contact_trial_or_purchase_authorized", "series_value_access_authorized", "private_database_access_authorized",
    "power_analysis_authorized", "model_or_calibration_authorized", "factor_or_sleeve_admission_authorized",
    "holdout_access_authorized", "allocation_authorized", "capital_deployment_authorized", "orders_authorized", "trades_authorized",
]
EXPECTED_BINDINGS = {
    "rejected_v3_review": ("docs/fund/stage3-cross-country-coverage-expansion-v3-independent-review-2026-08-07.json", "132bee10c28fe6a8d8cb52e9550c73608a510dfc8b76c8abb45b70aade3eb78b", "governing_v4_remediation_requirements"),
    "pit_v7_review": ("docs/fund/stage3-pit-v7-trusted-manifest-feature-foundation-independent-review-2026-08-07.json", "6f42efb093ddd528fb49a1597cfa51ea40435f8a2949c7be49f10d9943bc4603", "current_feature_candidate_rejection_not_authority"),
    "fold_v3_review": ("docs/fund/stage3-stage4-calendar-fold-contract-v3-independent-review-2026-08-07.json", "ae3d2fa73cd87caa4a123f249dcd80e23c889c1606ecef262d9d8849540364c9", "current_fold_candidate_rejection_not_authority"),
}
EXPECTED_GAPS = [
    "country_region_and_succession_acceptance", "definition_drift", "frequency_alignment", "staleness_tolerances",
    "metadata_quality_disputes", "activity_specific_licensing", "license_effective_dates_territory_and_obligations",
    "api_caching_storage_and_derived_database_rights", "cross_license_join_compatibility",
    "candidate_series_multiplicity_and_equivalence", "populated_grid_independent_review",
    "publication_calendar_and_known_by", "revision_and_release_completeness", "sealed_lineage_feature_adapter_acceptance",
    "feature_component_synchronization", "regional_global_predictor_nonindependence",
    "local_outcome_investability_and_total_return", "survivorship_closure_successors",
    "bond_defaults_restructurings_and_duration_match", "global_process_episode_sufficiency", "proxy_to_owner_mapping",
    "accepted_EUR_FX_and_real_return_policy", "EUR_transferability_holdout",
    "country_and_global_time_cluster_sufficiency", "holdout_isolated_fold_contract_acceptance",
]
TOP_LEVEL_KEYS = [
    *IDENTITY, "bindings", "pending_successors", "research_boundary", "scope_policy", "periods",
    "concept_catalog", "feature_contract", "topology_contract", "candidate_slots", "atomic_key_fields",
    "populated_cell_fields", "cell_enums", "required_license_activities", "evidence_registry_contract",
    "evidence_registries", "gap_ids", "deterministic_expansion", "populated_cells", "completion", "authority",
]


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _key(row: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(row[field] for field in KEY_FIELDS)


def key_hash(row: Mapping[str, Any]) -> str:
    return canonical_hash({field: row[field] for field in KEY_FIELDS})


def expand_expected_keys(payload: Mapping[str, Any]) -> list[dict[str, str]]:
    scope = payload["scope_policy"]
    catalog = payload["concept_catalog"]
    slots = payload["candidate_slots"]
    rows: list[dict[str, str]] = []

    def add(scope_id: str, concept: str, component: str, period: str, topology: str, slot: str) -> None:
        rows.append(dict(zip(KEY_FIELDS, (scope_id, concept, component, period, topology, slot))))

    predictor_scopes = [
        (scope["countries"], "country_local_predictor"),
        (scope["regions"], "regional_shared_predictor"),
        (scope["globals"], "global_shared_predictor"),
    ]
    for scopes, topology in predictor_scopes:
        for item in scopes:
            for concept, components in catalog["predictors"].items():
                for component in components:
                    for slot in slots["predictor"]:
                        add(item["scope_id"], concept, component, PERIODS["pit"], topology, slot)
    for item in scope["countries"]:
        for concept in catalog["country_local_outcomes"]:
            add(item["scope_id"], concept, "total_return", PERIODS["long"], "country_local_outcome", "primary")
    for item in scope["globals"]:
        for concept in catalog["global_outcomes"]:
            add(item["scope_id"], concept, "total_return", PERIODS["long"], "global_outcome", "primary")
    for item in scope["owner_bridges"]:
        for concept in catalog["owner_bridge_sleeves"]:
            for slot in slots["owner_bridge"]:
                add(item["scope_id"], concept, "total_return", PERIODS["owner"], "owner_instrument_bridge", slot)
    return sorted(rows, key=_key)


def expected_gap_ids(row: Mapping[str, str]) -> list[str]:
    gaps = {
        "definition_drift", "frequency_alignment", "staleness_tolerances", "metadata_quality_disputes",
        "activity_specific_licensing", "license_effective_dates_territory_and_obligations",
        "api_caching_storage_and_derived_database_rights", "cross_license_join_compatibility",
        "candidate_series_multiplicity_and_equivalence", "populated_grid_independent_review",
        "holdout_isolated_fold_contract_acceptance",
    }
    topology, concept = row["topology"], row["concept"]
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


def seal_registry(registry_id: str, registry_type: str, records: Mapping[str, Any]) -> dict[str, Any]:
    return {"registry_id": registry_id, "registry_type": registry_type, "version": 1, "immutable": True,
            "records": dict(records), "records_sha256": canonical_hash(records)}


def seal_record(evidence_id: str, evidence_type: str, applicable_key_sha256: str, payload: Mapping[str, Any], *, disposition: str = "accepted", effective_date: str = "2026-01-01", expires_on: str = "2099-12-31") -> dict[str, Any]:
    return {"evidence_id": evidence_id, "evidence_type": evidence_type, "applicable_key_sha256": applicable_key_sha256,
            "disposition": disposition, "effective_date": effective_date, "expires_on": expires_on,
            "payload": dict(payload), "payload_sha256": canonical_hash(payload)}


def _validated_registries(registries: Mapping[str, Any]) -> Mapping[str, Any]:
    if not isinstance(registries, Mapping) or list(registries) != REGISTRY_TYPES:
        raise ValueError("v4 evidence registry set differs")
    for kind in REGISTRY_TYPES:
        registry = registries[kind]
        if not isinstance(registry, Mapping) or list(registry) != REGISTRY_FIELDS:
            raise ValueError(f"v4 {kind} registry schema differs")
        if registry["registry_type"] != kind or registry["version"] != 1 or registry["immutable"] is not True:
            raise ValueError(f"v4 {kind} registry is not immutable and typed")
        if not isinstance(registry["registry_id"], str) or not registry["registry_id"]:
            raise ValueError(f"v4 {kind} registry id invalid")
        records = registry["records"]
        if not isinstance(records, Mapping) or registry["records_sha256"] != canonical_hash(records):
            raise ValueError(f"v4 {kind} registry hash differs")
        for handle, record in records.items():
            if not isinstance(handle, str) or not handle or not isinstance(record, Mapping) or list(record) != RECORD_FIELDS:
                raise ValueError(f"v4 {kind} record schema differs")
            if record["evidence_id"] != handle or record["evidence_type"] != kind:
                raise ValueError(f"v4 {kind} record identity differs")
            if record["payload_sha256"] != canonical_hash(record["payload"]):
                raise ValueError(f"v4 {kind} record payload hash differs")
    return registries


def _resolve(registries: Mapping[str, Any], kind: str, handle: Any, row: Mapping[str, Any]) -> Mapping[str, Any] | None:
    if not isinstance(handle, str):
        return None
    record = registries[kind]["records"].get(handle)
    if not isinstance(record, Mapping) or record.get("applicable_key_sha256") != key_hash(row) or record.get("disposition") != "accepted":
        return None
    try:
        effective = date.fromisoformat(record["effective_date"])
        expiry = date.fromisoformat(record["expires_on"])
    except (TypeError, ValueError):
        return None
    if effective > AS_OF or expiry < AS_OF:
        return None
    return record["payload"]


def _cell_is_resolved(row: Mapping[str, Any], registries: Mapping[str, Any]) -> bool:
    if not isinstance(row, Mapping) or list(row) != CELL_FIELDS or row["unresolved"] is not False:
        return False
    if any(not isinstance(row[field], str) or not row[field] for field in KEY_FIELDS + ["series_id", "provider_id", "frequency", "definition_version", "feature_cutoff_rule"]):
        return False
    if row["metadata_status"] != "verified" or row["period_coverage_status"] != "full":
        return False
    if row["known_by_authority"] not in KNOWN_BY or row["snapshot_or_reconstruction_status"] not in SNAPSHOTS[:2]:
        return False
    if row["release_completeness"] != "verified_complete" or row["revision_completeness"] != "verified_complete" or row["staleness_rule_status"] != "verified_within_policy":
        return False
    if row["publication_evidence_handle"] != row["vintage_evidence_handle"]:
        return False
    permissions = row["license_activity_permissions"]
    if not isinstance(permissions, Mapping) or list(permissions) != LICENSE_ACTIVITIES or any(permissions[a] != "permitted" for a in LICENSE_ACTIVITIES):
        return False
    expected_gaps = expected_gap_ids(row)
    if row["gap_ids"] != expected_gaps or not isinstance(row["gap_resolution_handles"], Mapping) or list(row["gap_resolution_handles"]) != expected_gaps:
        return False

    vintage = _resolve(registries, "vintage", row["vintage_evidence_handle"], row)
    if vintage != {
        "feature_cutoff_rule": row["feature_cutoff_rule"],
        "snapshot_or_reconstruction_status": row["snapshot_or_reconstruction_status"],
        "publication_calendar_verified": True,
        "known_by_authority": row["known_by_authority"],
        "release_completeness": row["release_completeness"],
        "revision_completeness": row["revision_completeness"],
        "staleness_rule_status": row["staleness_rule_status"],
    }:
        return False
    license_payload = _resolve(registries, "license", row["license_evidence_handle"], row)
    if not isinstance(license_payload, Mapping) or license_payload.get("activity_permissions") != dict(permissions):
        return False
    required_license_fields = {"effective_date", "territory", "authorized_users", "scope", "attribution", "display", "caching_and_storage", "derived_database", "post_termination"}
    if set(license_payload) != required_license_fields | {"activity_permissions"} or any(not license_payload[field] for field in required_license_fields):
        return False
    handles = row["cross_source_compatibility_evidence_handles"]
    if not isinstance(handles, list) or not handles:
        return False
    for handle in handles:
        compatibility = _resolve(registries, "compatibility", handle, row)
        if not isinstance(compatibility, Mapping) or compatibility.get("compatible") is not True or row["series_id"] not in compatibility.get("series_ids", []):
            return False
    review = _resolve(registries, "independent_review", row["independent_review_handle"], row)
    if review != {"verdict": "accepted", "reviewer": "independent_codex_reviewer", "scope": "populated_cell_and_evidence"}:
        return False
    for gap_id, handle in row["gap_resolution_handles"].items():
        gap = _resolve(registries, "gap_resolution", handle, row)
        if not isinstance(gap, Mapping) or gap != {"gap_id": gap_id, "resolved": True, "review_handle": row["independent_review_handle"]}:
            return False
    return True


def assess_populated_cells(payload: Mapping[str, Any], cells: Sequence[Mapping[str, Any]] | None = None, *, evidence_registries: Mapping[str, Any] | None = None) -> dict[str, Any]:
    expected_rows = expand_expected_keys(payload)
    expected = {_key(row) for row in expected_rows}
    population = list(payload["populated_cells"] if cells is None else cells)
    registries = _validated_registries(payload["evidence_registries"] if evidence_registries is None else evidence_registries)
    keys: list[tuple[str, ...]] = []
    unresolved: set[tuple[str, ...]] = set()
    for row in population:
        try:
            key = _key(row)
        except (KeyError, TypeError):
            key = tuple("<invalid>" for _ in KEY_FIELDS)
        keys.append(key)
        if not _cell_is_resolved(row, registries):
            unresolved.add(key)
    counts = Counter(keys)
    actual = set(keys)
    return {
        "expected_key_count": len(expected), "populated_cell_count": len(population),
        "missing_keys": [list(key) for key in sorted(expected - actual)],
        "duplicate_keys": [list(key) for key, count in sorted(counts.items()) if count > 1],
        "extra_keys": [list(key) for key in sorted(actual - expected)],
        "unresolved_keys": [list(key) for key in sorted(unresolved & expected)],
        "coverage_complete": bool(expected) and actual == expected and not unresolved and all(count == 1 for count in counts.values()),
    }


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("v4 bindings differ")
    for name, (path, digest, role) in EXPECTED_BINDINGS.items():
        if bindings[name] != {"path": path, "sha256": digest, "role": role}:
            raise ValueError(f"v4 binding differs: {name}")
        candidate = repo_root / path
        if not candidate.is_file() or candidate.is_symlink() or _file_hash(candidate) != digest:
            raise ValueError(f"v4 binding changed: {name}")


def validate_cross_country_coverage_expansion_v4(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or list(payload) != TOP_LEVEL_KEYS:
        raise ValueError("v4 top-level schema differs")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("v4 canonical content differs")
    if {key: payload.get(key) for key in IDENTITY} != IDENTITY:
        raise ValueError("v4 identity differs")
    _validate_bindings(payload.get("bindings"), repo_root)
    expected_pending = {
        "pit_v8": {"path": "docs/fund/stage3-pit-v8-process-trust-feature-foundation-2026-08-07.json", "sha256": "2f10692b07c5f646cff415752c460b6fffff372f84fa492032b3f865be0b1fc1", "status": "candidate_present_pending_independent_review_not_authority"},
        "fold_v4": {"path": "docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json", "sha256": "3ca7c93b016470ca47799e8728570ee1cb494fd7869e79e1547856692fa4bf5b", "status": "candidate_present_pending_independent_review_not_authority"},
    }
    if payload.get("pending_successors") != expected_pending:
        raise ValueError("v4 pending successor semantics differ")
    for name, pending in expected_pending.items():
        candidate = repo_root / pending["path"]
        if not candidate.is_file() or candidate.is_symlink() or _file_hash(candidate) != pending["sha256"]:
            raise ValueError(f"v4 pending successor changed: {name}")
    boundary = payload.get("research_boundary", {})
    expected_boundary_keys = ["scope_freeze_only", "web_access_performed", "metadata_access_performed", "provider_endpoint_accessed", "series_or_outcome_values_accessed", "private_database_accessed", "populated_coverage_claimed", "calibration_allocation_order_or_trade_run"]
    if list(boundary) != expected_boundary_keys or boundary.get("scope_freeze_only") is not True or any(value is not False for key, value in boundary.items() if key != "scope_freeze_only"):
        raise ValueError("v4 research boundary weakened")
    scope = payload.get("scope_policy", {})
    if scope.get("minimum_history_policy") != {"predictor_months": 213, "strategic_outcome_months": 208, "owner_bridge_is_measurement_only": True, "failure_action": "abstain_without_shortening_after_results"}:
        raise ValueError("v4 minimum-history policy differs")
    if any(scope.get(field) != value for field, value in SCOPE_TEXT.items()) or scope.get("scope_feasibility_status") != "candidate_scope_not_empirically_feasible_until_authenticated_metadata_population_and_review":
        raise ValueError("v4 scope rationale differs")
    countries = scope.get("countries", [])
    if [(r.get("scope_id"), r.get("iso_alpha2"), r.get("succession_id"), r.get("euro_membership_rule")) for r in countries] != COUNTRY_ROWS or [r.get("succession_rule") for r in countries] != COUNTRY_RULES or any(list(r) != ["scope_id", "iso_alpha2", "succession_id", "succession_rule", "euro_membership_rule"] for r in countries):
        raise ValueError("v4 country or succession semantics differ")
    if scope.get("regions") != [{"scope_id":"region:EA","region_id":"EA","succession_id":"EA_VINTAGE_MEMBERSHIP","succession_rule":"Use membership and aggregation weights known at each observation vintage; never backfill current membership.","membership_rule":"vintage_specific_euro_area_membership_and_weights"}]:
        raise ValueError("v4 euro-area membership differs")
    if scope.get("globals") != [{"scope_id":"global:WORLD","global_id":"WORLD","succession_id":"WORLD_SINGLE_SHARED_PROCESS","succession_rule":"One shared global time process; never duplicate by country or currency."}] or scope.get("owner_bridges") != [{"scope_id":"owner:PILOT_EUR","owner_profile_id":"pilot_project_owner_personal_fund","succession_id":"OWNER_MANDATE_CONTINUOUS","succession_rule":"Exact EUR owner mandate bridge; proxy and owner vehicle remain distinct."}]:
        raise ValueError("v4 global or owner scope differs")
    if payload.get("periods") != [
        {"period_id":"pit_modern_1990_2026m07","start_inclusive":"1990-01-01","end_exclusive":"2026-08-01","role":"strict_point_in_time_predictor_metadata"},
        {"period_id":"long_history_1970_2026m07","start_inclusive":"1970-01-01","end_exclusive":"2026-08-01","role":"outcome_and_robustness_metadata"},
        {"period_id":"owner_bridge_2011m06_2026m07","start_inclusive":"2011-06-01","end_exclusive":"2026-08-01","role":"exact_owner_instrument_bridge_metadata"},
    ]:
        raise ValueError("v4 periods differ")
    if payload.get("concept_catalog") != {"predictors": PREDICTORS, "country_local_outcomes": LOCAL_OUTCOMES, "global_outcomes": GLOBAL_OUTCOMES, "owner_bridge_sleeves": OWNER_SLEEVES}:
        raise ValueError("v4 concept catalog differs")
    feature = payload.get("feature_contract", {})
    if feature != {"formulas": FORMULAS, "known_by_cutoff": "each_component_must_be_available_under_its_authenticated_source_policy_not_after_same_forecast_origin", "real_yield_maturity_match": "both_legs_target_10_year_horizon", "maximum_reference_date_divergence_days": 31, "one_leg_fallback_permitted": False, "future_or_cross_vintage_leg_permitted": False}:
        raise ValueError("v4 feature or known-by semantics differ")
    expected_topology = {
        "country_local_predictor": {"scope_type":"country","replication_unit":"country_time_process","replication_permitted":False,"dependence_controls":["country_cluster","global_time_episode_cluster","leave_country_out","leave_era_out"]},
        "regional_shared_predictor": {"scope_type":"region","replication_unit":"region_time_process","replication_permitted":False,"dependence_controls":["region_cluster","global_time_episode_cluster","vintage_membership_control"]},
        "global_shared_predictor": {"scope_type":"global","replication_unit":"single_global_time_process","replication_permitted":False,"dependence_controls":["global_time_episode_cluster","leave_era_out"]},
        "country_local_outcome": {"scope_type":"country","replication_unit":"genuinely_local_total_return_process","replication_permitted":False,"dependence_controls":["country_cluster","global_time_episode_cluster","leave_country_out","leave_era_out"]},
        "global_outcome": {"scope_type":"global","replication_unit":"single_global_time_process","replication_permitted":False,"dependence_controls":["global_time_episode_cluster","leave_era_out"]},
        "owner_instrument_bridge": {"scope_type":"owner","replication_unit":"owner_vehicle_bridge_not_panel_observation","replication_permitted":False,"dependence_controls":["named_EUR_transfer_holdout","exact_owner_vehicle_reconciliation"]},
    }
    if payload.get("topology_contract") != expected_topology:
        raise ValueError("v4 topology or dependence controls differ")
    if payload.get("candidate_slots") != {"predictor":["primary","alternate"],"country_local_outcome":["primary"],"global_outcome":["primary"],"owner_bridge":["owner_exact","proxy_primary"],"selection_after_value_access_permitted":False}:
        raise ValueError("v4 candidate multiplicity differs")
    if payload.get("atomic_key_fields") != KEY_FIELDS or payload.get("populated_cell_fields") != CELL_FIELDS:
        raise ValueError("v4 cell schema differs")
    enums = payload.get("cell_enums", {})
    if enums != {"metadata_status":["verified","disputed","unresolved"],"period_coverage_status":["full","partial","none","unresolved"],"known_by_authority":KNOWN_BY,"snapshot_or_reconstruction_status":SNAPSHOTS,"completeness_status":["verified_complete","verified_incomplete","unknown"],"staleness_status":["verified_within_policy","stale","unknown"],"permission":["permitted","prohibited","legal_clearance_required","contract_confirmation_required","unknown"]}:
        raise ValueError("v4 enum semantics differ")
    if payload.get("required_license_activities") != LICENSE_ACTIVITIES:
        raise ValueError("v4 licensing activities differ")
    registry_contract = payload.get("evidence_registry_contract", {})
    if registry_contract != {"registry_types":REGISTRY_TYPES,"registry_fields":REGISTRY_FIELDS,"record_fields":RECORD_FIELDS,"resolver_inputs_must_be_immutable_hash_verified_and_external_to_cells":True,"nonempty_strings_never_count_as_evidence":True,"expired_mismatched_unreviewed_or_unresolved_records_fail_closed":True,"empty_registry_records_sha256":canonical_hash({})}:
        raise ValueError("v4 evidence contract differs")
    _validated_registries(payload.get("evidence_registries"))
    if any(payload["evidence_registries"][kind]["records"] for kind in REGISTRY_TYPES):
        raise ValueError("v4 artifact registries must remain empty")
    if payload.get("gap_ids") != EXPECTED_GAPS:
        raise ValueError("v4 gap taxonomy differs")
    expected = expand_expected_keys(payload)
    expansion = payload.get("deterministic_expansion", {})
    if expansion != {"expected_key_count":175,"expected_key_sha256":"2d5a1d3dfefe9f9350fd50bdd9b2b3294afcdb5a28e96d5f6371ec16b31a0bce","lexicographic":True,"population_separate":True} or len(expected) != 175 or canonical_hash(expected) != expansion["expected_key_sha256"]:
        raise ValueError("v4 deterministic expansion differs")
    if payload.get("populated_cells") != []:
        raise ValueError("v4 artifact must remain unpopulated")
    assessment = assess_populated_cells(payload)
    completion = payload.get("completion", {})
    if completion != {"expected_key_count":175,"populated_cell_count":0,"missing_key_count":175,"duplicate_key_count":0,"extra_key_count":0,"unresolved_key_count":0,"coverage_complete":False,"populated_coverage_claimed":False,"rule":"all_175_unique_expected_cells_require_exact_enum_semantics_and_authenticated_unexpired_applicable_vintage_license_compatibility_gap_and_independent_review_evidence"} or len(assessment["missing_keys"]) != 175:
        raise ValueError("v4 completion claim differs")
    authority = payload.get("authority", {})
    if list(authority) != AUTHORITY_KEYS or any(authority[key] is not False for key in AUTHORITY_KEYS):
        raise ValueError("v4 authority must remain closed")
    return assessment


def load_and_validate_cross_country_coverage_expansion_v4(path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    return validate_cross_country_coverage_expansion_v4(json.loads(path.read_text(encoding="ascii")), repo_root=repo_root)
