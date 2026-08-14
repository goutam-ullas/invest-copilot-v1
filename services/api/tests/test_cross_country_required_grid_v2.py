import copy
import hashlib
import json

import pytest

from app.fund_policy import cross_country_required_grid_v2 as grid
from app.fund_policy.cross_country_required_grid_v2 import (
    DEFAULT_PATH,
    EXPECTED_BINDINGS,
    GAP_IDS,
    load_and_validate_cross_country_required_grid_v2,
    validate_cross_country_required_grid_v2,
)


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def _rebound_rejection(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(grid, "CANONICAL_SHA256", grid.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_cross_country_required_grid_v2(payload)


def test_repository_v2_validates_as_unpopulated_and_closed():
    assert load_and_validate_cross_country_required_grid_v2() == {
        "valid": True,
        "classification": "unpopulated_atomic_metadata_template",
        "atomic_requirements": 17,
        "atomic_cells": 0,
        "required_gaps": 22,
        "country_universe_resolved": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_complete_current_methodology_chain_is_bound_by_exact_bytes():
    assert len(EXPECTED_BINDINGS) == 18
    for path_text, digest, _role in EXPECTED_BINDINGS.values():
        assert hashlib.sha256((grid.REPO_ROOT / path_text).read_bytes()).hexdigest() == digest


def test_requirement_keys_are_scalar_atomic_and_unique():
    payload = _payload()
    primary_key = payload["atomic_cell_schema"]["primary_key"]
    keys = []
    for row in payload["required_atomic_requirements"]:
        assert all(isinstance(row[field], str) for field in primary_key)
        keys.append(tuple(row[field] for field in primary_key))
    assert len(keys) == len(set(keys)) == 17
    assert payload["atomic_cells"] == []


def test_local_equity_and_owner_global_equity_are_distinct():
    universe = _payload()["concept_universe"]
    assert "local_equity_total_return" in universe["country_local_outcomes"]
    assert "global_equity" not in universe["country_local_outcomes"]
    assert "global_equity" in universe["owner_bridge_sleeves"]


def test_complete_gap_taxonomy_remains_unresolved_and_blocking():
    gaps = _payload()["gap_taxonomy"]
    assert [gap["gap_id"] for gap in gaps] == GAP_IDS
    assert all(gap["status"] == "unresolved" for gap in gaps)
    assert all(gap["blocked_authorities"] and gap["resolution_evidence_required"] for gap in gaps)


def test_canonical_mutation_is_rejected():
    payload = _payload()
    payload["atomic_cells"].append({"coverage_verified": True})
    with pytest.raises(ValueError, match="differs from frozen content"):
        validate_cross_country_required_grid_v2(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="coverage_complete"), "identity differs"),
        (lambda p: p["bindings"]["pit_v5_feature_review"].update(role="accepted_feature_contract"), "binding pit_v5_feature_review differs"),
        (lambda p: p["research_boundary"].update(provider_or_series_values_accessed=True), "research boundary differs"),
        (lambda p: p["country_universe_and_succession_gate"].update(country_universe_frozen=True), "country universe gate differs"),
        (lambda p: p["atomic_cell_schema"]["primary_key"].pop(), "primary key differs"),
        (lambda p: p["atomic_cell_schema"]["required_cell_fields"].remove("publication_lag"), "required cell fields differs"),
        (lambda p: p["atomic_cell_schema"].update(zero_unresolved_cells_required_before_power_or_value_access=False), "unresolved cell gate weakened"),
        (lambda p: p["concept_universe"]["predictors"].__setitem__(0, "nonsense"), "concept universe differs"),
        (lambda p: p["concept_universe"]["country_local_outcomes"].__setitem__(1, "global_equity"), "concept universe differs"),
        (lambda p: p["topology_contract"]["country_local_panel"].update(global_equity_permitted=True), "local topology weakened"),
        (lambda p: p["topology_contract"]["global_time_series"].update(country_replication_permitted=True), "global topology weakened"),
        (lambda p: p["topology_contract"]["owner_instrument_bridge"].update(pending_FX_proposal_confers_authority=True), "owner topology weakened"),
        (lambda p: p["vintage_contract"]["source_class_enum"].pop(), "source classes differs"),
        (lambda p: p["vintage_contract"]["known_by_timestamp_authority_enum"].pop(), "known-by authorities differs"),
        (lambda p: p["vintage_contract"]["feature_origin_cutoff_enum"].pop(), "feature cutoffs differs"),
        (lambda p: p["vintage_contract"]["template_defaults"].update(pit_admission="admitted"), "vintage defaults differs"),
        (lambda p: p["vintage_contract"].update(snapshot_status_alone_confers_PIT_admission=True), "vintage admission gate weakened"),
        (lambda p: p["license_contract"]["permission_enum"].pop(), "license permissions differs"),
        (lambda p: p["license_contract"]["required_activities"].remove("AI_or_ML_processing"), "license activities differs"),
        (lambda p: p["license_contract"]["template_permissions"].update(model_input="permitted"), "license permission defaults differs"),
        (lambda p: p["license_contract"]["template_scope_clearance"].update(authorized_user_count=1), "license scope defaults differs"),
        (lambda p: p["license_contract"].update(public_availability_implies_permission=True), "license gate weakened"),
        (lambda p: p["required_atomic_requirements"].pop(), "atomic requirements differ"),
        (lambda p: p["required_atomic_requirements"][0].update(concept="nonsense"), "atomic requirement semantics differ"),
        (lambda p: p["required_atomic_requirements"][0].update(series_candidate="FAKE"), "atomic requirement semantics differ"),
        (lambda p: p["required_atomic_requirements"][0].update(period_role="long_history_robustness"), "atomic requirement semantics differ"),
        (lambda p: p["required_atomic_requirements"][8].update(country_or_global_scope="DE"), "requirement topology incompatible"),
        (lambda p: p["required_atomic_requirements"][0].update(gap_ids=[]), "atomic requirement gap coverage differs"),
        (lambda p: p["atomic_cells"].append({}), "must remain an unpopulated template"),
        (lambda p: p["gap_taxonomy"].pop(), "gap taxonomy differs"),
        (lambda p: p["gap_taxonomy"][0].update(status="resolved"), "gap semantics differ"),
        (lambda p: p["gap_taxonomy"][1].update(blocked_authorities=[]), "gap semantics differ"),
        (lambda p: p["gap_taxonomy"][1].update(resolution_evidence_required="anything"), "gap semantics differ"),
        (lambda p: p["phase_zero_and_next_step"].update(next_permitted_step="fetch_provider_values"), "next step differs"),
        (lambda p: p["phase_zero_and_next_step"].update(provider_metadata_fetch_authorized=True), "next step differs"),
        (lambda p: p["completion_and_abstention"].update(series_coverage_verified=True), "completion claim opened"),
        (lambda p: p["authority"].update(series_value_fetch_authorized=True), "authority differs"),
        (lambda p: p["authority"].update(trades_authorized=0), "authority differs"),
    ],
)
def test_hash_rebinding_cannot_weaken_semantic_gates(monkeypatch, mutate, message):
    _rebound_rejection(monkeypatch, mutate, message)
