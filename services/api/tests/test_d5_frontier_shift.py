from __future__ import annotations

import copy
import math

import numpy as np
import pytest

from app.fund_policy import d5_frontier_shift as d5
from app.fund_policy import strategic_risk_completion_d1b as d1b


pytestmark = pytest.mark.unit

BASE_ASSETS = ("global_equity", "bonds", "gold", "cash")
ELIGIBLE = d5.EligibilityContract(True, True, True)
PRIOR_ID = "1" * 64


def _weights():
    return {
        point: {
            "global_equity": equity,
            "bonds": 0.20,
            "gold": 0.10,
            "cash": 0.70 - equity,
        }
        for point, equity in zip(d5.POINT_IDS, (0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70), strict=True)
    }


def _evidence():
    return {
        point: {
            "product": {"identity": f"synthetic-{point}"} if point == "R04" else None,
            "tax": "synthetic-tax" if point == "R04" else None,
            "liquidity": {"status": "synthetic"} if point == "R04" else None,
            "loss_biography_delta": "shallower synthetic loss" if point == "R04" else None,
        }
        for point in d5.POINT_IDS
    }


def _inputs(spec=None, *, risk_scales=1.0, return_scales=1.0, zero_prior=True):
    spec = spec or d5.SuccessorSpec("successor", "managed_futures", "diversifier", 0.05)
    months = 36
    returns = {
        "global_equity": np.tile([0.02, -0.01, 0.015], 12),
        "bonds": np.tile([0.004, 0.002, -0.001], 12),
        "gold": np.tile([0.01, -0.006, 0.003], 12),
        "cash": np.full(months, 0.001),
        spec.successor_id: np.tile([0.012, -0.003, 0.007], 12),
    }
    costs = {asset: 0.0001 for asset in returns}
    assets = (*BASE_ASSETS, spec.successor_id)
    covariance = np.zeros((5, 5)) if zero_prior else np.diag([0.04, 0.01, 0.025, 0.0, 0.02])
    expected = {asset: 0.03 for asset in assets} if zero_prior else dict(
        zip(assets, (0.07, 0.025, 0.04, 0.012, 0.05), strict=True)
    )
    prior = d5.FrozenPriorContract(
        assets,
        covariance,
        expected,
        "cash",
        {point: risk_scales for point in d5.POINT_IDS},
        {point: return_scales for point in d5.POINT_IDS},
        PRIOR_ID,
    )
    return spec, returns, costs, prior


def _evaluate(spec=None, **kwargs):
    spec, returns, costs, prior = _inputs(spec, **kwargs)
    return d5.evaluate_frontier_shift(
        base_weights=_weights(),
        monthly_returns=returns,
        monthly_costs=costs,
        successor=spec,
        eligibility=ELIGIBLE,
        prior=prior,
        point_evidence=_evidence(),
    )


def _four_results():
    specs = (
        d5.SuccessorSpec("qv", "qv_long_only", "alpha", 0.05),
        d5.SuccessorSpec("trend", "managed_futures", "diversifier", 0.05),
        d5.SuccessorSpec("macro", "macro_long_only", "alpha", 0.05),
        d5.SuccessorSpec(
            "tail", "tail_insurance", "hedge", 0.02,
            funding_sleeve="global_equity", premium_budget=0.025,
        ),
    )
    return [_evaluate(spec) for spec in specs]


def _four_held_results():
    class PoisonMapping(dict):
        def __iter__(self):
            raise AssertionError("outcomes were accessed")

        def keys(self):
            raise AssertionError("outcomes were accessed")

    specs = (
        d5.SuccessorSpec("qv", "qv_long_only", "alpha", 0.05),
        d5.SuccessorSpec("trend", "managed_futures", "diversifier", 0.05),
        d5.SuccessorSpec("macro", "macro_long_only", "alpha", 0.05),
        d5.SuccessorSpec(
            "tail", "tail_insurance", "hedge", 0.02,
            funding_sleeve="global_equity", premium_budget=0.025,
        ),
    )
    return [
        d5.evaluate_frontier_shift(
            base_weights=_weights(),
            monthly_returns=PoisonMapping(),
            monthly_costs=PoisonMapping(),
            successor=spec,
            eligibility=d5.EligibilityContract(True, False, False),
            prior=None,
            point_evidence=PoisonMapping(),
        )
        for spec in specs
    ]


