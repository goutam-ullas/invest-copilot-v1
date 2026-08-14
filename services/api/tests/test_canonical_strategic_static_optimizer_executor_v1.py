from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pytest

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import canonical_strategic_static_optimizer_executor_v1 as executor


def _prior(seed: int = 11, observations: int = 60, scale: float = 0.018) -> np.ndarray:
    rng = np.random.default_rng(seed)
    common = rng.normal(0.004, scale, size=(observations, 1))
    idiosyncratic = rng.normal(0.0, scale * 0.55, size=(observations, 6))
    values = common * np.array([[1.0, -0.25, -0.1, 0.35, 0.55, 0.0]]) + idiosyncratic
    values[:, 5] *= 0.08
    return values


def _canonical_panel(fill: float = 0.0) -> runtime.AdaptedPanel:
    returns = np.full(runtime.CANONICAL_SHAPE, fill, dtype=np.float64)
    returns.setflags(write=False)
    return runtime.AdaptedPanel(
        "value_blind_canonical_panel",
        runtime.PRIVATE_PANEL_SHA256,
        runtime.CANONICAL_VARIANT_IDS,
        runtime.CANONICAL_MONTHS,
        runtime.POLICY_SLEEVES,
        returns,
    )


def _decision(
    tier: str,
    *,
    status: str = "selected_research_target",
    units: tuple[int, ...] | None = None,
) -> runtime.OptimizerDecision:
    if status == "origin_infeasible":
        return runtime.OptimizerDecision(status, runtime.GRID_CANDIDATE_COUNT, 0)
    chosen = units or tuple(int(round(value / 0.05)) for value in runtime.ANCHORS[tier])
    weights = tuple(unit * 0.05 for unit in chosen)
    return runtime.OptimizerDecision(
        status,
        runtime.GRID_CANDIDATE_COUNT,
        7,
        chosen,
        weights,
        "0.010000000000",
        0.0,
        0.0,
    )


def _assert_same_decision(left: runtime.OptimizerDecision, right: runtime.OptimizerDecision) -> None:
    assert left.status == right.status
    assert left.candidates_generated == right.candidates_generated
    assert left.feasible_candidates == right.feasible_candidates
    assert left.weight_units == right.weight_units
    assert left.weights == right.weights
    assert left.objective == right.objective
    assert left.turnover == right.turnover
    assert left.trading_cost == right.trading_cost


def test_frozen_universe_and_chronology() -> None:
    assert len(executor.ORIGINS) == 167
    assert executor.ORIGINS[0] == "2012-09"
    assert executor.ORIGINS[-1] == "2026-07"
    assert executor.CANDIDATE_IDS == (
        "static__F1_defensive",
        "static__F2_balanced",
        "static__F3_growth",
        "static__F4_aggressive",
        "static__F5_maximum_liquid_growth",
        "optimizer__F1_defensive",
        "optimizer__F2_balanced",
        "optimizer__F3_growth",
        "optimizer__F4_aggressive",
        "optimizer__F5_maximum_liquid_growth",
    )
    assert executor.EXPECTED_PATH_RECORDS == 1350


@pytest.mark.parametrize("seed,scale", [(3, 0.007), (9, 0.018), (21, 0.035)])
def test_shared_optimizer_is_exactly_equivalent_to_five_runtime_calls(seed: int, scale: float) -> None:
    prior = _prior(seed=seed, scale=scale)
    pretrade = {tier: runtime.ANCHORS[tier] for tier in executor.DESIGN_TIERS}
    shared = executor.shared_optimizer_decisions(prior, pretrade)
    assert tuple(shared) == executor.DESIGN_TIERS
    for tier in executor.DESIGN_TIERS:
        separate = runtime.optimizer_decision(
            prior,
            pretrade[tier],
            tier,
            runtime.OptimizerEstimationMode.primary_expanding,
        )
        _assert_same_decision(shared[tier], separate)


def test_shared_optimizer_equivalence_with_turnover_boundary_pretrades() -> None:
    prior = _prior(seed=44, scale=0.014)
    pretrade = {
        "F1_defensive": (0.10, 0.50, 0.10, 0.05, 0.00, 0.25),
        "F2_balanced": (0.70, 0.00, 0.00, 0.05, 0.00, 0.25),
        "F3_growth": (0.45, 0.25, 0.10, 0.05, 0.05, 0.10),
        "F4_aggressive": (0.80, 0.00, 0.00, 0.05, 0.05, 0.10),
        "F5_maximum_liquid_growth": (0.80, 0.00, 0.00, 0.00, 0.00, 0.20),
    }
    shared = executor.shared_optimizer_decisions(prior, pretrade)
    for tier in executor.DESIGN_TIERS:
        _assert_same_decision(
            shared[tier],
            runtime.optimizer_decision(
                prior, pretrade[tier], tier, runtime.OptimizerEstimationMode.primary_expanding
            ),
        )


