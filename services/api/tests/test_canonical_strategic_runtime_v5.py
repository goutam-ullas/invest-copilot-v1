from __future__ import annotations

import dataclasses
import hashlib
import math
from decimal import Decimal

import numpy as np
import pytest

from app.fund_policy import canonical_strategic_runtime_v5 as runtime


def _months(count: int, first: str = "2020-01") -> list[str]:
    year, month = map(int, first.split("-"))
    result = []
    for _ in range(count):
        result.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return result


def _synthetic_payload(returns: np.ndarray | None = None) -> dict:
    values = np.zeros((2, 60, 6), dtype=np.float64) if returns is None else returns
    return {
        "schema_version": "5.0-synthetic",
        "artifact": "canonical_strategic_runtime_v5_synthetic_fixture",
        "dataset_kind": "synthetic_fixture",
        "protocol_hashes": dict(runtime.PROTOCOL_HASHES),
        "fixture_id": "synthetic_canonical_strategic_runtime_v5_unit",
        "variant_ids": ["synthetic_variant_a", "synthetic_variant_b"][: values.shape[0]],
        "months": _months(values.shape[1]),
        "source_sleeve_order": list(runtime.SOURCE_SLEEVES),
        "returns": values.tolist(),
    }


def _canonical_payload() -> dict:
    return {
        "schema_version": "5.0",
        "artifact": "canonical_strategic_runtime_v5_value_blind_input",
        "dataset_kind": "value_blind_canonical_panel",
        "protocol_hashes": dict(runtime.PROTOCOL_HASHES),
        "panel_sha256": runtime.PRIVATE_PANEL_SHA256,
        "lineage_sha256": runtime.PRIVATE_LINEAGE_SHA256,
        "variant_ids": list(runtime.CANONICAL_VARIANT_IDS),
        "months": list(runtime.CANONICAL_MONTHS),
        "source_sleeve_order": list(runtime.SOURCE_SLEEVES),
        "returns": np.zeros(runtime.CANONICAL_SHAPE, dtype=np.float64).tolist(),
    }


def test_protocol_bindings_authority_and_public_surface_are_closed() -> None:
    assert runtime.PROTOCOL_HASHES == {
        "v3": "6b21e96b1750b88b17b7d82f0f407a2831a84e5f314257a8b37a208caecfa0fb",
        "v4": "7d1c23f0d519480b2c84e692a8932b3a39841b3a16ebb4fb6d43af8d0aded848",
        "v5": "f6247c16a005a30aff76b2e5a8f5532afe67beeb4a3319af50ca2b7d5cfd82d0",
    }
    assert all(value is False for value in runtime.AUTHORITY.values())
    assert not any(token in runtime.__all__ for token in ("main", "run", "read", "write", "connect", "execute"))


def test_strict_canonical_adapter_accepts_only_exact_135_by_227_by_6_shape() -> None:
    adapted = runtime.adapt_value_blind_panel(_canonical_payload())
    assert adapted.returns.shape == (135, 227, 6)
    assert adapted.variant_ids == runtime.CANONICAL_VARIANT_IDS
    assert adapted.months[0] == "2007-09" and adapted.months[-1] == "2026-07"
    assert adapted.sleeve_order == runtime.POLICY_SLEEVES
    assert adapted.returns.flags.writeable is False

    short = _canonical_payload()
    short["returns"] = short["returns"][:-1]
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="dimensions"):
        runtime.adapt_value_blind_panel(short)


def test_canonical_adapter_rejects_hash_reorder_extra_and_synthetic_inputs() -> None:
    payload = _canonical_payload()
    payload["panel_sha256"] = "0" * 64
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="panel hash"):
        runtime.adapt_value_blind_panel(payload)

    payload = _canonical_payload()
    payload["months"][0], payload["months"][1] = payload["months"][1], payload["months"][0]
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="months"):
        runtime.adapt_value_blind_panel(payload)

    payload = _canonical_payload()
    payload["unexpected"] = True
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="schema"):
        runtime.adapt_value_blind_panel(payload)

    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="canonical adapter schema"):
        runtime.adapt_value_blind_panel(_synthetic_payload())