def test_qv_uses_literal_global_equity_and_has_no_configurable_funding_field():
    base = {"global_equity": 0.4, "bonds": 0.3, "gold": 0.1, "cash": 0.2}
    shifted = d5.construct_successor_weights(base, d5.SuccessorSpec("qv", "qv_long_only", "alpha", 0.1))
    assert shifted == pytest.approx({"global_equity": 0.3, "bonds": 0.3, "gold": 0.1, "cash": 0.2, "qv": 0.1})
    with pytest.raises(TypeError, match="equity_sleeve"):
        d5.SuccessorSpec("qv", "qv_long_only", "alpha", 0.1, equity_sleeve="bonds")
    with pytest.raises(ValueError, match="literal global_equity"):
        d5.construct_successor_weights(
            {"equity": 0.4, "bonds": 0.3, "gold": 0.1, "cash": 0.2},
            d5.SuccessorSpec("qv", "qv_long_only", "alpha", 0.1),
        )


@pytest.mark.parametrize("kind,role", [("managed_futures", "diversifier"), ("macro_long_only", "alpha")])
def test_managed_futures_and_macro_use_pro_rata_positive_funding(kind, role):
    base = {"global_equity": 0.5, "bonds": 0.3, "gold": 0.0, "cash": 0.2}
    shifted = d5.construct_successor_weights(base, d5.SuccessorSpec("new", kind, role, 0.1))
    assert shifted == pytest.approx({"global_equity": 0.45, "bonds": 0.27, "gold": 0.0, "cash": 0.18, "new": 0.1})


def test_tail_adapter_obeys_premium_budget_and_funding_sleeve():
    base = {"global_equity": 0.4, "bonds": 0.3, "gold": 0.1, "cash": 0.2}
    spec = d5.SuccessorSpec("tail", "tail_insurance", "hedge", 0.02, funding_sleeve="cash", premium_budget=0.025)
    shifted = d5.construct_successor_weights(base, spec)
    assert shifted["cash"] == pytest.approx(0.18)
    assert shifted["tail"] == pytest.approx(0.02)
    with pytest.raises(ValueError, match="premium budget"):
        d5.construct_successor_weights(
            base,
            d5.SuccessorSpec("tail", "tail_insurance", "hedge", 0.03, funding_sleeve="cash", premium_budget=0.025),
        )


@pytest.mark.parametrize(
    "mutation,match",
    [
        (lambda w, r, c: w.pop("R04"), "seven fixed"),
        (lambda w, r, c: w["R04"].update(global_equity=2.0), "sum to one"),
        (lambda w, r, c: r["bonds"].__setitem__(0, math.nan), "finite"),
        (lambda w, r, c: r.__setitem__("bonds", r["bonds"][:-1]), "equal finite lengths"),
        (lambda w, r, c: c.update(gold=-0.1), "cannot be negative"),
        (lambda w, r, c: r["gold"].__setitem__(1, -1.0), "greater than -100 percent"),
    ],
)
def test_strict_validation_rejects_bad_weights_lengths_nonfinite_and_asset_loss_values(mutation, match):
    spec, returns, costs, prior = _inputs()
    weights = _weights()
    mutation(weights, returns, costs)
    with pytest.raises(ValueError, match=match):
        d5.evaluate_frontier_shift(
            base_weights=weights,
            monthly_returns=returns,
            monthly_costs=costs,
            successor=spec,
            eligibility=ELIGIBLE,
            prior=prior,
        )


