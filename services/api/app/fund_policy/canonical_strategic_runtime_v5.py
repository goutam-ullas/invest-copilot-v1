"""Pure value-blind and synthetic primitives for canonical strategic protocol v5.

This module deliberately has no reader, runner, persistence, environment, database,
or network surface.  Callers may adapt an already authenticated in-memory canonical
panel, while smaller inputs are accepted only through the explicitly synthetic API.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
from enum import Enum
from functools import lru_cache
from itertools import product
from typing import Any, Mapping, Sequence

import numpy as np


class CanonicalStrategicRuntimeV5Error(ValueError):
    """Raised when a frozen protocol invariant is not satisfied."""


class OptimizerEstimationMode(str, Enum):
    primary_expanding = "primary_expanding"
    fixed_36 = "fixed_36"
    fixed_60 = "fixed_60"
    fixed_84 = "fixed_84"
    leave_era = "leave_era"


PROTOCOL_HASHES = {
    "v3": "6b21e96b1750b88b17b7d82f0f407a2831a84e5f314257a8b37a208caecfa0fb",
    "v4": "7d1c23f0d519480b2c84e692a8932b3a39841b3a16ebb4fb6d43af8d0aded848",
    "v5": "f6247c16a005a30aff76b2e5a8f5532afe67beeb4a3319af50ca2b7d5cfd82d0",
}
PRIVATE_PANEL_SHA256 = "ddf3f06fd1f23f86062887966963aca27e8d0d3caa1fe98c03cf58f52f29343e"
PRIVATE_LINEAGE_SHA256 = "48ba25321f3867940dee0e14aa80c3d3e9db57842d04d2410494dae5a8cafc5e"

SOURCE_SLEEVES = (
    "global_equity",
    "nominal_government_bonds",
    "inflation_linked_bonds",
    "gold",
    "broad_commodities",
    "cash",
)
POLICY_SLEEVES = (
    "global_public_equity",
    "eur_high_quality_nominal_bonds",
    "global_inflation_linked_bonds_eur_hedged",
    "gold",
    "broad_commodities",
    "eur_cash_and_short_sovereigns",
)
CANONICAL_VARIANT_COUNT = 135
CANONICAL_MONTH_COUNT = 227
CANONICAL_SHAPE = (CANONICAL_VARIANT_COUNT, CANONICAL_MONTH_COUNT, len(POLICY_SLEEVES))

AUTHORITY = {
    "private_file_access": False,
    "database_access": False,
    "environment_access": False,
    "network_access": False,
    "runner": False,
    "discretionary_calibration": False,
    "candidate_selection": False,
    "owner_options": False,
    "capital_admission": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

ANCHORS = {
    "F1_defensive": (0.25, 0.30, 0.15, 0.10, 0.05, 0.15),
    "F2_balanced": (0.45, 0.20, 0.10, 0.10, 0.05, 0.10),
    "F3_growth": (0.65, 0.15, 0.05, 0.05, 0.05, 0.05),
    "F4_aggressive": (0.80, 0.10, 0.00, 0.05, 0.00, 0.05),
    "F5_maximum_liquid_growth": (1.00, 0.00, 0.00, 0.00, 0.00, 0.00),
}
RISK_BANDS = {
    "F1_defensive": (Decimal("0.00"), True, Decimal("0.075")),
    "F2_balanced": (Decimal("0.075"), False, Decimal("0.10")),
    "F3_growth": (Decimal("0.10"), False, Decimal("0.12")),
    "F4_aggressive": (Decimal("0.12"), False, Decimal("0.15")),
    "F5_maximum_liquid_growth": (Decimal("0.15"), False, Decimal("0.20")),
}
GRID_BOUNDS = ((2, 16), (0, 10), (0, 5), (0, 3), (0, 2), (2, 6))
GRID_UNITS = 20
GRID_STEP = Decimal("0.05")
GRID_CANDIDATE_COUNT = 3370
TURNOVER_CEILING = Decimal("0.25")
ALLOWED_COST_MULTIPLIERS = (1.0, 1.5, 2.0)

SLEEVE_SPREAD_BPS = (8.0, 8.0, 10.0, 8.0, 15.0, 4.0)
SLEEVE_IMPACT_BPS = (5.0, 5.0, 5.0, 5.0, 10.0, 5.0)
BASE_TRADE_COST_BPS = tuple(5.0 + spread / 2.0 + impact for spread, impact in zip(SLEEVE_SPREAD_BPS, SLEEVE_IMPACT_BPS))

METRIC_DIRECTIONS = {
    "pre_tax_nominal_geometric_return": "maximize",
    "annualized_volatility": "minimize",
    "maximum_drawdown_magnitude": "minimize",
    "expected_shortfall_5pct": "minimize",
    "annualized_turnover": "minimize",
    "annualized_trading_cost": "minimize",
}
COMPARISON_TOLERANCE = 0.000001
STRICT_IMPROVEMENT_TOLERANCE = 0.0001

_CANONICAL_KEYS = {
    "schema_version",
    "artifact",
    "dataset_kind",
    "protocol_hashes",
    "panel_sha256",
    "lineage_sha256",
    "variant_ids",
    "months",
    "source_sleeve_order",
    "returns",
}
_SYNTHETIC_KEYS = {
    "schema_version",
    "artifact",
    "dataset_kind",
    "protocol_hashes",
    "fixture_id",
    "variant_ids",
    "months",
    "source_sleeve_order",
    "returns",
}


@dataclass(frozen=True)
class AdaptedPanel:
    dataset_kind: str
    dataset_id: str
    variant_ids: tuple[str, ...]
    months: tuple[str, ...]
    sleeve_order: tuple[str, ...]
    returns: np.ndarray


@dataclass(frozen=True)
class RecurrenceResult:
    gross_factor: float
    trading_cost: float
    fund_factor: float
    fund_return: float
    next_pretrade_weights: tuple[float, ...]


@dataclass(frozen=True)
class StaticDecision:
    eligible: bool
    rebalance_required: bool
    trade_executed: bool
    target_weights: tuple[float, ...]
    turnover: float
    trading_cost: float
    failure_reason: str | None


@dataclass(frozen=True)
class _PriorEstimate:
    observations: int
    newey_west_lag: int
    mean_mid: np.ndarray
    mean_half_width: np.ndarray
    covariance: np.ndarray
    oas_alpha: float


@dataclass(frozen=True)
class OptimizerDecision:
    status: str
    candidates_generated: int
    feasible_candidates: int
    weight_units: tuple[int, ...] | None = None
    weights: tuple[float, ...] | None = None
    objective: str | None = None
    turnover: float | None = None
    trading_cost: float | None = None


@dataclass(frozen=True)
class TrendMemory:
    effective_states: tuple[str, ...]
    pending_states: tuple[str | None, ...]
    pending_counts: tuple[int, ...]


@dataclass(frozen=True)
class TrendDecision:
    target_weights: tuple[float, ...]
    scores: tuple[float | None, ...]
    warmup: bool
    memory: TrendMemory


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CanonicalStrategicRuntimeV5Error(message)


def _calendar_months(first: str, last: str) -> tuple[str, ...]:
    year, month = map(int, first.split("-"))
    end_year, end_month = map(int, last.split("-"))
    output: list[str] = []
    while (year, month) <= (end_year, end_month):
        output.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return tuple(output)


CANONICAL_MONTHS = _calendar_months("2007-09", "2026-07")


def canonical_variant_ids() -> tuple[str, ...]:
    equity = ("eq_55_35_10", "eq_65_25_10", "eq_45_45_10", "eq_50_30_20", "eq_60_40_00")
    gold = ("gold_base", "gold_minus_50bp", "gold_plus_50bp")
    countries = ("DE_NL_IT_equal", "DE_NL_core", "DE_NL_IT_stress")
    return tuple(
        f"{equity_id}__{gold_id}__bond_D{duration}_{country_id}"
        for equity_id, gold_id, duration, country_id in product(equity, gold, (5, 7, 9), countries)
    )


CANONICAL_VARIANT_IDS = canonical_variant_ids()


def _validate_protocol_hashes(value: Any) -> None:
    _require(type(value) is dict and value == PROTOCOL_HASHES, "protocol hashes differ")


def _validated_return_cube(value: Any, expected_shape: tuple[int, int, int]) -> np.ndarray:
    _require(isinstance(value, (list, tuple)), "returns must be a nested sequence")
    raw = np.asarray(value, dtype=object)
    _require(raw.shape == expected_shape, f"return dimensions differ; expected {expected_shape}")
    for item in raw.flat:
        _require(not isinstance(item, (bool, np.bool_)), "boolean returns are prohibited")
        _require(isinstance(item, (str, int, float, Decimal, np.integer, np.floating)), "returns are not decimal values")
        try:
            decimal_value = Decimal(str(item))
        except Exception as exc:
            raise CanonicalStrategicRuntimeV5Error("returns are not decimal values") from exc
        _require(decimal_value.is_finite() and decimal_value > Decimal("-1"), "returns must be finite and strictly greater than minus one")
    try:
        array = np.asarray(raw, dtype=np.float64)
    except (TypeError, ValueError, OverflowError) as exc:
        raise CanonicalStrategicRuntimeV5Error("returns are not finite decimal values") from exc
    _require(bool(np.isfinite(array).all()), "returns must be finite")
    _require(bool((array > -1.0).all()), "returns must be strictly greater than minus one")
    output = np.array(array, dtype=np.float64, copy=True, order="C")
    output.setflags(write=False)
    return output


def adapt_value_blind_panel(payload: Mapping[str, Any]) -> AdaptedPanel:
    """Validate the exact canonical in-memory panel without computing statistics."""

    _require(type(payload) is dict and set(payload) == _CANONICAL_KEYS, "canonical adapter schema differs")
    _require(payload["schema_version"] == "5.0", "canonical adapter version differs")
    _require(payload["artifact"] == "canonical_strategic_runtime_v5_value_blind_input", "canonical adapter artifact differs")
    _require(payload["dataset_kind"] == "value_blind_canonical_panel", "canonical dataset kind differs")
    _validate_protocol_hashes(payload["protocol_hashes"])
    _require(payload["panel_sha256"] == PRIVATE_PANEL_SHA256, "canonical panel hash differs")
    _require(payload["lineage_sha256"] == PRIVATE_LINEAGE_SHA256, "canonical lineage hash differs")
    variants = tuple(payload["variant_ids"])
    months = tuple(payload["months"])
    sleeves = tuple(payload["source_sleeve_order"])
    _require(variants == CANONICAL_VARIANT_IDS, "canonical variant identities or order differ")
    _require(months == CANONICAL_MONTHS, "canonical months are missing, duplicate, or reordered")
    _require(sleeves == SOURCE_SLEEVES, "source sleeve order differs")
    returns = _validated_return_cube(payload["returns"], CANONICAL_SHAPE)
    return AdaptedPanel(
        dataset_kind="value_blind_canonical_panel",
        dataset_id=PRIVATE_PANEL_SHA256,
        variant_ids=variants,
        months=months,
        sleeve_order=POLICY_SLEEVES,
        returns=returns,
    )


def adapt_synthetic_fixture(payload: Mapping[str, Any]) -> AdaptedPanel:
    """Validate an explicitly synthetic fixture; this is the only smaller-input API."""

    _require(type(payload) is dict and set(payload) == _SYNTHETIC_KEYS, "synthetic adapter schema differs")
    _require(payload["schema_version"] == "5.0-synthetic", "synthetic adapter version differs")
    _require(payload["artifact"] == "canonical_strategic_runtime_v5_synthetic_fixture", "synthetic artifact differs")
    _require(payload["dataset_kind"] == "synthetic_fixture", "only synthetic fixtures are accepted")
    _validate_protocol_hashes(payload["protocol_hashes"])
    fixture_id = payload["fixture_id"]
    _require(isinstance(fixture_id, str) and fixture_id.startswith("synthetic_canonical_strategic_runtime_v5_"), "synthetic fixture id differs")
    variants = tuple(payload["variant_ids"])
    months = tuple(payload["months"])
    sleeves = tuple(payload["source_sleeve_order"])
    _require(0 < len(variants) <= CANONICAL_VARIANT_COUNT and len(set(variants)) == len(variants), "synthetic variants differ")
    _require(12 <= len(months) <= CANONICAL_MONTH_COUNT and months == _calendar_months(months[0], months[-1]), "synthetic months must be contiguous")
    _require(sleeves == SOURCE_SLEEVES, "source sleeve order differs")
    returns = _validated_return_cube(payload["returns"], (len(variants), len(months), len(SOURCE_SLEEVES)))
    return AdaptedPanel("synthetic_fixture", fixture_id, variants, months, POLICY_SLEEVES, returns)


def _weights(value: Sequence[float], *, name: str) -> np.ndarray:
    array = np.asarray(value, dtype=np.float64)
    _require(array.shape == (6,) and bool(np.isfinite(array).all()), f"{name} must contain six finite values")
    _require(bool((array >= 0.0).all()) and abs(float(array.sum()) - 1.0) <= 1e-12, f"{name} must be nonnegative and sum to one")
    return array


def _validated_cost_multiplier(value: float) -> float:
    _require(type(value) in (int, float) and float(value) in ALLOWED_COST_MULTIPLIERS, "cost multiplier must be exactly 1.0, 1.5, or 2.0")
    return float(value)


def trading_cost_fraction(
    target_weights: Sequence[float],
    pretrade_weights: Sequence[float],
    *,
    cost_multiplier: float = 1.0,
    fx_sensitivity: bool = False,
) -> float:
    _require(type(fx_sensitivity) is bool, "FX sensitivity must be Boolean")
    target = _weights(target_weights, name="target weights")
    pretrade = _weights(pretrade_weights, name="pretrade weights")
    multiplier = _validated_cost_multiplier(cost_multiplier)
    bps = np.asarray(BASE_TRADE_COST_BPS, dtype=np.float64)
    if fx_sensitivity:
        bps = bps + np.asarray((3.0, 3.0, 3.0, 3.0, 3.0, 0.0))
    return float(np.dot(np.abs(target - pretrade), bps) / 10_000.0 * multiplier)


def apply_recurrence(
    target_weights: Sequence[float],
    pretrade_weights: Sequence[float],
    origin_returns: Sequence[float],
    *,
    cost_multiplier: float = 1.0,
    fx_sensitivity: bool = False,
) -> RecurrenceResult:
    target = _weights(target_weights, name="target weights")
    pretrade = _weights(pretrade_weights, name="pretrade weights")
    returns = np.asarray(origin_returns, dtype=np.float64)
    _require(returns.shape == (6,) and bool(np.isfinite(returns).all()) and bool((returns > -1.0).all()), "origin returns differ")
    gross = float(np.dot(target, 1.0 + returns))
    cost = trading_cost_fraction(target, pretrade, cost_multiplier=cost_multiplier, fx_sensitivity=fx_sensitivity)
    fund_factor = gross - cost
    _require(math.isfinite(gross) and gross > 0.0, "gross factor must be finite and positive")
    _require(math.isfinite(fund_factor) and fund_factor > 0.0, "fund factor after trading cost must be finite and positive")
    next_weights = target * (1.0 + returns) / gross
    _require(bool(np.isfinite(next_weights).all()) and abs(float(next_weights.sum()) - 1.0) <= 1e-12, "next pretrade weights differ")
    return RecurrenceResult(gross, cost, fund_factor, fund_factor - 1.0, tuple(float(x) for x in next_weights))


def apply_cost_sensitivities(
    target_weights: Sequence[float],
    pretrade_weights: Sequence[float],
    origin_returns: Sequence[float],
    *,
    fx_sensitivity: bool = False,
) -> dict[float, RecurrenceResult]:
    """Reapply the frozen target at every allowed cost multiplier."""

    target = tuple(float(value) for value in _weights(target_weights, name="target weights"))
    return {
        multiplier: apply_recurrence(
            target,
            pretrade_weights,
            origin_returns,
            cost_multiplier=multiplier,
            fx_sensitivity=fx_sensitivity,
        )
        for multiplier in ALLOWED_COST_MULTIPLIERS
    }


def static_decision(
    anchor_id: str,
    pretrade_weights: Sequence[float],
    month: str,
    *,
    first_origin: bool = False,
    cost_multiplier: float = 1.0,
    fx_sensitivity: bool = False,
) -> StaticDecision:
    _require(anchor_id in ANCHORS, "unknown static anchor")
    _require(type(fx_sensitivity) is bool, "FX sensitivity must be Boolean")
    _validated_cost_multiplier(cost_multiplier)
    pretrade = _weights(pretrade_weights, name="pretrade weights")
    anchor = np.asarray(ANCHORS[anchor_id], dtype=np.float64)
    _require(month in CANONICAL_MONTHS, "static month must be canonical")
    if first_origin:
        _require(month == "2012-09", "first origin must be 2012-09")
        _require(bool(np.allclose(pretrade, anchor, rtol=0.0, atol=1e-12)), "first-origin pretrade weights must equal the anchor")
        return StaticDecision(True, False, False, tuple(anchor), 0.0, 0.0, None)
    drift = tuple(abs(_d12(value) - _d12(target)) for value, target in zip(pretrade, anchor))
    triggered = month.endswith("-01") or any(
        (
            drift[index] > Decimal("0.02")
            and (drift[index] / _d12(anchor[index]) > Decimal("0.20") if anchor[index] > 0.0 else True)
        )
        for index in range(6)
    )
    if not triggered:
        return StaticDecision(True, False, False, tuple(float(x) for x in pretrade), 0.0, 0.0, None)
    turnover = 0.5 * float(np.abs(anchor - pretrade).sum())
    if turnover > float(TURNOVER_CEILING):
        return StaticDecision(False, True, False, tuple(anchor), turnover, 0.0, "static_per_rebalance_turnover_breach")
    cost = trading_cost_fraction(anchor, pretrade, cost_multiplier=cost_multiplier, fx_sensitivity=fx_sensitivity)
    return StaticDecision(True, True, True, tuple(anchor), turnover, cost, None)


def _validated_estimation_sample(
    prior_returns: Sequence[Sequence[float]],
    mode: OptimizerEstimationMode,
) -> np.ndarray:
    _require(type(mode) is OptimizerEstimationMode, "optimizer estimation mode differs")
    sample = np.asarray(prior_returns, dtype=np.float64)
    _require(sample.ndim == 2 and sample.shape[1] == 6, "prior sample shape differs")
    observations = sample.shape[0]
    valid_length = {
        OptimizerEstimationMode.primary_expanding: observations >= 60,
        OptimizerEstimationMode.fixed_36: observations == 36,
        OptimizerEstimationMode.fixed_60: observations == 60,
        OptimizerEstimationMode.fixed_84: observations == 84,
        OptimizerEstimationMode.leave_era: observations >= 36,
    }[mode]
    _require(valid_length, f"prior sample length differs for {mode.value}")
    _require(bool(np.isfinite(sample).all()) and bool((sample > -1.0).all()), "prior returns differ")
    return sample


def estimate_nw_oas(
    prior_returns: Sequence[Sequence[float]],
    mode: OptimizerEstimationMode = OptimizerEstimationMode.primary_expanding,
) -> _PriorEstimate:
    sample = _validated_estimation_sample(prior_returns, mode)
    n = sample.shape[0]
    mean = sample.mean(axis=0)
    mean_mid = 12.0 * mean
    centered = sample - mean
    lag = min(12, math.floor(4.0 * (n / 100.0) ** (2.0 / 9.0)))
    gamma0 = np.sum(centered * centered, axis=0) / n
    long_run = np.array(gamma0, copy=True)
    for k in range(1, lag + 1):
        gamma = np.sum(centered[k:] * centered[:-k], axis=0) / n
        long_run += 2.0 * (1.0 - k / (lag + 1.0)) * gamma
    standard_error = np.sqrt(np.maximum(long_run, 0.0) / n)
    half_width = np.maximum(0.005, 1.96 * 12.0 * standard_error)

    covariance = 12.0 * np.cov(sample, rowvar=False, ddof=1)
    covariance = (covariance + covariance.T) / 2.0
    p = 6
    mu = float(np.trace(covariance) / p)
    trace_s2 = float(np.sum(covariance * covariance.T))
    trace_squared = float(np.trace(covariance) ** 2)
    numerator = (1.0 - 2.0 / p) * trace_s2 + trace_squared
    denominator = (n + 1.0 - 2.0 / p) * (trace_s2 - trace_squared / p)
    alpha = 1.0 if not math.isfinite(denominator) or denominator <= 0.0 else float(np.clip(numerator / denominator, 0.0, 1.0))
    shrunk = (1.0 - alpha) * covariance + alpha * mu * np.eye(p)
    shrunk = (shrunk + shrunk.T) / 2.0
    try:
        eigenvalues = np.linalg.eigvalsh(shrunk)
    except np.linalg.LinAlgError as exc:
        raise CanonicalStrategicRuntimeV5Error("OAS eigen decomposition failed") from exc
    maximum = float(eigenvalues[-1])
    minimum = float(eigenvalues[0])
    if minimum <= maximum * 1e-10:
        shrunk = shrunk + np.eye(p) * max(1e-12, maximum * 1e-10 - minimum)
    shrunk = (shrunk + shrunk.T) / 2.0
    try:
        final_eigenvalues = np.linalg.eigvalsh(shrunk)
    except np.linalg.LinAlgError as exc:
        raise CanonicalStrategicRuntimeV5Error("OAS post-floor eigen decomposition failed") from exc
    _require(bool(np.isfinite(shrunk).all()) and float(final_eigenvalues[0]) > 0.0, "OAS covariance is not positive definite")
    for array in (mean_mid, half_width, shrunk):
        array.setflags(write=False)
    return _PriorEstimate(n, lag, mean_mid, half_width, shrunk, alpha)


@lru_cache(maxsize=1)
def grid_weight_units() -> tuple[tuple[int, ...], ...]:
    values = tuple(
        units
        for units in product(*(range(lower, upper + 1) for lower, upper in GRID_BOUNDS))
        if sum(units) == GRID_UNITS
    )
    _require(len(values) == GRID_CANDIDATE_COUNT, "optimizer grid candidate count differs")
    return values


def canonical_decimal_12(value: int | float | Decimal | np.integer | np.floating) -> str:
    """Return the protocol's finite canonical fixed-point 12-decimal text."""

    _require(not isinstance(value, (bool, np.bool_)), "boolean values cannot be serialized")
    if isinstance(value, Decimal):
        numeric = value
    elif isinstance(value, (int, np.integer)):
        numeric = Decimal(int(value))
    elif isinstance(value, (float, np.floating)):
        numeric_float = float(value)
        _require(math.isfinite(numeric_float), "serialized value must be finite")
        rendered = format(numeric_float, ".12f")
        return "0.000000000000" if rendered == "-0.000000000000" else rendered
    else:
        raise CanonicalStrategicRuntimeV5Error("value is not numeric")
    _require(numeric.is_finite(), "serialized value must be finite")
    precision = max(50, len(numeric.as_tuple().digits) + abs(numeric.as_tuple().exponent) + 20)
    try:
        with localcontext() as context:
            context.prec = precision
            rounded = numeric.quantize(Decimal("0.000000000001"), rounding=ROUND_HALF_EVEN)
    except InvalidOperation as exc:
        raise CanonicalStrategicRuntimeV5Error("value cannot be serialized") from exc
    if rounded == 0:
        rounded = Decimal("0.000000000000")
    return format(rounded, ".12f")


