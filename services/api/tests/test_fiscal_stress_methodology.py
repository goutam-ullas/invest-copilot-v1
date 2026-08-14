"""Adversarial no-results tests for the fiscal-stress method proposal."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy.fiscal_stress_methodology import (
    BLOCKERS,
    COMPONENTS,
    EXPECTED_PROPOSAL,
    PROPOSAL_PATH,
    REPOSITORY_BINDINGS,
    validate_fiscal_stress_proposal,
    validate_repository_bindings,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def test_repository_artifact_matches_exact_no_results_proposal():
    artifact = json.loads((REPO_ROOT / PROPOSAL_PATH).read_text(encoding="utf-8"))
    result = validate_fiscal_stress_proposal(artifact)

    assert artifact == EXPECTED_PROPOSAL
    assert result["valid"] is True
    assert result["status"] == "method_proposal_complete_data_archives_blocked"
    assert result["admission_authorized"] is False
    assert result["historical_pit_authorized"] is False
    assert result["blockers"] == BLOCKERS


def test_repository_source_bindings_match_audited_code_and_config():
    validate_repository_bindings()
    for binding in REPOSITORY_BINDINGS.values():
        assert hashlib.sha256((REPO_ROOT / binding["path"]).read_bytes()).hexdigest() == binding[
            "file_sha256"
        ]


def test_components_have_fixed_equal_weights_directions_and_exact_inputs():
    assert [item["component_id"] for item in COMPONENTS] == [
        "interest_burden",
        "deficit_burden",
        "debt_burden",
    ]
    assert all(item["direction"] == "higher_is_more_fiscal_stress" for item in COMPONENTS)
    assert all(item["weight"] == {"numerator": 1, "denominator": 3} for item in COMPONENTS)
    source_ids = {
        item["series_id"]
        for component in COMPONENTS
        for item in component["source_inputs"]
    }
    assert source_ids == {
        "interest_expense_usd",
        "MTSR133FMS",
        "MTSDS133FMS",
        "GDP",
        "debt_outstanding_usd",
    }


@pytest.mark.parametrize(
    "mutation",
    [
        lambda value: value["candidate_components"][0].update(direction="lower_is_more_stress"),
        lambda value: value["candidate_components"][0]["weight"].update(numerator=True),
        lambda value: value["weighting"].update(rule="outcome_optimized"),
        lambda value: value["standardization"].update(window="expanding"),
        lambda value: value["standardization"].update(current_month_in_window=0),
        lambda value: value["frequency_alignment"]["maximum_staleness_months"].update(gdp=5),
        lambda value: value["publication_and_pit"].update(fixed_lags_admissible_as_historical_pit_evidence=True),
        lambda value: value["missingness"].update(partial_composite_permitted=True),
        lambda value: value["authority"].update(factor_admission_authorized=True),
        lambda value: value["unavailable_data_archives"].pop(),
    ],
)
def test_method_formula_types_pit_missingness_and_authority_are_immutable(mutation):
    artifact = copy.deepcopy(EXPECTED_PROPOSAL)
    mutation(artifact)
    with pytest.raises(ValueError):
        validate_fiscal_stress_proposal(artifact)


@pytest.mark.parametrize(
    "field",
    [
        "scenario_outcomes",
        "empirical_outcomes",
        "calibration_estimates",
        "factor_outcomes",
        "trade_recommendations",
    ],
)
def test_result_or_trade_content_cannot_be_smuggled_at_any_depth(field):
    artifact = copy.deepcopy(EXPECTED_PROPOSAL)
    artifact["source_audit"]["current_store"][field] = []
    with pytest.raises(ValueError, match="empirical result field"):
        validate_fiscal_stress_proposal(artifact)


def test_proposal_explicitly_withholds_results_admission_and_database_action():
    preregistration = EXPECTED_PROPOSAL["preregistration"]
    assert preregistration == {
        "status": "method_proposal_complete_data_archives_blocked",
        "empirical_outcomes_inspected": False,
        "empirical_results_present": False,
        "scenario_results_accessed": False,
        "database_mutated": False,
        "admission_claimed": False,
        "mutation_policy": "new_version_required",
    }
    assert all(value is False for value in EXPECTED_PROPOSAL["authority"].values())
    assert EXPECTED_PROPOSAL["missingness"]["missing_output"] == "abstain_no_factor_value"


def test_archive_blockers_distinguish_method_completion_from_data_readiness():
    assert EXPECTED_PROPOSAL["preregistration"]["status"] == (
        "method_proposal_complete_data_archives_blocked"
    )
    assert EXPECTED_PROPOSAL["unavailable_data_archives"] == BLOCKERS[:7]
    assert "exact_source_manifest_hashes_absent" in BLOCKERS
    assert "independent_review_and_owner_acceptance_absent" in BLOCKERS