@pytest.mark.parametrize(
    "spec",
    [
        d5.SuccessorSpec("macro", "macro_long_only", "alpha", 0.05),
        d5.SuccessorSpec("tail", "tail_insurance", "hedge", 0.02, funding_sleeve="cash", premium_budget=0.025),
    ],
)
def test_held_macro_and_tail_fail_closed_without_outcome_access(spec):
    class PoisonMapping(dict):
        def __iter__(self):
            raise AssertionError("outcomes were accessed")

        def keys(self):
            raise AssertionError("outcomes were accessed")

    result = d5.evaluate_frontier_shift(
        base_weights=_weights(),
        monthly_returns=PoisonMapping(),
        monthly_costs=PoisonMapping(),
        successor=spec,
        eligibility=d5.EligibilityContract(True, False, False),
        prior=None,
        point_evidence=PoisonMapping(),
    )
    assert result["eligibility"]["status"] == "HELD_INELIGIBLE"
    assert all(cell["status"] == "HELD_NO_OUTCOME_ACCESS" for cell in result["cells"].values())
    assert all(cell["paired_monthly_paths"] is None for cell in result["cells"].values())
    assert all(
        cell["evidence"]["loss_biography"]["status"] == "HELD_NO_OUTCOME_ACCESS"
        for cell in result["cells"].values()
    )


def test_eligibility_contract_rejects_nonboolean_fields():
    spec, returns, costs, prior = _inputs()
    with pytest.raises(ValueError, match="booleans"):
        d5.evaluate_frontier_shift(
            base_weights=_weights(), monthly_returns=returns, monthly_costs=costs,
            successor=spec, eligibility=d5.EligibilityContract(1, True, True), prior=prior,
        )


def test_scale_above_one_is_allowed_when_cash_residual_remains_nonnegative():
    weights = np.asarray([0.2, 0.2, 0.6])
    scaled = d5._scaled_weights(weights, 1.5, 2)
    assert scaled == pytest.approx([0.3, 0.3, 0.4])


def test_scale_is_infeasible_only_when_cash_residual_becomes_negative():
    weights = np.asarray([0.4, 0.4, 0.2])
    assert d5._scaled_weights(weights, 1.25, 2) == pytest.approx([0.5, 0.5, 0.0])
    assert d5._scaled_weights(weights, 1.251, 2) is None


def test_infeasible_matches_are_declared_without_paths_or_optimization():
    result = _evaluate(risk_scales=10.0, return_scales=10.0)
    for cell in result["cells"].values():
        assert cell["risk_matched_return_comparison"]["status"] == "INFEASIBLE_UNLEVERED"
        assert cell["return_matched_risk_comparison"]["status"] == "INFEASIBLE_UNLEVERED"
        assert cell["paired_monthly_paths"] is None
    assert "bootstrap_inference" not in result


def test_exact_tolerance_boundaries_are_inclusive_and_one_ulp_outside_is_not():
    assert d5._within_tolerance(d5.RISK_MATCH_TOLERANCE, d5.RISK_MATCH_TOLERANCE)
    assert d5._within_tolerance(-d5.RETURN_MATCH_TOLERANCE, d5.RETURN_MATCH_TOLERANCE)
    assert not d5._within_tolerance(
        np.nextafter(d5.RISK_MATCH_TOLERANCE, math.inf), d5.RISK_MATCH_TOLERANCE
    )
    assert not d5._within_tolerance(
        np.nextafter(-d5.RETURN_MATCH_TOLERANCE, -math.inf), d5.RETURN_MATCH_TOLERANCE
    )


def test_d1_recovery_semantics_distinguish_completed_and_terminal_censoring():
    completed = d5._recovery(np.asarray([-0.10, 1 / 9, 0.01, 0.01]))
    assert completed == {
        "longest_completed_recovery_months": 2,
        "longest_recovery_months": 2,
        "terminal_censored": False,
        "terminal_underwater_months": 0,
    }
    censored = d5._recovery(np.asarray([0.10, -0.20, 0.01, 0.01]))
    assert censored["longest_completed_recovery_months"] == 0
    assert censored["longest_recovery_months"] == 3
    assert censored["terminal_censored"] is True
    assert censored["terminal_underwater_months"] == 3


def test_expected_shortfall_matches_d1_fractional_tail_loss_magnitude():
    path = np.linspace(-0.20, 0.10, 37)
    expected = float(d1b._fractional_expected_shortfall(path[None, :])[0])
    assert d5._fractional_expected_shortfall(path) == pytest.approx(expected)
    assert expected > 0


