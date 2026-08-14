from __future__ import annotations

import copy
import json
import math

import pytest

from app.fund_policy import robust_frontier_optimizer_v1 as policy


def _document():
    return json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))


def _fixture():
    records = []
    mids = (0.065, 0.025, 0.030, 0.035, 0.040, 0.015)
    widths = (0.035, 0.015, 0.018, 0.025, 0.030, 0.008)
    for index, sleeve in enumerate(policy.SLEEVES):
        records.append({
            "sleeve_id": sleeve,
            "source_id": "synthetic_fixture",
            "source_publication_date": "2026-08-01",
            "source_vintage_id": f"synthetic_vintage_{index}",
            "information_available_at_utc": "2026-08-07T12:00:00Z",
            "mu_mid": mids[index],
            "return_half_width": widths[index],
        })
    rows = []
    scales = (0.045, 0.014, 0.018, 0.025, 0.035, 0.004)
    for month in range(60):
        rows.append([
            scales[index] * math.sin((month + 1) * (index + 1) * 0.71)
            + scales[index] * 0.35 * math.cos((month + 2) * (index + 2) * 0.37)
            for index in range(6)
        ])
    return {
        "dataset_kind": "synthetic_fixture",
        "dataset_id": "synthetic_robust_frontier_unit_v1",
        "prior_records": records,
        "monthly_returns": rows,
        "predecision_weights": {
            "global_public_equity": 0.35,
            "eur_high_quality_nominal_bonds": 0.20,
            "global_inflation_linked_bonds_eur_hedged": 0.10,
            "gold": 0.10,
            "broad_commodities": 0.05,
            "eur_cash_and_short_sovereigns": 0.20,
        },
    }


def test_canonical_preregistration_is_exact_results_blind_and_non_authoritative():
    assert policy.validate_preregistration() == {
        "valid": True,
        "results_blind": True,
        "synthetic_only": True,
        "tier_count": 5,
        "real_optimizer_execution_authorized": False,
        "optimizer_weights_authorized": False,
        "allocation_authority_granted": False,
        "trades_authorized": False,
    }
    document = policy.load_canonical_preregistration()
    assert document["results_blind_freeze"]["outcome_values_accessed"] is False
    assert document["authority"]["real_prior_access_authorized"] is False
    assert document["authority"]["real_optimizer_execution_authorized"] is False
    assert document["authority"]["optimizer_weights_authorized"] is False
    assert document["authority"]["policy_authority_granted"] is False
    assert document["authority"]["allocation_authority_granted"] is False
    assert document["authority"]["trades_authorized"] is False


def test_tier_labels_are_hypotheses_and_mandate_partition_is_exactly_separated():
    risk = _document()["tier_risk_budgets"]
    assert risk["labels_are_uncalibrated_research_hypotheses_not_risk_promises"] is True
    assert risk["tiers"]["balanced"]["upper"] == 0.10
    assert risk["tiers"]["balanced"]["upper_operator"] == "<="
    for name in ("growth", "aggressive", "maximum_liquid_growth"):
        tier = risk["tiers"][name]
        assert tier["mandate_class"] == "amendment_required_research"
        assert tier["lower_operator"] == ">"
        assert tier["lower"] >= 0.10
    assert risk["tiers"]["growth"]["lower"] == 0.10


@pytest.mark.parametrize("mutation", [
    lambda p: p["results_blind_freeze"].update(outcome_values_accessed=True),
    lambda p: p["results_blind_freeze"].update(real_forward_prior_values_accessed=True),
    lambda p: p["objective"].update(direction="minimize"),
    lambda p: p["sleeve_bounds"]["global_public_equity"].__setitem__(1, 0.90),
    lambda p: p["tier_risk_budgets"].update(labels_are_uncalibrated_research_hypotheses_not_risk_promises=False),
    lambda p: p["tier_risk_budgets"]["tiers"]["growth"].update(lower_operator=">="),
    lambda p: p["forward_prior_contract"].update(panel_as_of_cutoff_utc="2026-08-08T23:59:59Z"),
    lambda p: p["covariance_contract"].update(shrinkage_intensity=0.25),
    lambda p: p["constraints"].update(one_way_turnover_ceiling=0.50),
    lambda p: p["tax_cost_turnover"].update(research_tax_drag_rate=0.0),
    lambda p: p["solver_contract"].update(maximum_iterations=5000),
    lambda p: p["solver_contract"].update(multiple_starts_or_solver_fallbacks_permitted=True),
    lambda p: p["infeasibility_and_failure"].update(manual_weight_edit_permitted=True),
    lambda p: p["synthetic_executor_boundary"].update(file_database_network_brokerage_or_environment_data_reads_permitted=True),
    lambda p: p["authority"].update(real_optimizer_execution_authorized=True),
    lambda p: p["authority"].update(optimizer_weights_authorized=True),
    lambda p: p["authority"].update(allocation_authority_granted=True),
    lambda p: p["authority"].update(trades_authorized=True),
])
def test_semantic_mutations_fail_closed_without_relying_on_full_file_hash(mutation):
    document = copy.deepcopy(_document())
    mutation(document)
    with pytest.raises(policy.RobustFrontierValidationError):
        policy.validate_preregistration_semantics(document)


