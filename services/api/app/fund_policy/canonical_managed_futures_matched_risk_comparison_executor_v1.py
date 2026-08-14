"""Pure binary64 matched-risk comparison executor and source validator."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from typing import Any, Mapping, Sequence

import numpy as np

from app.fund_policy import canonical_managed_futures_proxy_executor_v1 as proxy_executor
from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import canonical_strategic_static_optimizer_executor_v2 as static_executor


class CanonicalManagedFuturesMatchedRiskComparisonV1Error(ValueError):
    """A source, method, schema, order, or binary64 invariant differs."""


CONTRACT_SHA256 = "b8312b53a89c45b28b85cb2ec0590efc6ba966535e55332a971ec47d3a317618"
CONTRACT_REVIEW_SHA256 = "113e853bf46b817c1b3bafb8cabd3846808607fb70562c52ac0de584c2ce4464"
PREREGISTRATION_SHA256 = "5744b05bd2a3296fb08ac507ef1dddc8cc4ae3266b992bb275f5d47c9254629d"
PREREGISTRATION_REVIEW_SHA256 = "5929cf1aeace8592f92ee808460dcd0f1a19a2576ec0c4fbcb91782fa8ea40b7"
BASE_CANDIDATE_IDS = (
    "static__F1_defensive", "static__F2_balanced", "static__F3_growth",
    "static__F4_aggressive", "static__F5_maximum_liquid_growth",
    "optimizer__F1_defensive", "optimizer__F2_balanced",
    "optimizer__F3_growth", "optimizer__F4_aggressive",
)
TREND_CANDIDATE_IDS = (
    "trend__blended_3_6_12__cost_10", "trend__blended_3_6_12__cost_25",
    "trend__blended_3_6_12__cost_50", "trend__12_1__cost_10",
    "trend__12_1__cost_25", "trend__12_1__cost_50",
)
OVERLAY_WEIGHTS = (0.025, 0.05, 0.1)
OVERLAY_WEIGHT_TEXT = ("0.025000000000", "0.050000000000", "0.100000000000")
ORIGINS = runtime.CANONICAL_MONTHS[60:]
EVALUATION_ORIGINS = ORIGINS[36:]
FOLDS = {
    "fold_01": ("2015-09", "2019-03"),
    "fold_02": ("2019-04", "2022-10"),
    "fold_03": ("2022-11", "2026-07"),
}
FOLD_SLICES = (slice(0, 43), slice(43, 86), slice(86, 131))
TARGETS = {
    "F1_defensive": 0.065, "F2_balanced": 0.09, "F3_growth": 0.115,
    "F4_aggressive": 0.145, "F5_maximum_liquid_growth": 0.19,
}
PRIMARY_TREND = "trend__blended_3_6_12__cost_25"
VETO_TRENDS = (
    "trend__blended_3_6_12__cost_50",
    "trend__12_1__cost_25",
    "trend__12_1__cost_50",
)
EXPECTED_PATH_RECORDS = 21870
EXPECTED_AGGREGATE_RECORDS = 162
EXPECTED_LINE_COUNT = 22034

_SHA_RE = re.compile(r"[0-9a-f]{64}")
_DECIMAL_RE = re.compile(r"-?(0|[1-9][0-9]*)\.[0-9]{12}")
_MANIFEST_KEYS = {
    "artifact", "base_candidate_ids", "contract_review_sha256", "contract_sha256",
    "evaluation_origins", "expected_aggregate_records", "expected_path_records", "folds",
    "implementation_review_sha256", "implementation_sha256", "input_hashes", "origins",
    "overlay_weights", "preregistration_review_sha256", "preregistration_sha256",
    "run_identity", "schema_version", "trend_candidate_ids", "variant_ids",
}
_PATH_KEYS = {
    "annualized_turnover_and_cost", "base_candidate_id", "concentration_metrics",
    "fold_metrics", "full_window_metrics", "overlay_weight", "record_type",
    "risk_normalization_diagnostic", "trend_candidate_id", "variant_id",
}
_FULL_KEYS = {
    "base_annualized_return", "base_annualized_volatility", "base_expected_shortfall",
    "base_maximum_drawdown", "base_recovery_months", "drawdown_improvement",
    "expected_shortfall_relative_improvement", "expected_shortfall_valid",
    "mixed_annualized_return", "mixed_annualized_volatility", "mixed_expected_shortfall",
    "mixed_maximum_drawdown", "mixed_recovery_months", "return_difference",
}
_FOLD_KEYS = {
    "base_annualized_return", "base_expected_shortfall", "base_maximum_drawdown",
    "drawdown_improvement", "end", "expected_shortfall_relative_improvement",
    "expected_shortfall_valid", "fold_id", "fold_pass", "mixed_annualized_return",
    "mixed_expected_shortfall", "mixed_maximum_drawdown", "return_difference", "start",
}
_CONCENTRATION_KEYS = {
    "concentration_pass", "fold_downside_reductions", "maximum_fold_share",
    "total_downside_reduction",
}
_TURNOVER_KEYS = {
    "base_cost", "base_turnover", "overlay_cost", "overlay_turnover",
    "trend_cost", "trend_turnover",
}
_RISK_KEYS = {
    "absolute_volatility_mismatch", "base_scaled_annualized_volatility",
    "mixed_scaled_annualized_volatility", "risk_match",
}
_AGGREGATE_KEYS = {
    "base_candidate_id", "complete_pair_requirement", "conservative_concentration_pass",
    "conservative_concentration_share", "conservative_drawdown_improvement",
    "conservative_expected_shortfall_improvement", "conservative_expected_shortfall_valid",
    "conservative_fold_passes", "conservative_return_difference",
    "maximum_scaled_volatility_mismatch", "overlay_weight", "per_base_pass",
    "record_type", "risk_match", "sensitivity_pass", "trend_candidate_id",
}
_TERMINAL_KEYS = {
    "balanced_gate", "frontier_breadth_gate", "funded_vehicle_diligence_supported",
    "mechanism_priority_disposition", "optimizer_pass_count", "prospective_shadow_supported",
    "record_type", "sensitivity_veto", "static_frontier_pass_count",
}
_INPUT_HASH_KEYS = {
    "lineage_sha256", "panel_sha256", "proxy_ledger_sha256", "static_ledger_sha256",
}


@dataclass(frozen=True)
class ComparisonIdentity:
    implementation_sha256: str
    implementation_review_sha256: str
    run_identity: str
    input_hashes: Mapping[str, str]


@dataclass(frozen=True)
class MatchedRiskComparisonLedgerV1:
    manifest: dict[str, Any]
    path_records: tuple[dict[str, Any], ...]
    aggregate_records: tuple[dict[str, Any], ...]
    terminal_record: dict[str, Any]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CanonicalManagedFuturesMatchedRiskComparisonV1Error(message)


def _finite(value: float, message: str) -> float:
    output = float(value)
    _require(math.isfinite(output), message)
    return output


def _left_sum(values: Sequence[float]) -> float:
    total = 0.0
    for value in values:
        total = _finite(total + float(value), "binary64 sum is nonfinite")
    return total


def _decimal(value: float) -> str:
    return runtime.canonical_decimal_12(_finite(value, "reported value is nonfinite"))


def _parse_decimal(value: Any, name: str) -> float:
    _require(type(value) is str and _DECIMAL_RE.fullmatch(value) is not None, f"{name} is not canonical decimal")
    _require(value != "-0.000000000000", f"{name} is negative zero")
    parsed = float(value)
    _require(math.isfinite(parsed) and runtime.canonical_decimal_12(parsed) == value, f"{name} differs from canonical decimal")
    return parsed


def _validate_identity(identity: ComparisonIdentity) -> None:
    _require(type(identity) is ComparisonIdentity, "comparison identity type differs")
    _require(_SHA_RE.fullmatch(identity.implementation_sha256) is not None, "implementation hash differs")
    _require(_SHA_RE.fullmatch(identity.implementation_review_sha256) is not None, "implementation review hash differs")
    _require(_SHA_RE.fullmatch(identity.run_identity) is not None, "run identity differs")
    _require(type(identity.input_hashes) is dict and set(identity.input_hashes) == _INPUT_HASH_KEYS, "input hash keys differ")
    _require(all(type(value) is str and _SHA_RE.fullmatch(value) is not None for value in identity.input_hashes.values()), "input hash differs")


def _tier(base_candidate_id: str) -> str:
    return base_candidate_id.split("__", 1)[1]


def _geometric_return(returns: Sequence[float]) -> float:
    _require(len(returns) > 0, "geometric-return window is empty")
    wealth = 1.0
    for value in returns:
        _require(math.isfinite(value) and value > -1.0, "return is outside the admissible domain")
        wealth = _finite(wealth * (1.0 + value), "wealth is nonfinite")
    _require(wealth > 0.0, "wealth is nonpositive")
    exponent = _finite(12.0 / len(returns), "annualization exponent is nonfinite")
    return _finite(math.pow(wealth, exponent) - 1.0, "annualized return is nonfinite")


def _annualized_volatility(returns: Sequence[float]) -> float:
    n = len(returns)
    _require(n > 1, "volatility window is too short")
    mean = _finite(_left_sum(returns) / n, "mean is nonfinite")
    squared = 0.0
    for value in returns:
        deviation = _finite(value - mean, "deviation is nonfinite")
        squared = _finite(squared + deviation * deviation, "squared-deviation sum is nonfinite")
    variance = _finite(squared / (n - 1), "sample variance is nonfinite")
    _require(variance >= 0.0, "sample variance is negative")
    return _finite(math.sqrt(variance * 12.0), "annualized volatility is nonfinite")


def _maximum_drawdown(returns: Sequence[float]) -> float:
    wealth = 1.0
    peak = 1.0
    maximum = 0.0
    for value in returns:
        wealth = _finite(wealth * (1.0 + value), "drawdown wealth is nonfinite")
        peak = max(peak, wealth)
        drawdown = _finite(1.0 - wealth / peak, "drawdown is nonfinite")
        maximum = max(maximum, drawdown)
    return _finite(maximum, "maximum drawdown is nonfinite")


def _expected_shortfall(returns: Sequence[float]) -> float:
    _require(bool(returns), "expected-shortfall window is empty")
    ordered = sorted(enumerate(returns), key=lambda item: (item[1], item[0]))
    count = math.ceil(0.05 * len(returns))
    total = 0.0
    for _, value in ordered[:count]:
        total = _finite(total + value, "expected-shortfall sum is nonfinite")
    return _finite(max(0.0, -(total / count)), "expected shortfall is nonfinite")


def _recovery_months(returns: Sequence[float]) -> int:
    wealth = 1.0
    peak = 1.0
    current = 0
    maximum = 0
    for value in returns:
        wealth = _finite(wealth * (1.0 + value), "recovery wealth is nonfinite")
        if wealth >= peak:
            peak = wealth
            current = 0
        else:
            current += 1
            maximum = max(maximum, current)
    return maximum


def _return_metrics(base: Sequence[float], mixed: Sequence[float], *, recovery: bool) -> dict[str, Any]:
    _require(len(base) == len(mixed) and len(base) > 1, "metric windows differ")
    base_return = _geometric_return(base)
    mixed_return = _geometric_return(mixed)
    base_drawdown = _maximum_drawdown(base)
    mixed_drawdown = _maximum_drawdown(mixed)
    base_es = _expected_shortfall(base)
    mixed_es = _expected_shortfall(mixed)
    es_valid = base_es > 0.0
    es_improvement = _finite((base_es - mixed_es) / base_es, "ES improvement is nonfinite") if es_valid else None
    output = {
        "base_annualized_return": base_return,
        "mixed_annualized_return": mixed_return,
        "return_difference": _finite(mixed_return - base_return, "return difference is nonfinite"),
        "base_maximum_drawdown": base_drawdown,
        "mixed_maximum_drawdown": mixed_drawdown,
        "drawdown_improvement": _finite(base_drawdown - mixed_drawdown, "drawdown improvement is nonfinite"),
        "base_expected_shortfall": base_es,
        "mixed_expected_shortfall": mixed_es,
        "expected_shortfall_valid": es_valid,
        "expected_shortfall_relative_improvement": es_improvement,
    }
    if recovery:
        output.update({
            "base_annualized_volatility": _annualized_volatility(base),
            "mixed_annualized_volatility": _annualized_volatility(mixed),
            "base_recovery_months": _recovery_months(base),
            "mixed_recovery_months": _recovery_months(mixed),
        })
    return output


@lru_cache(maxsize=1)
def _ewma_normalized_weights() -> tuple[float, ...]:
    weights = tuple(_finite(math.pow(0.5, j / 12.0), "EWMA weight is nonfinite") for j in range(36))
    total_weight = _left_sum(weights)
    _require(total_weight > 0.0, "EWMA weight sum is nonpositive")
    return tuple(_finite(value / total_weight, "EWMA normalized weight is nonfinite") for value in weights)


def _ewma_scale(prior: Sequence[float], target: float) -> float:
    _require(len(prior) == 36, "EWMA window differs")
    newest = tuple(reversed(prior))
    normalized = _ewma_normalized_weights()
    mean = 0.0
    for weight, value in zip(normalized, newest):
        mean = _finite(mean + weight * value, "EWMA mean is nonfinite")
    variance = 0.0
    for weight, value in zip(normalized, newest):
        deviation = _finite(value - mean, "EWMA deviation is nonfinite")
        variance = _finite(variance + weight * (deviation * deviation), "EWMA variance is nonfinite")
    _require(variance >= 0.0, "EWMA variance is negative")
    volatility = _finite(math.sqrt(12.0 * variance), "EWMA volatility is nonfinite")
    _require(volatility > 0.0, "EWMA volatility is nonpositive")
    return _finite(min(1.0, max(0.5, target / volatility)), "risk scale is nonfinite")


def _annualized_mean(values: Sequence[float]) -> float:
    _require(bool(values), "annualized-mean window is empty")
    return _finite(12.0 * (_left_sum(values) / len(values)), "annualized mean is nonfinite")


def _source_paths(static_ledger: Any, proxy_ledger: Any, panel: runtime.AdaptedPanel) -> tuple[dict[tuple[str, str], Any], dict[tuple[str, str], Any]]:
    static_executor.validate_ledger(static_ledger)
    proxy_executor.validate_ledger(proxy_ledger)
    _require(type(panel) is runtime.AdaptedPanel, "panel type differs")
    _require(
        panel.dataset_kind == "value_blind_canonical_panel"
        and panel.dataset_id == runtime.PRIVATE_PANEL_SHA256
        and panel.variant_ids == runtime.CANONICAL_VARIANT_IDS
        and panel.months == runtime.CANONICAL_MONTHS
        and panel.sleeve_order == runtime.POLICY_SLEEVES
        and isinstance(panel.returns, np.ndarray)
        and panel.returns.shape == runtime.CANONICAL_SHAPE
        and panel.returns.dtype == np.float64
        and not panel.returns.flags.writeable
        and bool(np.isfinite(panel.returns).all())
        and bool((panel.returns > -1.0).all()),
        "authenticated panel differs",
    )
    _require(static_ledger.manifest["variant_ids"] == list(runtime.CANONICAL_VARIANT_IDS), "static variants differ")
    _require(proxy_ledger.manifest["variant_ids"] == list(runtime.CANONICAL_VARIANT_IDS), "proxy variants differ")
    _require(static_ledger.manifest["origins"] == list(ORIGINS) == proxy_ledger.manifest["origins"], "source origins differ")
    _require(static_ledger.manifest["sleeve_order"] == list(runtime.POLICY_SLEEVES), "static sleeves differ")
    _require(proxy_ledger.manifest["sleeve_order"] == list(runtime.POLICY_SLEEVES), "proxy sleeves differ")
    hashes = {"lineage_sha256": runtime.PRIVATE_LINEAGE_SHA256, "panel_sha256": runtime.PRIVATE_PANEL_SHA256}
    _require(static_ledger.manifest["input_hashes"] == hashes == proxy_ledger.manifest["input_hashes"], "source panel lineage differs")
    static_map = {(record["candidate_id"], record["variant_id"]): record for record in static_ledger.path_records}
    proxy_map = {(record["candidate_id"], record["variant_id"]): record for record in proxy_ledger.path_records}
    _require(len(static_map) == len(static_ledger.path_records), "duplicate static path identity")
    _require(len(proxy_map) == len(proxy_ledger.path_records), "duplicate proxy path identity")
    for candidate in BASE_CANDIDATE_IDS:
        for variant in runtime.CANONICAL_VARIANT_IDS:
            record = static_map.get((candidate, variant))
            _require(record is not None and record["completed_origin_count"] == 167 and record["failure_origin"] is None and record["failure_reason"] is None, "permitted static path is incomplete")
    for candidate in TREND_CANDIDATE_IDS:
        for variant in runtime.CANONICAL_VARIANT_IDS:
            record = proxy_map.get((candidate, variant))
            _require(record is not None and record["status"] == "complete" and record["completed_origin_count"] == 167, "permitted trend path is incomplete")
    return static_map, proxy_map


def _path_state(
    base_record: Mapping[str, Any], trend_record: Mapping[str, Any], panel: runtime.AdaptedPanel,
    variant_index: int, overlay: float, tier: str,
) -> dict[str, Any]:
    base_returns = tuple(_parse_decimal(value, "base return") for value in base_record["fund_returns"])
    trend_returns = tuple(_parse_decimal(value, "trend return") for value in trend_record["net_returns"])
    _require(len(base_returns) == len(trend_returns) == 167, "source return dimensions differ")
    mixed_returns: list[float] = []
    overlay_turnover: list[float] = []
    overlay_cost: list[float] = []
    prior_drift = 0.0
    for index, (base_return, trend_return) in enumerate(zip(base_returns, trend_returns)):
        _require(base_return > -1.0 and trend_return > -1.0, "source return is not greater than minus one")
        base_factor = _finite(1.0 + base_return, "base factor is nonfinite")
        trend_factor = _finite(1.0 + trend_return, "trend factor is nonfinite")
        denominator = _finite(((1.0 - overlay) * base_factor) + (overlay * trend_factor), "segment factor is nonfinite")
        _require(denominator > 0.0, "segment factor is nonpositive")
        turnover = overlay if index == 0 else abs(overlay - prior_drift)
        turnover = _finite(turnover, "overlay turnover is nonfinite")
        cost = _finite(turnover * (10.0 / 10000.0), "overlay cost is nonfinite")
        _require(0.0 <= cost < 1.0, "overlay cost is outside bounds")
        factor = _finite((1.0 - cost) * denominator, "mixed factor is nonfinite")
        _require(factor > 0.0, "mixed factor is nonpositive")
        mixed_returns.append(_finite(factor - 1.0, "mixed return is nonfinite"))
        overlay_turnover.append(turnover)
        overlay_cost.append(cost)
        prior_drift = _finite((overlay * trend_factor) / denominator, "drifted overlay share is nonfinite")

    base_eval = base_returns[36:]
    mixed_eval = tuple(mixed_returns[36:])
    full = _return_metrics(base_eval, mixed_eval, recovery=True)
    fold_states: list[dict[str, Any]] = []
    downside_by_fold: dict[str, float] = {}
    for (fold_id, (start, end)), fold_slice in zip(FOLDS.items(), FOLD_SLICES):
        fold_base = base_eval[fold_slice]
        fold_mixed = mixed_eval[fold_slice]
        metrics = _return_metrics(fold_base, fold_mixed, recovery=False)
        fold_pass = (
            metrics["return_difference"] >= -0.005
            and (
                metrics["drawdown_improvement"] >= 0.03
                or (
                    metrics["expected_shortfall_valid"]
                    and metrics["expected_shortfall_relative_improvement"] >= 0.10
                )
            )
        )
        fold_states.append({"fold_id": fold_id, "start": start, "end": end, **metrics, "fold_pass": fold_pass})
        reductions: list[float] = []
        for base_value, mixed_value in zip(fold_base, fold_mixed):
            base_downside = max(0.0, -base_value)
            mixed_downside = max(0.0, -mixed_value)
            reductions.append(_finite(max(0.0, base_downside - mixed_downside), "downside reduction is nonfinite"))
        downside_by_fold[fold_id] = _left_sum(reductions)
    total_downside = _left_sum(tuple(downside_by_fold.values()))
    maximum_share = _finite(max(downside_by_fold.values()) / total_downside, "concentration share is nonfinite") if total_downside > 0.0 else None
    concentration_pass = total_downside > 0.0 and maximum_share <= 0.60

    target = TARGETS[tier]
    scaled_base: list[float] = []
    scaled_mixed: list[float] = []
    for index in range(36, 167):
        base_scale = _ewma_scale(base_returns[index - 36:index], target)
        mixed_scale = _ewma_scale(mixed_returns[index - 36:index], target)
        cash = float(panel.returns[variant_index, 60 + index, 5])
        scaled_base.append(_finite(cash + base_scale * (base_returns[index] - cash), "scaled base return is nonfinite"))
        scaled_mixed.append(_finite(cash + mixed_scale * (mixed_returns[index] - cash), "scaled mixed return is nonfinite"))
    base_scaled_vol = _annualized_volatility(scaled_base)
    mixed_scaled_vol = _annualized_volatility(scaled_mixed)
    mismatch = _finite(abs(mixed_scaled_vol - base_scaled_vol), "scaled volatility mismatch is nonfinite")

    base_turnover = tuple(_parse_decimal(value, "base turnover") for value in base_record["turnovers"])[36:]
    base_cost = tuple(_parse_decimal(value, "base cost") for value in base_record["trading_costs"])[36:]
    trend_turnover = tuple(_parse_decimal(value, "trend turnover") for value in trend_record["turnovers"])[36:]
    trend_cost = tuple(_parse_decimal(value, "trend cost") for value in trend_record["trading_costs"])[36:]
    return {
        "full": full,
        "folds": tuple(fold_states),
        "concentration": {
            "fold_downside_reductions": downside_by_fold,
            "total_downside_reduction": total_downside,
            "maximum_fold_share": maximum_share,
            "concentration_pass": concentration_pass,
        },
        "turnover": {
            "base_turnover": _annualized_mean(base_turnover),
            "base_cost": _annualized_mean(base_cost),
            "trend_turnover": _annualized_mean(trend_turnover),
            "trend_cost": _annualized_mean(trend_cost),
            "overlay_turnover": _annualized_mean(overlay_turnover[36:]),
            "overlay_cost": _annualized_mean(overlay_cost[36:]),
        },
        "risk": {
            "base_scaled_annualized_volatility": base_scaled_vol,
            "mixed_scaled_annualized_volatility": mixed_scaled_vol,
            "absolute_volatility_mismatch": mismatch,
            "risk_match": mismatch <= 0.005,
        },
    }


def _render_metrics(state: Mapping[str, Any], *, full: bool) -> dict[str, Any]:
    keys = (
        "base_annualized_return", "mixed_annualized_return", "return_difference",
        "base_maximum_drawdown", "mixed_maximum_drawdown", "drawdown_improvement",
        "base_expected_shortfall", "mixed_expected_shortfall",
    )
    output = {key: _decimal(state[key]) for key in keys}
    output["expected_shortfall_valid"] = state["expected_shortfall_valid"]
    output["expected_shortfall_relative_improvement"] = (
        _decimal(state["expected_shortfall_relative_improvement"])
        if state["expected_shortfall_relative_improvement"] is not None else None
    )
    if full:
        output.update({
            "base_annualized_volatility": _decimal(state["base_annualized_volatility"]),
            "mixed_annualized_volatility": _decimal(state["mixed_annualized_volatility"]),
            "base_recovery_months": state["base_recovery_months"],
            "mixed_recovery_months": state["mixed_recovery_months"],
        })
    return output


def _render_path(base_id: str, trend_id: str, overlay_text: str, variant_id: str, state: Mapping[str, Any]) -> dict[str, Any]:
    folds = []
    for fold in state["folds"]:
        folds.append({
            "fold_id": fold["fold_id"], "start": fold["start"], "end": fold["end"],
            **_render_metrics(fold, full=False), "fold_pass": fold["fold_pass"],
        })
    concentration = state["concentration"]
    return {
        "annualized_turnover_and_cost": {key: _decimal(value) for key, value in state["turnover"].items()},
        "base_candidate_id": base_id,
        "concentration_metrics": {
            "concentration_pass": concentration["concentration_pass"],
            "fold_downside_reductions": {key: _decimal(value) for key, value in concentration["fold_downside_reductions"].items()},
            "maximum_fold_share": _decimal(concentration["maximum_fold_share"]) if concentration["maximum_fold_share"] is not None else None,
            "total_downside_reduction": _decimal(concentration["total_downside_reduction"]),
        },
        "fold_metrics": folds,
        "full_window_metrics": _render_metrics(state["full"], full=True),
        "overlay_weight": overlay_text,
        "record_type": "comparison_path",
        "risk_normalization_diagnostic": {
            key: (value if key == "risk_match" else _decimal(value))
            for key, value in state["risk"].items()
        },
        "trend_candidate_id": trend_id,
        "variant_id": variant_id,
    }


def _aggregate_state(base_id: str, trend_id: str, overlay_text: str, states: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    _require(len(states) == 135, "aggregate variant count differs")
    return_difference = min(state["full"]["return_difference"] for state in states)
    drawdown = min(state["full"]["drawdown_improvement"] for state in states)
    es_valid = all(state["full"]["expected_shortfall_valid"] for state in states)
    es_improvement = min(state["full"]["expected_shortfall_relative_improvement"] for state in states) if es_valid else None
    fold_passes = min(sum(fold["fold_pass"] for fold in state["folds"]) for state in states)
    shares = [state["concentration"]["maximum_fold_share"] for state in states]
    concentration_share = max(shares) if all(value is not None for value in shares) else None
    concentration_pass = all(state["concentration"]["concentration_pass"] for state in states)
    mismatch = max(state["risk"]["absolute_volatility_mismatch"] for state in states)
    primary_role = trend_id == PRIMARY_TREND and overlay_text == "0.050000000000"
    per_base_pass = None
    if primary_role:
        per_base_pass = (
            return_difference >= -0.005
            and (drawdown >= 0.03 or (es_valid and es_improvement >= 0.10))
            and fold_passes >= 2
            and concentration_pass
        )
    sensitivity_role = base_id == "static__F2_balanced" and overlay_text == "0.050000000000" and trend_id in VETO_TRENDS
    sensitivity_pass = None
    if sensitivity_role:
        sensitivity_pass = (
            return_difference >= -0.01
            and es_valid
            and (drawdown >= 0.0 or es_improvement >= 0.0)
        )
    return {
        "base_candidate_id": base_id,
        "complete_pair_requirement": True,
        "conservative_concentration_pass": concentration_pass,
        "conservative_concentration_share": concentration_share,
        "conservative_drawdown_improvement": drawdown,
        "conservative_expected_shortfall_improvement": es_improvement,
        "conservative_expected_shortfall_valid": es_valid,
        "conservative_fold_passes": fold_passes,
        "conservative_return_difference": return_difference,
        "maximum_scaled_volatility_mismatch": mismatch,
        "overlay_weight": overlay_text,
        "per_base_pass": per_base_pass,
        "record_type": "comparison_aggregate",
        "risk_match": mismatch <= 0.005,
        "sensitivity_pass": sensitivity_pass,
        "trend_candidate_id": trend_id,
    }


def _render_aggregate(state: Mapping[str, Any]) -> dict[str, Any]:
    decimal_keys = (
        "conservative_return_difference", "conservative_drawdown_improvement",
        "maximum_scaled_volatility_mismatch",
    )
    output = dict(state)
    for key in decimal_keys:
        output[key] = _decimal(state[key])
    for key in ("conservative_expected_shortfall_improvement", "conservative_concentration_share"):
        output[key] = _decimal(state[key]) if state[key] is not None else None
    return output


def _terminal(aggregate_states: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    primary = {
        state["base_candidate_id"]: state["per_base_pass"]
        for state in aggregate_states
        if state["trend_candidate_id"] == PRIMARY_TREND and state["overlay_weight"] == "0.050000000000"
    }
    _require(set(primary) == set(BASE_CANDIDATE_IDS) and all(type(value) is bool for value in primary.values()), "primary aggregate roles differ")
    balanced = primary["static__F2_balanced"] and primary["optimizer__F2_balanced"]
    static_count = sum(primary[candidate] for candidate in BASE_CANDIDATE_IDS[:5])
    optimizer_count = sum(primary[candidate] for candidate in BASE_CANDIDATE_IDS[5:])
    sensitivity = [
        state["sensitivity_pass"] for state in aggregate_states
        if state["base_candidate_id"] == "static__F2_balanced"
        and state["overlay_weight"] == "0.050000000000"
        and state["trend_candidate_id"] in VETO_TRENDS
    ]
    _require(len(sensitivity) == 3 and all(type(value) is bool for value in sensitivity), "sensitivity aggregate roles differ")
    veto = all(sensitivity)
    breadth = static_count >= 3
    positive = balanced and breadth and veto
    return {
        "balanced_gate": balanced,
        "frontier_breadth_gate": breadth,
        "funded_vehicle_diligence_supported": positive,
        "mechanism_priority_disposition": "mechanism_priority_positive" if positive else "mechanism_priority_not_established",
        "optimizer_pass_count": optimizer_count,
        "prospective_shadow_supported": positive,
        "record_type": "comparison_terminal",
        "sensitivity_veto": veto,
        "static_frontier_pass_count": static_count,
    }


def build_manifest(identity: ComparisonIdentity) -> dict[str, Any]:
    _validate_identity(identity)
    return {
        "artifact": "canonical_strategic_managed_futures_matched_risk_comparison_v1_ledger_manifest",
        "base_candidate_ids": list(BASE_CANDIDATE_IDS),
        "contract_review_sha256": CONTRACT_REVIEW_SHA256,
        "contract_sha256": CONTRACT_SHA256,
        "evaluation_origins": list(EVALUATION_ORIGINS),
        "expected_aggregate_records": EXPECTED_AGGREGATE_RECORDS,
        "expected_path_records": EXPECTED_PATH_RECORDS,
        "folds": {key: list(value) for key, value in FOLDS.items()},
        "implementation_review_sha256": identity.implementation_review_sha256,
        "implementation_sha256": identity.implementation_sha256,
        "input_hashes": dict(identity.input_hashes),
        "origins": list(ORIGINS),
        "overlay_weights": list(OVERLAY_WEIGHT_TEXT),
        "preregistration_review_sha256": PREREGISTRATION_REVIEW_SHA256,
        "preregistration_sha256": PREREGISTRATION_SHA256,
        "run_identity": identity.run_identity,
        "schema_version": "1.0",
        "trend_candidate_ids": list(TREND_CANDIDATE_IDS),
        "variant_ids": list(runtime.CANONICAL_VARIANT_IDS),
    }


def execute_matched_risk_comparison(
    static_ledger: Any, proxy_ledger: Any, panel: runtime.AdaptedPanel,
    identity: ComparisonIdentity,
) -> MatchedRiskComparisonLedgerV1:
    """Recompute all 21,870 paths and decide only from unrounded binary64."""

    static_map, proxy_map = _source_paths(static_ledger, proxy_ledger, panel)
    paths: list[dict[str, Any]] = []
    aggregate_records: list[dict[str, Any]] = []
    aggregate_states: list[dict[str, Any]] = []
    for base_id in BASE_CANDIDATE_IDS:
        tier = _tier(base_id)
        for trend_id in TREND_CANDIDATE_IDS:
            for overlay, overlay_text in zip(OVERLAY_WEIGHTS, OVERLAY_WEIGHT_TEXT):
                states = []
                for variant_index, variant_id in enumerate(runtime.CANONICAL_VARIANT_IDS):
                    state = _path_state(
                        static_map[(base_id, variant_id)], proxy_map[(trend_id, variant_id)],
                        panel, variant_index, overlay, tier,
                    )
                    states.append(state)
                    paths.append(_render_path(base_id, trend_id, overlay_text, variant_id, state))
                aggregate = _aggregate_state(base_id, trend_id, overlay_text, states)
                aggregate_states.append(aggregate)
                aggregate_records.append(_render_aggregate(aggregate))
    terminal = _terminal(aggregate_states)
    ledger = MatchedRiskComparisonLedgerV1(
        build_manifest(identity), tuple(paths), tuple(aggregate_records), terminal,
    )
    validate_compact_ledger(ledger, identity)
    return ledger


def _expected_manifest(identity: ComparisonIdentity) -> dict[str, Any]:
    return build_manifest(identity)


def _validate_decimal_fields(value: Mapping[str, Any], keys: Sequence[str]) -> None:
    for key in keys:
        _parse_decimal(value[key], key)


def _validate_path_record(record: Mapping[str, Any], base_id: str, trend_id: str, overlay: str, variant_id: str) -> None:
    _require(type(record) is dict and set(record) == _PATH_KEYS, "path schema differs")
    _require(record["record_type"] == "comparison_path" and record["base_candidate_id"] == base_id and record["trend_candidate_id"] == trend_id and record["overlay_weight"] == overlay and record["variant_id"] == variant_id, "path identity or order differs")
    full = record["full_window_metrics"]
    _require(type(full) is dict and set(full) == _FULL_KEYS, "full-window schema differs")
    _validate_decimal_fields(full, tuple(_FULL_KEYS - {"expected_shortfall_valid", "expected_shortfall_relative_improvement", "base_recovery_months", "mixed_recovery_months"}))
    _require(type(full["expected_shortfall_valid"]) is bool, "full-window ES validity differs")
    _require(type(full["base_recovery_months"]) is int and not isinstance(full["base_recovery_months"], bool) and full["base_recovery_months"] >= 0, "base recovery differs")
    _require(type(full["mixed_recovery_months"]) is int and not isinstance(full["mixed_recovery_months"], bool) and full["mixed_recovery_months"] >= 0, "mixed recovery differs")
    if full["expected_shortfall_valid"]:
        _parse_decimal(full["expected_shortfall_relative_improvement"], "ES improvement")
    else:
        _require(full["expected_shortfall_relative_improvement"] is None, "ES improvement nullability differs")
    folds = record["fold_metrics"]
    _require(type(folds) is list and len(folds) == 3, "fold dimensions differ")
    for item, (fold_id, bounds) in zip(folds, FOLDS.items()):
        _require(type(item) is dict and set(item) == _FOLD_KEYS, "fold schema differs")
        _require(item["fold_id"] == fold_id and [item["start"], item["end"]] == list(bounds), "fold identity or order differs")
        _validate_decimal_fields(item, tuple(_FOLD_KEYS - {"fold_id", "start", "end", "expected_shortfall_valid", "expected_shortfall_relative_improvement", "fold_pass"}))
        _require(type(item["expected_shortfall_valid"]) is bool and type(item["fold_pass"]) is bool, "fold booleans differ")
        if item["expected_shortfall_valid"]:
            _parse_decimal(item["expected_shortfall_relative_improvement"], "fold ES improvement")
        else:
            _require(item["expected_shortfall_relative_improvement"] is None, "fold ES nullability differs")
    concentration = record["concentration_metrics"]
    _require(type(concentration) is dict and set(concentration) == _CONCENTRATION_KEYS, "concentration schema differs")
    reductions = concentration["fold_downside_reductions"]
    _require(type(reductions) is dict and tuple(reductions) == tuple(FOLDS), "concentration fold identities differ")
    _validate_decimal_fields(reductions, tuple(FOLDS))
    _parse_decimal(concentration["total_downside_reduction"], "total downside reduction")
    _require(type(concentration["concentration_pass"]) is bool, "concentration pass differs")
    if concentration["maximum_fold_share"] is not None:
        _parse_decimal(concentration["maximum_fold_share"], "maximum fold share")
    else:
        _require(not concentration["concentration_pass"], "concentration nullability differs")
    turnover = record["annualized_turnover_and_cost"]
    _require(type(turnover) is dict and set(turnover) == _TURNOVER_KEYS, "turnover schema differs")
    _validate_decimal_fields(turnover, tuple(_TURNOVER_KEYS))
    risk = record["risk_normalization_diagnostic"]
    _require(type(risk) is dict and set(risk) == _RISK_KEYS, "risk schema differs")
    _validate_decimal_fields(risk, tuple(_RISK_KEYS - {"risk_match"}))
    _require(type(risk["risk_match"]) is bool, "risk-match type differs")


def _validate_aggregate_record(record: Mapping[str, Any], base_id: str, trend_id: str, overlay: str) -> None:
    _require(type(record) is dict and set(record) == _AGGREGATE_KEYS, "aggregate schema differs")
    _require(record["record_type"] == "comparison_aggregate" and record["base_candidate_id"] == base_id and record["trend_candidate_id"] == trend_id and record["overlay_weight"] == overlay and record["complete_pair_requirement"] is True, "aggregate identity or order differs")
    _validate_decimal_fields(record, ("conservative_return_difference", "conservative_drawdown_improvement", "maximum_scaled_volatility_mismatch"))
    for key in ("conservative_expected_shortfall_improvement", "conservative_concentration_share"):
        if record[key] is not None:
            _parse_decimal(record[key], key)
    for key in ("conservative_expected_shortfall_valid", "conservative_concentration_pass", "risk_match"):
        _require(type(record[key]) is bool, f"{key} type differs")
    _require(type(record["conservative_fold_passes"]) is int and not isinstance(record["conservative_fold_passes"], bool) and 0 <= record["conservative_fold_passes"] <= 3, "fold-pass count differs")
    _require((record["conservative_expected_shortfall_valid"] and record["conservative_expected_shortfall_improvement"] is not None) or (not record["conservative_expected_shortfall_valid"] and record["conservative_expected_shortfall_improvement"] is None), "aggregate ES nullability differs")
    primary_role = trend_id == PRIMARY_TREND and overlay == "0.050000000000"
    _require(type(record["per_base_pass"]) is bool if primary_role else record["per_base_pass"] is None, "per-base role differs")
    sensitivity_role = base_id == "static__F2_balanced" and trend_id in VETO_TRENDS and overlay == "0.050000000000"
    _require(type(record["sensitivity_pass"]) is bool if sensitivity_role else record["sensitivity_pass"] is None, "sensitivity role differs")


def _validate_terminal(record: Mapping[str, Any]) -> None:
    _require(type(record) is dict and set(record) == _TERMINAL_KEYS and record["record_type"] == "comparison_terminal", "terminal schema differs")
    for key in ("balanced_gate", "frontier_breadth_gate", "funded_vehicle_diligence_supported", "prospective_shadow_supported", "sensitivity_veto"):
        _require(type(record[key]) is bool, f"terminal {key} differs")
    _require(type(record["static_frontier_pass_count"]) is int and not isinstance(record["static_frontier_pass_count"], bool) and 0 <= record["static_frontier_pass_count"] <= 5, "static pass count differs")
    _require(type(record["optimizer_pass_count"]) is int and not isinstance(record["optimizer_pass_count"], bool) and 0 <= record["optimizer_pass_count"] <= 4, "optimizer pass count differs")
    positive = record["mechanism_priority_disposition"] == "mechanism_priority_positive"
    _require(positive or record["mechanism_priority_disposition"] == "mechanism_priority_not_established", "terminal disposition differs")
    _require(record["funded_vehicle_diligence_supported"] is positive and record["prospective_shadow_supported"] is positive, "terminal support invariant differs")


def validate_compact_ledger(ledger: MatchedRiskComparisonLedgerV1, identity: ComparisonIdentity) -> None:
    _require(type(ledger) is MatchedRiskComparisonLedgerV1, "comparison ledger type differs")
    _require(type(ledger.manifest) is dict and set(ledger.manifest) == _MANIFEST_KEYS and ledger.manifest == _expected_manifest(identity), "manifest differs")
    _require(type(ledger.path_records) is tuple and len(ledger.path_records) == EXPECTED_PATH_RECORDS, "path count differs")
    _require(type(ledger.aggregate_records) is tuple and len(ledger.aggregate_records) == EXPECTED_AGGREGATE_RECORDS, "aggregate count differs")
    index = 0
    aggregate_index = 0
    for base_id in BASE_CANDIDATE_IDS:
        for trend_id in TREND_CANDIDATE_IDS:
            for overlay in OVERLAY_WEIGHT_TEXT:
                for variant_id in runtime.CANONICAL_VARIANT_IDS:
                    _validate_path_record(ledger.path_records[index], base_id, trend_id, overlay, variant_id)
                    index += 1
                _validate_aggregate_record(ledger.aggregate_records[aggregate_index], base_id, trend_id, overlay)
                aggregate_index += 1
    _validate_terminal(ledger.terminal_record)


def _canonical_line(value: Any) -> bytes:
    try:
        return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise CanonicalManagedFuturesMatchedRiskComparisonV1Error("canonical serialization failed") from exc


def canonical_ledger_bytes(ledger: MatchedRiskComparisonLedgerV1, identity: ComparisonIdentity) -> bytes:
    validate_compact_ledger(ledger, identity)
    return b"".join(_canonical_line(value) for value in (ledger.manifest, *ledger.path_records, *ledger.aggregate_records, ledger.terminal_record))


def parse_canonical_ledger_bytes(raw: bytes, identity: ComparisonIdentity) -> MatchedRiskComparisonLedgerV1:
    _require(type(raw) is bytes and raw.endswith(b"\n") and not raw.endswith(b"\n\n") and b"\r" not in raw, "ledger framing differs")
    lines = raw.splitlines(keepends=True)
    _require(len(lines) == EXPECTED_LINE_COUNT, "ledger line count differs")
    values: list[Any] = []
    for line in lines:
        def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            output: dict[str, Any] = {}
            for key, value in pairs:
                _require(key not in output, "duplicate JSON key")
                output[key] = value
            return output
        try:
            value = json.loads(line, object_pairs_hook=unique_object, parse_constant=lambda _value: (_ for _ in ()).throw(ValueError("nonfinite JSON")))
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise CanonicalManagedFuturesMatchedRiskComparisonV1Error("ledger JSON differs") from exc
        _require(line == _canonical_line(value), "ledger JSON is noncanonical")
        values.append(value)
    ledger = MatchedRiskComparisonLedgerV1(
        values[0], tuple(values[1:1 + EXPECTED_PATH_RECORDS]),
        tuple(values[1 + EXPECTED_PATH_RECORDS:-1]), values[-1],
    )
    validate_compact_ledger(ledger, identity)
    return ledger


def validate_ledger_against_sources(
    static_ledger: Any, proxy_ledger: Any, panel: runtime.AdaptedPanel,
    supplied_bytes: bytes, identity: ComparisonIdentity,
) -> MatchedRiskComparisonLedgerV1:
    """Rerun unrounded decisions and require exact compact-ledger byte identity."""

    parsed = parse_canonical_ledger_bytes(supplied_bytes, identity)
    expected = execute_matched_risk_comparison(static_ledger, proxy_ledger, panel, identity)
    _require(canonical_ledger_bytes(expected, identity) == supplied_bytes, "ledger differs from source recomputation")
    return parsed


__all__ = (
    "BASE_CANDIDATE_IDS", "CONTRACT_REVIEW_SHA256", "CONTRACT_SHA256",
    "CanonicalManagedFuturesMatchedRiskComparisonV1Error", "ComparisonIdentity",
    "EVALUATION_ORIGINS", "EXPECTED_AGGREGATE_RECORDS", "EXPECTED_PATH_RECORDS",
    "FOLDS", "MatchedRiskComparisonLedgerV1", "ORIGINS", "OVERLAY_WEIGHT_TEXT",
    "PREREGISTRATION_REVIEW_SHA256", "PREREGISTRATION_SHA256", "TREND_CANDIDATE_IDS",
    "build_manifest", "canonical_ledger_bytes", "execute_matched_risk_comparison",
    "parse_canonical_ledger_bytes", "validate_compact_ledger", "validate_ledger_against_sources",
)