def test_point_level_evidence_and_plain_loss_biography_are_explicit():
    result = _evaluate()
    r04 = result["cells"]["R04"]["evidence"]
    r06 = result["cells"]["R06"]["evidence"]
    assert r04["product"]["status"] == "AVAILABLE"
    assert r04["tax"]["status"] == "AVAILABLE"
    assert r04["liquidity"]["status"] == "AVAILABLE"
    assert r04["loss_biography"] == {"status": "AVAILABLE", "delta": "shallower synthetic loss"}
    assert r06["product"] == {"status": "UNAVAILABLE", "value": None}
    assert r06["loss_biography"] == {"status": "UNAVAILABLE", "delta": None}


@pytest.mark.parametrize(
    "mutation",
    [
        lambda evidence: evidence.pop("R04"),
        lambda evidence: evidence["R04"].pop("tax"),
        lambda evidence: evidence["R04"].update(loss_biography_delta=3.0),
    ],
)
def test_malformed_point_evidence_is_rejected(mutation):
    evidence = _evidence()
    mutation(evidence)
    spec, returns, costs, prior = _inputs()
    with pytest.raises(ValueError, match="point evidence"):
        d5.evaluate_frontier_shift(
            base_weights=_weights(), monthly_returns=returns, monthly_costs=costs,
            successor=spec, eligibility=ELIGIBLE, prior=prior, point_evidence=evidence,
        )


def test_metrics_cost_and_both_matched_deltas_are_complete_and_authority_false():
    result = _evaluate()
    cell = result["cells"]["R04"]
    expected_metrics = {
        "annualized_return", "annualized_volatility", "maximum_drawdown_magnitude",
        "expected_shortfall_5pct", "recovery", "annualized_cost", "cumulative_cost",
    }
    assert set(cell["base_metrics"]) == expected_metrics
    assert set(cell["unmatched_deltas"]) == expected_metrics
    assert set(cell["risk_matched_return_comparison"]["deltas"]) == expected_metrics
    assert set(cell["return_matched_risk_comparison"]["deltas"]) == expected_metrics
    assert cell["return_matched_risk_comparison"]["deltas"]["annualized_cost"] == pytest.approx(
        cell["return_matched_risk_comparison"]["metrics"]["annualized_cost"]
        - cell["base_metrics"]["annualized_cost"]
    )
    assert result["authority"] and not any(result["authority"].values())


def test_stationary_indices_are_exactly_equivalent_to_d1b_for_same_seed():
    block_length = 6
    expected = d1b.stationary_indices(36, block_length, 40)
    actual = d5.stationary_indices(36, block_length, 40, seed=d1b.bootstrap_seed(block_length))
    assert np.array_equal(actual, expected)


def test_family_requires_exactly_four_successors_and_declares_exactly_28_cells():
    results = _four_results()
    with pytest.raises(ValueError, match="exactly four"):
        d5.evaluate_frontier_shift_family(results[:3], replications=20, block_length=6)
    family = d5.evaluate_frontier_shift_family(results, replications=40, seed="fixed", block_length=6)
    assert family["family_size"] == 28
    assert family["holm_denominator"] == 28
    assert len(family["cells"]) == 28
    assert len(family["index_family_sha256"]) == 64
    assert not any(family["authority"].values())
    assert family["frozen_prior_id"] == PRIOR_ID
    assert len(family["comparator_binding_sha256"]) == 64


def test_family_requires_exactly_one_of_each_prescribed_successor_kind():
    results = _four_results()
    results[3]["successor"]["kind"] = "managed_futures"
    with pytest.raises(ValueError, match="one of each"):
        d5.evaluate_frontier_shift_family(results, replications=20, block_length=6)


@pytest.mark.parametrize("field", ["comparator_binding_sha256", "frozen_prior_id"])
def test_family_rejects_different_comparator_or_prior_bindings(field):
    results = _four_results()
    results[3][field] = "2" * 64
    with pytest.raises(ValueError, match="binding differs"):
        d5.evaluate_frontier_shift_family(results, replications=20, block_length=6)