def _d12(value: float) -> Decimal:
    return Decimal(canonical_decimal_12(value))


def _decimal_trade_cost(weights: tuple[Decimal, ...], pretrade: tuple[Decimal, ...], multiplier: Decimal) -> Decimal:
    bps = tuple(Decimal(format(value, ".12f")) for value in BASE_TRADE_COST_BPS)
    return sum(abs(weight - prior) * cost for weight, prior, cost in zip(weights, pretrade, bps)) / Decimal(10_000) * multiplier


def optimizer_decision(
    prior_returns: Sequence[Sequence[float]],
    pretrade_weights: Sequence[float],
    design_tier: str,
    estimation_mode: OptimizerEstimationMode,
) -> OptimizerDecision:
    """Select a primary-cost target after internally validating and estimating history."""

    _require(design_tier in RISK_BANDS, "unknown optimizer design tier")
    pretrade_float = _weights(pretrade_weights, name="pretrade weights")
    prior = estimate_nw_oas(prior_returns, estimation_mode)
    _require(prior.mean_mid.shape == (6,) and prior.mean_half_width.shape == (6,) and prior.covariance.shape == (6, 6), "prior estimate dimensions differ")
    with localcontext() as context:
        context.prec = 50
        midpoint = tuple(_d12(value) for value in prior.mean_mid)
        width = tuple(_d12(value) for value in prior.mean_half_width)
        covariance = tuple(tuple(_d12(value) for value in row) for row in prior.covariance)
        pretrade = tuple(_d12(value) for value in pretrade_float)
        multiplier = Decimal("1.000000000000")
        lower, lower_inclusive, upper = RISK_BANDS[design_tier]
        lower_variance = lower * lower
        upper_variance = upper * upper
        best: tuple[Decimal, Decimal, tuple[int, ...], Decimal] | None = None
        feasible = 0
        for units in grid_weight_units():
            weights = tuple(Decimal(unit) * GRID_STEP for unit in units)
            turnover = Decimal("0.5") * sum(abs(weight - prior_weight) for weight, prior_weight in zip(weights, pretrade))
            if turnover > TURNOVER_CEILING:
                continue
            variance = Decimal("1.25") * sum(
                weights[i] * covariance[i][j] * weights[j]
                for i in range(6)
                for j in range(6)
            )
            lower_ok = variance >= lower_variance if lower_inclusive else variance > lower_variance
            if not lower_ok or variance > upper_variance:
                continue
            feasible += 1
            cost = _decimal_trade_cost(weights, pretrade, multiplier)
            objective = (
                sum(weights[i] * (midpoint[i] - width[i]) for i in range(6))
                - Decimal("0.5") * variance
                - Decimal(12) * cost
            )
            candidate = (objective, turnover, units, cost)
            if best is None or objective > best[0] or (
                objective == best[0] and (turnover < best[1] or (turnover == best[1] and units < best[2]))
            ):
                best = candidate
        if best is None:
            return OptimizerDecision("origin_infeasible", GRID_CANDIDATE_COUNT, 0)
        objective, turnover, units, cost = best
        weights = tuple(float(Decimal(unit) * GRID_STEP) for unit in units)
        return OptimizerDecision(
            "selected_research_target",
            GRID_CANDIDATE_COUNT,
            feasible,
            units,
            weights,
            canonical_decimal_12(objective),
            float(turnover),
            float(cost),
        )


