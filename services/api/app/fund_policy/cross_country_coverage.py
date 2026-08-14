"""Fail-closed validation for the metadata-only cross-country coverage matrix."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-cross-country-history-coverage-matrix-2026-08-07.json"
CANONICAL_SHA256 = "978fcde4ccf05944f3ecc40a42956aaa8514bcab8ddee3db063569c3af6cf1c4"

EXPECTED_TOP_LEVEL = {
    "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose",
    "research_boundary", "authority_classes", "sources", "ranked_execution",
    "country_time_clustering_feasibility_checklist", "next_gate", "authority",
}
EXPECTED_SOURCE_IDS = [
    "alfred", "philadelphia_fed_rtdsm", "oecd_revisions", "ecb_rtd",
    "bis_long_current_history", "jst_macrohistory", "ubs_dms", "aqr_long_run_datasets",
    "lseg_datastream", "finaeon", "msci_targeted_indices", "sp_targeted_indices",
]
EXPECTED_AUTHORITY_BY_SOURCE = {
    "alfred": "true_real_time_vintage",
    "philadelphia_fed_rtdsm": "true_real_time_vintage",
    "oecd_revisions": "true_real_time_vintage",
    "ecb_rtd": "partial_or_reconstructed_vintage",
    "bis_long_current_history": "current_or_reconstructed_history_only",
    "jst_macrohistory": "current_or_reconstructed_history_only",
    "ubs_dms": "current_or_reconstructed_history_only",
    "aqr_long_run_datasets": "current_or_reconstructed_history_only",
    "lseg_datastream": "mixed_separate_contracts_required",
    "finaeon": "current_or_reconstructed_history_only",
    "msci_targeted_indices": "current_or_reconstructed_history_only",
    "sp_targeted_indices": "current_or_reconstructed_history_only",
}
EXPECTED_ROLE_BY_SOURCE = {
    "alfred": ["predictor", "release_and_revision_lineage"],
    "philadelphia_fed_rtdsm": ["predictor", "release_and_revision_lineage", "US_robustness_panel"],
    "oecd_revisions": ["predictor", "release_and_revision_lineage", "cross_country_panel"],
    "ecb_rtd": ["predictor", "release_and_revision_lineage", "EUR_transferability_evidence"],
    "bis_long_current_history": ["predictor_robustness_only", "long_run_stress_context", "cross_country_current_history"],
    "jst_macrohistory": ["outcome_proxy", "strategic_allocation_prior", "long_run_stress_context", "cross_country_panel_robustness"],
    "ubs_dms": ["outcome_proxy", "strategic_allocation_prior", "long_run_stress_context", "cross_country_panel_robustness"],
    "aqr_long_run_datasets": ["outcome_proxy", "managed_futures_research", "strategic_allocation_prior", "methodology_robustness"],
    "lseg_datastream": ["predictor", "release_and_revision_lineage", "outcome_proxy", "cross_country_panel", "vendor_coverage_candidate"],
    "finaeon": ["outcome_proxy", "strategic_allocation_prior", "long_run_stress_context", "vendor_coverage_candidate"],
    "msci_targeted_indices": ["outcome_proxy", "global_equity_benchmark", "targeted_index_vendor_candidate"],
    "sp_targeted_indices": ["outcome_proxy", "commodity_benchmark", "nominal_and_inflation_linked_bond_candidate", "targeted_index_vendor_candidate"],
}
EXPECTED_PHASES = [
    {
        "rank": 1,
        "phase": "free_metadata_and_coverage_validation",
        "source_ids": ["alfred", "philadelphia_fed_rtdsm", "oecd_revisions", "ecb_rtd", "bis_long_current_history", "jst_macrohistory", "aqr_long_run_datasets"],
        "permitted_actions": ["read_official_documentation", "record_catalog_metadata_without_series_values", "record_terms_and_attribution", "prepare_candidate_series_and_country_questionnaire"],
        "forbidden_actions": ["fetch_series_values", "query_private_databases", "run_calibration", "infer_power_from_unobserved_coverage"],
    },
    {
        "rank": 2,
        "phase": "vendor_metadata_trial_and_license_validation",
        "source_ids": ["lseg_datastream", "finaeon", "ubs_dms", "msci_targeted_indices", "sp_targeted_indices"],
        "permitted_actions": ["request_written_coverage_matrix", "request_license_terms", "request_trial_entitlements_without_value_download", "verify_series_metadata_start_launch_backtest_and_vintage_flags"],
        "forbidden_actions": ["purchase_without_owner_approval", "fetch_series_values", "treat_marketing_coverage_as_verified", "combine_long_history_with_PIT_authority"],
    },
]
EXPECTED_CHECK_IDS = [
    "local_information_set", "local_outcome", "country_cluster_id", "global_time_cluster_id",
    "two_way_dependence", "overlap_rule", "leave_one_country_out", "leave_one_era_out",
    "EUR_transfer_holdout", "currency_and_inflation", "coverage_comparability",
    "breaks_and_reconstructions", "effective_sample_power", "scenario_balance", "licensing_partition",
]
EXPECTED_SOURCE_HASHES = {
    "alfred": "bc6df0f7fd2a526add9cb023f078b84548315f0f423dd171c9c93f829e157045",
    "philadelphia_fed_rtdsm": "3d928414159ac206777a3aa8496e2c7cfc22caec2ef3ae99d006958d7c536857",
    "oecd_revisions": "a6563a3f7b709da528ec829af871c0a7fe5073726b6277efcbf8fdeeea6baee8",
    "ecb_rtd": "fb02cef15eabd22483e2f49c5ac12ae82bb6953d57d09245675df285386174a7",
    "bis_long_current_history": "07248b3f13b36d0fa534fae11a47f391c184d040218cf38dd26cd26b268830b0",
    "jst_macrohistory": "945877a4cb564f217e2e62970709445234700036c1da9a917e3e1d34623d3317",
    "ubs_dms": "7edabc00da41d51a8ede711cec5673bfa7f7f3a0a4c8c7907ad069db4a4b8ff6",
    "aqr_long_run_datasets": "0bdf5b7a624e8373cf5d0a42c1140c429f0eac124c52443648075c75a32dd945",
    "lseg_datastream": "a366bf02d4879efeeaaa322ffbca822465180deff589e71c7b1c9673c84ec0d5",
    "finaeon": "a8d68aa30824aa4cc6a86d5256806d88ef056ea3c6f7dbe00c14a05bacd8d0ee",
    "msci_targeted_indices": "b9fd27b6113986d37c76e47d9b9ea856f3e6aec0b67a9d6318f3a0aeefb4b1d3",
    "sp_targeted_indices": "61dc3222a21a829a8a871929e559f627c34702618c5b8d9cc2863a93f526c988",
}
EXPECTED_CHECK_HASHES = {
    "local_information_set": "2b0020b2330edfc78f5ed1cc938b8b155f994013f23619a29eff7a5a9121be45",
    "local_outcome": "dea3cb6042ac8cf3483ed716c507c79d1152ca6d83e237afa05a218222615a92",
    "country_cluster_id": "17e03fb074af8d524a0267d6092a24b14d57fe3d6d0455d359d26fd7abd5c35d",
    "global_time_cluster_id": "f0c8aff1bbeccfdd281be7be4fb6224e1083b69f62a7db14a7368a52da427392",
    "two_way_dependence": "b43d57978562c84305369e8b054657133f6ded85eeebce4748a27a8cbfecfa35",
    "overlap_rule": "52879b27bea7cfbc6aa3cf97adc29a0f7cf1035bacde6fef2542bfb3620f49e4",
    "leave_one_country_out": "91647d9af4af5b50499af15a38212a60b5d7b07c6497a5e2ea23c1ab219d6bfc",
    "leave_one_era_out": "97d367c8f2f32eea338dc32230fa2449b84c6258fff68ce39a871afd618fc0c1",
    "EUR_transfer_holdout": "af3e893d5ed00d0dfe1f28c12ac262883b37726dc7a6c31a669ced61337be924",
    "currency_and_inflation": "235bd3506a5571de92a70ee9f1ba5db47314fab46b029ea7bf1d78885fc1703c",
    "coverage_comparability": "71b9deaee14f37fece6af2c3d0943e15a5febb3e68ece956326dcd8a63c39c13",
    "breaks_and_reconstructions": "131627a654a5370aa798deafc5ab6f45681fe621e1fc66996f2e83ca5194bca8",
    "effective_sample_power": "bd18c432d3236d0449c7021fc5bd181219fbb32a43c78c714b659bd20b894d77",
    "scenario_balance": "fbf1eee2cf7731a11286b3f25504d266808f7db9d57e131fd47b730f6efd7c32",
    "licensing_partition": "983ddab1a503b83d9dd440699627de9e510e5e47710dc223faea731cf89fbaf2",
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(
            _strict_equal(actual[key], expected[key]) for key in expected
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _strict_equal(item, target) for item, target in zip(actual, expected)
        )
    return actual == expected


def _require_exact(actual: Any, expected: Any, label: str) -> None:
    if not _strict_equal(actual, expected):
        raise ValueError(f"cross-country coverage {label} differs")


def validate_cross_country_coverage(payload: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or set(payload) != EXPECTED_TOP_LEVEL:
        raise ValueError("cross-country coverage top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("cross-country coverage differs from frozen content")

    _require_exact(
        {key: payload[key] for key in ("schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose")},
        {
            "schema_version": "1.0",
            "artifact": "stage3_cross_country_history_coverage_matrix",
            "as_of_date": "2026-08-07",
            "owner_profile_id": "pilot_project_owner_personal_fund",
            "status": "metadata_only_coverage_candidate_no_value_access",
            "purpose": "rank_metadata_validation_and_vendor_coverage_work_for_a_future_results_blind_cross_country_and_long_history_design",
        },
        "identity",
    )
    _require_exact(
        payload["research_boundary"],
        {
            "series_values_fetched": False,
            "private_databases_queried": False,
            "provider_series_endpoints_queried": False,
            "documentation_and_public_metadata_only": True,
            "coverage_claims_are_indicative_not_series_level_entitlements": True,
            "procurement_authorized": False,
            "calibration_authorized": False,
        },
        "research boundary",
    )
    _require_exact(
        payload["authority_classes"],
        {
            "true_real_time_vintage": "historical_snapshots_or_release_vintages_are_documented_by_the_source_but_series_level_depth_still_requires_metadata_validation",
            "partial_or_reconstructed_vintage": "some_vintages_are_frozen_or_reconstructed_but_scope_and_quality_are_not_uniform",
            "current_or_reconstructed_history_only": "long_history_is_not_evidence_of_what_was_known_at_the_historical_decision_date",
            "mixed_separate_contracts_required": "provider_offers_both_long_market_history_and_shorter_point_in_time_economics_that_must_never_be_conflated",
        },
        "authority classes",
    )

    sources = payload["sources"]
    if not isinstance(sources, list) or [source.get("source_id") for source in sources] != EXPECTED_SOURCE_IDS:
        raise ValueError("cross-country coverage source order differs")
    required_source_fields = {
        "source_id", "provider", "candidate_product", "documentation_urls", "frequency",
        "geography", "indicative_start", "real_time_vintage_authority", "roles",
        "licensing_status", "value_fetch_authorization", "limitations",
        "exact_questions_before_procurement",
    }
    for source in sources:
        source_id = source["source_id"]
        if canonical_hash(source) != EXPECTED_SOURCE_HASHES[source_id]:
            raise ValueError(f"cross-country coverage source contract differs for {source_id}")
        if set(source) != required_source_fields:
            raise ValueError(f"cross-country coverage source fields differ for {source_id}")
        if source["real_time_vintage_authority"] != EXPECTED_AUTHORITY_BY_SOURCE[source_id]:
            raise ValueError(f"cross-country coverage vintage authority differs for {source_id}")
        _require_exact(source["roles"], EXPECTED_ROLE_BY_SOURCE[source_id], f"roles for {source_id}")
        if source["value_fetch_authorization"] is not False:
            raise ValueError(f"cross-country coverage value access opened for {source_id}")
        for field in ("documentation_urls", "frequency", "geography", "limitations", "exact_questions_before_procurement"):
            values = source[field]
            if not isinstance(values, list) or not values or any(type(value) is not str or not value for value in values):
                raise ValueError(f"cross-country coverage {field} invalid for {source_id}")
            if len(values) != len(set(values)):
                raise ValueError(f"cross-country coverage {field} duplicates for {source_id}")
        if len(source["exact_questions_before_procurement"]) < 4:
            raise ValueError(f"cross-country coverage procurement questions incomplete for {source_id}")
        if any(not url.startswith("https://") for url in source["documentation_urls"]):
            raise ValueError(f"cross-country coverage documentation URL invalid for {source_id}")
        for field in ("provider", "candidate_product", "indicative_start", "licensing_status"):
            if type(source[field]) is not str or not source[field]:
                raise ValueError(f"cross-country coverage {field} invalid for {source_id}")

    _require_exact(payload["ranked_execution"], EXPECTED_PHASES, "ranked execution")
    checklist = payload["country_time_clustering_feasibility_checklist"]
    if not isinstance(checklist, list) or [item.get("check_id") for item in checklist] != EXPECTED_CHECK_IDS:
        raise ValueError("cross-country coverage clustering checklist differs")
    for item in checklist:
        if canonical_hash(item) != EXPECTED_CHECK_HASHES[item["check_id"]]:
            raise ValueError(f"cross-country coverage clustering contract differs for {item['check_id']}")
        if set(item) != {"check_id", "requirement", "required_before_value_fetch"}:
            raise ValueError("cross-country coverage clustering checklist fields differ")
        if type(item["requirement"]) is not str or not item["requirement"]:
            raise ValueError("cross-country coverage clustering requirement invalid")
        if item["required_before_value_fetch"] is not True:
            raise ValueError("cross-country coverage clustering gate weakened")

    _require_exact(
        payload["next_gate"],
        {
            "required_artifact": "results_blind_country_series_metadata_manifest_and_power_feasibility_design",
            "requires_independent_review": True,
            "requires_owner_acceptance_before_vendor_purchase_or_value_fetch": True,
            "value_fetch_authorization": False,
        },
        "next gate",
    )
    _require_exact(
        payload["authority"],
        {
            "metadata_matrix_complete": True,
            "source_coverage_verified_at_series_level": False,
            "vendor_trial_authorized": False,
            "vendor_purchase_authorized": False,
            "series_value_fetch_authorized": False,
            "private_database_access_authorized": False,
            "calibration_authorized": False,
            "allocation_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
        "authority",
    )
    return {
        "valid": True,
        "status": "metadata_only",
        "sources": 12,
        "vintage_capable_sources": 5,
        "execution_phases": 2,
        "clustering_checks": 15,
        "value_fetch_authorized": False,
    }


def load_and_validate_cross_country_coverage(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_cross_country_coverage(json.loads(path.read_text(encoding="utf-8")))
