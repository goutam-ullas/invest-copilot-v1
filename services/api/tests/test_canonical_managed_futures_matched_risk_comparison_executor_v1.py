from __future__ import annotations

from copy import deepcopy

import numpy as np
import pytest

from app.fund_policy import canonical_managed_futures_matched_risk_comparison_executor_v1 as subject
from app.fund_policy import canonical_strategic_runtime_v5 as runtime


def _identity() -> subject.ComparisonIdentity:
    hashes = {
        "static_ledger_sha256": "1" * 64,
        "proxy_ledger_sha256": "2" * 64,
        "panel_sha256": "3" * 64,
        "lineage_sha256": "4" * 64,
    }
    return subject.ComparisonIdentity("5" * 64, "6" * 64, "7" * 64, hashes)


def _state(*, return_difference=0.0, drawdown=0.04, es_valid=True, es_improvement=0.2, mismatch=0.001):
    full = {
        "base_annualized_return": 0.04, "mixed_annualized_return": 0.04 + return_difference,
        "return_difference": return_difference, "base_annualized_volatility": 0.1,
        "mixed_annualized_volatility": 0.1 + mismatch, "base_maximum_drawdown": 0.2,
        "mixed_maximum_drawdown": 0.2 - drawdown, "drawdown_improvement": drawdown,
        "base_expected_shortfall": 0.05, "mixed_expected_shortfall": 0.04,
        "expected_shortfall_valid": es_valid,
        "expected_shortfall_relative_improvement": es_improvement if es_valid else None,
        "base_recovery_months": 12, "mixed_recovery_months": 10,
    }
    folds = tuple({
        "fold_id": fold_id, "start": bounds[0], "end": bounds[1],
        "base_annualized_return": 0.04, "mixed_annualized_return": 0.04,
        "return_difference": 0.0, "base_maximum_drawdown": 0.2,
        "mixed_maximum_drawdown": 0.16, "drawdown_improvement": 0.04,
        "base_expected_shortfall": 0.05, "mixed_expected_shortfall": 0.04,
        "expected_shortfall_valid": True,
        "expected_shortfall_relative_improvement": 0.2, "fold_pass": True,
    } for fold_id, bounds in subject.FOLDS.items())
    return {
        "full": full,
        "folds": folds,
        "concentration": {
            "fold_downside_reductions": {key: 0.01 for key in subject.FOLDS},
            "total_downside_reduction": 0.03, "maximum_fold_share": 1.0 / 3.0,
            "concentration_pass": True,
        },
        "turnover": {
            "base_turnover": 0.1, "base_cost": 0.001, "trend_turnover": 0.2,
            "trend_cost": 0.002, "overlay_turnover": 0.03, "overlay_cost": 0.00003,
        },
        "risk": {
            "base_scaled_annualized_volatility": 0.1,
            "mixed_scaled_annualized_volatility": 0.1 + mismatch,
            "absolute_volatility_mismatch": mismatch, "risk_match": mismatch <= 0.005,
        },
    }


@pytest.fixture(scope="module")
def fast_ledger():
    patch = pytest.MonkeyPatch()
    static_map = {(base, variant): object() for base in subject.BASE_CANDIDATE_IDS for variant in runtime.CANONICAL_VARIANT_IDS}
    proxy_map = {(trend, variant): object() for trend in subject.TREND_CANDIDATE_IDS for variant in runtime.CANONICAL_VARIANT_IDS}
    patch.setattr(subject, "_source_paths", lambda *_args: (static_map, proxy_map))
    patch.setattr(subject, "_path_state", lambda *_args: _state())
    try:
        ledger = subject.execute_matched_risk_comparison(object(), object(), object(), _identity())
    finally:
        patch.undo()
    return ledger