def initial_trend_memory() -> TrendMemory:
    return TrendMemory(("full",) * 5, (None,) * 5, (0,) * 5)


def _validate_trend_memory(memory: TrendMemory) -> None:
    _require(type(memory) is TrendMemory, "trend memory differs")
    _require(
        type(memory.effective_states) is tuple
        and type(memory.pending_states) is tuple
        and type(memory.pending_counts) is tuple
        and len(memory.effective_states) == len(memory.pending_states) == len(memory.pending_counts) == 5,
        "trend memory differs",
    )
    for effective, pending, count in zip(memory.effective_states, memory.pending_states, memory.pending_counts):
        _require(type(effective) is str and effective in ("full", "half"), "trend memory differs")
        _require(pending is None or (type(pending) is str and pending in ("full", "half")), "trend memory differs")
        _require(type(count) is int and count in (0, 1), "trend memory differs")
        _require((pending is None) == (count == 0), "trend memory differs")
        _require(pending is None or pending != effective, "trend memory differs")


def _sign(value: float) -> int:
    return 1 if value > 0.0 else (-1 if value < 0.0 else 0)


def trend_scores(prior_returns: Sequence[Sequence[float]]) -> tuple[float | None, ...]:
    history = np.asarray(prior_returns, dtype=np.float64)
    _require(history.ndim == 2 and history.shape[1] == 6, "trend history shape differs")
    _require(bool(np.isfinite(history).all()) and bool((history > -1.0).all()), "trend history returns differ")
    if history.shape[0] < 12:
        return (None,) * 5
    scores: list[float] = []
    for sleeve in range(5):
        signs = []
        for window in (3, 6, 12):
            compounded = float(np.prod(1.0 + history[-window:, sleeve]) - 1.0)
            signs.append(_sign(compounded))
        scores.append(sum(signs) / 3.0)
    return tuple(scores)


