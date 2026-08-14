"""Deterministic ledger-only recovery and stress completion for strategic candidates."""

from __future__ import annotations

from decimal import Decimal
import math
from typing import Any, Mapping, Sequence

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import canonical_strategic_static_optimizer_executor_v2 as ledger_api


SCENARIO_IDS = (
    "global_equity_crash",
    "inflation_rate_shock",
    "stagflation",
    "liquidity_crisis",
)
EXPECTED_SHOCKS = {
    "global_equity_crash": (-0.4, 0.08, 0.04, 0.0, -0.2, 0.0),
    "inflation_rate_shock": (-0.2, -0.15, -0.08, 0.1, 0.2, 0.0),
    "stagflation": (-0.25, -0.12, 0.0, 0.12, 0.2, 0.0),
    "liquidity_crisis": (-0.35, 0.05, -0.05, -0.05, -0.2, 0.0),
}
MAXIMUM_CANDIDATE_LOSS = -0.2
WINDOWS = {
    "pandemic": ("2020-02", "2020-04"),
    "inflation_rate_shock": ("2021-01", "2022-10"),
}


class StrategicRiskCompletionError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicRiskCompletionError(message)


def _floats(values: Sequence[str]) -> list[float]:
    _require(all(type(value) is str for value in values), "numeric path value differs")
    parsed = [float(Decimal(value)) for value in values]
    _require(all(math.isfinite(value) for value in parsed), "numeric path value differs")
    return parsed


def recovery_diagnostic(returns: Sequence[float]) -> dict[str, int | bool]:
    _require(bool(returns), "recovery path is empty")
    wealth = 1.0
    peak = 1.0
    underwater_start: int | None = None
    longest = 0
    for month, value in enumerate(returns, start=1):
        _require(math.isfinite(value) and value > -1, "recovery return differs")
        wealth *= 1 + value
        if wealth >= peak:
            if underwater_start is not None:
                longest = max(longest, month - underwater_start)
                underwater_start = None
            peak = wealth
        elif underwater_start is None:
            underwater_start = month - 1
    terminal_months = 0 if underwater_start is None else len(returns) - underwater_start
    return {
        "longest_recovery_months": max(longest, terminal_months),
        "terminal_censored": underwater_start is not None,
        "terminal_underwater_months": terminal_months,
    }


def validate_stress_contract(contract: Mapping[str, Any], sleeve_order: Sequence[str]) -> tuple[dict[str, list[float]], float]:
    _require(
        isinstance(contract, Mapping)
        and contract.get("method") == "fixed_linear_prior_shocks_not_empirically_calibrated"
        and contract.get("interpretation") == "governance_survival_screen_not_probability_forecast_or_scenario_calibration",
        "stress contract identity differs",
    )
    scenarios = contract.get("scenarios")
    _require(isinstance(scenarios, Mapping) and set(scenarios) == set(SCENARIO_IDS), "stress scenario set differs")
    vectors: dict[str, list[float]] = {}
    for scenario_id in SCENARIO_IDS:
        shock = scenarios[scenario_id]
        _require(isinstance(shock, Mapping) and set(shock) == set(sleeve_order), "stress sleeve set differs")
        vector = [shock[sleeve] for sleeve in sleeve_order]
        _require(all(not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(float(value)) for value in vector), "stress shock differs")
        parsed = [float(value) for value in vector]
        expected_by_sleeve = dict(zip(runtime.POLICY_SLEEVES, EXPECTED_SHOCKS[scenario_id], strict=True))
        _require(parsed == [expected_by_sleeve[sleeve] for sleeve in sleeve_order], "stress shock differs from frozen contract")
        vectors[scenario_id] = parsed
    threshold = contract.get("maximum_candidate_loss")
    _require(not isinstance(threshold, bool) and isinstance(threshold, (int, float)) and float(threshold) == MAXIMUM_CANDIDATE_LOSS, "stress threshold differs")
    return vectors, float(threshold)