def test_exact_21870_162_order_terminal_and_canonical_roundtrip(fast_ledger):
    assert len(fast_ledger.path_records) == 21870
    assert len(fast_ledger.aggregate_records) == 162
    first = fast_ledger.path_records[0]
    last = fast_ledger.path_records[-1]
    assert (first["base_candidate_id"], first["trend_candidate_id"], first["overlay_weight"], first["variant_id"]) == (
        subject.BASE_CANDIDATE_IDS[0], subject.TREND_CANDIDATE_IDS[0], "0.025000000000", runtime.CANONICAL_VARIANT_IDS[0],
    )
    assert (last["base_candidate_id"], last["trend_candidate_id"], last["overlay_weight"], last["variant_id"]) == (
        subject.BASE_CANDIDATE_IDS[-1], subject.TREND_CANDIDATE_IDS[-1], "0.100000000000", runtime.CANONICAL_VARIANT_IDS[-1],
    )
    assert fast_ledger.terminal_record["mechanism_priority_disposition"] == "mechanism_priority_positive"
    raw = subject.canonical_ledger_bytes(fast_ledger, _identity())
    assert len(raw.splitlines()) == 22034 and raw.endswith(b"\n") and b"\r" not in raw
    assert subject.canonical_ledger_bytes(subject.parse_canonical_ledger_bytes(raw, _identity()), _identity()) == raw


def test_binary64_decisions_precede_rounded_aggregate_serialization():
    states = [_state(return_difference=-0.0050000000004) for _ in range(135)]
    aggregate = subject._aggregate_state(
        "static__F2_balanced", subject.PRIMARY_TREND, "0.050000000000", states,
    )
    rendered = subject._render_aggregate(aggregate)
    assert rendered["conservative_return_difference"] == "-0.005000000000"
    assert aggregate["per_base_pass"] is False


def test_sensitivity_role_and_es_nullability_are_exact():
    states = [_state(es_valid=False, es_improvement=None) for _ in range(135)]
    sensitivity = subject._aggregate_state(
        "static__F2_balanced", "trend__12_1__cost_25", "0.050000000000", states,
    )
    assert sensitivity["conservative_expected_shortfall_valid"] is False
    assert sensitivity["conservative_expected_shortfall_improvement"] is None
    assert sensitivity["sensitivity_pass"] is False
    descriptive = subject._aggregate_state(
        "static__F1_defensive", "trend__12_1__cost_25", "0.050000000000", states,
    )
    assert descriptive["per_base_pass"] is None and descriptive["sensitivity_pass"] is None


def test_metric_edges_operation_order_folds_concentration_and_recovery():
    base = (0.02, -0.10, 0.03, -0.02, 0.01) * 10
    mixed = (0.015, -0.05, 0.02, -0.01, 0.008) * 10
    metrics = subject._return_metrics(base, mixed, recovery=True)
    wealth = 1.0
    for value in base:
        wealth = wealth * (1.0 + value)
    assert metrics["base_annualized_return"] == pytest.approx(wealth ** (12.0 / len(base)) - 1.0)
    assert metrics["base_recovery_months"] >= 0
    positive_only = subject._return_metrics((0.01,) * 12, (0.02,) * 12, recovery=False)
    assert positive_only["expected_shortfall_valid"] is False
    assert positive_only["expected_shortfall_relative_improvement"] is None


def test_exact_overlay_recurrence_and_cash_binding_only_affects_scaler():
    cycle = tuple(runtime.canonical_decimal_12(0.004 + ((index % 7) - 3) * 0.001) for index in range(167))
    trend = tuple(runtime.canonical_decimal_12(0.003 + ((index % 5) - 2) * 0.0015) for index in range(167))
    base_record = {"fund_returns": list(cycle), "turnovers": ["0.010000000000"] * 167, "trading_costs": ["0.000100000000"] * 167}
    trend_record = {"net_returns": list(trend), "turnovers": ["0.020000000000"] * 167, "trading_costs": ["0.000200000000"] * 167}
    returns = np.zeros((1, 227, 6), dtype=np.float64)
    returns[0, :, 5] = 0.001 + np.arange(227) % 3 * 0.0001
    panel = runtime.AdaptedPanel("synthetic_fixture", "synthetic", ("v",), runtime.CANONICAL_MONTHS, runtime.POLICY_SLEEVES, returns)
    state = subject._path_state(base_record, trend_record, panel, 0, 0.05, "F2_balanced")
    first_d = ((1.0 - 0.05) * (1.0 + float(cycle[0]))) + (0.05 * (1.0 + float(trend[0])))
    first_mixed = ((1.0 - (0.05 * (10.0 / 10000.0))) * first_d) - 1.0
    manual = [first_mixed]
    drift = (0.05 * (1.0 + float(trend[0]))) / first_d
    for base_value, trend_value in zip(cycle[1:], trend[1:]):
        denominator = ((1.0 - 0.05) * (1.0 + float(base_value))) + (0.05 * (1.0 + float(trend_value)))
        cost = abs(0.05 - drift) * (10.0 / 10000.0)
        manual.append(((1.0 - cost) * denominator) - 1.0)
        drift = (0.05 * (1.0 + float(trend_value))) / denominator
    assert state["full"]["mixed_annualized_return"] == subject._geometric_return(manual[36:])
    changed = returns.copy()
    changed[0, 96:, 5] += 0.02
    changed_panel = runtime.AdaptedPanel("synthetic_fixture", "synthetic", ("v",), runtime.CANONICAL_MONTHS, runtime.POLICY_SLEEVES, changed)
    changed_state = subject._path_state(base_record, trend_record, changed_panel, 0, 0.05, "F2_balanced")
    assert changed_state["full"] == state["full"]
    assert changed_state["risk"] != state["risk"]