def test_all_held_family_still_validates_bootstrap_contract_and_keeps_28_cells():
    results = _four_held_results()
    with pytest.raises(ValueError, match="bootstrap arguments"):
        d5.evaluate_frontier_shift_family(results, replications=0, block_length=6)
    family = d5.evaluate_frontier_shift_family(results, replications=20, block_length=6)
    assert family["observations"] is None
    assert family["index_family_sha256"] is None
    assert family["comparator_binding_sha256"] is None
    assert family["frozen_prior_id"] is None
    assert len(family["cells"]) == 28
    assert all(cell["status"] == "NON_INFERENTIAL" for cell in family["cells"].values())


def test_family_rejects_held_parent_with_an_outcome_bearing_cell():
    held = _four_held_results()
    eligible_cell = copy.deepcopy(_four_results()[2]["cells"]["R04"])
    held[2]["cells"]["R04"] = eligible_cell
    with pytest.raises(ValueError, match="held result cell contains outcome-bearing"):
        d5.evaluate_frontier_shift_family(held, replications=20, block_length=6)


def test_family_keeps_mixed_feasibility_declared_and_noninferential_without_shrinking_holm():
    results = _four_results()
    results[0]["cells"]["R04"]["paired_monthly_paths"] = None
    results[0]["cells"]["R04"]["risk_matched_return_comparison"] = {
        "status": "INFEASIBLE_MATCH_TOLERANCE"
    }
    family = d5.evaluate_frontier_shift_family(results, replications=40, seed="fixed", block_length=6)
    unavailable = family["cells"]["qv|R04"]
    assert unavailable == {
        "status": "NON_INFERENTIAL",
        "reason": "INFEASIBLE_MATCH_TOLERANCE",
        "observed_geometric_annualized_return_delta": None,
        "unadjusted_interval_95": None,
        "raw_two_sided_p": None,
        "holm_adjusted_p": None,
        "holm_reject_5pct": None,
    }
    assert family["holm_denominator"] == 28
    assert sum(cell["status"] == "INFERENTIAL" for cell in family["cells"].values()) == 27


def test_family_bootstraps_displayed_geometric_estimand_not_arithmetic_mean():
    results = _four_results()
    family = d5.evaluate_frontier_shift_family(results, replications=60, seed="geometric", block_length=6)
    cell = results[0]["cells"]["R04"]
    paired = cell["paired_monthly_paths"]
    base = np.asarray(paired["base_net_returns"])
    successor = np.asarray(paired["successor_net_returns"])
    geometric = d5._geometric_annualized(successor) - d5._geometric_annualized(base)
    arithmetic = 12.0 * float(np.mean(successor - base))
    observed = family["cells"]["qv|R04"]["observed_geometric_annualized_return_delta"]
    assert observed == pytest.approx(geometric)
    assert not math.isclose(observed, arithmetic, rel_tol=0.0, abs_tol=1e-8)


def test_holm_ties_use_the_full_28_cell_family_and_are_deterministic():
    results = _four_results()
    prototype_paths = copy.deepcopy(results[0]["cells"])
    for result in results:
        result["cells"] = copy.deepcopy(prototype_paths)
    first = d5.evaluate_frontier_shift_family(results, replications=80, seed="ties", block_length=6)
    second = d5.evaluate_frontier_shift_family(results, replications=80, seed="ties", block_length=6)
    assert first == second
    raw = {cell["raw_two_sided_p"] for cell in first["cells"].values()}
    adjusted = {cell["holm_adjusted_p"] for cell in first["cells"].values()}
    assert len(raw) == 1
    assert len(adjusted) == 1
    assert next(iter(adjusted)) >= next(iter(raw))
    assert first["holm_denominator"] == 28


def test_family_rejects_tampered_displayed_return_delta():
    results = _four_results()
    results[0]["cells"]["R04"]["risk_matched_return_comparison"]["deltas"]["annualized_return"] += 0.01
    with pytest.raises(ValueError, match="displayed geometric"):
        d5.evaluate_frontier_shift_family(results, replications=20, block_length=6)
