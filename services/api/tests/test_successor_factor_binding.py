from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import successor_factor_binding as successor
from app.fund_policy.successor_factor_binding import (
    DEFAULT_PATH,
    load_and_validate_successor_factor_binding,
    validate_successor_factor_binding,
)


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_successor_factor_binding_validates():
    assert load_and_validate_successor_factor_binding() == {
        "valid": True,
        "strict_core_candidates": 4,
        "prospective_market_diagnostics": 4,
        "mandatory_scenario_abstentions": 4,
        "admitted_factors": 0,
        "calibration_authorized": False,
    }


def test_successor_binding_rejects_frozen_mutation():
    payload = _payload()
    payload["policy_currency"] = "USD"
    with pytest.raises(ValueError, match="frozen content"):
        validate_successor_factor_binding(payload)


def test_successor_binding_semantically_rejects_market_factor_in_strict_core(monkeypatch):
    payload = copy.deepcopy(_payload())
    next(item for item in payload["factor_roles"] if item["factor_id"] == "global_equity")["track"] = "strict_historical_core_candidate"
    monkeypatch.setattr(successor, "CANONICAL_SHA256", successor.canonical_hash(payload))
    with pytest.raises(ValueError, match="strict core differs"):
        validate_successor_factor_binding(payload)


def test_successor_binding_semantically_rejects_incomplete_scenario_abstention(monkeypatch):
    payload = copy.deepcopy(_payload())
    del payload["scenario_disposition"]["mandatory_abstention"]["liquidity_crisis"]
    monkeypatch.setattr(successor, "CANONICAL_SHA256", successor.canonical_hash(payload))
    with pytest.raises(ValueError, match="dependency graph"):
        validate_successor_factor_binding(payload)


def test_successor_binding_preserves_zero_authority():
    payload = _payload()
    assert all(item["current_admission"] is False for item in payload["factor_roles"])
    assert payload["controls"]["outcome_values_accessed"] is False
    assert payload["authority"]["calibration_authorized"] is False
    assert payload["authority"]["capital_deployment_authorized"] is False


def test_successor_binding_rejects_retained_source_and_semantic_substitution(monkeypatch):
    payload = copy.deepcopy(_payload())
    growth = next(item for item in payload["factor_roles"] if item["factor_id"] == "growth")
    growth["source_series"] = ["FEDFUNDS"]
    growth["semantic_measure"] = "policy_rate"
    monkeypatch.setattr(successor, "CANONICAL_SHA256", successor.canonical_hash(payload))
    with pytest.raises(ValueError, match="factor semantics differ: growth"):
        validate_successor_factor_binding(payload)


def test_successor_binding_rejects_source_manifest_role_or_hash_change(monkeypatch):
    payload = copy.deepcopy(_payload())
    payload["source_manifests"]["fred_alfred"] = {
        "manifest_hash": "0" * 64,
        "historical_PIT_role": "production_authority",
    }
    monkeypatch.setattr(successor, "CANONICAL_SHA256", successor.canonical_hash(payload))
    with pytest.raises(ValueError, match="source-manifest identities"):
        validate_successor_factor_binding(payload)


def test_successor_binding_rejects_managed_futures_promotion(monkeypatch):
    payload = copy.deepcopy(_payload())
    managed = payload["non_factor_sleeve_roles"]["managed_futures"]
    managed["deployable_weight"] = 0.1
    managed["candidate_admission"] = True
    monkeypatch.setattr(successor, "CANONICAL_SHA256", successor.canonical_hash(payload))
    with pytest.raises(ValueError, match="managed futures role differs"):
        validate_successor_factor_binding(payload)


def test_successor_binding_rejects_forward_track_promotion(monkeypatch):
    payload = copy.deepcopy(_payload())
    fiscal = next(item for item in payload["factor_roles"] if item["factor_id"] == "fiscal_stress")
    fiscal["track"] = "strict_historical_core_candidate"
    monkeypatch.setattr(successor, "CANONICAL_SHA256", successor.canonical_hash(payload))
    with pytest.raises(ValueError, match="strict core differs"):
        validate_successor_factor_binding(payload)


def test_successor_binding_rejects_look_ahead_known_by_rule(monkeypatch):
    payload = copy.deepcopy(_payload())
    growth = next(item for item in payload["factor_roles"] if item["factor_id"] == "growth")
    growth["known_by_rule"] = "latest_revised_values_regardless_of_episode_date"
    monkeypatch.setattr(successor, "CANONICAL_SHA256", successor.canonical_hash(payload))
    with pytest.raises(ValueError, match="factor semantics differ: growth"):
        validate_successor_factor_binding(payload)


def test_successor_binding_rejects_horizon_operator_drift(monkeypatch):
    payload = copy.deepcopy(_payload())
    equity = next(item for item in payload["factor_roles"] if item["factor_id"] == "global_equity")
    equity["horizon_aggregation"] = "sum_monthly_returns"
    monkeypatch.setattr(successor, "CANONICAL_SHA256", successor.canonical_hash(payload))
    with pytest.raises(ValueError, match="horizon operators differ"):
        validate_successor_factor_binding(payload)


def test_successor_binding_rejects_removed_remaining_gate(monkeypatch):
    payload = copy.deepcopy(_payload())
    payload["remaining_before_preregistration_freeze"].remove(
        "separate_threshold_power_and_economic_loss_budget_protocol"
    )
    monkeypatch.setattr(successor, "CANONICAL_SHA256", successor.canonical_hash(payload))
    with pytest.raises(ValueError, match="remaining preregistration gates differ"):
        validate_successor_factor_binding(payload)
