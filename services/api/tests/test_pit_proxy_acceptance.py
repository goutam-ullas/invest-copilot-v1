"""Adversarial tests for provisional Stage 3 proxy acceptance."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy.pit_proxy_acceptance import (
    DEFAULT_ACCEPTANCE_PATH,
    DEFAULT_STATUS_PATH,
    EXPECTED_PROXIES,
    validate_proxy_acceptance,
    validate_proxy_acceptance_status,
)


def _acceptance():
    return json.loads(DEFAULT_ACCEPTANCE_PATH.read_text(encoding="utf-8"))


def _status():
    return json.loads(DEFAULT_STATUS_PATH.read_text(encoding="utf-8"))


def test_repository_acceptance_is_provisional_and_exact():
    result = validate_proxy_acceptance(_acceptance())
    assert result["valid"] is True
    assert result["accepted_proxy_count"] == len(EXPECTED_PROXIES) == 8
    assert result["provisional_research_only"] is True
    assert result["final_admission_authorized"] is False
    assert validate_proxy_acceptance_status(_status())["valid"] is True


@pytest.mark.parametrize("field", [
    "final_proxy_admission", "candidate_ranking", "capital_deployment"
])
def test_scope_cannot_promote_provisional_acceptance(field):
    payload = _acceptance()
    payload["accepted_scope"][field] = True
    with pytest.raises(ValueError, match="overstates authority"):
        validate_proxy_acceptance(payload)


def test_proxy_substitution_and_omission_fail():
    payload = _acceptance()
    payload["accepted_proxies"][0]["proxy"] = "BAMLH0A0HYM2"
    with pytest.raises(ValueError, match="proxy mapping"):
        validate_proxy_acceptance(payload)
    payload = _acceptance()
    payload["accepted_proxies"].pop()
    with pytest.raises(ValueError, match="proxy set"):
        validate_proxy_acceptance(payload)


@pytest.mark.parametrize("field", [
    "historical_as_known_market_lineage_resolved", "fiscal_stress_method_and_pit_resolved",
    "market_liquidity_source_and_semantics_resolved", "technology_relative_operator_implemented",
    "preregistration_v3_produced", "calibration_input_emitted", "scenario_outcomes_inspected",
])
def test_unresolved_foundations_cannot_be_promoted(field):
    payload = _acceptance()
    payload["preserved_limitations"][field] = True
    with pytest.raises(ValueError, match="cannot be promoted"):
        validate_proxy_acceptance(payload)


def test_reassessment_cannot_be_disabled_or_silently_carried_forward():
    payload = _acceptance()
    payload["reassessment_policy"]["mandatory_before_final_factor_admission"] = False
    with pytest.raises(ValueError, match="not fail-closed"):
        validate_proxy_acceptance(payload)
    payload = _acceptance()
    payload["reassessment_policy"]["silent_carry_forward_permitted"] = True
    with pytest.raises(ValueError, match="not fail-closed"):
        validate_proxy_acceptance(payload)


def test_binding_and_owner_text_are_exactly_bound():
    payload = _acceptance()
    payload["accepted_factor_binding"]["canonical_content_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="binding differs"):
        validate_proxy_acceptance(payload)
    payload = _acceptance()
    payload["owner_decision_source"]["verbatim_response"] += "."
    with pytest.raises(ValueError, match="decision text"):
        validate_proxy_acceptance(payload)


@pytest.mark.parametrize("field", ["accepted_at"])
def test_attestation_metadata_is_frozen(field):
    payload = _acceptance()
    payload[field] = "2026-08-06T18:09:00+02:00"
    with pytest.raises(ValueError, match="identity differs"):
        validate_proxy_acceptance(payload)
    for source_field in ("channel", "authentication_level"):
        payload = _acceptance()
        payload["owner_decision_source"][source_field] = "cryptographically_authenticated"
        with pytest.raises(ValueError, match="differs"):
            validate_proxy_acceptance(payload)


def test_missing_or_altered_binding_file_fails_closed(tmp_path):
    with pytest.raises(ValueError, match="binding file is missing"):
        validate_proxy_acceptance(_acceptance(), repo_root=tmp_path)
    target = tmp_path / "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-v2.json"
    target.parent.mkdir(parents=True)
    target.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="file hash differs"):
        validate_proxy_acceptance(_acceptance(), repo_root=tmp_path)


@pytest.mark.parametrize("mutation", [
    lambda value: value["accepted_scope"].update(accepted_proxy_count=7),
    lambda value: value["closed_current_owner_decisions"].pop(),
    lambda value: value["preserved_foundation_blockers"].pop(),
    lambda value: value["mandatory_reassessment"].update(silent_carry_forward_permitted=True),
    lambda value: value["controls"].update(candidate_admission_authorized=True),
    lambda value: value["owner_acceptance"].update(file_sha256="0" * 64),
])
def test_status_mutations_fail_closed(mutation):
    payload = _status()
    mutation(payload)
    with pytest.raises(ValueError):
        validate_proxy_acceptance_status(payload)


def test_results_and_unknown_fields_fail_closed():
    payload = _acceptance()
    payload["scenario_outcomes"] = []
    with pytest.raises(ValueError, match="results field"):
        validate_proxy_acceptance(payload)
    payload = _acceptance()
    payload["extra"] = True
    with pytest.raises(ValueError, match="fields differ"):
        validate_proxy_acceptance(payload)
