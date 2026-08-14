from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import final_proxy_reassessment as reassessment
from app.fund_policy.final_proxy_reassessment import (
    DEFAULT_ACCEPTANCE_PATH,
    DEFAULT_PATH,
    load_and_validate_final_proxy_reassessment_acceptance,
    load_and_validate_final_proxy_reassessment,
    validate_final_proxy_reassessment_acceptance,
    validate_final_proxy_reassessment,
)


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_final_proxy_reassessment_validates():
    assert load_and_validate_final_proxy_reassessment() == {
        "valid": True,
        "macro_core_candidates": 4,
        "market_proxies_denied_strict_core": 4,
        "owner_acceptance_required": True,
        "calibration_authorized": False,
    }


def test_final_proxy_reassessment_rejects_mutation():
    payload = copy.deepcopy(_payload())
    payload["proxy_decisions"][0]["decision"] = "admit"
    with pytest.raises(ValueError, match="frozen content"):
        validate_final_proxy_reassessment(payload)


def test_final_proxy_reassessment_has_no_silent_substitution_or_market_admission():
    payload = _payload()
    architecture = payload["recommended_successor_architecture"]
    market = {
        item["factor_id"]: item["decision"] for item in payload["proxy_decisions"]
        if item["factor_id"] in {
            "energy_commodities", "global_equity", "technology_equity",
            "technology_relative_equity",
        }
    }
    assert architecture["silent_market_proxy_carry_forward"] is False
    assert architecture["silent_macro_substitution_for_market_returns"] is False
    assert set(market.values()) == {
        "deny_strict_historical_core_admission_retain_prospective_diagnostic_only"
    }


def test_final_proxy_reassessment_requires_owner_decision_and_denies_authority():
    payload = _payload()
    assert payload["owner_decision_requested"]["owner_acceptance_recorded"] is False
    assert payload["authority"]["successor_binding_authorized"] is False
    assert payload["authority"]["calibration_authorized"] is False
    assert payload["authority"]["capital_deployment_authorized"] is False


def test_final_proxy_reassessment_compares_high_yield_credit_alternative():
    payload = _payload()
    credit = next(item for item in payload["proxy_decisions"] if item["factor_id"] == "credit_spreads")
    assert "BAMLH0A0HYM2" in payload["existing_alternative_inventory"]["strict_PIT_macro_store"]["usable_for_existing_bound_macro_proxies"]
    assert credit["decision"].startswith("replace_with_BAMLH0A0HYM2")


def test_final_proxy_reassessment_abstains_every_scenario_with_unavailable_dependency():
    payload = _payload()
    architecture = payload["recommended_successor_architecture"]
    assert set(architecture["strict_scenario_abstentions_until_all_bound_factor_dependencies_are_eligible"]) == {
        "fiscal_bond_selloff", "technology_drawdown", "energy_shock", "liquidity_crisis",
    }
    assert set(architecture["strict_scenarios_remaining_candidate_eligible_after_successor_binding"]) == {
        "goldilocks", "reflation", "stagflation", "recession_disinflation",
    }


def test_final_proxy_reassessment_owner_scope_excludes_unreassessed_ten_year_yield():
    architecture = _payload()["recommended_successor_architecture"]
    assert set(architecture["strict_historical_core_candidates_within_this_eight_proxy_decision"]) == {
        "credit_spreads", "growth", "inflation", "real_yield",
    }
    assert architecture["factors_outside_this_eight_proxy_acceptance_scope"] == ["ten_year_yield"]


def test_semantic_validator_rejects_incomplete_scenario_abstention(monkeypatch):
    payload = copy.deepcopy(_payload())
    payload["recommended_successor_architecture"][
        "strict_scenario_abstentions_until_all_bound_factor_dependencies_are_eligible"
    ].remove("liquidity_crisis")
    monkeypatch.setattr(reassessment, "CANONICAL_SHA256", reassessment.canonical_hash(payload))
    with pytest.raises(ValueError, match="abstention policy"):
        validate_final_proxy_reassessment(payload)


def test_semantic_validator_rejects_duplicate_ninth_proxy_row(monkeypatch):
    payload = copy.deepcopy(_payload())
    payload["proxy_decisions"].append(copy.deepcopy(payload["proxy_decisions"][0]))
    monkeypatch.setattr(reassessment, "CANONICAL_SHA256", reassessment.canonical_hash(payload))
    with pytest.raises(ValueError, match="exactly eight unique proxies"):
        validate_final_proxy_reassessment(payload)


def test_repository_owner_acceptance_validates_without_opening_results():
    assert load_and_validate_final_proxy_reassessment_acceptance() == {
        "valid": True,
        "owner_accepted": True,
        "successor_development_authorized": True,
        "outcome_value_access_authorized": False,
        "calibration_authorized": False,
    }


def test_owner_acceptance_rejects_premature_calibration_authority():
    payload = json.loads(DEFAULT_ACCEPTANCE_PATH.read_text(encoding="utf-8"))
    payload["authority"]["calibration_authorized"] = True
    with pytest.raises(ValueError, match="frozen owner decision"):
        validate_final_proxy_reassessment_acceptance(payload)


def test_owner_acceptance_semantically_rejects_weakened_preserved_gate(monkeypatch):
    payload = json.loads(DEFAULT_ACCEPTANCE_PATH.read_text(encoding="utf-8"))
    payload["preserved_gates"]["outcome_access_requires_a_later_explicit_gate"] = False
    monkeypatch.setattr(
        reassessment, "ACCEPTANCE_CANONICAL_SHA256", reassessment.canonical_hash(payload)
    )
    with pytest.raises(ValueError, match="preserved gates differ"):
        validate_final_proxy_reassessment_acceptance(payload)


def test_owner_acceptance_semantically_rejects_changed_retained_candidates(monkeypatch):
    payload = json.loads(DEFAULT_ACCEPTANCE_PATH.read_text(encoding="utf-8"))
    payload["accepted_effect"]["retained_macro_successor_candidates"] = ["INDPRO"]
    monkeypatch.setattr(
        reassessment, "ACCEPTANCE_CANONICAL_SHA256", reassessment.canonical_hash(payload)
    )
    with pytest.raises(ValueError, match="accepted proxy effect differs"):
        validate_final_proxy_reassessment_acceptance(payload)