def test_smaller_fixture_is_available_only_through_explicit_synthetic_entry() -> None:
    adapted = runtime.adapt_synthetic_fixture(_synthetic_payload())
    assert adapted.dataset_kind == "synthetic_fixture"
    assert adapted.returns.shape == (2, 60, 6)
    payload = _synthetic_payload()
    payload["dataset_kind"] = "historical_returns"
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="only synthetic"):
        runtime.adapt_synthetic_fixture(payload)

    payload = _synthetic_payload()
    payload["returns"][0][0][0] = True
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="boolean"):
        runtime.adapt_synthetic_fixture(payload)

    payload = _synthetic_payload()
    payload["returns"][0][0][0] = "-1"
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="strictly greater"):
        runtime.adapt_synthetic_fixture(payload)


def test_common_cost_and_wealth_recurrence_is_exact_and_cost_does_not_change_weights() -> None:
    pretrade = (0.40, 0.20, 0.10, 0.10, 0.05, 0.15)
    target = runtime.ANCHORS["F2_balanced"]
    returns = (0.02, -0.01, 0.005, 0.01, -0.02, 0.001)
    cost = runtime.trading_cost_fraction(target, pretrade)
    expected_bps = sum(abs(a - b) * c for a, b, c in zip(target, pretrade, runtime.BASE_TRADE_COST_BPS))
    assert cost == pytest.approx(expected_bps / 10_000.0)
    result = runtime.apply_recurrence(target, pretrade, returns)
    gross = sum(weight * (1.0 + value) for weight, value in zip(target, returns))
    assert result.gross_factor == pytest.approx(gross)
    assert result.fund_factor == pytest.approx(gross - cost)
    assert result.fund_return == pytest.approx(gross - cost - 1.0)
    assert result.next_pretrade_weights == pytest.approx(tuple(weight * (1.0 + value) / gross for weight, value in zip(target, returns)))
    sensitivity = runtime.apply_recurrence(target, pretrade, returns, cost_multiplier=2.0)
    assert sensitivity.gross_factor == result.gross_factor
    assert sensitivity.next_pretrade_weights == result.next_pretrade_weights
    assert sensitivity.trading_cost == pytest.approx(2.0 * result.trading_cost)
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="exactly 1.0, 1.5, or 2.0"):
        runtime.apply_recurrence(target, pretrade, returns, cost_multiplier=1.25)
    sensitivities = runtime.apply_cost_sensitivities(target, pretrade, returns)
    assert tuple(sensitivities) == (1.0, 1.5, 2.0)
    assert {item.next_pretrade_weights for item in sensitivities.values()} == {result.next_pretrade_weights}
    assert sensitivities[1.5].trading_cost == pytest.approx(1.5 * result.trading_cost)


def test_static_adapter_has_no_first_trade_and_fails_turnover_breach() -> None:
    anchor = runtime.ANCHORS["F2_balanced"]
    first = runtime.static_decision("F2_balanced", anchor, "2012-09", first_origin=True)
    assert dataclasses.asdict(first) == {
        "eligible": True,
        "rebalance_required": False,
        "trade_executed": False,
        "target_weights": anchor,
        "turnover": 0.0,
        "trading_cost": 0.0,
        "failure_reason": None,
    }
    quiet = runtime.static_decision("F2_balanced", (0.46, 0.19, 0.10, 0.10, 0.05, 0.10), "2012-10")
    assert quiet.rebalance_required is False
    breach = runtime.static_decision("F2_balanced", (0.0, 0.0, 0.0, 0.0, 0.0, 1.0), "2013-01")
    assert breach.eligible is False and breach.trade_executed is False
    assert breach.failure_reason == "static_per_rebalance_turnover_breach"
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="first origin"):
        runtime.static_decision("F2_balanced", anchor, "2012-10", first_origin=True)
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="canonical"):
        runtime.static_decision("F2_balanced", anchor, "2026-08")
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="exactly 1.0, 1.5, or 2.0"):
        runtime.static_decision("F2_balanced", anchor, "2012-09", first_origin=True, cost_multiplier=1.25)


def test_static_drift_thresholds_are_strict_in_canonical_decimal_space() -> None:
    anchor = runtime.ANCHORS["F2_balanced"]
    exact = list(anchor)
    exact[4] += 0.02
    exact[5] -= 0.02
    assert runtime.static_decision("F2_balanced", exact, "2012-10").rebalance_required is False

    breach = list(anchor)
    breach[4] += 0.020000000001
    breach[5] -= 0.020000000001
    decision = runtime.static_decision("F2_balanced", breach, "2012-10")
    assert decision.rebalance_required is True and decision.trade_executed is True