def lagged_trend_decision(
    prior_returns: Sequence[Sequence[float]],
    anchor_id: str,
    memory: TrendMemory | None = None,
) -> TrendDecision:
    _require(anchor_id in ANCHORS, "unknown trend anchor")
    current = memory or initial_trend_memory()
    _validate_trend_memory(current)
    scores = trend_scores(prior_returns)
    if scores[0] is None:
        return TrendDecision(tuple(ANCHORS[anchor_id]), scores, True, current)
    effective = list(current.effective_states)
    pending = list(current.pending_states)
    counts = list(current.pending_counts)
    for index, score in enumerate(scores):
        desired = "full" if score is not None and score > 0.0 else "half"
        if desired == effective[index]:
            pending[index], counts[index] = None, 0
        elif pending[index] == desired:
            counts[index] += 1
            if counts[index] >= 2:
                effective[index], pending[index], counts[index] = desired, None, 0
        else:
            pending[index], counts[index] = desired, 1
    anchor = ANCHORS[anchor_id]
    if all(state == "full" for state in effective):
        target = list(anchor)
    else:
        target = [anchor[index] * (1.0 if effective[index] == "full" else 0.5) for index in range(5)]
        removed = sum(anchor[index] - target[index] for index in range(5))
        target.append(anchor[5] + removed)
    next_memory = TrendMemory(tuple(effective), tuple(pending), tuple(counts))
    return TrendDecision(tuple(target), scores, False, next_memory)


