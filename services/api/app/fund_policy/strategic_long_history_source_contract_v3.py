from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any


SLEEVE_ORDER = (
    "cash_EUR_overnight", "global_equity", "nominal_EUR_government_bonds",
    "EUR_inflation_linked_bonds", "physical_gold", "broad_commodities",
)
STATE_ORDER = ("ABSENT", "DOCUMENTED_UNVERIFIED", "SOURCE_BOUND", "INDEPENDENTLY_REVIEWED")
STATE_RANK = {state: rank for rank, state in enumerate(STATE_ORDER)}
IDENTITIES = {
    "cash_EUR_overnight": ("Xtrackers_exact_benchmark_version_chain_ending_in_Solactive_ESTR_plus_8_5_Daily_Total_Return", "UNRESOLVED", "current_total_return_name_supported_historical_chain_UNRESOLVED"),
    "global_equity": ("MSCI_ACWI_IMI_Index", "UNRESOLVED", "UNRESOLVED"),
    "nominal_EUR_government_bonds": ("Bloomberg_Euro_Treasury_Bond_Index", "UNRESOLVED", "UNRESOLVED"),
    "EUR_inflation_linked_bonds": ("BBG_Euro_Government_Inflation_Linked_Bond_Index_EUR", "UNRESOLVED", "UNRESOLVED"),
    "physical_gold": ("LBMA_Gold_Price", "UNRESOLVED", "exact_fixing_and_timestamp_UNRESOLVED"),
    "broad_commodities": ("Bloomberg_Commodity_Euro_Total_Return_Index", "UNRESOLVED", "total_return_name_supported_exact_construction_UNRESOLVED"),
}
OFFICIAL_REFERENCES = {
    "cash_EUR_overnight": ("PUBLIC_CASH", "current_benchmark_Solactive_ESTR_plus_8_5_Daily_Total_Return_and_2023-11-30_benchmark_change", ()),
    "global_equity": ("PUBLIC_GLOBAL_EQUITY", "MSCI_ACWI_IMI_Index", ("exact_return_variant", "long_history_start", "license_rights")),
    "nominal_EUR_government_bonds": ("PUBLIC_NOMINAL_BONDS", "Bloomberg_Euro_Treasury_Bond_Index", ("exact_return_variant", "long_history_start", "license_rights")),
    "EUR_inflation_linked_bonds": ("PUBLIC_INFLATION_BONDS", "BBG_Euro_Government_Inflation_Linked_Bond_Index_EUR", ("all_maturities_variant", "exact_return_variant", "identifier_BEIG1T", "long_history_start", "license_rights")),
    "physical_gold": ("PUBLIC_GOLD", "LBMA_Gold_Price", ("exact_fixing", "fixing_timestamp", "long_history_start", "license_rights")),
    "broad_commodities": ("PUBLIC_COMMODITIES", "Bloomberg_Commodity_Euro_Total_Return_Index", ("exact_identifier", "long_history_start", "license_rights")),
}
PUBLIC_URLS = {
    "PUBLIC_CASH": "https://etf.dws.com/en-gb/AssetDownload/Index/42e11275-ddf0-45d2-8319-ad55635c3a08/LU0290358497-GBB-FS-EN-2020-12-31.pdf",
    "PUBLIC_GLOBAL_EQUITY": "https://www.ssga.com/uk/en_gb/institutional/etfs/state-street-spdr-msci-all-country-world-investable-market-ucits-etf-acc-spyi-gy",
    "PUBLIC_NOMINAL_BONDS": "https://www.ishares.com/uk/individual/en/products/251740/ishares-core-govt-bond-ucits-etf",
    "PUBLIC_INFLATION_BONDS": "https://www.ishares.com/uk/professional/en/products/251739/ishares-inflation-linked-govt-bond-ucits-etf",
    "PUBLIC_GOLD": "https://www.ishares.com/uk/individual/en/products/258441/ishares-physical-gold-etc-fund",
    "PUBLIC_COMMODITIES": "https://www.ishares.com/uk/professionals/en/products/251772/ishares-dow-jonesubs-commodity-swap-ucits-etf-de-fund",
}
SP2B_REQUIREMENTS = (
    "results_blind_minimum_overlap_power_or_precision_justification",
    "exact_null_and_equivalence_hypotheses_by_sleeve",
    "alpha_and_familywise_error_definition",
    "stationary_or_moving_block_bootstrap_algorithm_block_rule_replicates_and_seed",
    "confirmation_partition_and_diagnostic_freeze_rule",
    "complete_case_missingness_staleness_and_methodology_break_rules",
    "conjunction_rule_across_bias_tracking_error_beta_tail_and_drawdown_tests",
    "Holm_family_and_ordering",
    "failure_nonreplacement_and_challenger_quarantine_rule",
    "independent_review_and_separate_owner_authority_for_any_empirical_run",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _validate_evidence_registry(registry: Mapping[str, Any], repo_root: Path) -> None:
    for evidence_id, evidence in registry.items():
        maximum = evidence["maximum_supported_state"]
        if maximum not in STATE_RANK:
            raise ValueError(f"invalid evidence maximum: {evidence_id}")
        kind = evidence["kind"]
        if kind in {"exact_repository_artifact", "process_separated_independent_review"}:
            if _sha256(repo_root / evidence["path"]) != evidence["sha256"]:
                raise ValueError(f"evidence hash mismatch: {evidence_id}")
        elif kind == "public_official_metadata_reference_not_byte_archived":
            if maximum != "DOCUMENTED_UNVERIFIED" or not evidence["url"].startswith("https://"):
                raise ValueError(f"public evidence overclaim: {evidence_id}")
        else:
            raise ValueError(f"unknown evidence kind: {evidence_id}")
    observed_public_urls = {
        evidence_id: evidence["url"]
        for evidence_id, evidence in registry.items()
        if evidence["kind"] == "public_official_metadata_reference_not_byte_archived"
    }
    if observed_public_urls != PUBLIC_URLS:
        raise ValueError("public reference URL semantics changed")


def _validate_field_state(
    state_payload: Mapping[str, Any], registry: Mapping[str, Any], repo_root: Path
) -> None:
    state = state_payload["state"]
    evidence_ids: Sequence[str] = state_payload["evidence_ids"]
    if state not in STATE_RANK or len(evidence_ids) != len(set(evidence_ids)):
        raise ValueError("invalid field state")
    if state == "ABSENT":
        if evidence_ids:
            raise ValueError("absent field has evidence")
        return
    if not evidence_ids or any(evidence_id not in registry for evidence_id in evidence_ids):
        raise ValueError("missing or unknown evidence")
    if max(STATE_RANK[registry[evidence_id]["maximum_supported_state"]] for evidence_id in evidence_ids) < STATE_RANK[state]:
        raise ValueError("state exceeds evidence")
    if state == "SOURCE_BOUND" and not any(
        registry[evidence_id]["kind"] == "exact_repository_artifact" for evidence_id in evidence_ids
    ):
        raise ValueError("source-bound field lacks source")
    if state == "INDEPENDENTLY_REVIEWED":
        sources = {
            evidence_id for evidence_id in evidence_ids
            if registry[evidence_id]["kind"] == "exact_repository_artifact"
        }
        reviews = [
            registry[evidence_id] for evidence_id in evidence_ids
            if registry[evidence_id]["kind"] == "process_separated_independent_review"
        ]
        if not sources or not any(review.get("reviews_evidence_id") in sources for review in reviews):
            raise ValueError("reviewed field lacks authenticated source-review pair")


def validate_contract(payload: Mapping[str, Any], required_fields: Sequence[str], repo_root: Path) -> None:
    if payload.get("artifact") != "strategic_policy_long_history_source_contract_v3":
        raise ValueError("unexpected artifact")
    if tuple(payload["state_order"]) != STATE_ORDER:
        raise ValueError("state order changed")
    registry = payload["evidence_registry"]
    _validate_evidence_registry(registry, repo_root)
    identities = payload["supported_identity_granularity"]
    observed_identities = {
        sleeve: (value["primary_family"], value["exact_identifier"], value["return_variant"])
        for sleeve, value in identities.items()
    }
    if tuple(identities) != SLEEVE_ORDER or observed_identities != IDENTITIES:
        raise ValueError("identity semantics changed")
    if tuple(payload["SP2b_required_before_any_value_access"]) != SP2B_REQUIREMENTS:
        raise ValueError("SP2b prerequisite semantics changed")
    references = payload["official_reference_semantics"]
    observed_references = {
        sleeve: (value["evidence_id"], value["supported_identity"], tuple(value["unsupported_claims"]))
        for sleeve, value in references.items()
    }
    if tuple(references) != SLEEVE_ORDER or observed_references != OFFICIAL_REFERENCES:
        raise ValueError("official reference semantics changed")

    fields = payload["authenticated_field_states"]
    if tuple(fields) != SLEEVE_ORDER:
        raise ValueError("field sleeve order changed")
    required_set = set(required_fields)
    for sleeve, state_map in fields.items():
        if set(state_map["overrides"]) - required_set:
            raise ValueError(f"unknown field: {sleeve}")
        _validate_field_state(state_map["default"], registry, repo_root)
        for field in required_fields:
            _validate_field_state(state_map["overrides"].get(field, state_map["default"]), registry, repo_root)
        if state_map["overall_admissibility_state"] != "UNRESOLVED_METADATA":
            raise ValueError("premature metadata admission")
    if any(payload["authority"].values()):
        raise ValueError("authority opened")