def test_exact_newey_west_oas_estimator_is_deterministic_and_positive_definite() -> None:
    sample = np.zeros((60, 6), dtype=np.float64)
    sample[:, 0] = np.linspace(-0.02, 0.03, 60)
    sample[:, 1] = np.sin(np.arange(60)) * 0.005
    first = runtime.estimate_nw_oas(sample)
    second = runtime.estimate_nw_oas(sample.copy())
    assert first.observations == 60
    assert first.newey_west_lag == min(12, math.floor(4 * (60 / 100) ** (2 / 9)))
    assert np.array_equal(first.mean_mid, second.mean_mid)
    assert np.array_equal(first.mean_half_width, second.mean_half_width)
    assert np.array_equal(first.covariance, second.covariance)
    assert np.all(first.mean_half_width >= 0.005)
    assert np.linalg.eigvalsh(first.covariance)[0] > 0.0
    assert first.covariance.flags.writeable is False


def test_grid_has_3370_points_and_optimizer_decision_is_replay_deterministic() -> None:
    assert len(runtime.grid_weight_units()) == 3370
    sample = np.zeros((60, 6), dtype=np.float64)
    rng = np.random.default_rng(7)
    sample[:] = rng.normal(0.003, 0.015, size=sample.shape)
    mode = runtime.OptimizerEstimationMode.primary_expanding
    first = runtime.optimizer_decision(sample, runtime.ANCHORS["F2_balanced"], "F2_balanced", mode)
    second = runtime.optimizer_decision(sample.copy(), runtime.ANCHORS["F2_balanced"], "F2_balanced", mode)
    assert first == second
    assert first.candidates_generated == 3370
    assert first.status in {"selected_research_target", "origin_infeasible"}
    if first.weights is not None:
        assert sum(first.weight_units or ()) == 20
        assert sum(first.weights) == pytest.approx(1.0)
        assert first.turnover is not None and first.turnover <= 0.25


def test_optimizer_revalidates_raw_history_and_has_no_prior_or_cost_injection_surface() -> None:
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="primary_expanding"):
        runtime.optimizer_decision(
            np.zeros((59, 6)),
            runtime.ANCHORS["F2_balanced"],
            "F2_balanced",
            runtime.OptimizerEstimationMode.primary_expanding,
        )
    estimate = runtime.estimate_nw_oas(np.zeros((60, 6)))
    with pytest.raises((runtime.CanonicalStrategicRuntimeV5Error, TypeError)):
        runtime.optimizer_decision(
            estimate,
            runtime.ANCHORS["F2_balanced"],
            "F2_balanced",
            runtime.OptimizerEstimationMode.primary_expanding,
        )
    with pytest.raises(TypeError):
        runtime.optimizer_decision(
            np.zeros((60, 6)),
            runtime.ANCHORS["F2_balanced"],
            "F2_balanced",
            runtime.OptimizerEstimationMode.primary_expanding,
            cost_multiplier=2.0,
        )
    assert "PriorEstimate" not in runtime.__all__


def test_optimizer_estimation_modes_enforce_exact_history_lengths() -> None:
    modes = runtime.OptimizerEstimationMode
    assert tuple(item.value for item in modes) == (
        "primary_expanding",
        "fixed_36",
        "fixed_60",
        "fixed_84",
        "leave_era",
    )
    valid = ((modes.primary_expanding, 61), (modes.fixed_36, 36), (modes.fixed_60, 60), (modes.fixed_84, 84), (modes.leave_era, 36))
    for mode, length in valid:
        assert runtime.estimate_nw_oas(np.zeros((length, 6)), mode).observations == length

    invalid = ((modes.primary_expanding, 59), (modes.fixed_36, 37), (modes.fixed_60, 61), (modes.fixed_84, 83), (modes.leave_era, 35))
    for mode, length in invalid:
        with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match=mode.value):
            runtime.estimate_nw_oas(np.zeros((length, 6)), mode)
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="mode"):
        runtime.estimate_nw_oas(np.zeros((60, 6)), "primary_expanding")


def test_optimizer_fixed_36_mode_estimates_internally_at_primary_cost() -> None:
    sample = np.random.default_rng(11).normal(0.002, 0.012, size=(36, 6))
    decision = runtime.optimizer_decision(
        sample,
        runtime.ANCHORS["F2_balanced"],
        "F2_balanced",
        runtime.OptimizerEstimationMode.fixed_36,
    )
    assert decision.candidates_generated == 3370
    assert decision.status in {"selected_research_target", "origin_infeasible"}


