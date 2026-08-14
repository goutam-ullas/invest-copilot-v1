import copy
import hashlib
import json

import pytest

from app.fund_policy import cross_country_required_grid as grid
from app.fund_policy.cross_country_required_grid import (
    DEFAULT_PATH,
    EXPECTED_BINDINGS,
    load_and_validate_cross_country_required_grid,
    validate_cross_country_required_grid,
)


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def _semantic_mutation(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(grid, "CANONICAL_SHA256", grid.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_cross_country_required_grid(payload)


def test_repository_required_grid_validates_without_coverage_claims():
    assert load_and_validate_cross_country_required_grid() == {
        "valid": True,
        "classification": "requirements_grid_only",
        "target_groups": 4,
        "explicit_gaps": 8,
        "phase_zero_status": "required_not_executed",
        "coverage_verified": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_all_governing_inputs_are_bound_by_exact_bytes():
    assert set(EXPECTED_BINDINGS) == {
        "coverage_independent_review", "provider_shortlist", "existing_lineage_inventory",
        "owner_outcome_manifest", "outcome_fx_policy_proposal",
    }
    for binding in EXPECTED_BINDINGS.values():
        path = grid.REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_any_unfrozen_content_mutation_is_rejected():
    payload = _payload()
    payload["explicit_gap_ledger"][0]["current_state"] = "resolved"
    with pytest.raises(ValueError, match="differs from frozen content"):
        validate_cross_country_required_grid(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="coverage_verified"), "identity differs"),
        (lambda p: p["bindings"]["provider_shortlist"].update(role="coverage_evidence"), "bindings differs"),
        (lambda p: p["research_boundary"].update(provider_or_series_values_accessed=True), "research boundary differs"),
        (lambda p: p["research_boundary"].update(private_database_queried=0), "research boundary differs"),
        (lambda p: p["grid_schema"]["primary_key"].pop(), "primary key differs"),
        (lambda p: p["grid_schema"]["required_predictor_concepts"].pop(), "predictors differs"),
        (lambda p: p["grid_schema"]["required_outcome_sleeves"].remove("managed_futures_research_only"), "sleeves differs"),
        (lambda p: p["grid_schema"]["required_metadata_fields"].remove("license_state_and_permitted_uses"), "metadata fields differ"),
        (lambda p: p["grid_schema"].update(zero_unresolved_required_cells_before_power_claim=False), "unresolved-cell gate weakened"),
        (lambda p: p["series_period_vintage_authority_enum"]["states"].reverse(), "vintage states differs"),
        (lambda p: p["series_period_vintage_authority_enum"].update(provider_level_label_sufficient=True), "vintage gate weakened"),
        (lambda p: p["license_state_enum"]["states"].pop(), "license states differs"),
        (lambda p: p["license_state_enum"].update(public_availability_implies_model_permission=True), "license gate weakened"),
        (lambda p: p["topology_rules"]["country_local_panel"].update(duplicate_global_outcome_across_countries_permitted=True), "local topology weakened"),
        (lambda p: p["topology_rules"]["global_time_series"].update(country_replication_permitted=True), "global topology weakened"),
        (lambda p: p["topology_rules"]["owner_instrument_bridge"].update(pending_FX_proposal_confers_authority=True), "owner bridge weakened"),
        (lambda p: p["required_target_cells"].pop(), "target cells differ"),
        (lambda p: p["required_target_cells"][0].update(coverage_verified=True), "coverage claim opened"),
        (lambda p: p["phase_zero_existing_entitlement_reconciliation"].update(vendor_first_gap_definition_permitted=True), "phase zero gate weakened"),
        (lambda p: p["phase_zero_existing_entitlement_reconciliation"].update(completion_authorized=True), "phase zero authority opened"),
        (lambda p: p["explicit_gap_ledger"].pop(), "gap ledger differs"),
        (lambda p: p["explicit_gap_ledger"][5].update(current_state="resolved"), "gap improperly resolved"),
        (lambda p: p["completion_and_abstention_rules"].update(series_level_coverage_verified=True), "completion claim opened"),
        (lambda p: p["completion_and_abstention_rules"].update(strategic_allocation_anchor_retained=False), "abstention fallback weakened"),
        (lambda p: p["authority"].update(series_value_fetch_authorized=True), "authority differs"),
        (lambda p: p["authority"].update(trades_authorized=0), "authority differs"),
    ],
)
def test_semantic_rebinding_cannot_weaken_requirements(monkeypatch, mutate, message):
    _semantic_mutation(monkeypatch, mutate, message)


def test_every_target_and_gap_remains_unverified_or_unresolved():
    payload = _payload()
    assert all(cell["coverage_verified"] is False for cell in payload["required_target_cells"])
    assert all(gap["current_state"].startswith("unresolved") for gap in payload["explicit_gap_ledger"])
    assert all(value is False for value in payload["authority"].values())


def test_global_sleeves_cannot_be_multiplied_into_country_observations():
    payload = _payload()
    global_rule = payload["topology_rules"]["global_time_series"]
    assert global_rule["required_when_one_global_economic_process_exists"] == [
        "broad_commodities", "gold", "managed_futures_research_only"
    ]
    assert global_rule["country_replication_permitted"] is False
    assert payload["topology_rules"]["country_local_panel"]["currency_translation_creates_independent_outcome"] is False