def nominal_metrics(
    fund_returns: Sequence[float],
    turnovers: Sequence[float],
    trading_costs: Sequence[float],
) -> dict[str, float]:
    returns = np.asarray(fund_returns, dtype=np.float64)
    turnover = np.asarray(turnovers, dtype=np.float64)
    costs = np.asarray(trading_costs, dtype=np.float64)
    n = returns.size
    _require(returns.ndim == turnover.ndim == costs.ndim == 1 and n == turnover.size == costs.size, "metric series lengths differ")
    _require(n >= 20, "nominal metrics require at least 20 returns")
    _require(bool(np.isfinite(returns).all()) and bool((returns > -1.0).all()), "metric returns differ")
    _require(bool(np.isfinite(turnover).all()) and bool((turnover >= 0.0).all()), "turnover series differs")
    _require(bool(np.isfinite(costs).all()) and bool((costs >= 0.0).all()), "trading-cost series differs")
    geometric = math.exp(12.0 / n * float(np.log1p(returns).sum())) - 1.0
    volatility = float(np.std(returns, ddof=1) * math.sqrt(12.0))
    wealth = np.cumprod(1.0 + returns)
    peaks = np.maximum.accumulate(np.concatenate(([1.0], wealth)))
    drawdown = float(np.max(1.0 - wealth / peaks[1:]))
    ordered = np.sort(returns)
    q = 0.05 * n
    m = math.floor(q)
    fraction = q - m
    tail_sum = float(ordered[:m].sum())
    if fraction != 0.0:
        tail_sum += fraction * float(ordered[m])
    expected_shortfall = -tail_sum / q
    result = {
        "pre_tax_nominal_geometric_return": geometric,
        "annualized_volatility": volatility,
        "maximum_drawdown_magnitude": drawdown,
        "expected_shortfall_5pct": expected_shortfall,
        "annualized_turnover": 12.0 / n * float(turnover.sum()),
        "annualized_trading_cost": 12.0 / n * float(costs.sum()),
    }
    _require(all(math.isfinite(value) for value in result.values()), "nominal metric is nonfinite")
    return result