def test_lagged_3_6_12_trend_requires_two_signals_and_moves_removed_weight_to_cash() -> None:
    anchor = runtime.ANCHORS["F2_balanced"]
    warmup = runtime.lagged_trend_decision(np.full((11, 6), -0.01), "F2_balanced")
    assert warmup.warmup is True and warmup.target_weights == anchor
    history = np.full((12, 6), -0.01)
    first = runtime.lagged_trend_decision(history, "F2_balanced", warmup.memory)
    assert first.target_weights == anchor
    second = runtime.lagged_trend_decision(history, "F2_balanced", first.memory)
    expected = tuple(weight * 0.5 for weight in anchor[:5]) + (1.0 - sum(weight * 0.5 for weight in anchor[:5]),)
    assert second.target_weights == pytest.approx(expected)
    assert second.memory.effective_states == ("half",) * 5


@pytest.mark.parametrize(
    "memory",
    (
        runtime.TrendMemory(("full",) * 5, (None,) * 5, (1, 0, 0, 0, 0)),
        runtime.TrendMemory(("full",) * 5, ("half", None, None, None, None), (0, 0, 0, 0, 0)),
        runtime.TrendMemory(("full",) * 5, ("full", None, None, None, None), (1, 0, 0, 0, 0)),
        runtime.TrendMemory(("full",) * 5, ("half", None, None, None, None), (2, 0, 0, 0, 0)),
        runtime.TrendMemory(("full",) * 5, ("bad", None, None, None, None), (1, 0, 0, 0, 0)),
        runtime.TrendMemory(("full",) * 5, ("half", None, None, None, None), (True, 0, 0, 0, 0)),
    ),
)
def test_malformed_trend_memory_fails_closed(memory: runtime.TrendMemory) -> None:
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="trend memory"):
        runtime.lagged_trend_decision(np.zeros((12, 6)), "F2_balanced", memory)


def test_nominal_metric_formulas_and_proxy_conservative_aggregation() -> None:
    returns = np.asarray([0.01] * 18 + [-0.10, -0.05], dtype=np.float64)
    turnover = np.full(20, 0.02)
    costs = np.full(20, 0.0001)
    metrics = runtime.nominal_metrics(returns, turnover, costs)
    assert metrics["pre_tax_nominal_geometric_return"] == pytest.approx(math.exp(12 / 20 * np.log1p(returns).sum()) - 1)
    assert metrics["annualized_volatility"] == pytest.approx(np.std(returns, ddof=1) * math.sqrt(12))
    assert metrics["expected_shortfall_5pct"] == pytest.approx(0.10)
    assert metrics["annualized_turnover"] == pytest.approx(0.24)
    worse = dict(metrics)
    worse["pre_tax_nominal_geometric_return"] -= 0.01
    worse["maximum_drawdown_magnitude"] += 0.02
    conservative = runtime.conservative_synthetic_metrics({"synthetic_base": metrics, "synthetic_worse": worse})
    assert conservative["pre_tax_nominal_geometric_return"] == worse["pre_tax_nominal_geometric_return"]
    assert conservative["maximum_drawdown_magnitude"] == worse["maximum_drawdown_magnitude"]


def test_fractional_expected_shortfall_formula_for_exact_167_month_path() -> None:
    returns = np.linspace(-0.12, 0.08, 167, dtype=np.float64)
    metrics = runtime.nominal_metrics(returns, np.zeros(167), np.zeros(167))
    ordered = np.sort(returns)
    q = 0.05 * 167
    m = math.floor(q)
    fraction = q - m
    expected = -(ordered[:m].sum() + fraction * ordered[m]) / q
    assert q == pytest.approx(8.35)
    assert metrics["expected_shortfall_5pct"] == pytest.approx(expected)


def test_maximum_drawdown_uses_prior_peak_and_initial_wealth() -> None:
    returns = np.asarray([0.10, -0.50] + [0.0] * 18)
    metrics = runtime.nominal_metrics(returns, np.zeros(20), np.zeros(20))
    assert metrics["maximum_drawdown_magnitude"] == pytest.approx(0.50)


def test_canonical_aggregation_requires_exact_mapping_of_all_135_variants() -> None:
    base = {
        "pre_tax_nominal_geometric_return": 0.04,
        "annualized_volatility": 0.08,
        "maximum_drawdown_magnitude": 0.15,
        "expected_shortfall_5pct": 0.03,
        "annualized_turnover": 0.20,
        "annualized_trading_cost": 0.001,
    }
    all_variants = {variant_id: dict(base) for variant_id in runtime.CANONICAL_VARIANT_IDS}
    adverse_id = runtime.CANONICAL_VARIANT_IDS[-1]
    all_variants[adverse_id]["pre_tax_nominal_geometric_return"] = 0.02
    all_variants[adverse_id]["annualized_volatility"] = 0.11
    aggregate = runtime.conservative_metrics(all_variants)
    assert aggregate["pre_tax_nominal_geometric_return"] == 0.02
    assert aggregate["annualized_volatility"] == 0.11
    all_variants.pop(adverse_id)
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="all 135"):
        runtime.conservative_metrics(all_variants)


