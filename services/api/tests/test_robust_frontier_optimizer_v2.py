from __future__ import annotations

import copy
import json
from decimal import Decimal, localcontext

import pytest

from app.fund_policy import robust_frontier_optimizer_v2 as policy


def _fixture() -> dict:
    diagonal_covariance = [
        ["0.004" if row == column else "0" for column in range(6)]
        for row in range(6)
    ]
    return {
        "dataset_kind": "synthetic_fixture",
        "dataset_id": "synthetic_robust_frontier_v2_unit",
        "synthetic_mu_mid": ["0.065", "0.025", "0.030", "0.035", "0.040", "0.015"],
        "return_half_width": ["0.035", "0.015", "0.018", "0.025", "0.030", "0.008"],
        "synthetic_shrunk_covariance": diagonal_covariance,
        "predecision_weights": {
            "global_public_equity": "0.35",
            "eur_high_quality_nominal_bonds": "0.20",
            "global_inflation_linked_bonds_eur_hedged": "0.10",
            "gold": "0.10",
            "broad_commodities": "0.05",
            "eur_cash_and_short_sovereigns": "0.20"
        },
    }


def _document() -> dict:
    return json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))


def test_preregistration_freezes_dependency_free_grid_and_unambiguous_authority():
    validation = policy.validate_preregistration()
    assert validation["valid"] is True
    assert validation["dependency_free"] is True
    assert validation["candidate_universe_size"] == 3370
    assert validation["synthetic_fixture_compilation_authorized"] is True
    assert validation["synthetic_fixture_execution_authorized"] is True
    assert validation["real_prior_access_authorized"] is False
    assert validation["real_outcome_access_authorized"] is False
    assert validation["real_optimizer_execution_authorized"] is False
    for key in (
        "optimizer_weights_authorized",
        "policy_weights_approved",
        "instrument_selection_authorized",
        "allocation_authorized",
        "capital_deployment_authorized",
        "orders_authorized",
        "trades_authorized",
    ):
        assert validation[key] is False

    document = _document()
    assert document["runtime_and_failure"]["external_dependencies"] == []
    assert document["runtime_and_failure"]["required_candidates_generated"] == 3370
    assert document["finite_grid"]["weight_step"] == "0.05"
    assert document["objective"]["objective_equivalence"] == "exact_Decimal_equality_no_tolerance"


def test_semantic_authority_or_grid_escalation_fails_closed():
    document = _document()
    document["authority"]["real_optimizer_execution_authorized"] = True
    with pytest.raises(policy.RobustFrontierV2Error, match="authority differs"):
        policy.validate_preregistration_semantics(document)

    document = _document()
    document["finite_grid"]["weight_step"] = "0.01"
    with pytest.raises(policy.RobustFrontierV2Error, match="finite grid differs"):
        policy.validate_preregistration_semantics(document)


def test_exact_tie_break_prefers_lower_turnover_then_lexicographic_weights():
    objective = Decimal("0.012500")
    incumbent = (objective, 6, (7, 4, 2, 2, 1, 4))
    lower_turnover = (objective, 4, (8, 3, 2, 2, 1, 4))
    assert policy._candidate_is_better(lower_turnover, incumbent) is True
    assert policy._candidate_is_better(incumbent, lower_turnover) is False

    lexicographically_larger = (objective, 4, (8, 3, 2, 1, 2, 4))
    lexicographically_smaller = (objective, 4, (8, 3, 1, 2, 2, 4))
    assert policy._candidate_is_better(lexicographically_smaller, lexicographically_larger) is True
    assert policy._candidate_is_better(lexicographically_larger, lexicographically_smaller) is False


def test_complete_enumeration_and_deterministic_replay_are_exact():
    first = policy.execute_synthetic(_fixture(), "defensive")
    with localcontext() as hostile_context:
        hostile_context.prec = 6
        second = policy.execute_synthetic(copy.deepcopy(_fixture()), "defensive")
    assert first == second
    assert first["status"] == "synthetic_fixture_solution_only"
    assert first["candidates_generated"] == policy.MAX_CANDIDATES == 3370
    assert first["feasible_candidates"] > 0
    assert sum(first["synthetic_weight_units"].values()) == 20
    assert all(0 <= unit <= 20 for unit in first["synthetic_weight_units"].values())
    assert all(Decimal(weight) % Decimal("0.05") == 0 for weight in first["synthetic_weights"].values())
    assert first["authority"] == policy.AUTHORITY


def test_infeasible_tier_fails_after_complete_enumeration_without_weights():
    with pytest.raises(policy.InfeasibleProblemError, match="infeasible after complete enumeration; no weights"):
        policy.execute_synthetic(_fixture(), "maximum_liquid_growth")


@pytest.mark.parametrize("kind", ["real", "historical", "portfolio", None])
def test_real_or_unlabelled_input_is_rejected_before_compilation(kind):
    fixture = _fixture()
    fixture["dataset_kind"] = kind
    fixture["synthetic_mu_mid"] = ["not-a-number"] * 6
    with pytest.raises(policy.SyntheticOnlyError, match="rejected before compilation"):
        policy.compile_synthetic_problem(fixture, "defensive")


def test_non_grid_predecision_and_non_positive_definite_covariance_fail_closed():
    fixture = _fixture()
    fixture["predecision_weights"]["global_public_equity"] = "0.36"
    with pytest.raises(policy.RobustFrontierV2Error, match="exact 0.05 grid"):
        policy.compile_synthetic_problem(fixture, "defensive")

    fixture = _fixture()
    fixture["synthetic_shrunk_covariance"][0][0] = "0"
    with pytest.raises(policy.RobustFrontierV2Error, match="positive definite"):
        policy.compile_synthetic_problem(fixture, "defensive")
