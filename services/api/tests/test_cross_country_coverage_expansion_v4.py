from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import cross_country_coverage_expansion_v4 as contract


def load_payload() -> dict:
    return json.loads(contract.DEFAULT_PATH.read_text(encoding="ascii"))


def rebind(payload: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(contract, "CANONICAL_SHA256", contract.canonical_hash(payload))


def make_cell(row: dict, *, prefix: str = "e") -> dict:
    gaps = contract.expected_gap_ids(row)
    return {
        **row,
        "series_id": f"series:{contract.key_hash(row)[:12]}",
        "provider_id": "provider:synthetic",
        "metadata_status": "verified",
        "period_coverage_status": "full",
        "frequency": "monthly",
        "definition_version": "synthetic-v1",
        "feature_cutoff_rule": "source_date_plus_conservative_lag",
        "snapshot_or_reconstruction_status": "actual_snapshot",
        "publication_evidence_handle": f"{prefix}:vintage",
        "known_by_authority": "observed_release_date_with_conservative_next_day_cutoff",
        "release_completeness": "verified_complete",
        "revision_completeness": "verified_complete",
        "staleness_rule_status": "verified_within_policy",
        "vintage_evidence_handle": f"{prefix}:vintage",
        "license_activity_permissions": {activity: "permitted" for activity in contract.LICENSE_ACTIVITIES},
        "license_evidence_handle": f"{prefix}:license",
        "cross_source_compatibility_evidence_handles": [f"{prefix}:compatibility"],
        "gap_ids": gaps,
        "gap_resolution_handles": {gap: f"{prefix}:gap:{gap}" for gap in gaps},
        "independent_review_handle": f"{prefix}:review",
        "unresolved": False,
    }


def make_records(cell: dict) -> dict[str, dict[str, dict]]:
    key_digest = contract.key_hash(cell)
    review_handle = cell["independent_review_handle"]
    records: dict[str, dict[str, dict]] = {kind: {} for kind in contract.REGISTRY_TYPES}
    vintage_payload = {
        "feature_cutoff_rule": cell["feature_cutoff_rule"],
        "snapshot_or_reconstruction_status": cell["snapshot_or_reconstruction_status"],
        "publication_calendar_verified": True,
        "known_by_authority": cell["known_by_authority"],
        "release_completeness": cell["release_completeness"],
        "revision_completeness": cell["revision_completeness"],
        "staleness_rule_status": cell["staleness_rule_status"],
    }
    records["vintage"][cell["vintage_evidence_handle"]] = contract.seal_record(cell["vintage_evidence_handle"], "vintage", key_digest, vintage_payload)
    license_payload = {
        "activity_permissions": dict(cell["license_activity_permissions"]),
        "effective_date": "2026-01-01", "territory": "EU", "authorized_users": "owner_and_independent_reviewer",
        "scope": "research_and_owner_reporting", "attribution": "required", "display": "restricted",
        "caching_and_storage": "permitted", "derived_database": "permitted", "post_termination": "retained_audit_only",
    }
    records["license"][cell["license_evidence_handle"]] = contract.seal_record(cell["license_evidence_handle"], "license", key_digest, license_payload)
    for handle in cell["cross_source_compatibility_evidence_handles"]:
        payload = {"compatible": True, "series_ids": [cell["series_id"]]}
        records["compatibility"][handle] = contract.seal_record(handle, "compatibility", key_digest, payload)
    review_payload = {"verdict": "accepted", "reviewer": "independent_codex_reviewer", "scope": "populated_cell_and_evidence"}
    records["independent_review"][review_handle] = contract.seal_record(review_handle, "independent_review", key_digest, review_payload)
    for gap, handle in cell["gap_resolution_handles"].items():
        payload = {"gap_id": gap, "resolved": True, "review_handle": review_handle}
        records["gap_resolution"][handle] = contract.seal_record(handle, "gap_resolution", key_digest, payload)
    return records


def merge_registries(record_sets: list[dict[str, dict[str, dict]]]) -> dict:
    merged: dict[str, dict[str, dict]] = {kind: {} for kind in contract.REGISTRY_TYPES}
    for record_set in record_sets:
        for kind in contract.REGISTRY_TYPES:
            merged[kind].update(record_set[kind])
    return {kind: contract.seal_registry(f"test:{kind}", kind, merged[kind]) for kind in contract.REGISTRY_TYPES}


def test_default_contract_is_valid_unpopulated_and_closed() -> None:
    result = contract.load_and_validate_cross_country_coverage_expansion_v4()
    assert result["expected_key_count"] == 175
    assert result["populated_cell_count"] == 0
    assert len(result["missing_keys"]) == 175
    assert result["coverage_complete"] is False
    assert all(value is False for value in load_payload()["authority"].values())


def test_expansion_is_preserved_deterministic_unique_and_lexicographic() -> None:
    payload = load_payload()
    first = contract.expand_expected_keys(payload)
    second = contract.expand_expected_keys(copy.deepcopy(payload))
    keys = [tuple(row[field] for field in contract.KEY_FIELDS) for row in first]
    assert first == second
    assert keys == sorted(keys)
    assert len(keys) == len(set(keys)) == 175
    assert contract.canonical_hash(first) == "2d5a1d3dfefe9f9350fd50bdd9b2b3294afcdb5a28e96d5f6371ec16b31a0bce"


def test_one_cell_requires_authenticated_typed_evidence() -> None:
    payload = load_payload()
    row = contract.expand_expected_keys(payload)[0]
    cell = make_cell(row)
    result = contract.assess_populated_cells(payload, [cell])
    assert [list(contract._key(row))] == result["unresolved_keys"]
    registries = merge_registries([make_records(cell)])
    result = contract.assess_populated_cells(payload, [cell], evidence_registries=registries)
    assert result["unresolved_keys"] == []
    assert result["coverage_complete"] is False


def test_all_175_cells_can_complete_only_with_authenticated_evidence() -> None:
    payload = load_payload()
    cells = [make_cell(row, prefix=f"e{i}") for i, row in enumerate(contract.expand_expected_keys(payload))]
    registries = merge_registries([make_records(cell) for cell in cells])
    result = contract.assess_populated_cells(payload, cells, evidence_registries=registries)
    assert result["missing_keys"] == []
    assert result["unresolved_keys"] == []
    assert result["coverage_complete"] is True


def test_bogus_nonempty_evidence_attack_cannot_complete_grid() -> None:
    payload = load_payload()
    cells = [make_cell(row, prefix="bogus") for row in contract.expand_expected_keys(payload)]
    result = contract.assess_populated_cells(payload, cells)
    assert len(result["unresolved_keys"]) == 175
    assert result["coverage_complete"] is False


@pytest.mark.parametrize(
    "attack",
    [
        lambda c, r: c.update({"known_by_authority": "future_values_allowed"}),
        lambda c, r: c.update({"snapshot_or_reconstruction_status": "reconstructed_not_PIT"}),
        lambda c, r: c.update({"revision_completeness": "unknown"}),
        lambda c, r: c["license_activity_permissions"].update({"AI_or_ML_processing": "unknown"}),
        lambda c, r: c.update({"independent_review_handle": "made-up-review"}),
        lambda c, r: c["gap_resolution_handles"].update({c["gap_ids"][0]: "plain-nonempty-string"}),
    ],
)
def test_populated_bogus_evidence_and_enum_attacks_fail(attack) -> None:
    payload = load_payload()
    cell = make_cell(contract.expand_expected_keys(payload)[0])
    registries = merge_registries([make_records(cell)])
    attack(cell, registries)
    result = contract.assess_populated_cells(payload, [cell], evidence_registries=registries)
    assert len(result["unresolved_keys"]) == 1


def test_tampered_registry_or_record_fails_closed() -> None:
    payload = load_payload()
    cell = make_cell(contract.expand_expected_keys(payload)[0])
    registries = merge_registries([make_records(cell)])
    registries["license"]["records"][cell["license_evidence_handle"]]["payload"]["territory"] = "bogus"
    with pytest.raises(ValueError, match="registry hash"):
        contract.assess_populated_cells(payload, [cell], evidence_registries=registries)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p["scope_policy"].update({"inclusion_rationale": "anything"}),
        lambda p: p["scope_policy"]["countries"][0].update({"iso_alpha2": "ZZ"}),
        lambda p: p["scope_policy"]["countries"][0].update({"succession_rule": "nonsense"}),
        lambda p: p["scope_policy"]["regions"][0].update({"membership_rule": "current_membership_backfilled"}),
        lambda p: p["scope_policy"]["minimum_history_policy"].update({"predictor_months": 12}),
        lambda p: p["concept_catalog"]["predictors"].update({"growth": ["future_gdp"]}),
        lambda p: p["feature_contract"].update({"known_by_cutoff": "future_values_allowed"}),
        lambda p: p["topology_contract"]["global_shared_predictor"].update({"dependence_controls": ["none"]}),
        lambda p: p["cell_enums"]["known_by_authority"].append("self_asserted"),
        lambda p: p["required_license_activities"].remove("AI_or_ML_processing"),
        lambda p: p["evidence_registry_contract"].update({"nonempty_strings_never_count_as_evidence": False}),
        lambda p: p["pending_successors"]["pit_v8"].update({"status": "accepted"}),
        lambda p: p["completion"].update({"coverage_complete": True}),
        lambda p: p["authority"].update({"metadata_population_authorized": True}),
    ],
)
def test_authority_semantic_mutations_fail_after_canonical_rebind(mutate, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = load_payload()
    mutate(payload)
    rebind(payload, monkeypatch)
    with pytest.raises(ValueError):
        contract.validate_cross_country_coverage_expansion_v4(payload)


def test_binding_mutation_fails_after_canonical_rebind(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = load_payload()
    payload["bindings"]["pit_v7_review"]["sha256"] = "0" * 64
    rebind(payload, monkeypatch)
    with pytest.raises(ValueError, match="binding differs"):
        contract.validate_cross_country_coverage_expansion_v4(payload)


def test_unbound_edit_fails_canonical_hash() -> None:
    payload = load_payload()
    payload["purpose"] = "changed"
    with pytest.raises(ValueError, match="canonical"):
        contract.validate_cross_country_coverage_expansion_v4(payload)