def _aggregate_metrics(metrics_by_variant: Mapping[str, Mapping[str, float]]) -> dict[str, float]:
    for item in metrics_by_variant.values():
        _require(set(item) == set(METRIC_DIRECTIONS), "variant metric schema differs")
        _require(all(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)) for value in item.values()), "variant metric differs")
    return {
        key: (min(float(item[key]) for item in metrics_by_variant.values()) if direction == "maximize" else max(float(item[key]) for item in metrics_by_variant.values()))
        for key, direction in METRIC_DIRECTIONS.items()
    }


def conservative_metrics(metrics_by_variant: Mapping[str, Mapping[str, float]]) -> dict[str, float]:
    """Aggregate only an exact complete mapping of all canonical proxy variants."""

    _require(type(metrics_by_variant) is dict, "canonical variant metrics must be a mapping")
    _require(set(metrics_by_variant) == set(CANONICAL_VARIANT_IDS) and len(metrics_by_variant) == CANONICAL_VARIANT_COUNT, "canonical aggregation requires all 135 exact variant IDs")
    return _aggregate_metrics(metrics_by_variant)


def conservative_synthetic_metrics(metrics_by_variant: Mapping[str, Mapping[str, float]]) -> dict[str, float]:
    """Aggregate a smaller, explicitly synthetic metric mapping for tests."""

    _require(type(metrics_by_variant) is dict and 0 < len(metrics_by_variant) <= CANONICAL_VARIANT_COUNT, "synthetic variant metrics must be a nonempty bounded mapping")
    _require(all(isinstance(key, str) and key.startswith("synthetic_") for key in metrics_by_variant), "synthetic variant IDs must be explicit")
    return _aggregate_metrics(metrics_by_variant)