def test_any_byte_change_fails_exact_artifact_validation():
    raw = policy.DEFAULT_PATH.read_bytes()
    with pytest.raises(policy.RobustFrontierValidationError, match="exact artifact"):
        policy.validate_preregistration(raw + b"\n")


def test_duplicate_keys_and_nonfinite_json_fail_strict_parser():
    with pytest.raises(policy.RobustFrontierValidationError, match="duplicate JSON key"):
        policy._parse_json(b'{"a":1,"a":2}')
    with pytest.raises(policy.RobustFrontierValidationError, match="non-finite JSON number"):
        policy._parse_json(b'{"a":NaN}')


def test_synthetic_compiler_is_deterministic_and_produces_no_weights():
    fixture = _fixture()
    first = policy.compile_synthetic_problem(fixture, "balanced")
    second = policy.compile_synthetic_problem(copy.deepcopy(fixture), "balanced")
    assert first == second
    assert first["produces_optimizer_weights"] is False
    assert first["real_optimizer_execution_authorized"] is False
    assert first["allocation_authority_granted"] is False
    assert first["risk_lower"] == 0.075
    assert first["risk_lower_strict"] is True
    assert first["risk_upper"] == 0.10
    assert len(first["shrunk_covariance"]) == len(policy.SLEEVES)
    assert all(first["shrunk_covariance"][i][i] >= 1e-10 for i in range(6))
    assert first["robust_covariance"] == tuple(
        tuple(1.25 * value for value in row) for row in first["shrunk_covariance"]
    )


@pytest.mark.parametrize("kind", ["real", "historical", "portfolio", None])
def test_non_synthetic_input_is_rejected_before_compilation(kind):
    fixture = _fixture()
    fixture["dataset_kind"] = kind
    with pytest.raises(policy.SyntheticOnlyError, match="rejected before compilation"):
        policy.compile_synthetic_problem(fixture, "defensive")


def test_post_cutoff_prior_and_nonfinite_outcome_like_values_fail_closed():
    fixture = _fixture()
    fixture["prior_records"][0]["information_available_at_utc"] = "2026-08-08T00:00:00Z"
    with pytest.raises(policy.RobustFrontierValidationError, match="post-cutoff"):
        policy.compile_synthetic_problem(fixture, "defensive")

    fixture = _fixture()
    fixture["monthly_returns"][10][2] = float("nan")
    with pytest.raises(policy.RobustFrontierValidationError, match="finite"):
        policy.compile_synthetic_problem(fixture, "defensive")


def test_unknown_tier_and_invalid_predecision_weights_do_not_relax_constraints():
    with pytest.raises(policy.RobustFrontierValidationError, match="unknown risk tier"):
        policy.compile_synthetic_problem(_fixture(), "custom")
    fixture = _fixture()
    fixture["predecision_weights"]["eur_cash_and_short_sovereigns"] = 0.05
    fixture["predecision_weights"]["global_public_equity"] = 0.50
    with pytest.raises(policy.RobustFrontierValidationError, match="sleeve bounds"):
        policy.compile_synthetic_problem(fixture, "defensive")


def test_execution_is_dependency_explicit_and_never_grants_authority():
    fixture = _fixture()
    if not policy.solver_available():
        with pytest.raises(policy.SolverUnavailableError, match="compiled problem contains no optimizer weights"):
            policy.execute_synthetic(fixture, "defensive")
        return
    result = policy.execute_synthetic(fixture, "defensive")
    assert result["status"] == "synthetic_solution_only"
    assert sum(result["synthetic_weights"].values()) == pytest.approx(1.0, abs=1e-8)
    assert result["robust_volatility"] <= 0.075 + 1e-8
    assert result["one_way_turnover"] <= 0.25 + 1e-8
    assert result["optimizer_weights_authorized"] is False
    assert result["policy_authority_granted"] is False
    assert result["allocation_authority_granted"] is False
    assert result["trades_authorized"] is False