def test_closed_schemas_role_placement_and_reordering_fail(fast_ledger):
    path = deepcopy(fast_ledger.path_records[0])
    path["unknown"] = None
    bad = subject.MatchedRiskComparisonLedgerV1(fast_ledger.manifest, (path, *fast_ledger.path_records[1:]), fast_ledger.aggregate_records, fast_ledger.terminal_record)
    with pytest.raises(subject.CanonicalManagedFuturesMatchedRiskComparisonV1Error, match="path schema"):
        subject.validate_compact_ledger(bad, _identity())
    aggregate = deepcopy(fast_ledger.aggregate_records[0])
    aggregate["per_base_pass"] = True
    bad = subject.MatchedRiskComparisonLedgerV1(fast_ledger.manifest, fast_ledger.path_records, (aggregate, *fast_ledger.aggregate_records[1:]), fast_ledger.terminal_record)
    with pytest.raises(subject.CanonicalManagedFuturesMatchedRiskComparisonV1Error, match="per-base role"):
        subject.validate_compact_ledger(bad, _identity())
    reordered = subject.MatchedRiskComparisonLedgerV1(fast_ledger.manifest, (fast_ledger.path_records[1], fast_ledger.path_records[0], *fast_ledger.path_records[2:]), fast_ledger.aggregate_records, fast_ledger.terminal_record)
    with pytest.raises(subject.CanonicalManagedFuturesMatchedRiskComparisonV1Error, match="order"):
        subject.validate_compact_ledger(reordered, _identity())


def test_source_recomputed_validator_rejects_compact_value_attack(fast_ledger, monkeypatch):
    expected_raw = subject.canonical_ledger_bytes(fast_ledger, _identity())
    attacked_paths = list(deepcopy(fast_ledger.path_records))
    attacked_paths[0]["full_window_metrics"]["return_difference"] = "0.123000000000"
    attacked = subject.MatchedRiskComparisonLedgerV1(fast_ledger.manifest, tuple(attacked_paths), fast_ledger.aggregate_records, fast_ledger.terminal_record)
    attacked_raw = subject.canonical_ledger_bytes(attacked, _identity())
    monkeypatch.setattr(subject, "execute_matched_risk_comparison", lambda *_args: fast_ledger)
    with pytest.raises(subject.CanonicalManagedFuturesMatchedRiskComparisonV1Error, match="source recomputation"):
        subject.validate_ledger_against_sources(object(), object(), object(), attacked_raw, _identity())
    assert subject.validate_ledger_against_sources(object(), object(), object(), expected_raw, _identity()).terminal_record == fast_ledger.terminal_record


def test_compact_validator_does_not_reinterpret_rounded_concentration_threshold(fast_ledger):
    paths = list(deepcopy(fast_ledger.path_records))
    paths[0]["concentration_metrics"]["total_downside_reduction"] = "0.000000000000"
    paths[0]["concentration_metrics"]["maximum_fold_share"] = "0.500000000000"
    paths[0]["concentration_metrics"]["concentration_pass"] = True
    ledger = subject.MatchedRiskComparisonLedgerV1(
        fast_ledger.manifest,
        tuple(paths),
        fast_ledger.aggregate_records,
        fast_ledger.terminal_record,
    )
    subject.validate_compact_ledger(ledger, _identity())
