"""Pure PMO1 Phase A statistical kernel.

The module has no filesystem, database, network, environment, portfolio, or
broker access. Callers supply all rows and synthetic tests exercise all paths.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable, Mapping, Sequence


CLAIMS = ("growth_lower", "inflation_higher", "credit_wider", "real_yield_higher")
CANDIDATES = ("C1_designated_single_module", "C2_fixed_linear_pool", "C3_fixed_log_opinion_pool")
CELL_ORDER = tuple(f"{claim}__{candidate}" for claim in CLAIMS for candidate in CANDIDATES)
FOLDS = ("F1", "F2", "F3")
FOLD_TEST_STARTS = {
    "F1": date(2017, 9, 30),
    "F2": date(2019, 9, 30),
    "F3": date(2021, 9, 30),
}
FOLD_TRAINING_CUTOFFS = {
    fold_id: test_start - timedelta(days=1)
    for fold_id, test_start in FOLD_TEST_STARTS.items()
}
MIN_CLASS = 5
MIN_CELL_TOTAL = 20
MIN_CELL_PER_FOLD = 5
SLOTS = {
    "C1_designated_single_module": {
        "growth_lower": ("M_growth_INDPRO",),
        "inflation_higher": ("M_inflation_CPI",),
        "credit_wider": ("M_credit_HYOAS",),
        "real_yield_higher": ("M_real_yield",),
    },
    "C2_fixed_linear_pool": {
        "growth_lower": ("M_growth_INDPRO", "M_credit_HYOAS", "M_real_yield"),
        "inflation_higher": ("M_inflation_CPI", "M_real_yield"),
        "credit_wider": ("M_credit_HYOAS", "M_real_yield"),
        "real_yield_higher": ("M_real_yield", "M_inflation_CPI"),
    },
    "C3_fixed_log_opinion_pool": {
        "growth_lower": ("M_growth_INDPRO", "M_credit_HYOAS", "M_real_yield"),
        "inflation_higher": ("M_inflation_CPI", "M_real_yield"),
        "credit_wider": ("M_credit_HYOAS", "M_real_yield"),
        "real_yield_higher": ("M_real_yield", "M_inflation_CPI"),
    },
}
_DECIMAL_RE = re.compile(r"(?:0|-?[1-9][0-9]*(?:\.[0-9]*[1-9])?|-?0\.[0-9]*[1-9])")


class PMO1PhaseAError(ValueError):
    pass


@dataclass(frozen=True)
class VintageObservation:
    series_id: str
    observation_date: date
    realtime_start: date
    realtime_end: date
    value: str


@dataclass(frozen=True)
class ClaimOutcome:
    claim: str
    reference_period: tuple[int, int]
    origin_measure: float
    target_measure: float
    label: int
    resolution_cutoff: date


@dataclass(frozen=True)
class TrainingRow:
    origin: date
    claim: str
    module_id: str
    reference_period: tuple[int, int]
    resolution_cutoff: date
    label: int | None
    feature_status: str
    feature_value: str | None


@dataclass(frozen=True)
class LogisticComponent:
    mean: float
    standard_deviation: float
    beta0: float
    beta1: float

    def predict(self, value: str) -> float:
        numeric = _source_float(value)
        z = (numeric - self.mean) / self.standard_deviation
        linear = self.beta0 + self.beta1 * z
        if not math.isfinite(linear):
            raise PMO1PhaseAError("nonfinite component prediction")
        return _clip_probability(stable_sigmoid(linear))


@dataclass(frozen=True)
class ScoreRow:
    origin: str
    fold_id: str
    status: str
    label: int | None
    candidate_probability: float | None
    null_probability: float | None
    candidate_brier: float | None
    null_brier: float | None
    paired_skill: float | None


@dataclass(frozen=True)
class CellResult:
    mean_skill: float
    raw_p: float
    probability_count: int
    common_mask_count: int
    fold_probability_counts: Mapping[str, int]
    selectable: bool


def canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii") + b"\n"


def _source_float(value: str) -> float:
    if (
        not isinstance(value, str) or not value or len(value) > 128
        or not value.isascii() or _DECIMAL_RE.fullmatch(value) is None
    ):
        raise PMO1PhaseAError("source decimal differs")
    try:
        result = float(value)
    except (ValueError, OverflowError) as exc:
        raise PMO1PhaseAError("source decimal differs") from exc
    if not math.isfinite(result):
        raise PMO1PhaseAError("source decimal is nonfinite")
    return result


def _clip_probability(value: float) -> float:
    if not math.isfinite(value):
        raise PMO1PhaseAError("probability is nonfinite")
    return min(0.99, max(0.01, value))


def stable_sigmoid(value: float) -> float:
    if not math.isfinite(value):
        raise PMO1PhaseAError("linear predictor is nonfinite")
    try:
        if value >= 0.0:
            return 1.0 / (1.0 + math.exp(-value))
        exponential = math.exp(value)
        return exponential / (1.0 + exponential)
    except (OverflowError, ValueError) as exc:
        raise PMO1PhaseAError("sigmoid arithmetic differs") from exc


def _month_shift(period: tuple[int, int], offset: int) -> tuple[int, int]:
    ordinal = period[0] * 12 + period[1] - 1 + offset
    return ordinal // 12, ordinal % 12 + 1


def _month_end(period: tuple[int, int]) -> date:
    return date(period[0], period[1], monthrange(*period)[1])


def _active_value(
    rows: Sequence[VintageObservation], series_id: str, observed: date, cutoff: date,
) -> float | None:
    active = [
        row for row in rows
        if row.series_id == series_id and row.observation_date == observed
        and row.realtime_start <= cutoff <= row.realtime_end
    ]
    if len(active) != 1:
        return None
    try:
        return _source_float(active[0].value)
    except PMO1PhaseAError:
        return None


def _monthly_value(
    rows: Sequence[VintageObservation], series_id: str,
    period: tuple[int, int], cutoff: date,
) -> float | None:
    observed_dates = {
        row.observation_date for row in rows
        if row.series_id == series_id
        and (row.observation_date.year, row.observation_date.month) == period
    }
    if len(observed_dates) != 1:
        return None
    return _active_value(rows, series_id, next(iter(observed_dates)), cutoff)


def _latest_monthly_R(
    rows: Sequence[VintageObservation], series_id: str, cutoff: date,
) -> tuple[int, int] | None:
    periods = sorted({
        (row.observation_date.year, row.observation_date.month)
        for row in rows if row.series_id == series_id and row.observation_date <= cutoff
    }, reverse=True)
    for period in periods:
        if (
            _monthly_value(rows, series_id, period, cutoff) is not None
            and _monthly_value(rows, series_id, _month_shift(period, -12), cutoff) is not None
        ):
            return period
    return None


def _daily_values_by_date(
    rows: Sequence[VintageObservation], series_id: str,
    period: tuple[int, int], cutoff: date,
) -> dict[date, float]:
    result = {}
    dates = sorted({
        row.observation_date for row in rows
        if row.series_id == series_id
        and (row.observation_date.year, row.observation_date.month) == period
        and row.observation_date <= cutoff
    })
    for observed in dates:
        value = _active_value(rows, series_id, observed, cutoff)
        if value is not None:
            result[observed] = value
    return result


def _latest_daily_R(
    rows: Sequence[VintageObservation], series: Sequence[str], cutoff: date,
) -> tuple[int, int] | None:
    periods = sorted({
        (row.observation_date.year, row.observation_date.month)
        for row in rows if row.series_id in series and row.observation_date <= cutoff
    }, reverse=True)
    for period in periods:
        by_series = [_daily_values_by_date(rows, item, period, cutoff) for item in series]
        common = set(by_series[0])
        for values in by_series[1:]:
            common.intersection_update(values)
        if common:
            return period
    return None


def _daily_measure(
    rows: Sequence[VintageObservation], claim: str,
    period: tuple[int, int], cutoff: date,
) -> float | None:
    if claim == "credit_wider":
        values = _daily_values_by_date(rows, "BAMLH0A0HYM2", period, cutoff)
        return 100.0 * values[max(values)] if values else None
    nominal = _daily_values_by_date(rows, "DGS10", period, cutoff)
    breakeven = _daily_values_by_date(rows, "T10YIE", period, cutoff)
    common = set(nominal).intersection(breakeven)
    return 100.0 * (nominal[max(common)] - breakeven[max(common)]) if common else None


def _construct_claim_outcome_unchecked(
    rows: Sequence[VintageObservation], claim: str, origin: date,
    maximum_resolution_cutoff: date | None = None,
) -> ClaimOutcome | None:
    if claim not in CLAIMS:
        raise PMO1PhaseAError("claim differs")
    if claim in {"growth_lower", "inflation_higher"}:
        series = "INDPRO" if claim == "growth_lower" else "CPIAUCSL"
        reference = _latest_monthly_R(rows, series, origin)
        if reference is None:
            return None
        current = _monthly_value(rows, series, reference, origin)
        prior = _monthly_value(rows, series, _month_shift(reference, -12), origin)
        if current is None or prior in {None, 0.0}:
            return None
        origin_measure = 100.0 * (current / prior - 1.0)
    else:
        series = ("BAMLH0A0HYM2",) if claim == "credit_wider" else ("DGS10", "T10YIE")
        reference = _latest_daily_R(rows, series, origin)
        if reference is None:
            return None
        origin_measure = _daily_measure(rows, claim, reference, origin)
    if origin_measure is None or not math.isfinite(origin_measure):
        return None
    target = _month_shift(reference, 12)
    resolution = _month_end(target) + timedelta(days=120)
    if maximum_resolution_cutoff is not None and resolution > maximum_resolution_cutoff:
        return None
    if claim in {"growth_lower", "inflation_higher"}:
        series = "INDPRO" if claim == "growth_lower" else "CPIAUCSL"
        current = _monthly_value(rows, series, target, resolution)
        prior = _monthly_value(rows, series, _month_shift(target, -12), resolution)
        if current is None or prior in {None, 0.0}:
            return None
        target_measure = 100.0 * (current / prior - 1.0)
    else:
        target_measure = _daily_measure(rows, claim, target, resolution)
    if target_measure is None or not math.isfinite(target_measure):
        return None
    lower = claim == "growth_lower"
    label = int(target_measure < origin_measure) if lower else int(target_measure > origin_measure)
    return ClaimOutcome(claim, reference, origin_measure, target_measure, label, resolution)


def construct_oos_outcome(
    rows: Sequence[VintageObservation], claim: str, fold_id: str, origin: date,
) -> ClaimOutcome | None:
    identity = (fold_id, origin.isoformat())
    if identity not in OUTER_ORIGINS:
        raise PMO1PhaseAError("origin is outside the exact outer-fold universe")
    return _construct_claim_outcome_unchecked(rows, claim, origin)


def construct_matured_training_outcome(
    rows: Sequence[VintageObservation], claim: str, fold_id: str, origin: date,
) -> ClaimOutcome | None:
    if fold_id not in FOLDS or origin not in _training_origins(fold_id):
        raise PMO1PhaseAError("origin is outside the exact fold training universe")
    return _construct_claim_outcome_unchecked(
        rows, claim, origin,
        maximum_resolution_cutoff=FOLD_TRAINING_CUTOFFS[fold_id],
    )


def label_matured(outcome: ClaimOutcome | None, fold_training_cutoff: date) -> bool:
    return outcome is not None and outcome.resolution_cutoff <= fold_training_cutoff


def phase_a_origin_allowed(origin: date) -> bool:
    return (
        date(2007, 9, 30) <= origin <= date(2023, 8, 31)
        and origin.day == monthrange(origin.year, origin.month)[1]
    )


def newton_converged(delta0: float, delta1: float, iteration: int) -> bool:
    if not isinstance(iteration, int) or isinstance(iteration, bool) or not 1 <= iteration <= 100:
        raise PMO1PhaseAError("Newton iteration differs")
    if not math.isfinite(delta0) or not math.isfinite(delta1):
        return False
    return max(abs(delta0), abs(delta1)) <= 1e-12


def _fold_climatology(labels: Sequence[int]) -> float | None:
    if any(type(item) is not int or item not in {0, 1} for item in labels):
        raise PMO1PhaseAError("label differs")
    zeros, ones = labels.count(0), labels.count(1)
    if zeros < MIN_CLASS or ones < MIN_CLASS:
        return None
    return _clip_probability((float(ones) + 0.5) / (float(len(labels)) + 1.0))


def _fit_logistic_component(
    feature_values: Sequence[str], labels: Sequence[int], climatology: float,
) -> LogisticComponent | None:
    if (
        len(feature_values) != len(labels) or not feature_values
        or any(type(item) is not int or item not in {0, 1} for item in labels)
    ):
        raise PMO1PhaseAError("component rows differ")
    if labels.count(0) < MIN_CLASS or labels.count(1) < MIN_CLASS:
        return None
    try:
        values = [_source_float(item) for item in feature_values]
        count = float(len(values))
        mean = math.fsum(values) / count
        variance = math.fsum((item - mean) * (item - mean) for item in values) / count
        standard_deviation = math.sqrt(variance)
        if not math.isfinite(mean) or not math.isfinite(standard_deviation) or standard_deviation <= 0.0:
            return None
        standardized = [(item - mean) / standard_deviation for item in values]
        clipped = _clip_probability(climatology)
        beta0, beta1 = math.log(clipped / (1.0 - clipped)), 0.0
        for _iteration in range(1, 101):
            predictors = [beta0 + beta1 * item for item in standardized]
            probabilities = [stable_sigmoid(item) for item in predictors]
            weights = [item * (1.0 - item) for item in probabilities]
            g0 = math.fsum(p - float(y) for p, y in zip(probabilities, labels))
            g1 = math.fsum((p - float(y)) * z for p, y, z in zip(probabilities, labels, standardized)) + beta1
            h00 = math.fsum(weights)
            h01 = math.fsum(w * z for w, z in zip(weights, standardized))
            h11 = math.fsum(w * z * z for w, z in zip(weights, standardized)) + 1.0
            determinant = h00 * h11 - h01 * h01
            if not math.isfinite(determinant) or determinant <= 1e-18:
                return None
            delta0 = (g0 * h11 - g1 * h01) / determinant
            delta1 = (h00 * g1 - h01 * g0) / determinant
            new0, new1 = beta0 - delta0, beta1 - delta1
            if not all(math.isfinite(item) for item in (delta0, delta1, new0, new1)):
                return None
            beta0, beta1 = new0, new1
            if newton_converged(delta0, delta1, _iteration):
                return LogisticComponent(mean, standard_deviation, beta0, beta1)
        return None
    except (ArithmeticError, PMO1PhaseAError, ValueError):
        return None


def _claim_modules(claim: str) -> tuple[str, ...]:
    if claim not in CLAIMS:
        raise PMO1PhaseAError("claim differs")
    return tuple(dict.fromkeys(
        module_id
        for candidate in CANDIDATES
        for module_id in SLOTS[candidate][claim]
    ))


def _month_ends(start: tuple[int, int], end: tuple[int, int]) -> tuple[date, ...]:
    output = []
    current = start
    while current <= end:
        output.append(_month_end(current))
        current = _month_shift(current, 1)
    return tuple(output)


def _training_origins(fold_id: str) -> tuple[date, ...]:
    if fold_id not in FOLDS:
        raise PMO1PhaseAError("fold differs")
    test_start = FOLD_TEST_STARTS[fold_id]
    return _month_ends((2007, 9), _month_shift((test_start.year, test_start.month), -1))


TRAINING_ORIGINS = _training_origins("F3")


def _validated_training_rows(
    rows: Mapping[str, Sequence[TrainingRow]], claim: str,
) -> tuple[TrainingRow, ...]:
    if not isinstance(rows, Mapping) or set(rows) != set(CLAIMS) or claim not in CLAIMS:
        raise PMO1PhaseAError("training family differs")
    claim_rows = rows[claim]
    modules = _claim_modules(claim)
    expected = tuple((origin, module_id) for origin in TRAINING_ORIGINS for module_id in modules)
    if len(claim_rows) != len(expected):
        raise PMO1PhaseAError("training row cardinality differs")
    for row, identity in zip(claim_rows, expected):
        if (
            not isinstance(row, TrainingRow)
            or row.claim != claim
            or (row.origin, row.module_id) != identity
            or row.origin.day != monthrange(row.origin.year, row.origin.month)[1]
            or not (2007, 9) <= row.reference_period <= (row.origin.year, row.origin.month)
        ):
            raise PMO1PhaseAError("training row identity differs")
        expected_resolution = _month_end(_month_shift(row.reference_period, 12)) + timedelta(days=120)
        if row.resolution_cutoff != expected_resolution:
            raise PMO1PhaseAError("training resolution cutoff differs")
        if row.label is not None and type(row.label) is not int:
            raise PMO1PhaseAError("training label differs")
        if row.label not in {None, 0, 1}:
            raise PMO1PhaseAError("training label differs")
        if row.module_id == "M_credit_HYOAS":
            if row.feature_status != "ABSTAIN" or row.feature_value is not None:
                raise PMO1PhaseAError("rejected training module differs")
        elif row.feature_status == "AVAILABLE":
            _source_float(row.feature_value)  # type: ignore[arg-type]
        elif row.feature_status == "ABSTAIN":
            if row.feature_value is not None:
                raise PMO1PhaseAError("abstaining training feature differs")
        else:
            raise PMO1PhaseAError("training feature status differs")
    for offset in range(0, len(claim_rows), len(modules)):
        group = claim_rows[offset:offset + len(modules)]
        if len({(row.reference_period, row.resolution_cutoff, row.label) for row in group}) != 1:
            raise PMO1PhaseAError("training outcome differs across modules")
    return tuple(claim_rows)


def _fold_training_rows(
    rows: Mapping[str, Sequence[TrainingRow]], claim: str, fold_id: str,
) -> tuple[TrainingRow, ...]:
    claim_rows = _validated_training_rows(rows, claim)
    if fold_id not in FOLDS:
        raise PMO1PhaseAError("fold differs")
    allowed_origins = set(_training_origins(fold_id))
    cutoff = FOLD_TRAINING_CUTOFFS[fold_id]
    return tuple(
        row for row in claim_rows
        if row.origin in allowed_origins and row.resolution_cutoff <= cutoff
    )


def fold_climatology_from_training(
    rows: Mapping[str, Sequence[TrainingRow]], claim: str, fold_id: str,
) -> float | None:
    fold_rows = _fold_training_rows(rows, claim, fold_id)
    modules = _claim_modules(claim)
    labels = [
        fold_rows[index].label
        for index in range(0, len(fold_rows), len(modules))
        if fold_rows[index].label is not None
    ]
    return _fold_climatology(labels)  # type: ignore[arg-type]


def fit_logistic_component_from_training(
    rows: Mapping[str, Sequence[TrainingRow]], claim: str, fold_id: str, module_id: str,
) -> LogisticComponent | None:
    if module_id not in _claim_modules(claim) or module_id == "M_credit_HYOAS":
        return None
    fold_rows = _fold_training_rows(rows, claim, fold_id)
    selected = [
        row for row in fold_rows
        if row.module_id == module_id and row.label is not None and row.feature_status == "AVAILABLE"
    ]
    climatology = fold_climatology_from_training(rows, claim, fold_id)
    if climatology is None:
        return None
    return _fit_logistic_component(
        [row.feature_value for row in selected],  # type: ignore[list-item]
        [row.label for row in selected],  # type: ignore[list-item]
        climatology,
    )


def candidate_probability(
    candidate: str, claim: str, components: Mapping[str, float | None], climatology: float,
) -> float | None:
    if candidate not in CANDIDATES or claim not in CLAIMS or not isinstance(components, Mapping):
        raise PMO1PhaseAError("candidate, claim, or components differ")
    expected_slots = SLOTS[candidate][claim]
    if set(components) != set(expected_slots):
        raise PMO1PhaseAError("candidate slot universe differs")
    if components.get("M_credit_HYOAS") is not None:
        raise PMO1PhaseAError("rejected credit component must be missing")
    if type(climatology) is not float or any(
        value is not None and type(value) is not float for value in components.values()
    ):
        raise PMO1PhaseAError("candidate probability type differs")
    slots = [components[module_id] for module_id in expected_slots]
    base = _clip_probability(climatology)
    if candidate == CANDIDATES[0]:
        return None if slots[0] is None else _clip_probability(slots[0])
    if candidate == CANDIDATES[1]:
        probabilities = [base if item is None else _clip_probability(item) for item in slots]
        return _clip_probability(math.fsum(probabilities) / float(len(slots)))
    base_logit = math.log(base / (1.0 - base))
    weight = 1.0 / float(len(slots))
    deviations = []
    for item in slots:
        if item is None:
            deviations.append(0.0)
        else:
            probability = _clip_probability(item)
            deviations.append(weight * (math.log(probability / (1.0 - probability)) - base_logit))
    return _clip_probability(stable_sigmoid(base_logit + math.fsum(deviations)))


def score_row(
    origin: str, fold_id: str, label: int | None,
    candidate_probability_value: float | None, null_probability_value: float | None,
) -> ScoreRow:
    if fold_id not in FOLDS:
        raise PMO1PhaseAError("fold differs")
    if label is None:
        return ScoreRow(origin, fold_id, "UNRESOLVED_LABEL", None, None, None, None, None, None)
    if type(label) is int and label in {0, 1} and null_probability_value is None:
        if candidate_probability_value is not None:
            raise PMO1PhaseAError("unscoreable row has candidate probability")
        return ScoreRow(origin, fold_id, "UNSCOREABLE_CLIMATOLOGY", label, None, None, None, None, None)
    if (
        type(label) is not int or label not in {0, 1}
        or type(null_probability_value) is not float
        or (candidate_probability_value is not None and type(candidate_probability_value) is not float)
    ):
        raise PMO1PhaseAError("resolved score row differs")
    null_probability = _clip_probability(null_probability_value)
    null_brier = (null_probability - float(label)) ** 2
    if candidate_probability_value is None:
        return ScoreRow(origin, fold_id, "ABSTAIN", label, None, null_probability, None, null_brier, 0.0)
    candidate_probability_clipped = _clip_probability(candidate_probability_value)
    candidate_brier = (candidate_probability_clipped - float(label)) ** 2
    return ScoreRow(
        origin, fold_id, "PROBABILITY", label, candidate_probability_clipped,
        null_probability, candidate_brier, null_brier, null_brier - candidate_brier,
    )


def bootstrap_raw_p(cell_id: str, skills: Sequence[float]) -> float:
    if cell_id not in CELL_ORDER or not skills or any(not math.isfinite(item) for item in skills):
        return 1.0
    count = len(skills)
    observed = math.fsum(skills) / float(count)
    centered = [item - observed for item in skills]
    exceed = 0
    block_count = (count + 11) // 12
    for resample in range(1, 10000):
        draw = []
        for block in range(block_count):
            preimage = f"PMO1A4|{cell_id}|{resample}|{block}".encode("ascii")
            start = int.from_bytes(hashlib.sha256(preimage).digest()[:8], "big", signed=False) % count
            draw.extend(centered[(start + offset) % count] for offset in range(12))
        boot_mean = math.fsum(draw[:count]) / float(count)
        exceed += boot_mean >= observed
    return (1.0 + float(exceed)) / 10000.0


def _evaluate_cell(cell_id: str, rows: Sequence[ScoreRow]) -> CellResult:
    if cell_id not in CELL_ORDER:
        raise PMO1PhaseAError("cell differs")
    common = [row for row in rows if row.status in {"ABSTAIN", "PROBABILITY"}]
    probability_rows = [row for row in common if row.status == "PROBABILITY"]
    fold_counts = {fold: sum(row.fold_id == fold for row in probability_rows) for fold in FOLDS}
    selectable = len(probability_rows) >= MIN_CELL_TOTAL and all(fold_counts[fold] >= MIN_CELL_PER_FOLD for fold in FOLDS)
    skills = [float(row.paired_skill) for row in common]
    mean_skill = math.fsum(skills) / float(len(skills)) if skills else 0.0
    raw_p = bootstrap_raw_p(cell_id, skills) if selectable else 1.0
    return CellResult(mean_skill, raw_p, len(probability_rows), len(common), fold_counts, selectable)


def _outer_origins() -> tuple[tuple[str, str], ...]:
    output = []
    starts = (("F1", 2017, 9), ("F2", 2019, 9), ("F3", 2021, 9))
    for fold_id, year, month in starts:
        for offset in range(24):
            ordinal = year * 12 + month - 1 + offset
            period = (ordinal // 12, ordinal % 12 + 1)
            output.append((fold_id, _month_end(period).isoformat()))
    return tuple(output)


OUTER_ORIGINS = _outer_origins()


def _validate_score_row(row: ScoreRow, fold_id: str, origin: str) -> None:
    if not isinstance(row, ScoreRow) or row.fold_id != fold_id or row.origin != origin:
        raise PMO1PhaseAError("score row identity differs")
    if row.status == "UNRESOLVED_LABEL":
        if any(item is not None for item in (
            row.label, row.candidate_probability, row.null_probability,
            row.candidate_brier, row.null_brier, row.paired_skill,
        )):
            raise PMO1PhaseAError("unresolved score payload differs")
        return
    if row.status == "UNSCOREABLE_CLIMATOLOGY":
        if type(row.label) is not int or row.label not in {0, 1} or any(item is not None for item in (
            row.candidate_probability, row.null_probability, row.candidate_brier,
            row.null_brier, row.paired_skill,
        )):
            raise PMO1PhaseAError("unscoreable climatology payload differs")
        return
    if type(row.label) is not int or row.label not in {0, 1} or row.null_probability is None:
        raise PMO1PhaseAError("resolved score payload differs")
    null_probability = _clip_probability(row.null_probability)
    null_brier = (null_probability - float(row.label)) ** 2
    if row.null_brier != null_brier:
        raise PMO1PhaseAError("null Brier differs")
    if row.status == "ABSTAIN":
        if row.candidate_probability is not None or row.candidate_brier is not None or row.paired_skill != 0.0:
            raise PMO1PhaseAError("abstain score payload differs")
        return
    if row.status != "PROBABILITY" or row.candidate_probability is None:
        raise PMO1PhaseAError("score status differs")
    candidate_probability_value = _clip_probability(row.candidate_probability)
    candidate_brier = (candidate_probability_value - float(row.label)) ** 2
    if (
        row.candidate_probability != candidate_probability_value
        or row.candidate_brier != candidate_brier
        or row.paired_skill != null_brier - candidate_brier
    ):
        raise PMO1PhaseAError("candidate score arithmetic differs")


def evaluate_family(
    panel: Mapping[str, Sequence[ScoreRow]],
    training_rows: Mapping[str, Sequence[TrainingRow]],
) -> dict[str, CellResult]:
    if not isinstance(panel, Mapping) or set(panel) != set(CELL_ORDER):
        raise PMO1PhaseAError("score family differs")
    climatologies = {}
    for claim in CLAIMS:
        _validated_training_rows(training_rows, claim)
        climatologies[claim] = {}
        for fold_id in FOLDS:
            climatologies[claim][fold_id] = fold_climatology_from_training(training_rows, claim, fold_id)
    for cell_id in CELL_ORDER:
        rows = panel[cell_id]
        if len(rows) != len(OUTER_ORIGINS):
            raise PMO1PhaseAError("score cell cardinality differs")
        for row, (fold_id, origin) in zip(rows, OUTER_ORIGINS):
            _validate_score_row(row, fold_id, origin)
    for claim in CLAIMS:
        claim_cells = [f"{claim}__{candidate}" for candidate in CANDIDATES]
        for index in range(len(OUTER_ORIGINS)):
            rows = [panel[cell][index] for cell in claim_cells]
            statuses = [row.status for row in rows]
            unresolved = [status == "UNRESOLVED_LABEL" for status in statuses]
            unscoreable = [status == "UNSCOREABLE_CLIMATOLOGY" for status in statuses]
            if len(set(unresolved)) != 1 or len(set(unscoreable)) != 1:
                raise PMO1PhaseAError("candidate label mask differs")
            expected_unscoreable = not unresolved[0] and climatologies[claim][rows[0].fold_id] is None
            if unscoreable[0] is not expected_unscoreable:
                raise PMO1PhaseAError("candidate climatology mask differs")
            if not unresolved[0] and not unscoreable[0] and (
                len({row.label for row in rows}) != 1
                or len({row.null_probability for row in rows}) != 1
                or len({row.null_brier for row in rows}) != 1
            ):
                raise PMO1PhaseAError("candidate common score mask differs")
            if not unresolved[0] and not unscoreable[0] and any(
                row.null_probability != climatologies[claim][row.fold_id] for row in rows
            ):
                raise PMO1PhaseAError("row null differs from fold climatology")
    return {cell_id: _evaluate_cell(cell_id, panel[cell_id]) for cell_id in CELL_ORDER}


def holm_bonferroni(raw_p: Mapping[str, float]) -> dict[str, tuple[float, bool]]:
    if set(raw_p) != set(CELL_ORDER):
        raise PMO1PhaseAError("Holm family differs")
    order_index = {cell: index for index, cell in enumerate(CELL_ORDER)}
    ordered = sorted(CELL_ORDER, key=lambda cell: (raw_p[cell], order_index[cell]))
    output: dict[str, tuple[float, bool]] = {}
    running_adjusted = 0.0
    still_rejecting = True
    for rank, cell in enumerate(ordered, start=1):
        p_value = raw_p[cell]
        if not math.isfinite(p_value) or not 0.0 <= p_value <= 1.0:
            raise PMO1PhaseAError("raw p differs")
        multiplier = len(CELL_ORDER) - rank + 1
        running_adjusted = max(running_adjusted, min(1.0, float(multiplier) * p_value))
        rejected = still_rejecting and p_value <= 0.05 / float(multiplier)
        if not rejected:
            still_rejecting = False
        output[cell] = (running_adjusted, rejected)
    return {cell: output[cell] for cell in CELL_ORDER}


def select_global_candidate(
    cell_results: Mapping[str, CellResult], holm: Mapping[str, tuple[float, bool]],
) -> tuple[str, dict[str, float]]:
    if set(cell_results) != set(CELL_ORDER) or set(holm) != set(CELL_ORDER):
        raise PMO1PhaseAError("global selection family differs")
    scores = {}
    eligible = []
    for candidate in CANDIDATES:
        cells = [f"{claim}__{candidate}" for claim in CLAIMS]
        contributions = [cell_results[cell].mean_skill if cell_results[cell].selectable else 0.0 for cell in cells]
        score = math.fsum(contributions) / 4.0
        scores[candidate] = score
        if score > 0.0 and any(holm[cell][1] for cell in cells):
            eligible.append(candidate)
    if not eligible:
        return "N0_matched_mask_expanding_climatology", scores
    selected = min(eligible, key=lambda item: (-scores[item], CANDIDATES.index(item)))
    return selected, scores


def attempt_id(hashes: Sequence[str]) -> str:
    if len(hashes) != 5 or any(
        not isinstance(item, str) or len(item) != 64
        or any(character not in "0123456789abcdef" for character in item)
        for item in hashes
    ):
        raise PMO1PhaseAError("attempt identity inputs differ")
    return hashlib.sha256(canonical_bytes(list(hashes))).hexdigest()


def transition_allowed(current: str, target: str) -> bool:
    edges = {
        "PREPARED": {"OUTCOME_SNAPSHOT_PENDING"},
        "OUTCOME_SNAPSHOT_PENDING": {"OUTCOMES_SEALED", "FAILED_AFTER_ACCESS"},
        "OUTCOMES_SEALED": {"OUTCOMES_SEALED", "RESULT_PENDING", "FAILED_AFTER_ACCESS"},
        "RESULT_PENDING": {"RESULT_PENDING", "PUBLIC_PENDING", "FAILED_AFTER_ACCESS"},
        "PUBLIC_PENDING": {"PUBLIC_PENDING", "COMPLETE", "FAILED_AFTER_ACCESS"},
        "COMPLETE": set(),
        "FAILED_AFTER_ACCESS": set(),
    }
    if current not in edges or target not in edges:
        raise PMO1PhaseAError("attempt state differs")
    return target in edges[current]


def validate_public_payload(value: object) -> None:
    top_keys = {
        "artifact", "schema_version", "status", "artifact_hashes",
        "row_and_status_counts", "availability_mask_hashes", "per_cell",
        "global_scores", "selected_global_candidate", "forecast_labels_accessed",
        "authority", "active_weight",
    }
    if not isinstance(value, Mapping) or set(value) != top_keys:
        raise PMO1PhaseAError("public schema differs")
    if (
        value["artifact"] != "PMO1_phase_A_v4_public_receipt"
        or value["schema_version"] != "1.0"
        or value["status"] != "completed_pending_independent_terminal_review"
        or value["forecast_labels_accessed"] is not True
        or type(value["active_weight"]) is not int or value["active_weight"] != 0
        or value["selected_global_candidate"] not in (*CANDIDATES, "N0_matched_mask_expanding_climatology")
    ):
        raise PMO1PhaseAError("public identity or status differs")
    _validate_hash_mapping(value["artifact_hashes"], {
        "preregistration_composite", "implementation_review", "private_manifest",
        "run_state", "outcome_source_manifest", "anchor_acceptance",
    })
    _validate_hash_mapping(value["availability_mask_hashes"], {
        "M_growth_INDPRO", "M_inflation_CPI", "M_credit_HYOAS", "M_real_yield",
    })
    counts = value["row_and_status_counts"]
    if not isinstance(counts, Mapping) or set(counts) != {
        "candidate_rows", "selected_rows", "PROBABILITY", "ABSTAIN", "UNRESOLVED_LABEL", "UNSCOREABLE_CLIMATOLOGY",
    } or counts["candidate_rows"] != 864 or counts["selected_rows"] != 288 or any(
        type(counts[key]) is not int or counts[key] < 0
        for key in ("PROBABILITY", "ABSTAIN", "UNRESOLVED_LABEL", "UNSCOREABLE_CLIMATOLOGY")
    ) or sum(counts[key] for key in ("PROBABILITY", "ABSTAIN", "UNRESOLVED_LABEL", "UNSCOREABLE_CLIMATOLOGY")) != 864:
        raise PMO1PhaseAError("public row counts differ")
    per_cell = value["per_cell"]
    if not isinstance(per_cell, Mapping) or set(per_cell) != set(CELL_ORDER):
        raise PMO1PhaseAError("public cell universe differs")
    for cell in CELL_ORDER:
        item = per_cell[cell]
        if not isinstance(item, Mapping) or set(item) != {
            "oos_count", "fold_oos_counts", "mean_skill", "raw_p",
            "holm_adjusted_p", "holm_rejected",
        } or type(item["oos_count"]) is not int or not 0 <= item["oos_count"] <= 72:
            raise PMO1PhaseAError("public cell schema differs")
        folds = item["fold_oos_counts"]
        if (
            not isinstance(folds, Mapping) or set(folds) != set(FOLDS)
            or any(type(folds[fold]) is not int or not 0 <= folds[fold] <= 24 for fold in FOLDS)
            or sum(folds.values()) != item["oos_count"]
        ):
            raise PMO1PhaseAError("public cell fold counts differ")
        for key in ("mean_skill", "raw_p", "holm_adjusted_p"):
            if type(item[key]) is not float or not math.isfinite(item[key]):
                raise PMO1PhaseAError("public cell numeric differs")
        if (
            not -1.0 <= item["mean_skill"] <= 1.0
            or not 0.0 <= item["raw_p"] <= 1.0
            or not 0.0 <= item["holm_adjusted_p"] <= 1.0
            or type(item["holm_rejected"]) is not bool
        ):
            raise PMO1PhaseAError("public cell inference differs")
    scores = value["global_scores"]
    if not isinstance(scores, Mapping) or set(scores) != set(CANDIDATES) or any(
        type(item) is not float or not math.isfinite(item) or not -1.0 <= item <= 1.0
        for item in scores.values()
    ):
        raise PMO1PhaseAError("public global scores differ")
    authority = value["authority"]
    if not isinstance(authority, Mapping) or set(authority) != {
        "phase_B", "allocation", "deployment", "orders", "trades",
    } or any(item is not False for item in authority.values()):
        raise PMO1PhaseAError("public authority differs")
    if sum(per_cell[cell]["oos_count"] for cell in CELL_ORDER) != counts["PROBABILITY"]:
        raise PMO1PhaseAError("public probability count reconciliation differs")
    raw_p = {cell: per_cell[cell]["raw_p"] for cell in CELL_ORDER}
    recomputed_holm = holm_bonferroni(raw_p)
    if any(
        per_cell[cell]["holm_adjusted_p"] != recomputed_holm[cell][0]
        or per_cell[cell]["holm_rejected"] != recomputed_holm[cell][1]
        for cell in CELL_ORDER
    ):
        raise PMO1PhaseAError("public Holm reconciliation differs")
    synthetic_results = {}
    for cell in CELL_ORDER:
        item = per_cell[cell]
        selectable = (
            item["oos_count"] >= MIN_CELL_TOTAL
            and all(item["fold_oos_counts"][fold] >= MIN_CELL_PER_FOLD for fold in FOLDS)
        )
        synthetic_results[cell] = CellResult(
            item["mean_skill"], item["raw_p"], item["oos_count"], 0,
            item["fold_oos_counts"], selectable,
        )
    selected, recomputed_scores = select_global_candidate(synthetic_results, recomputed_holm)
    if value["global_scores"] != recomputed_scores or value["selected_global_candidate"] != selected:
        raise PMO1PhaseAError("public global selection reconciliation differs")


def _validate_hash_mapping(value: object, expected_keys: set[str] | None) -> None:
    if not isinstance(value, Mapping) or not value or (expected_keys is not None and set(value) != expected_keys):
        raise PMO1PhaseAError("public hash mapping differs")
    for key, digest in value.items():
        if (
            not isinstance(key, str) or not key or not isinstance(digest, str)
            or re.fullmatch(r"[0-9a-f]{64}", digest) is None
        ):
            raise PMO1PhaseAError("public hash differs")


__all__ = [
    "CANDIDATES", "CELL_ORDER", "CLAIMS", "CellResult", "ClaimOutcome",
    "FOLDS", "FOLD_TRAINING_CUTOFFS", "LogisticComponent", "OUTER_ORIGINS",
    "PMO1PhaseAError", "ScoreRow", "TRAINING_ORIGINS", "TrainingRow",
    "VintageObservation",
    "attempt_id", "bootstrap_raw_p", "candidate_probability",
    "construct_matured_training_outcome", "construct_oos_outcome",
    "evaluate_family", "fit_logistic_component_from_training",
    "fold_climatology_from_training", "holm_bonferroni", "label_matured",
    "newton_converged", "phase_a_origin_allowed", "score_row",
    "select_global_candidate", "stable_sigmoid", "transition_allowed",
    "validate_public_payload",
]
