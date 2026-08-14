from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.fund_policy import cross_country_coverage_expansion_v3 as contract


def load_payload() -> dict:
    return json.loads(contract.DEFAULT_PATH.read_text(encoding="ascii"))


def rebind(payload: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(contract, "CANONICAL_SHA256", contract.canonical_hash(payload))


def test_default_contract_is_valid_and_unpopulated() -> None:
    result = contract.load_and_validate_cross_country_coverage_expansion_v3()
    assert result["expected_key_count"] == 175
    assert result["populated_cell_count"] == 0
    assert len(result["missing_keys"]) == 175
    assert result["duplicate_keys"] == []
    assert result["extra_keys"] == []
    assert result["unresolved_keys"] == []
    assert result["coverage_complete"] is False


def test_expansion_is_deterministic_unique_and_lexicographic() -> None:
    payload = load_payload()
    first = contract.expand_expected_keys(payload)
    second = contract.expand_expected_keys(copy.deepcopy(payload))
    assert first == second
    keys = [tuple(row[field] for field in contract.KEY_FIELDS) for row in first]
    assert keys == sorted(keys)
    assert len(keys) == len(set(keys)) == 175
    assert contract.canonical_hash(first) == payload["deterministic_expansion_contract"]["expected_key_sha256"]


def test_expansion_has_local_regional_global_predictors_and_owner_bridge() -> None:
    rows = contract.expand_expected_keys(load_payload())
    topologies = {row["topology"] for row in rows}
    assert topologies == {"country_local_predictor", "regional_shared_predictor", "global_shared_predictor", "country_local_outcome", "global_outcome", "owner_instrument_bridge"}
    real_yield_components = {row["component_id"] for row in rows if row["concept"] == "real_yield"}
    assert real_yield_components == {"nominal_government_yield_10y", "inflation_expectation_10y"}


def complete_cell(row: dict, gap_ids: list[str]) -> dict:
    return {
        **row,
        "series_id": "synthetic-series",
        "provider_id": "synthetic-provider",
        "metadata_status": "verified",
        "period_coverage_status": "full",
        "frequency": "monthly",
        "definition_version": "synthetic-v1",
        "known_by_authority": "observed_release_date_with_conservative_next_day_cutoff",
        "release_completeness": "verified",
        "revision_completeness": "verified",
        "staleness_rule_status": "verified",
        "license_evidence_id": "synthetic-license",
        "cross_source_compatibility_evidence_id": "synthetic-compatibility",
        "gap_ids": gap_ids,
        "gap_resolution_evidence": {gap_id: f"synthetic-evidence:{gap_id}" for gap_id in gap_ids},
        "unresolved": False,
    }


def test_population_assessment_detects_missing_duplicate_extra_and_unresolved() -> None:
    payload = load_payload()
    expected = contract.expand_expected_keys(payload)
    first = complete_cell(expected[0], contract.expected_gap_ids(expected[0]))
    unresolved = complete_cell(expected[1], contract.expected_gap_ids(expected[1]))
    unresolved["metadata_status"] = "unresolved"
    extra = dict(first)
    extra["scope_id"] = "country:ZZ"
    result = contract.assess_populated_cells(payload, [first, first, unresolved, extra])
    assert result["duplicate_keys"] == [[first[field] for field in contract.KEY_FIELDS]]
    assert [extra[field] for field in contract.KEY_FIELDS] in result["extra_keys"]
    assert [unresolved[field] for field in contract.KEY_FIELDS] in result["unresolved_keys"]
    assert len(result["missing_keys"]) == 173
    assert result["coverage_complete"] is False


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p["candidate_research_scope"].update({"scope_is_candidate_not_coverage_claim": False}),
        lambda p: p["feature_component_graph"]["real_yield"].update({"components": ["nominal_government_yield_10y"]}),
        lambda p: p["feature_synchronization"].update({"one_leg_fallback_permitted": True}),
        lambda p: p["candidate_series_multiplicity"].update({"selection_after_value_access_permitted": True}),
        lambda p: p["atomic_key_schema"].update({"completeness_algorithm": "present_rows_only"}),
        lambda p: p["populated_cell_schema"].update({"unresolved_cells_count_as_coverage": True}),
        lambda p: p["populated_cell_schema"].pop("partial_period_cells_count_as_complete"),
        lambda p: p["licensing_contract"]["required_evidence_fields"].remove("effective_date"),
        lambda p: p["licensing_contract"]["required_evidence_fields"].remove("territory"),
        lambda p: p["licensing_contract"]["required_evidence_fields"].remove("attribution_obligations"),
        lambda p: p["licensing_contract"]["required_evidence_fields"].remove("api_caching_and_storage_rights"),
        lambda p: p["licensing_contract"]["required_evidence_fields"].remove("derived_database_rights"),
        lambda p: p["licensing_contract"]["required_evidence_fields"].remove("cross_source_compatibility_evidence_ids"),
        lambda p: p["bindings"].pop("grid_v2_review"),
        lambda p: p["deterministic_expansion_contract"].update({"algorithm": "use_present_rows"}),
        lambda p: p["gap_taxonomy"][0].update({"applies_to": "no_cells"}),
        lambda p: p["gap_attachment_contract"].update({"omitted_applicable_gap_permitted": True}),
        lambda p: p["completion"].update({"coverage_complete": True}),
        lambda p: p["authority"].update({"series_value_access_authorized": True}),
    ],
)
def test_semantic_mutations_fail_after_legitimate_rebind(mutate, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = load_payload()
    mutate(payload)
    rebind(payload, monkeypatch)
    with pytest.raises(ValueError):
        contract.validate_cross_country_coverage_expansion_v3(payload)


def test_gap_attachment_is_topology_and_concept_specific() -> None:
    rows = contract.expand_expected_keys(load_payload())
    real_yield = next(row for row in rows if row["concept"] == "real_yield" and row["topology"] == "regional_shared_predictor")
    owner = next(row for row in rows if row["topology"] == "owner_instrument_bridge")
    global_outcome = next(row for row in rows if row["topology"] == "global_outcome")
    assert "feature_component_synchronization" in contract.expected_gap_ids(real_yield)
    assert "regional_global_predictor_nonindependence" in contract.expected_gap_ids(real_yield)
    assert "proxy_to_owner_mapping" in contract.expected_gap_ids(owner)
    assert "EUR_transferability_holdout" in contract.expected_gap_ids(owner)
    assert "global_process_episode_sufficiency" in contract.expected_gap_ids(global_outcome)


def test_binding_change_fails_even_after_rebind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = load_payload()
    name = next(iter(payload["bindings"]))
    payload["bindings"][name]["sha256"] = "0" * 64
    rebind(payload, monkeypatch)
    with pytest.raises(ValueError, match="binding differs"):
        contract.validate_cross_country_coverage_expansion_v3(payload)


def test_canonical_hash_rejects_unbound_edit(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = load_payload()
    payload["purpose"] = "changed"
    with pytest.raises(ValueError, match="canonical"):
        contract.validate_cross_country_coverage_expansion_v3(payload)