def within_tier_dominates(candidate_a: Mapping[str, Any], candidate_b: Mapping[str, Any]) -> bool:
    _require(set(candidate_a) == {"candidate_id", "design_tier", "metrics"}, "candidate A schema differs")
    _require(set(candidate_b) == {"candidate_id", "design_tier", "metrics"}, "candidate B schema differs")
    _require(candidate_a["design_tier"] == candidate_b["design_tier"] and candidate_a["design_tier"] in ANCHORS, "cross-tier dominance is prohibited")
    metrics_a = candidate_a["metrics"]
    metrics_b = candidate_b["metrics"]
    _require(type(metrics_a) is dict and type(metrics_b) is dict and set(metrics_a) == set(metrics_b) == set(METRIC_DIRECTIONS), "dominance metric schema differs")
    no_worse = True
    strictly_better = False
    for key, direction in METRIC_DIRECTIONS.items():
        a, b = float(metrics_a[key]), float(metrics_b[key])
        _require(math.isfinite(a) and math.isfinite(b), "dominance metric is nonfinite")
        if direction == "maximize":
            no_worse = no_worse and a >= b - COMPARISON_TOLERANCE
            strictly_better = strictly_better or a > b + STRICT_IMPROVEMENT_TOLERANCE
        else:
            no_worse = no_worse and a <= b + COMPARISON_TOLERANCE
            strictly_better = strictly_better or a < b - STRICT_IMPROVEMENT_TOLERANCE
    return no_worse and strictly_better


def active_bootstrap_seed() -> int:
    material = f"{PROTOCOL_HASHES['v4']}|active_return_IUT|12".encode("ascii")
    return int(hashlib.sha256(material).hexdigest()[:16], 16)


__all__ = (
    "AUTHORITY",
    "ANCHORS",
    "AdaptedPanel",
    "CanonicalStrategicRuntimeV5Error",
    "OptimizerDecision",
    "OptimizerEstimationMode",
    "PROTOCOL_HASHES",
    "RecurrenceResult",
    "StaticDecision",
    "TrendDecision",
    "TrendMemory",
    "active_bootstrap_seed",
    "adapt_synthetic_fixture",
    "adapt_value_blind_panel",
    "apply_cost_sensitivities",
    "apply_recurrence",
    "canonical_variant_ids",
    "canonical_decimal_12",
    "conservative_metrics",
    "conservative_synthetic_metrics",
    "estimate_nw_oas",
    "grid_weight_units",
    "initial_trend_memory",
    "lagged_trend_decision",
    "nominal_metrics",
    "optimizer_decision",
    "static_decision",
    "trading_cost_fraction",
    "trend_scores",
    "within_tier_dominates",
)