def test_shared_optimizer_preserves_infeasible_decision_shape() -> None:
    prior = _prior(seed=7, scale=0.00001)
    pretrade = {tier: runtime.ANCHORS[tier] for tier in executor.DESIGN_TIERS}
    shared = executor.shared_optimizer_decisions(prior, pretrade)
    for tier in executor.DESIGN_TIERS:
        separate = runtime.optimizer_decision(
            prior, pretrade[tier], tier, runtime.OptimizerEstimationMode.primary_expanding
        )
        _assert_same_decision(shared[tier], separate)
    assert any(decision.status == "origin_infeasible" for decision in shared.values())


def test_shared_optimizer_rejects_reordered_or_unknown_tiers() -> None:
    prior = _prior()
    with pytest.raises(executor.CanonicalStrategicStaticOptimizerExecutorV1Error):
        executor.shared_optimizer_decisions(
            prior,
            {"F2_balanced": runtime.ANCHORS["F2_balanced"], "F1_defensive": runtime.ANCHORS["F1_defensive"]},
        )
    with pytest.raises(executor.CanonicalStrategicStaticOptimizerExecutorV1Error):
        executor.shared_optimizer_decisions(prior, {"F0": runtime.ANCHORS["F1_defensive"]})


def test_shared_grid_uses_exclusive_lower_and_inclusive_upper_risk_boundaries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def decision_at(units: tuple[int, ...], diagonal: float) -> runtime.OptimizerDecision:
        weights = tuple(unit * 0.05 for unit in units)
        monkeypatch.setattr(runtime, "grid_weight_units", lambda: (units,))
        monkeypatch.setattr(
            executor,
            "_GRID_DECIMAL_WEIGHTS",
            (tuple(Decimal(unit) * runtime.GRID_STEP for unit in units),),
        )
        estimate = SimpleNamespace(
            mean_mid=np.full(6, 0.02, dtype=np.float64),
            mean_half_width=np.full(6, 0.005, dtype=np.float64),
            covariance=np.eye(6, dtype=np.float64) * diagonal,
        )
        return executor._shared_optimizer_decisions_from_estimate(
            estimate, {"F2_balanced": weights}
        )["F2_balanced"]

    # 1.25 * 0.0125 * (144 * 0.05^2) == 0.075^2 exactly.
    lower = decision_at((2, 10, 0, 0, 2, 6), 0.0125)
    # 1.25 * 0.025 * (128 * 0.05^2) == 0.10^2 exactly.
    upper = decision_at((2, 10, 0, 2, 2, 4), 0.025)
    assert lower.status == "origin_infeasible"
    assert upper.status == "selected_research_target"