def analyze_candidate(
    candidate_id: str,
    origins: Sequence[str],
    paths: Sequence[Mapping[str, Any]],
    sleeve_order: Sequence[str],
    stress_contract: Mapping[str, Any],
) -> dict[str, Any]:
    _require(bool(candidate_id) and len(paths) == runtime.CANONICAL_VARIANT_COUNT, "candidate path set differs")
    vectors, threshold = validate_stress_contract(stress_contract, sleeve_order)
    recovery_rows = []
    stress_rows: dict[str, list[dict[str, Any]]] = {scenario_id: [] for scenario_id in SCENARIO_IDS}
    window_rows: dict[str, list[float]] = {window_id: [] for window_id in WINDOWS}
    for path in paths:
        _require(path.get("completed_origin_count") == len(origins), "candidate path is incomplete")
        returns = _floats(path["fund_returns"])
        weights = path["target_weights"]
        _require(len(returns) == len(origins) and len(weights) == len(origins), "candidate path length differs")
        recovery_rows.append(recovery_diagnostic(returns))
        for scenario_id, vector in vectors.items():
            values = []
            for origin, raw_weights in zip(origins, weights, strict=True):
                parsed_weights = _floats(raw_weights)
                _require(len(parsed_weights) == len(sleeve_order), "target-weight dimension differs")
                values.append((origin, sum(weight * shock for weight, shock in zip(parsed_weights, vector, strict=True))))
            worst_origin, worst_return = min(values, key=lambda item: (item[1], item[0]))
            stress_rows[scenario_id].append({
                "latest_target_return": values[-1][1],
                "worst_historical_target_return": worst_return,
                "worst_historical_target_origin": worst_origin,
            })
        for window_id, (start, end) in WINDOWS.items():
            selected = [value for origin, value in zip(origins, returns, strict=True) if start <= origin[:7] <= end]
            _require(bool(selected), "historical window is absent")
            compounded = math.prod(1 + value for value in selected) - 1
            _require(math.isfinite(compounded), "historical window outcome differs")
            window_rows[window_id].append(compounded)
    recovery_values = [row["longest_recovery_months"] for row in recovery_rows]
    terminal_values = [row["terminal_underwater_months"] for row in recovery_rows]
    stresses = {}
    for scenario_id, rows in stress_rows.items():
        worst = min(row["worst_historical_target_return"] for row in rows)
        stresses[scenario_id] = {
            "worst_historical_target_return": {"lower": worst, "upper": max(row["worst_historical_target_return"] for row in rows)},
            "latest_target_return": {"lower": min(row["latest_target_return"] for row in rows), "upper": max(row["latest_target_return"] for row in rows)},
            "earliest_origin_at_candidate_worst": min(row["worst_historical_target_origin"] for row in rows if row["worst_historical_target_return"] == worst),
            "survives_maximum_candidate_loss_threshold": worst >= threshold,
        }
    return {
        "candidate_id": candidate_id,
        "variant_count": len(paths),
        "recovery": {
            "longest_recovery_months": {"lower": min(recovery_values), "upper": max(recovery_values)},
            "terminal_censored_variant_count": sum(bool(row["terminal_censored"]) for row in recovery_rows),
            "terminal_underwater_months": {"lower": min(terminal_values), "upper": max(terminal_values)},
        },
        "fixed_stresses": stresses,
        "historical_windows": {
            window_id: {"start": WINDOWS[window_id][0], "end": WINDOWS[window_id][1], "compounded_return": {"lower": min(values), "upper": max(values)}}
            for window_id, values in window_rows.items()
        },
    }


def build_risk_completion(ledger: ledger_api.StaticOptimizerLedgerV2, stress_contract: Mapping[str, Any]) -> dict[str, Any]:
    ledger_api.validate_ledger(ledger)
    candidates = []
    ineligible = []
    for candidate_index, candidate_id in enumerate(ledger_api.CANDIDATE_IDS):
        start = candidate_index * runtime.CANONICAL_VARIANT_COUNT
        paths = ledger.path_records[start:start + runtime.CANONICAL_VARIANT_COUNT]
        if any(path["completed_origin_count"] != len(ledger_api.ORIGINS) for path in paths):
            ineligible.append({"candidate_id": candidate_id, "reason": "incomplete_variant_paths"})
            continue
        candidates.append(analyze_candidate(candidate_id, ledger_api.ORIGINS, paths, ledger.manifest["sleeve_order"], stress_contract))
    _require(bool(candidates), "eligible candidate universe is empty")
    return {
        "schema_version": "1.0",
        "status": "research_only_d1a_deterministic",
        "candidate_results": candidates,
        "ineligible_candidates": ineligible,
        "limitations": [
            "D1B_conditional_bootstrap_not_yet_completed",
            "no_forward_probability_or_failure_probability",
            "fixed_stresses_are_not_forecasts",
            "historical_windows_do_not_include_GFC_or_euro_area_stress",
            "no_real_return_tax_cash_hurdle_instrument_or_transition_evidence",
            "variant_probabilities_unknown",
            "no_ranking_selection_or_Pareto_recomputation",
        ],
        "portfolio_authority": "none",
    }


__all__ = (
    "SCENARIO_IDS",
    "StrategicRiskCompletionError",
    "WINDOWS",
    "analyze_candidate",
    "build_risk_completion",
    "recovery_diagnostic",
    "validate_stress_contract",
)