def test_canonical_12_decimal_serialization_is_finite_fixed_and_normalizes_negative_zero() -> None:
    assert runtime.canonical_decimal_12(1.25) == "1.250000000000"
    assert runtime.canonical_decimal_12(-1e-14) == "0.000000000000"
    assert runtime.canonical_decimal_12(0.1234567890126) == "0.123456789013"
    assert runtime.canonical_decimal_12(Decimal("1.2345678901225")) == "1.234567890122"
    assert runtime.canonical_decimal_12(Decimal("1.2345678901235")) == "1.234567890124"
    assert runtime.canonical_decimal_12(Decimal("-0.0000000000005")) == "0.000000000000"
    assert runtime.canonical_decimal_12(Decimal("-0.0000000000015")) == "-0.000000000002"
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="finite"):
        runtime.canonical_decimal_12(float("nan"))
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="boolean"):
        runtime.canonical_decimal_12(True)


def test_fx_sensitivity_requires_exact_boolean() -> None:
    weights = runtime.ANCHORS["F2_balanced"]
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="Boolean"):
        runtime.trading_cost_fraction(weights, weights, fx_sensitivity=1)
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="Boolean"):
        runtime.static_decision(
            "F2_balanced", weights, "2012-09", first_origin=True,
            fx_sensitivity="yes",
        )


def test_nominal_dominance_is_within_tier_directional_and_has_no_boundary_dominance() -> None:
    base = {
        "pre_tax_nominal_geometric_return": 0.04,
        "annualized_volatility": 0.08,
        "maximum_drawdown_magnitude": 0.15,
        "expected_shortfall_5pct": 0.03,
        "annualized_turnover": 0.20,
        "annualized_trading_cost": 0.001,
    }
    better = dict(base)
    better["pre_tax_nominal_geometric_return"] += 0.001
    a = {"candidate_id": "A", "design_tier": "F2_balanced", "metrics": better}
    b = {"candidate_id": "B", "design_tier": "F2_balanced", "metrics": base}
    assert runtime.within_tier_dominates(a, b) is True
    assert runtime.within_tier_dominates(b, a) is False
    assert runtime.within_tier_dominates(b, {**b, "candidate_id": "C"}) is False
    with pytest.raises(runtime.CanonicalStrategicRuntimeV5Error, match="cross-tier"):
        runtime.within_tier_dominates(a, {**b, "design_tier": "F3_growth"})


def test_dominance_tolerances_are_inclusive_for_no_worse_and_strict_for_improvement() -> None:
    base = {
        "pre_tax_nominal_geometric_return": 0.04,
        "annualized_volatility": 0.08,
        "maximum_drawdown_magnitude": 0.15,
        "expected_shortfall_5pct": 0.03,
        "annualized_turnover": 0.20,
        "annualized_trading_cost": 0.001,
    }
    boundary = dict(base)
    boundary["pre_tax_nominal_geometric_return"] += runtime.STRICT_IMPROVEMENT_TOLERANCE
    a = {"candidate_id": "A", "design_tier": "F2_balanced", "metrics": boundary}
    b = {"candidate_id": "B", "design_tier": "F2_balanced", "metrics": base}
    assert runtime.within_tier_dominates(a, b) is False

    improved = dict(boundary)
    improved["pre_tax_nominal_geometric_return"] += 1e-12
    improved["annualized_volatility"] += runtime.COMPARISON_TOLERANCE
    assert runtime.within_tier_dominates({**a, "metrics": improved}, b) is True
    improved["annualized_volatility"] += 1e-12
    assert runtime.within_tier_dominates({**a, "metrics": improved}, b) is False


def test_active_bootstrap_seed_matches_v5_draw_contract() -> None:
    material = b"7d1c23f0d519480b2c84e692a8932b3a39841b3a16ebb4fb6d43af8d0aded848|active_return_IUT|12"
    assert runtime.active_bootstrap_seed() == int(hashlib.sha256(material).hexdigest()[:16], 16)