def test_shared_grid_uses_lower_turnover_then_lexicographic_tie_break(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lexicographic_first = (4, 5, 2, 1, 2, 6)
    lexicographic_second = (5, 4, 2, 1, 2, 6)
    units = (lexicographic_second, lexicographic_first)
    monkeypatch.setattr(runtime, "grid_weight_units", lambda: units)
    monkeypatch.setattr(
        executor,
        "_GRID_DECIMAL_WEIGHTS",
        tuple(
            tuple(Decimal(unit) * runtime.GRID_STEP for unit in candidate)
            for candidate in units
        ),
    )
    estimate = SimpleNamespace(
        mean_mid=np.full(6, 0.02, dtype=np.float64),
        mean_half_width=np.full(6, 0.005, dtype=np.float64),
        covariance=np.eye(6, dtype=np.float64) * 0.001,
    )
    symmetric_pretrade = (0.225, 0.225, 0.10, 0.05, 0.10, 0.30)
    decision = executor._shared_optimizer_decisions_from_estimate(
        estimate, {"F1_defensive": symmetric_pretrade}
    )["F1_defensive"]
    assert decision.status == "selected_research_target"
    assert decision.weight_units == lexicographic_first
    assert decision.feasible_candidates == 2
    assert runtime.canonical_decimal_12(decision.trading_cost) == runtime.canonical_decimal_12(
        runtime.trading_cost_fraction(
            decision.weights, symmetric_pretrade, cost_multiplier=1.0, fx_sensitivity=False
        )
    )


def test_static_path_uses_only_prior_state_and_exact_origin_return(monkeypatch: pytest.MonkeyPatch) -> None:
    panel = _canonical_panel()
    calls: list[tuple[str, bool, float]] = []
    original = runtime.apply_recurrence

    def capture(target, pretrade, origin_returns, **kwargs):
        calls.append((executor.ORIGINS[len(calls)], len(calls) == 0, float(origin_returns[0])))
        return original(target, pretrade, origin_returns, **kwargs)

    monkeypatch.setattr(runtime, "apply_recurrence", capture)
    record = executor._execute_static_path(panel, 0, "F2_balanced")
    assert record["completed_origin_count"] == 167
    assert calls[0] == ("2012-09", True, 0.0)
    assert calls[-1] == ("2026-07", False, 0.0)


def test_optimizer_uses_expanding_prior_strictly_before_each_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    panel = _canonical_panel()
    prior_lengths: list[int] = []

    def selected(prior, pretrade):
        prior_lengths.append(len(prior))
        return {tier: _decision(tier) for tier in pretrade}

    monkeypatch.setattr(executor, "shared_optimizer_decisions", selected)
    records = executor._execute_optimizer_variant_paths(panel, 0)
    assert prior_lengths == list(range(60, 227))
    assert all(record["completed_origin_count"] == 167 for record in records.values())


def test_optimizer_infeasibility_terminates_only_that_tier_without_continuation(monkeypatch: pytest.MonkeyPatch) -> None:
    panel = _canonical_panel()
    calls = 0

    def decisions(prior, pretrade):
        nonlocal calls
        calls += 1
        output = {tier: _decision(tier) for tier in pretrade}
        if calls == 3 and "F3_growth" in output:
            output["F3_growth"] = _decision("F3_growth", status="origin_infeasible")
        return output

    monkeypatch.setattr(executor, "shared_optimizer_decisions", decisions)
    records = executor._execute_optimizer_variant_paths(panel, 0)
    failed = records["F3_growth"]
    assert failed["completed_origin_count"] == 2
    assert failed["failure_origin"] == "2012-11"
    assert failed["failure_reason"] == "optimizer_origin_infeasible"
    assert all(len(failed[key]) == 2 for key in (
        "target_weights", "fund_returns", "turnovers", "trading_costs",
        "target_weight_units", "objectives", "feasible_candidates",
    ))
    assert records["F2_balanced"]["completed_origin_count"] == 167


def test_unknown_optimizer_status_is_whole_run_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    panel = _canonical_panel()

    def decisions(prior, pretrade):
        return {
            tier: replace(_decision(tier), status="unexpected") if tier == "F1_defensive" else _decision(tier)
            for tier in pretrade
        }

    monkeypatch.setattr(executor, "shared_optimizer_decisions", decisions)
    with pytest.raises(executor.CanonicalStrategicStaticOptimizerExecutorV1Error):
        executor._execute_optimizer_variant_paths(panel, 0)


def test_execute_emits_candidate_outer_variant_inner_order(monkeypatch: pytest.MonkeyPatch) -> None:
    panel = _canonical_panel()

    def static_path(panel, variant_index, tier):
        record = executor._empty_path_record(
            f"static__{tier}", "static_anchor", tier, panel.variant_ids[variant_index]
        )
        record["failure_origin"] = executor.ORIGINS[0]
        record["failure_reason"] = "static_per_rebalance_turnover_breach"
        return record

    def optimizer_paths(panel, variant_index):
        output = {}
        for tier in executor.DESIGN_TIERS:
            record = executor._empty_path_record(
                f"optimizer__{tier}", "robust_optimizer", tier, panel.variant_ids[variant_index]
            )
            record["failure_origin"] = executor.ORIGINS[0]
            record["failure_reason"] = "optimizer_origin_infeasible"
            output[tier] = record
        return output

    monkeypatch.setattr(executor, "_execute_static_path", static_path)
    monkeypatch.setattr(executor, "_execute_optimizer_variant_paths", optimizer_paths)
    ledger = executor.execute_static_optimizer(panel)
    identities = [(record["candidate_id"], record["variant_id"]) for record in ledger.path_records]
    expected = [
        (candidate, variant)
        for candidate in executor.CANDIDATE_IDS
        for variant in runtime.CANONICAL_VARIANT_IDS
    ]
    assert identities == expected


def test_build_manifest_rejects_synthetic_or_mutable_panel() -> None:
    canonical = _canonical_panel()
    with pytest.raises(executor.CanonicalStrategicStaticOptimizerExecutorV1Error):
        executor.build_manifest(replace(canonical, dataset_kind="synthetic_fixture"))
    mutable = np.zeros(runtime.CANONICAL_SHAPE, dtype=np.float64)
    with pytest.raises(executor.CanonicalStrategicStaticOptimizerExecutorV1Error):
        executor.build_manifest(replace(canonical, returns=mutable))


def test_path_validator_accepts_exact_optimizer_boundary_units() -> None:
    record = executor._empty_path_record(
        "optimizer__F1_defensive", "robust_optimizer", "F1_defensive", runtime.CANONICAL_VARIANT_IDS[0]
    )
    units = runtime.grid_weight_units()[0]
    executor._append_completed_origin(
        record,
        tuple(unit * 0.05 for unit in units),
        0.0,
        0.25,
        0.0001,
        weight_units=units,
        objective="0.000000000000",
        feasible_candidates=1,
    )
    record["failure_origin"] = executor.ORIGINS[1]
    record["failure_reason"] = "optimizer_origin_infeasible"
    executor._validate_path_record(
        record, "optimizer__F1_defensive", runtime.CANONICAL_VARIANT_IDS[0]
    )


def test_path_validator_accepts_one_unit_of_last_decimal_weight_sum_tolerance() -> None:
    record = executor._empty_path_record(
        "static__F1_defensive", "static_anchor", "F1_defensive", runtime.CANONICAL_VARIANT_IDS[0]
    )
    executor._append_completed_origin(
        record,
        (0.249999999999, 0.30, 0.15, 0.10, 0.05, 0.15),
        0.0,
        0.0,
        0.0,
    )
    record["failure_origin"] = executor.ORIGINS[1]
    record["failure_reason"] = "static_per_rebalance_turnover_breach"
    executor._validate_path_record(
        record, "static__F1_defensive", runtime.CANONICAL_VARIANT_IDS[0]
    )


@pytest.mark.parametrize(
    "mutation",
    [
        "noncanonical_decimal",
        "wrong_failure_origin",
        "unit_weight_mismatch",
        "extra_key",
        "boolean_feasible_count",
    ],
)
def test_path_validator_fails_closed_on_ledger_corruption(mutation: str) -> None:
    record = executor._empty_path_record(
        "optimizer__F1_defensive", "robust_optimizer", "F1_defensive", runtime.CANONICAL_VARIANT_IDS[0]
    )
    units = runtime.grid_weight_units()[0]
    executor._append_completed_origin(
        record,
        tuple(unit * 0.05 for unit in units),
        0.0,
        0.0,
        0.0,
        weight_units=units,
        objective="0.000000000000",
        feasible_candidates=1,
    )
    record["failure_origin"] = executor.ORIGINS[1]
    record["failure_reason"] = "optimizer_origin_infeasible"
    if mutation == "noncanonical_decimal":
        record["fund_returns"][0] = "0.0"
    elif mutation == "wrong_failure_origin":
        record["failure_origin"] = executor.ORIGINS[2]
    elif mutation == "unit_weight_mismatch":
        record["target_weights"][0][0] = "0.999999999999"
    elif mutation == "extra_key":
        record["status"] = "complete"
    else:
        record["feasible_candidates"][0] = True
    with pytest.raises(executor.CanonicalStrategicStaticOptimizerExecutorV1Error):
        executor._validate_path_record(
            record, "optimizer__F1_defensive", runtime.CANONICAL_VARIANT_IDS[0]
        )


def test_canonical_serialization_has_sorted_ascii_jsonl_and_terminal_lf(monkeypatch: pytest.MonkeyPatch) -> None:
    panel = _canonical_panel()
    monkeypatch.setattr(executor, "validate_ledger", lambda ledger: None)
    ledger = executor.StaticOptimizerLedger(executor.build_manifest(panel), tuple())
    raw = executor.canonical_ledger_bytes(ledger)
    assert raw.endswith(b"\n") and b"\r" not in raw
    assert raw.startswith(b'{"artifact":"canonical_strategic_static_optimizer_primary_ledger_v1_manifest"')
    assert raw.decode("ascii")


def test_canonical_parser_round_trips_without_strategy_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    panel = _canonical_panel()
    ledger = executor.StaticOptimizerLedger(executor.build_manifest(panel), tuple())
    monkeypatch.setattr(executor, "EXPECTED_PATH_RECORDS", 0)
    monkeypatch.setattr(executor, "validate_ledger", lambda value: None)
    raw = executor.canonical_ledger_bytes(ledger)
    monkeypatch.setattr(executor, "execute_static_optimizer", lambda *_args: pytest.fail("must not execute"))
    assert executor.parse_canonical_ledger_bytes(raw) == ledger
    with pytest.raises(executor.CanonicalStrategicStaticOptimizerExecutorV1Error, match="serialization"):
        executor.parse_canonical_ledger_bytes(raw.replace(b'"artifact":', b'"artifact" :', 1))


def test_manifest_values_are_exact() -> None:
    manifest = executor.build_manifest(_canonical_panel())
    assert set(manifest) == executor._MANIFEST_KEYS
    assert manifest["origins"] == list(executor.ORIGINS)
    assert manifest["variant_ids"] == list(runtime.CANONICAL_VARIANT_IDS)
    assert manifest["candidate_ids"] == list(executor.CANDIDATE_IDS)
    assert manifest["input_hashes"] == {
        "lineage_sha256": runtime.PRIVATE_LINEAGE_SHA256,
        "panel_sha256": runtime.PRIVATE_PANEL_SHA256,
    }
