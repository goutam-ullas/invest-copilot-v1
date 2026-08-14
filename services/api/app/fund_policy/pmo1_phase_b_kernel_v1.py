"""Pure PMO1 Phase B translation and inference kernel.

No filesystem, environment, database, network, broker, or private-value access is
permitted here. Callers provide already authenticated rows; synthetic tests cover
the complete state and inference contracts.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Mapping, Sequence

import numpy as np


class PMO1PhaseBError(ValueError):
    pass


SLEEVES = (
    "global_public_equity",
    "eur_high_quality_nominal_bonds",
    "global_inflation_linked_bonds_eur_hedged",
    "gold",
    "broad_commodities",
    "eur_cash_and_short_sovereigns",
)
CLAIMS = ("growth_lower", "inflation_higher", "credit_wider", "real_yield_higher")
CANDIDATES = (
    "T1_core_stagger_25",
    "T2_core_stagger_50",
    "T3_confidence_hysteresis_stagger_25",
    "T4_inflation_only_hysteresis_stagger_25",
)
COMPARATORS = ("N0", "N1", "N2")
COST_BPS = (14.0, 14.0, 15.0, 14.0, 22.5, 12.0)
ACTIVE_CAPS = (0.075, 0.075, 0.05, 0.05, 0.05, 0.10)
DIRECTION_MATRIX = (
    (-0.60, -0.10, -0.40, -0.15),
    (0.35, -0.45, 0.20, -0.25),
    (0.15, 0.25, 0.10, -0.20),
    (0.10, 0.15, 0.10, -0.25),
    (-0.10, 0.25, -0.10, 0.05),
    (0.10, -0.10, 0.10, 0.80),
)
SPEEDS = {
    "T1_core_stagger_25": 0.25,
    "T2_core_stagger_50": 0.50,
    "T3_confidence_hysteresis_stagger_25": 0.25,
    "T4_inflation_only_hysteresis_stagger_25": 0.25,
    "N1": 1.0,
    "N2": 1.0,
}
BOUNDARIES = {"N0": 0.0, "N1": -0.005, "N2": -0.005}
TOLERANCE = 1e-12
LINEAGE_SHA256 = "48ba25321f3867940dee0e14aa80c3d3e9db57842d04d2410494dae5a8cafc5e"
ALLOWED_STATUSES = {"PROBABILITY", "ABSTAIN", "UNRESOLVED_LABEL", "UNSCOREABLE_CLIMATOLOGY"}


@dataclass(frozen=True)
class HysteresisState:
    active_sign: int = 0
    emitted_level: float = 0.0
    pending_kind: str = "none"
    pending_sign: int = 0
    pending_count: int = 0


@dataclass(frozen=True)
class TrendState:
    effective: str = "full"
    pending: str = "none"
    pending_count: int = 0


@dataclass(frozen=True)
class MonthInput:
    origin: date
    probabilities: Mapping[str, float | None]
    statuses: Mapping[str, str]
    sleeve_returns: tuple[float, ...]


@dataclass(frozen=True)
class PrehistoryInput:
    month_end: date
    sleeve_returns: tuple[float, ...]


@dataclass(frozen=True)
class BookState:
    pretrade: tuple[float, ...]
    wealth: float = 1.0


@dataclass(frozen=True)
class PathResult:
    candidate_id: str
    valid: bool
    returns: tuple[float, ...]
    turnovers: tuple[float, ...]
    costs: tuple[float, ...]
    active_l1: tuple[float, ...]
    targets: tuple[tuple[float, ...], ...]
    failure: str | None = None
    zero_cost_returns: tuple[float, ...] = field(default_factory=tuple)
    cost_1_5x_returns: tuple[float, ...] = field(default_factory=tuple)
    cost_2x_returns: tuple[float, ...] = field(default_factory=tuple)
    fx_sensitivity_returns: tuple[float, ...] = field(default_factory=tuple)
    tax_sensitivity_returns: tuple[float, ...] = field(default_factory=tuple)
    cost_drag: Mapping[str, float] | None = None
    reporting_metrics: Mapping[str, Mapping[str, float]] | None = None


@dataclass(frozen=True)
class SimulationResult:
    paths: Mapping[str, PathResult]
    generator_returns: tuple[float, ...]
    comparator_targets: tuple[tuple[float, ...], ...]


@dataclass(frozen=True)
class EvaluationResult:
    raw_p: Mapping[str, float]
    holm_rejected: Mapping[str, bool]
    training_passed: Mapping[str, bool]
    validation_passed: Mapping[str, bool]
    validation_log_growth_difference: Mapping[str, float | None]
    selected: str


@dataclass(frozen=True)
class FrontierEvidence:
    frontier_id: str
    validation_log_growth_difference: float
    validation_turnover: float
    volatility_mismatch: float
    drawdown_worsening: float
    es_relative_worsening: float
    active_l1: tuple[float, ...]
    lineage_document: bytes
    variants: tuple["VariantEvidence", ...]
    monthly_feasibility_passed: bool


@dataclass(frozen=True)
class VariantEvidence:
    variant_id: str
    validation_log_growth_difference: float
    input_path_sha256: str
    output_path_sha256: str


def _finite(value: float) -> float:
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise PMO1PhaseBError("nonfinite numeric input")
    return float(value)


def _vector(values: Sequence[float], *, length: int = 6) -> tuple[float, ...]:
    if len(values) != length:
        raise PMO1PhaseBError("vector cardinality differs")
    return tuple(_finite(value) for value in values)


def _weights(values: Sequence[float]) -> tuple[float, ...]:
    result = _vector(values)
    if any(value < -TOLERANCE or value > 1.0 + TOLERANCE for value in result):
        raise PMO1PhaseBError("weights outside long-only bounds")
    if abs(math.fsum(result) - 1.0) > TOLERANCE:
        raise PMO1PhaseBError("weights do not sum to one")
    return result


def _next_month_end(value: date) -> date:
    if (value + timedelta(days=1)).day != 1:
        raise PMO1PhaseBError("date is not a month end")
    next_month = value + timedelta(days=1)
    following_month = date(
        next_month.year + (next_month.month == 12),
        1 if next_month.month == 12 else next_month.month + 1,
        1,
    )
    return following_month - timedelta(days=1)


def _validate_chronology(months: Sequence[MonthInput], prehistory: Sequence[PrehistoryInput]) -> None:
    if len(months) != 72:
        raise PMO1PhaseBError("Phase B requires exactly 72 origins")
    expected_origins = [date(2017, 9, 30)]
    for _ in range(71):
        expected_origins.append(_next_month_end(expected_origins[-1]))
    if [item.origin for item in months] != expected_origins:
        raise PMO1PhaseBError("Phase B origin chronology differs")
    if not 24 <= len(prehistory) <= 60:
        raise PMO1PhaseBError("prehistory cardinality differs")
    if prehistory[-1].month_end != date(2017, 9, 30):
        raise PMO1PhaseBError("prehistory endpoint differs")
    for previous, current in zip(prehistory, prehistory[1:]):
        if current.month_end != _next_month_end(previous.month_end):
            raise PMO1PhaseBError("prehistory chronology differs")
    for item in prehistory:
        if (item.month_end + timedelta(days=1)).day != 1:
            raise PMO1PhaseBError("prehistory date is not month end")
        returns = _vector(item.sleeve_returns)
        if any(value <= -1.0 for value in returns):
            raise PMO1PhaseBError("prehistory return at or below minus one")


def centered_signal(probability: float | None, status: str, claim: str) -> float:
    if claim not in CLAIMS or status not in ALLOWED_STATUSES:
        raise PMO1PhaseBError("forecast status or claim differs")
    if status != "PROBABILITY":
        if probability is not None:
            raise PMO1PhaseBError("missing forecast status carries probability")
        return 0.0
    if probability is None:
        raise PMO1PhaseBError("probability status lacks value")
    value = _finite(probability)
    if not 0.0 <= value <= 1.0:
        raise PMO1PhaseBError("probability outside unit interval")
    return 0.0 if claim == "credit_wider" else 2.0 * value - 1.0


def confidence_signal(centered: float) -> float:
    value = _finite(centered)
    if not -1.0 <= value <= 1.0:
        raise PMO1PhaseBError("centered probability outside bounds")
    if abs(value) <= 0.10:
        return 0.0
    return math.copysign((abs(value) - 0.10) / 0.90, value)


def advance_hysteresis(state: HysteresisState, centered: float) -> HysteresisState:
    e = _finite(centered)
    if state.active_sign not in {-1, 0, 1} or state.pending_kind not in {"none", "entry", "exit", "reversal"}:
        raise PMO1PhaseBError("hysteresis state differs")
    sign = 1 if e > 0.0 else (-1 if e < 0.0 else 0)
    magnitude = abs(e)
    current = confidence_signal(e)
    if state.active_sign == 0:
        if magnitude < 0.20:
            return HysteresisState()
        if state.pending_kind == "entry" and state.pending_sign == sign and state.pending_count == 1:
            return HysteresisState(sign, current, "none", 0, 0)
        return HysteresisState(0, 0.0, "entry", sign, 1)
    active = state.active_sign
    if magnitude <= 0.10:
        if state.pending_kind == "exit" and state.pending_count == 1:
            return HysteresisState()
        return HysteresisState(active, state.emitted_level, "exit", 0, 1)
    if sign == active:
        return HysteresisState(active, current, "none", 0, 0)
    if magnitude < 0.20:
        return HysteresisState(active, state.emitted_level, "none", 0, 0)
    if state.pending_kind == "reversal" and state.pending_sign == sign and state.pending_count == 1:
        return HysteresisState(sign, current, "none", 0, 0)
    return HysteresisState(active, state.emitted_level, "reversal", sign, 1)


def horizon_total_return(values: Sequence[float], horizon: int) -> float:
    if horizon not in {3, 6, 12} or len(values) < horizon:
        raise PMO1PhaseBError("trend history differs")
    wealth = 1.0
    for value in values[-horizon:]:
        numeric = _finite(value)
        if numeric <= -1.0:
            raise PMO1PhaseBError("trend return at or below minus one")
        wealth *= 1.0 + numeric
    return wealth - 1.0


def trend_desired(values: Sequence[float]) -> str:
    signs = []
    for horizon in (3, 6, 12):
        value = horizon_total_return(values, horizon)
        signs.append(1 if value > 0.0 else (-1 if value < 0.0 else 0))
    return "full" if math.fsum(signs) / 3.0 > 0.0 else "half"


def advance_trend(state: TrendState, desired: str) -> TrendState:
    if state.effective not in {"full", "half"} or desired not in {"full", "half"}:
        raise PMO1PhaseBError("trend state differs")
    if desired == state.effective:
        return TrendState(state.effective, "none", 0)
    if state.pending == desired and state.pending_count == 1:
        return TrendState(desired, "none", 0)
    return TrendState(state.effective, desired, 1)


def weighted_covariance(rows: Sequence[Sequence[float]]) -> tuple[tuple[float, ...], ...]:
    if len(rows) < 24:
        raise PMO1PhaseBError("insufficient covariance history")
    selected = [_vector(row) for row in rows[-60:]]
    raw_weights = [0.94 ** (len(selected) - 1 - index) for index in range(len(selected))]
    total = math.fsum(raw_weights)
    weights = [value / total for value in raw_weights]
    means = [math.fsum(weights[k] * selected[k][i] for k in range(len(selected))) for i in range(6)]
    denominator = 1.0 - math.fsum(value * value for value in weights)
    if denominator <= 0.0:
        raise PMO1PhaseBError("covariance denominator differs")
    raw = [[0.0] * 6 for _ in range(6)]
    for i in range(6):
        for j in range(6):
            raw[i][j] = math.fsum(
                weights[k] * (selected[k][i] - means[i]) * (selected[k][j] - means[j])
                for k in range(len(selected))
            ) / denominator
    result = [[0.0] * 6 for _ in range(6)]
    for i in range(6):
        for j in range(6):
            symmetric = 0.5 * (raw[i][j] + raw[j][i])
            result[i][j] = symmetric if i == j else 0.5 * symmetric
            if i == j:
                result[i][j] = symmetric
    # The preceding assignment is equivalent to 0.5*C + 0.5*diag(C).
    matrix = tuple(tuple(row) for row in result)
    validate_psd(matrix)
    return matrix


def validate_psd(matrix: Sequence[Sequence[float]]) -> None:
    rows = tuple(_vector(row) for row in matrix)
    if any(abs(rows[i][j] - rows[j][i]) > TOLERANCE for i in range(6) for j in range(6)):
        raise PMO1PhaseBError("covariance is not symmetric")
    lower = [[0.0] * 6 for _ in range(6)]
    diagonal = [0.0] * 6
    for j in range(6):
        lower[j][j] = 1.0
        pivot = rows[j][j] - math.fsum(lower[j][k] * lower[j][k] * diagonal[k] for k in range(j))
        if pivot < -TOLERANCE:
            raise PMO1PhaseBError("covariance is not positive semidefinite")
        diagonal[j] = 0.0 if pivot <= 0.0 else pivot
        for i in range(j + 1, 6):
            residual = rows[i][j] - math.fsum(lower[i][k] * lower[j][k] * diagonal[k] for k in range(j))
            if diagonal[j] > 0.0:
                lower[i][j] = residual / diagonal[j]
            elif abs(residual) > TOLERANCE:
                raise PMO1PhaseBError("zero PSD pivot has nonzero residual")
            else:
                lower[i][j] = 0.0


def tracking_variance(overlay: Sequence[float], covariance: Sequence[Sequence[float]]) -> float:
    values = _vector(overlay)
    rows = tuple(_vector(row) for row in covariance)
    variance = 12.0 * math.fsum(values[i] * rows[i][j] * values[j] for i in range(6) for j in range(6))
    if variance < -TOLERANCE:
        raise PMO1PhaseBError("negative tracking variance")
    return 0.0 if variance <= 0.0 else variance


def raw_macro_overlay(signals: Sequence[float]) -> tuple[float, ...]:
    values = _vector(signals, length=4)
    result = tuple(math.fsum(DIRECTION_MATRIX[i][j] * values[j] for j in range(4)) for i in range(6))
    if abs(math.fsum(result)) > TOLERANCE:
        raise PMO1PhaseBError("direction matrix is not zero sum")
    return result


def cap_overlay(
    raw: Sequence[float], base: Sequence[float], covariance: Sequence[Sequence[float]], tracking_cap: float,
) -> tuple[float, ...]:
    vector = _vector(raw)
    base_weights = _weights(base)
    cap = _finite(tracking_cap)
    if cap <= 0.0:
        raise PMO1PhaseBError("tracking cap differs")
    candidates = [1.0]
    l1 = math.fsum(abs(value) for value in vector)
    if l1 > 0.0:
        candidates.append(0.10 / l1)
    for i, value in enumerate(vector):
        if value != 0.0:
            candidates.append(ACTIVE_CAPS[i] / abs(value))
        if value < 0.0:
            candidates.append(base_weights[i] / -value)
        elif value > 0.0:
            candidates.append((1.0 - base_weights[i]) / value)
    variance = tracking_variance(vector, covariance)
    if variance > 0.0:
        candidates.append(cap / math.sqrt(variance))
    alpha = min(candidates)
    if not math.isfinite(alpha) or alpha < 0.0:
        raise PMO1PhaseBError("overlay cap differs")
    result = tuple(alpha * value for value in vector)
    validate_overlay(result, base_weights, covariance, cap)
    return result


def validate_overlay(
    overlay: Sequence[float], base: Sequence[float], covariance: Sequence[Sequence[float]], tracking_cap: float,
) -> None:
    active = _vector(overlay)
    base_weights = _weights(base)
    if abs(math.fsum(active)) > TOLERANCE:
        raise PMO1PhaseBError("overlay is not zero sum")
    if math.fsum(abs(value) for value in active) > 0.10 + TOLERANCE:
        raise PMO1PhaseBError("active L1 cap failed")
    if any(abs(active[i]) > ACTIVE_CAPS[i] + TOLERANCE for i in range(6)):
        raise PMO1PhaseBError("sleeve active cap failed")
    total = tuple(base_weights[i] + active[i] for i in range(6))
    _weights(total)
    if tracking_variance(active, covariance) > tracking_cap * tracking_cap + TOLERANCE:
        raise PMO1PhaseBError("tracking-risk cap failed")


def scale_weights(weights: Sequence[float], scale: float) -> tuple[float, ...]:
    base = _weights(weights)
    value = _finite(scale)
    if not 0.5 <= value <= 1.0:
        raise PMO1PhaseBError("common scale differs")
    if value == 1.0:
        return base
    first = tuple(value * base[i] for i in range(5))
    cash = 1.0 - math.fsum(first)
    return _weights((*first, cash))


def scale_overlay(overlay: Sequence[float], scale: float) -> tuple[float, ...]:
    values = _vector(overlay)
    first = tuple(_finite(scale) * values[i] for i in range(5))
    return (*first, -math.fsum(first))


def turnover(pretrade: Sequence[float], target: Sequence[float]) -> float:
    before, after = _weights(pretrade), _weights(target)
    return 0.5 * math.fsum(abs(after[i] - before[i]) for i in range(6))


def trading_cost(pretrade: Sequence[float], target: Sequence[float], *, multiplier: float = 1.0, fx_bps: float = 0.0) -> float:
    before, after = _weights(pretrade), _weights(target)
    factor, fx = _finite(multiplier), _finite(fx_bps)
    if factor < 0.0 or fx < 0.0:
        raise PMO1PhaseBError("cost sensitivity differs")
    return math.fsum(
        abs(after[i] - before[i]) * (factor * COST_BPS[i] + (fx if i < 5 else 0.0)) / 10000.0
        for i in range(6)
    )


def settle(target: Sequence[float], sleeve_returns: Sequence[float], cost: float, wealth: float) -> tuple[tuple[float, ...], float, float]:
    weights, returns = _weights(target), _vector(sleeve_returns)
    if any(value <= -1.0 for value in returns):
        raise PMO1PhaseBError("sleeve return at or below minus one")
    notionals = tuple(weights[i] * (1.0 + returns[i]) for i in range(6))
    gross = math.fsum(notionals)
    if gross <= 0.0:
        raise PMO1PhaseBError("nonpositive gross wealth")
    net_return = gross - 1.0 - _finite(cost)
    if net_return <= -1.0:
        raise PMO1PhaseBError("net return at or below minus one")
    next_weights = _weights(tuple(value / gross for value in notionals))
    next_wealth = _finite(wealth) * (1.0 + net_return)
    if next_wealth <= 0.0:
        raise PMO1PhaseBError("nonpositive wealth")
    return next_weights, next_wealth, net_return


def annualized_log_growth(returns: Sequence[float]) -> float:
    if not returns:
        raise PMO1PhaseBError("empty return series")
    values = tuple(_finite(value) for value in returns)
    if any(value <= -1.0 for value in values):
        raise PMO1PhaseBError("return at or below minus one")
    return 12.0 * math.fsum(math.log1p(value) for value in values) / len(values)


def annualized_arithmetic_return(returns: Sequence[float]) -> float:
    values = tuple(_finite(value) for value in returns)
    if not values:
        raise PMO1PhaseBError("empty return series")
    return 12.0 * math.fsum(values) / len(values)


def annualized_geometric_return(returns: Sequence[float]) -> float:
    return math.exp(annualized_log_growth(returns)) - 1.0


def annualized_volatility(returns: Sequence[float]) -> float:
    values = tuple(_finite(value) for value in returns)
    if len(values) < 2:
        raise PMO1PhaseBError("insufficient volatility observations")
    mean = math.fsum(values) / len(values)
    variance = math.fsum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(12.0 * variance)


def maximum_drawdown(returns: Sequence[float]) -> float:
    wealth = peak = 1.0
    result = 0.0
    for value in returns:
        numeric = _finite(value)
        if numeric <= -1.0:
            raise PMO1PhaseBError("return at or below minus one")
        wealth *= 1.0 + numeric
        peak = max(peak, wealth)
        result = max(result, 1.0 - wealth / peak)
    return result


def expected_shortfall_5(returns: Sequence[float]) -> float:
    values = sorted(_finite(value) for value in returns)
    if len(values) < 20:
        raise PMO1PhaseBError("insufficient ES observations")
    q = 0.05 * len(values)
    m = math.floor(q)
    fraction = q - m
    total = math.fsum(values[:m])
    if fraction > 0.0:
        total += fraction * values[m]
    return -total / q


def cumulative_cost_drag(primary_returns: Sequence[float], zero_cost_returns: Sequence[float], costs: Sequence[float]) -> Mapping[str, float]:
    if not (len(primary_returns) == len(zero_cost_returns) == len(costs)) or not costs:
        raise PMO1PhaseBError("cost-drag cardinality differs")
    primary_wealth = zero_wealth = 1.0
    for primary, zero in zip(primary_returns, zero_cost_returns):
        primary_wealth *= 1.0 + _finite(primary)
        zero_wealth *= 1.0 + _finite(zero)
    return {
        "cumulative_cost_fraction": math.fsum(_finite(value) for value in costs),
        "terminal_wealth_cost_drag": zero_wealth - primary_wealth,
        "annualized_geometric_cost_drag": annualized_geometric_return(zero_cost_returns) - annualized_geometric_return(primary_returns),
    }


def provisional_tax_sensitivity(fund_return: float, cash_target_weight: float) -> float:
    value, cash = _finite(fund_return), _finite(cash_target_weight)
    if not 0.0 <= cash <= 1.0:
        raise PMO1PhaseBError("cash target weight differs")
    return value - (0.0035 / 12.0) * (1.0 - cash)


def _bootstrap_start(candidate: str, comparator: str, resample: int, block: int, block_length: int) -> int:
    if candidate not in CANDIDATES or comparator not in COMPARATORS or resample < 1 or block < 0:
        raise PMO1PhaseBError("bootstrap identity differs")
    preimage = f"PMO1B3|{block_length}|{candidate}|{comparator}|validation_2021-10_2023-09|{resample}|{block}".encode("ascii")
    return int.from_bytes(hashlib.sha256(preimage).digest()[:8], "big", signed=False) % 24


def bootstrap_p_value(
    differentials: Sequence[float], candidate: str, comparator: str, *, block_length: int = 6, resamples: int = 9999,
) -> float:
    values = tuple(_finite(value) for value in differentials)
    if len(values) != 24:
        raise PMO1PhaseBError("bootstrap contract differs")
    return float(bootstrap_p_values_matrix(
        np.asarray([values], dtype=np.float64), candidate, comparator,
        block_length=block_length, resamples=resamples,
    )[0])


def bootstrap_p_values_matrix(
    differentials: np.ndarray, candidate: str, comparator: str, *, block_length: int = 6,
    resamples: int = 9999, chunk: int = 100,
) -> np.ndarray:
    values = np.asarray(differentials, dtype=np.float64)
    if (
        values.ndim != 2 or values.shape[1] != 24 or not np.isfinite(values).all()
        or block_length not in {3, 6, 12} or resamples <= 0 or chunk <= 0
    ):
        raise PMO1PhaseBError("bootstrap contract differs")
    boundary = BOUNDARIES[comparator] / 12.0
    observed_sums = np.asarray([math.fsum(float(value) for value in row) for row in values], dtype=np.float64)
    means = observed_sums / 24.0
    null = np.empty_like(values)
    for row_index in range(values.shape[0]):
        for column in range(24):
            null[row_index, column] = float(values[row_index, column]) - float(means[row_index]) + boundary
    blocks = math.ceil(24 / block_length)
    counts = np.zeros((resamples, 24), dtype=np.float64)
    positions: list[tuple[int, ...]] = []
    for replication in range(1, resamples + 1):
        draw: list[int] = []
        for block in range(blocks):
            start = _bootstrap_start(candidate, comparator, replication, block, block_length)
            for offset in range(block_length):
                position = block * block_length + offset
                if position < 24:
                    sampled = (start + offset) % 24
                    counts[replication - 1, sampled] += 1.0
                    draw.append(sampled)
        positions.append(tuple(draw))
    result = np.empty(values.shape[0], dtype=np.float64)
    long_counts = counts.astype(np.longdouble)
    eps_long = np.finfo(np.longdouble).eps
    gamma = (24.0 * eps_long) / (1.0 - 24.0 * eps_long)
    eps_float = np.finfo(np.float64).eps
    for start in range(0, values.shape[0], chunk):
        stop = min(values.shape[0], start + chunk)
        long_null = null[start:stop].astype(np.longdouble)
        approximate = np.einsum("ij,kj->ik", long_null, long_counts, optimize=False)
        absolute = np.einsum("ij,kj->ik", np.abs(long_null), long_counts, optimize=False)
        observed_long = observed_sums[start:stop].astype(np.longdouble)[:, None]
        rounding_bound = gamma * absolute + 2.0 * eps_float * (np.abs(approximate) + np.abs(observed_long) + 1.0)
        difference = approximate - observed_long
        definitely_true = difference > rounding_bound
        definitely_false = difference < -rounding_bound
        extreme = np.count_nonzero(definitely_true, axis=1).astype(np.int64)
        ambiguous_rows, ambiguous_replications = np.nonzero(~(definitely_true | definitely_false))
        for local_row, replication in zip(ambiguous_rows.tolist(), ambiguous_replications.tolist()):
            exact = math.fsum(float(null[start + local_row, index]) for index in positions[replication])
            if exact >= float(observed_sums[start + local_row]):
                extreme[local_row] += 1
        result[start:stop] = (1.0 + extreme) / (1.0 + resamples)
    return result


def holm(raw_p: Mapping[str, float]) -> Mapping[str, bool]:
    if set(raw_p) != set(CANDIDATES):
        raise PMO1PhaseBError("Holm family differs")
    order = sorted(CANDIDATES, key=lambda item: (_finite(raw_p[item]), CANDIDATES.index(item)))
    rejected = {candidate: False for candidate in CANDIDATES}
    open_gate = True
    for rank, candidate in enumerate(order):
        if open_gate and raw_p[candidate] <= 0.05 / (4 - rank):
            rejected[candidate] = True
        else:
            open_gate = False
    return rejected


def nearest_rank_10(values: Sequence[float]) -> float:
    if len(values) != 135:
        raise PMO1PhaseBError("proxy variant count differs")
    return sorted(_finite(value) for value in values)[13]


def informative_transport(active_l1: Sequence[float]) -> bool:
    values = tuple(_finite(value) for value in active_l1)
    if len(values) != 24:
        raise PMO1PhaseBError("transport window differs")
    return sum(value >= 0.0025 for value in values) >= 12 and math.fsum(values) / 24.0 >= 0.005


def external_transport_gate(frontiers: Sequence[FrontierEvidence]) -> bool:
    expected = {
        "F1_defensive_25_equity", "F2_balanced_45_equity", "F3_growth_65_equity",
        "F4_aggressive_80_equity", "F5_maximum_liquid_growth_100_equity",
    }
    if len(frontiers) != 5 or {item.frontier_id for item in frontiers} != expected:
        raise PMO1PhaseBError("frontier evidence family differs")
    for item in frontiers:
        if hashlib.sha256(item.lineage_document).hexdigest() != LINEAGE_SHA256 or len(item.variants) != 135:
            raise PMO1PhaseBError("proxy lineage binding differs")
        ids = tuple(variant.variant_id for variant in item.variants)
        try:
            lineage = json.loads(item.lineage_document)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PMO1PhaseBError("proxy lineage document differs") from exc
        definitions = lineage.get("variant_definitions") if isinstance(lineage, dict) else None
        if (
            not isinstance(definitions, list)
            or len(definitions) != 135
            or any(not isinstance(definition, dict) for definition in definitions)
            or tuple(definition.get("variant_id") for definition in definitions) != ids
        ):
            raise PMO1PhaseBError("proxy ordered lineage differs")
        if len(set(ids)) != 135 or any(not value or not value.isascii() for value in ids):
            raise PMO1PhaseBError("proxy variant IDs differ")
        for variant in item.variants:
            if (
                len(variant.input_path_sha256) != 64 or len(variant.output_path_sha256) != 64
                or any(char not in "0123456789abcdef" for char in variant.input_path_sha256 + variant.output_path_sha256)
            ):
                raise PMO1PhaseBError("proxy path identity differs")
        informative = informative_transport(item.active_l1)
        if item.frontier_id == "F2_balanced_45_equity" and not informative:
            return False
        if not informative:
            continue
        if not (
            item.monthly_feasibility_passed is True
            and _finite(item.validation_log_growth_difference) >= -0.005
            and _finite(item.validation_turnover) <= 0.25
            and _finite(item.volatility_mismatch) <= 0.005
            and _finite(item.drawdown_worsening) <= 0.03
            and _finite(item.es_relative_worsening) <= 0.10
            and nearest_rank_10(tuple(variant.validation_log_growth_difference for variant in item.variants)) >= -0.010
        ):
            return False
    return True


def base_policy_target(pretrade: Sequence[float], anchor: Sequence[float], origin: date) -> tuple[float, ...]:
    current, frozen = _weights(pretrade), _weights(anchor)
    drifted = any(
        abs(current[i] - frozen[i]) > 0.02
        and (frozen[i] == 0.0 or abs(current[i] - frozen[i]) / frozen[i] > 0.20)
        for i in range(6)
    )
    return frozen if origin.month == 12 or drifted else current


def common_scale(generator_returns: Sequence[float], midpoint: float) -> float:
    target = _finite(midpoint)
    if target <= 0.0:
        raise PMO1PhaseBError("frontier midpoint differs")
    if len(generator_returns) < 24:
        return 1.0
    volatility = annualized_volatility(generator_returns[-60:])
    if volatility <= 0.0:
        raise PMO1PhaseBError("generator volatility differs")
    return min(1.0, max(0.50, target / volatility))


def _claim_vector(item: MonthInput) -> tuple[float, ...]:
    if set(item.probabilities) != set(CLAIMS) or set(item.statuses) != set(CLAIMS):
        raise PMO1PhaseBError("claim set differs")
    return tuple(centered_signal(item.probabilities[claim], item.statuses[claim], claim) for claim in CLAIMS)


def _trend_overlay(
    generator_target: Sequence[float], histories: Sequence[Sequence[float]], states: Sequence[TrendState],
) -> tuple[tuple[float, ...], tuple[TrendState, ...]]:
    base = _weights(generator_target)
    desired = list(base)
    next_states = []
    for i in range(5):
        state = advance_trend(states[i], trend_desired(histories[i]))
        next_states.append(state)
        if state.effective == "half":
            removed = 0.5 * base[i]
            desired[i] -= removed
            desired[5] += removed
    return tuple(desired[i] - base[i] for i in range(6)), tuple(next_states)


def _checked_actual_target(
    pretrade: Sequence[float], proposed: Sequence[float], comparator: Sequence[float],
    covariance: Sequence[Sequence[float]], tracking_cap: float,
) -> tuple[float, ...]:
    before, target, base = _weights(pretrade), _weights(proposed), _weights(comparator)
    suppressed = all(abs(target[i] - before[i]) < 0.0025 for i in range(6))
    chosen = before if suppressed else target
    overlay = tuple(chosen[i] - base[i] for i in range(6))
    try:
        validate_overlay(overlay, base, covariance, tracking_cap)
    except PMO1PhaseBError:
        if not suppressed:
            raise
        chosen = target
        validate_overlay(tuple(chosen[i] - base[i] for i in range(6)), base, covariance, tracking_cap)
    return chosen


def _reporting_metrics(
    primary: Sequence[float],
    turnovers: Sequence[float],
    zero_cost: Sequence[float],
    cost_1_5x: Sequence[float],
    cost_2x: Sequence[float],
    fx: Sequence[float],
    tax: Sequence[float],
) -> Mapping[str, Mapping[str, float]]:
    series = {
        "primary": primary,
        "zero_cost": zero_cost,
        "cost_1_5x": cost_1_5x,
        "cost_2x": cost_2x,
        "fx_plus_3bps": fx,
        "provisional_dutch_tax": tax,
    }
    result: dict[str, Mapping[str, float]] = {
        name: {
            "annualized_arithmetic_return": annualized_arithmetic_return(values),
            "annualized_geometric_return": annualized_geometric_return(values),
        }
        for name, values in series.items()
    }
    result["primary"] = {
        **result["primary"],
        "annualized_volatility": annualized_volatility(primary),
        "maximum_drawdown": maximum_drawdown(primary),
        "expected_shortfall_5": expected_shortfall_5(primary),
        "annualized_turnover": _annualized_turnover(turnovers),
    }
    return result


def simulate_family(
    months: Sequence[MonthInput], anchor: Sequence[float], frontier_midpoint: float,
    prehistory_returns: Sequence[PrehistoryInput],
) -> SimulationResult:
    """Execute a synthetic or authenticated 72-origin family in one synchronized pass."""
    _validate_chronology(months, prehistory_returns)
    frozen = _weights(anchor)
    history_rows = [_vector(item.sleeve_returns) for item in prehistory_returns]
    for item in months:
        _claim_vector(item)
        returns = _vector(item.sleeve_returns)
        if any(value <= -1.0 for value in returns):
            raise PMO1PhaseBError("sleeve return at or below minus one")

    generator = BookState(frozen)
    comparator = BookState(frozen)
    book_ids = (*CANDIDATES, "N1", "N2")
    books = {name: BookState(frozen) for name in book_ids}
    carried = {name: (0.0,) * 6 for name in book_ids}
    valid = {name: True for name in book_ids}
    failures: dict[str, str | None] = {name: None for name in book_ids}
    returns_out = {name: [] for name in ("N0", *book_ids)}
    turnover_out = {name: [] for name in ("N0", *book_ids)}
    costs_out = {name: [] for name in ("N0", *book_ids)}
    zero_cost_out = {name: [] for name in ("N0", *book_ids)}
    cost_1_5x_out = {name: [] for name in ("N0", *book_ids)}
    cost_2x_out = {name: [] for name in ("N0", *book_ids)}
    fx_out = {name: [] for name in ("N0", *book_ids)}
    tax_out = {name: [] for name in ("N0", *book_ids)}
    l1_out = {name: [] for name in ("N0", *book_ids)}
    targets_out = {name: [] for name in ("N0", *book_ids)}
    generator_returns: list[float] = []
    comparator_targets: list[tuple[float, ...]] = []
    hysteresis = {
        candidate: {claim: HysteresisState() for claim in CLAIMS}
        for candidate in ("T3_confidence_hysteresis_stagger_25", "T4_inflation_only_hysteresis_stagger_25")
    }
    trend_states = tuple(TrendState() for _ in range(5))
    sleeve_histories = [[row[i] for row in history_rows] for i in range(6)]

    for item in months:
        covariance = weighted_covariance(history_rows)
        generator_target = base_policy_target(generator.pretrade, frozen, item.origin)
        generator_cost = trading_cost(generator.pretrade, generator_target)
        scale = common_scale(generator_returns, frontier_midpoint)
        comparator_target = scale_weights(generator_target, scale)
        comparator_turnover = turnover(comparator.pretrade, comparator_target)
        comparator_cost = trading_cost(comparator.pretrade, comparator_target)
        tracking_cap = 0.25 * _finite(frontier_midpoint)
        centered = _claim_vector(item)
        desired_raw: dict[str, tuple[float, ...]] = {
            "T1_core_stagger_25": raw_macro_overlay(centered),
            "T2_core_stagger_50": raw_macro_overlay(centered),
            "N2": raw_macro_overlay(centered),
        }
        for candidate in ("T3_confidence_hysteresis_stagger_25", "T4_inflation_only_hysteresis_stagger_25"):
            emitted = []
            for index, claim in enumerate(CLAIMS):
                state = advance_hysteresis(hysteresis[candidate][claim], centered[index])
                hysteresis[candidate][claim] = state
                emitted.append(state.emitted_level)
            if candidate == "T4_inflation_only_hysteresis_stagger_25":
                emitted = [0.0, emitted[1], 0.0, 0.0]
            desired_raw[candidate] = raw_macro_overlay(emitted)
        trend_raw, trend_states = _trend_overlay(generator_target, sleeve_histories, trend_states)
        desired_raw["N1"] = trend_raw

        for name in book_ids:
            if not valid[name]:
                continue
            try:
                pre_scale = cap_overlay(desired_raw[name], generator_target, covariance, tracking_cap)
                desired = scale_overlay(pre_scale, scale)
                speed = SPEEDS[name]
                proposed_state = tuple((1.0 - speed) * carried[name][i] + speed * desired[i] for i in range(6))
                recapped = cap_overlay(proposed_state, comparator_target, covariance, tracking_cap)
                proposed_target = _weights(tuple(comparator_target[i] + recapped[i] for i in range(6)))
                actual = _checked_actual_target(
                    books[name].pretrade, proposed_target, comparator_target, covariance, tracking_cap,
                )
                current_turnover = turnover(books[name].pretrade, actual)
                current_cost = trading_cost(books[name].pretrade, actual)
                targets_out[name].append(actual)
                turnover_out[name].append(current_turnover)
                costs_out[name].append(current_cost)
                l1_out[name].append(math.fsum(abs(actual[i] - comparator_target[i]) for i in range(6)))
                carried[name] = tuple(actual[i] - comparator_target[i] for i in range(6))
            except PMO1PhaseBError as exc:
                valid[name] = False
                failures[name] = str(exc)

        prior_comparator = comparator
        generator_next, generator_wealth, generator_return = settle(
            generator_target, item.sleeve_returns, generator_cost, generator.wealth,
        )
        comparator_next, comparator_wealth, comparator_return = settle(
            comparator_target, item.sleeve_returns, comparator_cost, comparator.wealth,
        )
        generator = BookState(generator_next, generator_wealth)
        comparator = BookState(comparator_next, comparator_wealth)
        generator_returns.append(generator_return)
        comparator_targets.append(comparator_target)
        returns_out["N0"].append(comparator_return)
        turnover_out["N0"].append(comparator_turnover)
        costs_out["N0"].append(comparator_cost)
        l1_out["N0"].append(0.0)
        targets_out["N0"].append(comparator_target)
        comparator_gross_return = comparator_return + comparator_cost
        zero_cost_out["N0"].append(comparator_gross_return)
        cost_1_5x_out["N0"].append(comparator_gross_return - 1.5 * comparator_cost)
        cost_2x_out["N0"].append(comparator_gross_return - 2.0 * comparator_cost)
        fx_out["N0"].append(
            comparator_gross_return - trading_cost(prior_comparator.pretrade, comparator_target, fx_bps=3.0)
        )
        tax_out["N0"].append(provisional_tax_sensitivity(comparator_return, comparator_target[5]))
        for name in book_ids:
            if not valid[name] or len(targets_out[name]) != len(generator_returns):
                continue
            prior_book = books[name]
            next_weights, next_wealth, net_return = settle(
                targets_out[name][-1], item.sleeve_returns, costs_out[name][-1], prior_book.wealth,
            )
            books[name] = BookState(next_weights, next_wealth)
            returns_out[name].append(net_return)
            primary_cost = costs_out[name][-1]
            gross_return = net_return + primary_cost
            zero_cost_out[name].append(gross_return)
            cost_1_5x_out[name].append(gross_return - 1.5 * primary_cost)
            cost_2x_out[name].append(gross_return - 2.0 * primary_cost)
            fx_out[name].append(
                gross_return - trading_cost(prior_book.pretrade, targets_out[name][-1], fx_bps=3.0)
            )
            tax_out[name].append(provisional_tax_sensitivity(net_return, targets_out[name][-1][5]))
        history_rows.append(_vector(item.sleeve_returns))
        history_rows = history_rows[-60:]
        for i in range(6):
            sleeve_histories[i].append(item.sleeve_returns[i])

    paths = {}
    for name in ("N0", *book_ids):
        path_valid = True if name == "N0" else valid[name]
        path_failure = None if name == "N0" else failures[name]
        primary = tuple(returns_out[name])
        zero = tuple(zero_cost_out[name])
        costs = tuple(costs_out[name])
        paths[name] = PathResult(
            candidate_id=name,
            valid=path_valid,
            returns=primary,
            turnovers=tuple(turnover_out[name]),
            costs=costs,
            active_l1=tuple(l1_out[name]),
            targets=tuple(targets_out[name]),
            failure=path_failure,
            zero_cost_returns=zero,
            cost_1_5x_returns=tuple(cost_1_5x_out[name]),
            cost_2x_returns=tuple(cost_2x_out[name]),
            fx_sensitivity_returns=tuple(fx_out[name]),
            tax_sensitivity_returns=tuple(tax_out[name]),
            cost_drag=cumulative_cost_drag(primary, zero, costs) if path_valid and len(primary) == 72 else None,
            reporting_metrics=(
                _reporting_metrics(
                    primary,
                    turnover_out[name],
                    zero,
                    cost_1_5x_out[name],
                    cost_2x_out[name],
                    fx_out[name],
                    tax_out[name],
                )
                if path_valid and len(primary) == 72 else None
            ),
        )
    return SimulationResult(paths, tuple(generator_returns), tuple(comparator_targets))


def _log_differentials(candidate: Sequence[float], comparator: Sequence[float]) -> tuple[float, ...]:
    if len(candidate) != len(comparator) or not candidate:
        raise PMO1PhaseBError("comparison cardinality differs")
    result = []
    for active, null in zip(candidate, comparator):
        left, right = _finite(active), _finite(null)
        if left <= -1.0 or right <= -1.0:
            raise PMO1PhaseBError("comparison return at or below minus one")
        result.append(math.log1p(left) - math.log1p(right))
    return tuple(result)


def _annualized_difference(candidate: Sequence[float], comparator: Sequence[float]) -> float:
    values = _log_differentials(candidate, comparator)
    return 12.0 * math.fsum(values) / len(values)


def _annualized_turnover(values: Sequence[float]) -> float:
    if not values:
        raise PMO1PhaseBError("empty turnover series")
    return 12.0 * math.fsum(_finite(value) for value in values) / len(values)


def evaluate_translation(
    paths: Mapping[str, PathResult], frontier_evidence: Mapping[str, Sequence[FrontierEvidence]],
) -> EvaluationResult:
    required = {"N0", "N1", "N2", *CANDIDATES}
    if set(paths) != required or set(frontier_evidence) != set(CANDIDATES):
        raise PMO1PhaseBError("evaluation family differs")
    transport_gates = {
        candidate: external_transport_gate(frontier_evidence[candidate]) for candidate in CANDIDATES
    }
    raw_p: dict[str, float] = {}
    training_passed: dict[str, bool] = {}
    validation_metrics: dict[str, dict[str, float | bool | None]] = {}
    n0, n1, n2 = paths["N0"], paths["N1"], paths["N2"]
    if not all(path.valid and len(path.returns) == 72 for path in (n0, n1, n2)):
        raise PMO1PhaseBError("comparator path differs")
    for candidate in CANDIDATES:
        path = paths[candidate]
        training = False
        validation_difference: float | None = None
        metrics: dict[str, float | bool | None] = {
            "pre_holm": False,
            "difference": None,
            "turnover": None,
        }
        if path.valid and len(path.returns) == 72 and len(path.turnovers) == 72 and len(path.active_l1) == 72:
            try:
                train = slice(0, 48)
                validation = slice(48, 72)
                training = (
                    _annualized_difference(path.returns[train], n0.returns[train]) > 0.0
                    and _annualized_difference(path.returns[train], n1.returns[train]) >= -0.005
                    and _annualized_difference(path.returns[train], n2.returns[train]) >= -0.005
                    and _annualized_turnover(path.turnovers[train]) <= 0.25
                    and abs(annualized_volatility(path.returns[train]) - annualized_volatility(n0.returns[train])) <= 0.005
                    and maximum_drawdown(path.returns[train]) - maximum_drawdown(n0.returns[train]) <= 0.03
                )
                if training:
                    p_values = []
                    for comparator_id, comparator in (("N0", n0), ("N1", n1), ("N2", n2)):
                        differential = _log_differentials(path.returns[validation], comparator.returns[validation])
                        p_values.append(bootstrap_p_value(differential, candidate, comparator_id))
                    raw_p[candidate] = max(p_values)
                    validation_difference = _annualized_difference(path.returns[validation], n0.returns[validation])
                    candidate_es = expected_shortfall_5(path.returns[validation])
                    n0_es = expected_shortfall_5(n0.returns[validation])
                    if n0_es <= 1e-12:
                        raise PMO1PhaseBError("N0 ES denominator differs")
                    turnover_value = _annualized_turnover(path.turnovers[validation])
                    metrics = {
                        "difference": validation_difference,
                        "turnover": turnover_value,
                        "pre_holm": (
                            validation_difference > 0.0
                            and _annualized_difference(path.returns[48:60], n0.returns[48:60]) >= 0.0
                            and _annualized_difference(path.returns[60:72], n0.returns[60:72]) >= 0.0
                            and turnover_value <= 0.25
                            and abs(annualized_volatility(path.returns[validation]) - annualized_volatility(n0.returns[validation])) <= 0.005
                            and maximum_drawdown(path.returns[validation]) - maximum_drawdown(n0.returns[validation]) <= 0.03
                            and (candidate_es - n0_es) / n0_es <= 0.10
                            and informative_transport(path.active_l1[validation])
                            and transport_gates[candidate] is True
                        ),
                    }
                else:
                    raw_p[candidate] = 1.0
            except PMO1PhaseBError:
                training = False
                raw_p[candidate] = 1.0
        else:
            raw_p[candidate] = 1.0
        training_passed[candidate] = training
        validation_metrics[candidate] = metrics
    rejected = holm(raw_p)
    validation_passed = {
        candidate: bool(rejected[candidate] and validation_metrics[candidate]["pre_holm"])
        for candidate in CANDIDATES
    }
    passing = [candidate for candidate in CANDIDATES if validation_passed[candidate]]
    selected = "N0"
    if passing:
        if any(
            validation_metrics[candidate]["difference"] is None
            or validation_metrics[candidate]["turnover"] is None
            for candidate in passing
        ):
            raise PMO1PhaseBError("passing candidate lacks finite validation metrics")
        selected = sorted(
            passing,
            key=lambda candidate: (
                -float(validation_metrics[candidate]["difference"]),
                float(validation_metrics[candidate]["turnover"]),
                CANDIDATES.index(candidate),
            ),
        )[0]
    return EvaluationResult(
        raw_p=dict(raw_p),
        holm_rejected=dict(rejected),
        training_passed=training_passed,
        validation_passed=validation_passed,
        validation_log_growth_difference={
            candidate: (
                None if validation_metrics[candidate]["difference"] is None
                else float(validation_metrics[candidate]["difference"])
            )
            for candidate in CANDIDATES
        },
        selected=selected,
    )
