from __future__ import annotations

import math
import json
import hashlib
from dataclasses import asdict
from datetime import date

import pytest

from app.fund_policy import pmo1_phase_b_kernel_v1 as k


ANCHOR = (0.45, 0.20, 0.10, 0.10, 0.05, 0.10)


def synthetic_lineage_document() -> bytes:
    return json.dumps(
        {"variant_definitions": [{"variant_id": f"proxy_{index:03d}"} for index in range(135)]},
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")


@pytest.fixture(autouse=True)
def bind_synthetic_lineage(monkeypatch):
    monkeypatch.setattr(k, "LINEAGE_SHA256", hashlib.sha256(synthetic_lineage_document()).hexdigest())


def month_shift(start: date, offset: int) -> date:
    ordinal = start.year * 12 + start.month - 1 + offset
    year, month0 = divmod(ordinal, 12)
    month = month0 + 1
    next_ordinal = ordinal + 1
    next_year, next_month0 = divmod(next_ordinal, 12)
    return date(next_year, next_month0 + 1, 1) - __import__("datetime").timedelta(days=1)


def fixture_months(probability: float = 0.5, monthly_return: float = 0.002) -> list[k.MonthInput]:
    rows = []
    for index in range(72):
        realized = monthly_return + (0.0001 if index % 2 else 0.0)
        rows.append(k.MonthInput(
            origin=month_shift(date(2017, 9, 30), index),
            probabilities={claim: probability for claim in k.CLAIMS},
            statuses={claim: "PROBABILITY" for claim in k.CLAIMS},
            sleeve_returns=(realized, realized, realized, realized, realized, realized),
        ))
    return rows


def fixture_prehistory(value: float = 0.002) -> list[k.PrehistoryInput]:
    start = date(2012, 10, 31)
    return [
        k.PrehistoryInput(month_shift(start, index), (value, value, value, value, value, value))
        for index in range(60)
    ]


def test_direction_matrix_is_exactly_zero_sum_by_column():
    for column in range(4):
        assert abs(math.fsum(row[column] for row in k.DIRECTION_MATRIX)) <= k.TOLERANCE


@pytest.mark.parametrize("status", ["ABSTAIN", "UNRESOLVED_LABEL", "UNSCOREABLE_CLIMATOLOGY"])
def test_missing_status_and_credit_are_zero(status):
    assert k.centered_signal(None, status, "growth_lower") == 0.0
    assert k.centered_signal(0.99, "PROBABILITY", "credit_wider") == 0.0


def test_forecast_statuses_fail_closed():
    with pytest.raises(k.PMO1PhaseBError):
        k.centered_signal(None, "UNKNOWN", "growth_lower")
    with pytest.raises(k.PMO1PhaseBError):
        k.centered_signal(0.50, "ABSTAIN", "growth_lower")
    with pytest.raises(k.PMO1PhaseBError):
        k.centered_signal(None, "PROBABILITY", "growth_lower")


def test_confidence_boundaries():
    assert k.confidence_signal(0.10) == 0.0
    assert k.confidence_signal(-0.10) == 0.0
    assert k.confidence_signal(1.0) == 1.0
    assert k.confidence_signal(-1.0) == -1.0


def test_hysteresis_entry_exit_and_reversal_hold_prior_level():
    state = k.HysteresisState()
    state = k.advance_hysteresis(state, 0.20)
    assert state.active_sign == 0 and state.pending_kind == "entry"
    state = k.advance_hysteresis(state, 0.30)
    assert state.active_sign == 1 and state.emitted_level > 0.0
    prior = state.emitted_level
    state = k.advance_hysteresis(state, -0.30)
    assert state.active_sign == 1 and state.emitted_level == prior and state.pending_kind == "reversal"
    state = k.advance_hysteresis(state, -0.40)
    assert state.active_sign == -1 and state.emitted_level < 0.0
    prior = state.emitted_level
    state = k.advance_hysteresis(state, 0.10)
    assert state.active_sign == -1 and state.emitted_level == prior
    state = k.advance_hysteresis(state, 0.0)
    assert state == k.HysteresisState()


def test_hysteresis_broken_pending_resets():
    state = k.advance_hysteresis(k.HysteresisState(), 0.30)
    state = k.advance_hysteresis(state, 0.0)
    assert state == k.HysteresisState()


def test_trend_compounds_and_exact_zero_is_not_positive():
    assert k.horizon_total_return([0.10, -0.10, 0.0], 3) == pytest.approx(-0.01)
    assert k.trend_desired([0.0] * 12) == "half"
    assert k.trend_desired([0.01] * 12) == "full"
    state = k.advance_trend(k.TrendState(), "half")
    assert state.effective == "full"
    assert k.advance_trend(state, "half").effective == "half"


def test_weighted_covariance_and_zero_pivot_psd():
    rows = []
    for index in range(24):
        x = (index - 12) / 1000.0
        rows.append((x, x / 2, -x / 3, 0.0, x / 4, 0.001))
    covariance = k.weighted_covariance(rows)
    k.validate_psd(covariance)
    k.validate_psd(((0.0,) * 6,) * 6)


def test_negative_psd_and_zero_pivot_residual_fail():
    bad = [[0.0] * 6 for _ in range(6)]
    bad[0][0] = -1e-6
    with pytest.raises(k.PMO1PhaseBError):
        k.validate_psd(bad)
    bad = [[0.0] * 6 for _ in range(6)]
    bad[1][0] = bad[0][1] = 1e-6
    with pytest.raises(k.PMO1PhaseBError):
        k.validate_psd(bad)


def test_cap_overlay_enforces_all_bounds():
    covariance = tuple(tuple(0.01 if i == j else 0.0 for j in range(6)) for i in range(6))
    raw = (-0.6, 0.35, 0.15, 0.10, -0.10, 0.10)
    overlay = k.cap_overlay(raw, ANCHOR, covariance, 0.02)
    k.validate_overlay(overlay, ANCHOR, covariance, 0.02)
    assert math.fsum(abs(value) for value in overlay) <= 0.10 + k.TOLERANCE


def test_zero_weight_frontier_can_make_raw_direction_noninformative():
    covariance = tuple(tuple(0.001 if i == j else 0.0 for j in range(6)) for i in range(6))
    f5 = (1.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    overlay = k.cap_overlay((0.1, -0.1, 0.0, 0.0, 0.0, 0.0), f5, covariance, 0.05)
    assert overlay == (0.0,) * 6


def test_exact_cost_schedule_and_fx_excludes_cash():
    target = (0.44, 0.21, 0.10, 0.10, 0.05, 0.10)
    primary = k.trading_cost(ANCHOR, target)
    assert primary == pytest.approx((0.01 * 14 + 0.01 * 14) / 10000)
    fx = k.trading_cost(ANCHOR, target, fx_bps=3.0)
    assert fx - primary == pytest.approx((0.01 + 0.01) * 3 / 10000)
    cash_only = (0.45, 0.20, 0.10, 0.10, 0.04, 0.11)
    assert k.trading_cost(ANCHOR, cash_only, fx_bps=3.0) - k.trading_cost(ANCHOR, cash_only) == pytest.approx(0.01 * 3 / 10000)


def test_cost_changes_nav_but_not_drift_weights():
    returns = (0.10, 0.0, 0.0, 0.0, 0.0, 0.0)
    weights_a, wealth_a, return_a = k.settle(ANCHOR, returns, 0.0, 1.0)
    weights_b, wealth_b, return_b = k.settle(ANCHOR, returns, 0.01, 1.0)
    assert weights_a == weights_b
    assert return_a - return_b == pytest.approx(0.01)
    assert wealth_a - wealth_b == pytest.approx(0.01)


def test_metric_formulas_and_es_n24():
    returns = [0.01] * 23 + [-0.10]
    assert k.annualized_arithmetic_return(returns) == pytest.approx(12 * sum(returns) / 24)
    assert k.annualized_geometric_return(returns) == pytest.approx(math.exp(k.annualized_log_growth(returns)) - 1)
    assert k.maximum_drawdown(returns) > 0.0
    assert k.expected_shortfall_5(returns) == pytest.approx(-(-0.10 + 0.2 * 0.01) / 1.2)


def test_cost_drag_outputs():
    result = k.cumulative_cost_drag([0.0] * 24, [0.001] * 24, [0.001] * 24)
    assert result["cumulative_cost_fraction"] == pytest.approx(0.024)
    assert result["terminal_wealth_cost_drag"] > 0.0
    assert result["annualized_geometric_cost_drag"] > 0.0
    assert k.provisional_tax_sensitivity(0.01, 0.10) == pytest.approx(0.01 - 0.0035 / 12 * 0.90)


def test_bootstrap_is_deterministic_for_all_lengths_and_boundaries():
    values = [0.001 + 0.0001 * math.sin(index) for index in range(24)]
    for length in (3, 6, 12):
        first = k.bootstrap_p_value(values, k.CANDIDATES[0], "N0", block_length=length, resamples=99)
        second = k.bootstrap_p_value(values, k.CANDIDATES[0], "N0", block_length=length, resamples=99)
        assert first == second
        assert 0.01 <= first <= 1.0
    assert 0.01 <= k.bootstrap_p_value(values, k.CANDIDATES[0], "N1", resamples=99) <= 1.0


def test_bootstrap_matches_ordered_math_fsum_reference_on_adversarial_values():
    values = tuple(
        (1e12 if index % 4 == 0 else -1e12 if index % 4 == 1 else 1e-8 * (index + 1))
        for index in range(24)
    )
    candidate, comparator, resamples = k.CANDIDATES[2], "N1", 79
    observed_sum = math.fsum(values)
    null = tuple(value - observed_sum / 24.0 + k.BOUNDARIES[comparator] / 12.0 for value in values)
    extreme = 0
    for replication in range(1, resamples + 1):
        sampled = []
        for block in range(4):
            start = k._bootstrap_start(candidate, comparator, replication, block, 6)
            sampled.extend(null[(start + offset) % 24] for offset in range(6))
        extreme += int(math.fsum(sampled) >= observed_sum)
    expected = (1.0 + extreme) / (1.0 + resamples)
    assert k.bootstrap_p_value(values, candidate, comparator, resamples=resamples) == expected


def test_holm_ties_use_candidate_order_and_stop_after_failure():
    raw = {candidate: 1.0 for candidate in k.CANDIDATES}
    raw[k.CANDIDATES[0]] = 0.0125
    raw[k.CANDIDATES[1]] = 0.0125
    rejected = k.holm(raw)
    assert rejected[k.CANDIDATES[0]] is True
    assert rejected[k.CANDIDATES[1]] is True
    assert rejected[k.CANDIDATES[2]] is False


def test_proxy_nearest_rank_and_informative_transport():
    assert k.nearest_rank_10(list(range(135))) == 13.0
    assert k.informative_transport([0.01] * 12 + [0.0] * 12)
    assert not k.informative_transport([0.002] * 24)


def test_zero_overlay_family_is_byte_identical_to_n0():
    result = k.simulate_family(fixture_months(), ANCHOR, 0.0875, fixture_prehistory())
    n0 = result.paths["N0"]
    assert n0.valid and len(n0.returns) == 72
    for candidate in (*k.CANDIDATES, "N1", "N2"):
        path = result.paths[candidate]
        assert path.valid, path.failure
        assert path.returns == n0.returns
        assert path.targets == n0.targets
        assert path.costs == n0.costs


def test_no_trade_suppression_is_applied_when_proposed_equals_comparator():
    covariance = tuple(tuple(0.001 if i == j else 0.0 for j in range(6)) for i in range(6))
    pretrade = (0.451, 0.199, 0.10, 0.10, 0.05, 0.10)
    assert k._checked_actual_target(pretrade, ANCHOR, ANCHOR, covariance, 0.05) == pretrade


def test_active_family_stays_bounded_and_credit_probability_is_ignored():
    months = fixture_months(0.70)
    months = [
        k.MonthInput(
            item.origin,
            {**item.probabilities, "credit_wider": 0.99},
            item.statuses,
            (0.01, -0.002, 0.001, 0.003, 0.004, 0.0005),
        )
        for item in months
    ]
    prehistory = [
        k.PrehistoryInput(
            month_shift(date(2012, 10, 31), i),
            (0.01 + i * 1e-5, -0.002, 0.001, 0.003, 0.004, 0.0005),
        )
        for i in range(60)
    ]
    result = k.simulate_family(months, ANCHOR, 0.0875, prehistory)
    for candidate in k.CANDIDATES:
        path = result.paths[candidate]
        assert path.valid, path.failure
        assert len(path.returns) == 72
        assert all(value <= 0.10 + k.TOLERANCE for value in path.active_l1)


def test_simulation_requires_exact_72_origins_and_prehistory():
    with pytest.raises(k.PMO1PhaseBError):
        k.simulate_family(fixture_months()[:-1], ANCHOR, 0.0875, fixture_prehistory())
    with pytest.raises(k.PMO1PhaseBError):
        k.simulate_family(fixture_months(), ANCHOR, 0.0875, fixture_prehistory()[:23])


def test_simulation_rejects_shifted_or_non_month_end_chronology_and_silent_truncation():
    shifted = fixture_months()
    shifted[0] = k.MonthInput(date(2017, 10, 31), shifted[0].probabilities, shifted[0].statuses, shifted[0].sleeve_returns)
    with pytest.raises(k.PMO1PhaseBError):
        k.simulate_family(shifted, ANCHOR, 0.0875, fixture_prehistory())
    bad_dates = fixture_prehistory()
    bad_dates[-1] = k.PrehistoryInput(date(2017, 9, 29), bad_dates[-1].sleeve_returns)
    with pytest.raises(k.PMO1PhaseBError):
        k.simulate_family(fixture_months(), ANCHOR, 0.0875, bad_dates)
    too_long = [k.PrehistoryInput(date(2012, 9, 30), bad_dates[0].sleeve_returns), *fixture_prehistory()]
    with pytest.raises(k.PMO1PhaseBError):
        k.simulate_family(fixture_months(), ANCHOR, 0.0875, too_long)


def test_integrated_sensitivities_share_targets_and_do_not_change_drift():
    result = k.simulate_family(fixture_months(0.70), ANCHOR, 0.0875, fixture_prehistory())
    for path in result.paths.values():
        assert path.valid, path.failure
        assert len(path.targets) == len(path.returns) == 72
        assert len(path.zero_cost_returns) == len(path.cost_1_5x_returns) == 72
        assert len(path.cost_2x_returns) == len(path.fx_sensitivity_returns) == 72
        assert len(path.tax_sensitivity_returns) == 72
        for primary, zero, one_half, double, cost, target, tax in zip(
            path.returns,
            path.zero_cost_returns,
            path.cost_1_5x_returns,
            path.cost_2x_returns,
            path.costs,
            path.targets,
            path.tax_sensitivity_returns,
        ):
            assert primary == pytest.approx(zero - cost)
            assert one_half == pytest.approx(zero - 1.5 * cost)
            assert double == pytest.approx(zero - 2.0 * cost)
            assert tax == pytest.approx(k.provisional_tax_sensitivity(primary, target[5]))
        assert path.cost_drag == pytest.approx(k.cumulative_cost_drag(path.returns, path.zero_cost_returns, path.costs))
        assert path.reporting_metrics is not None
        assert path.reporting_metrics["cost_2x"]["annualized_geometric_return"] == pytest.approx(
            k.annualized_geometric_return(path.cost_2x_returns)
        )


def evaluation_paths() -> dict[str, k.PathResult]:
    null_returns = tuple(-0.02 if index % 2 == 0 else 0.015 for index in range(72))
    active_returns = tuple(value + 0.002 for value in null_returns)
    base = k.PathResult("N0", True, null_returns, (0.001,) * 72, (0.0,) * 72, (0.0,) * 72, (ANCHOR,) * 72)
    paths = {"N0": base}
    for comparator in ("N1", "N2"):
        paths[comparator] = k.PathResult(comparator, True, null_returns, (0.001,) * 72, (0.0,) * 72, (0.01,) * 72, (ANCHOR,) * 72)
    for candidate in k.CANDIDATES:
        paths[candidate] = k.PathResult(candidate, True, active_returns, (0.001,) * 72, (0.0,) * 72, (0.01,) * 72, (ANCHOR,) * 72)
    return paths


def frontier_evidence(passed: bool = True) -> dict[str, tuple[k.FrontierEvidence, ...]]:
    ids = (
        "F1_defensive_25_equity", "F2_balanced_45_equity", "F3_growth_65_equity",
        "F4_aggressive_80_equity", "F5_maximum_liquid_growth_100_equity",
    )
    result = {}
    for candidate in k.CANDIDATES:
        rows = []
        for frontier_id in ids:
            variants = tuple(
                k.VariantEvidence(
                    variant_id=f"proxy_{index:03d}",
                    validation_log_growth_difference=(0.001 if passed else -0.02),
                    input_path_sha256=f"{index:064x}",
                    output_path_sha256=f"{index + 135:064x}",
                )
                for index in range(135)
            )
            rows.append(k.FrontierEvidence(
                frontier_id=frontier_id,
                validation_log_growth_difference=0.001,
                validation_turnover=0.01,
                volatility_mismatch=0.001,
                drawdown_worsening=0.0,
                es_relative_worsening=0.0,
                active_l1=(0.01,) * 24,
                lineage_document=synthetic_lineage_document(),
                variants=variants,
                monthly_feasibility_passed=True,
            ))
        result[candidate] = tuple(rows)
    return result


def test_full_evaluation_applies_iut_holm_gates_and_fixed_tie_order():
    result = k.evaluate_translation(evaluation_paths(), frontier_evidence())
    assert all(result.training_passed.values())
    assert all(result.holm_rejected.values())
    assert all(result.validation_passed.values())
    assert result.selected == k.CANDIDATES[0]


def test_external_transport_failure_cannot_be_rescued():
    result = k.evaluate_translation(evaluation_paths(), frontier_evidence(False))
    assert not any(result.validation_passed.values())
    assert result.selected == "N0"


def test_noninformative_non_f2_is_neutral_but_noninformative_f2_fails():
    evidence = frontier_evidence()
    rows = list(evidence[k.CANDIDATES[0]])
    rows[0] = k.FrontierEvidence(**{**rows[0].__dict__, "active_l1": (0.0,) * 24})
    assert k.external_transport_gate(rows)
    rows[1] = k.FrontierEvidence(**{**rows[1].__dict__, "active_l1": (0.0,) * 24})
    assert not k.external_transport_gate(rows)


def test_transport_lineage_and_variant_identity_fail_closed():
    rows = list(frontier_evidence()[k.CANDIDATES[0]])
    rows[0] = k.FrontierEvidence(**{**rows[0].__dict__, "lineage_document": b"{}"})
    with pytest.raises(k.PMO1PhaseBError):
        k.external_transport_gate(rows)
    rows = list(frontier_evidence()[k.CANDIDATES[0]])
    reversed_document = json.dumps(
        {
            "variant_definitions": [
                {"variant_id": variant_id}
                for variant_id in reversed([f"proxy_{index:03d}" for index in range(135)])
            ]
        },
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")
    monkey_hash = hashlib.sha256(reversed_document).hexdigest()
    original_hash = k.LINEAGE_SHA256
    try:
        k.LINEAGE_SHA256 = monkey_hash
        rows = [k.FrontierEvidence(**{**row.__dict__, "lineage_document": reversed_document}) for row in rows]
        with pytest.raises(k.PMO1PhaseBError):
            k.external_transport_gate(rows)
    finally:
        k.LINEAGE_SHA256 = original_hash
    rows = list(frontier_evidence()[k.CANDIDATES[0]])
    variants = list(rows[0].variants)
    variants[1] = k.VariantEvidence(**{**variants[1].__dict__, "variant_id": variants[0].variant_id})
    rows[0] = k.FrontierEvidence(**{**rows[0].__dict__, "variants": tuple(variants)})
    with pytest.raises(k.PMO1PhaseBError):
        k.external_transport_gate(rows)


def test_failed_evaluation_is_canonical_json_without_nonfinite_sentinels():
    paths = evaluation_paths()
    paths[k.CANDIDATES[0]] = k.PathResult(
        k.CANDIDATES[0], False, (), (), (), (), (), "synthetic failure",
    )
    result = k.evaluate_translation(paths, frontier_evidence())
    assert result.validation_log_growth_difference[k.CANDIDATES[0]] is None
    json.dumps(asdict(result), allow_nan=False, sort_keys=True)
