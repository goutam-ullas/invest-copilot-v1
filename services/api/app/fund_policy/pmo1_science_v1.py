"""Pure point-in-time walk-forward evaluation for PMO1 science v1."""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date
import math
import random
from typing import Iterable, Sequence


CLAIMS = ("growth_lower", "inflation_higher", "real_yield_higher")
SERIES = ("BAMLH0A0HYM2", "CPIAUCSL", "DGS10", "INDPRO", "T10YIE")
FIRST_ORIGIN = date(2007, 9, 30)
LAST_ORIGIN = date(2025, 7, 31)
ACQUISITION_CUTOFF = date(2026, 8, 8)
MINIMUM_TRAINING_ROWS = 60
PROBABILITY_FLOOR = 0.01
RIDGE_PENALTY = 1.0
NEWTON_TOLERANCE = 1e-10
NEWTON_MAX_ITERATIONS = 100
HESSIAN_DETERMINANT_FLOOR = 1e-14
BOOTSTRAP_DRAWS = 10_000
BOOTSTRAP_BLOCK_LENGTH = 12
BOOTSTRAP_SEED = 20_260_814
FAMILY_ALPHA = 0.05


class PMO1ScienceError(ValueError):
    pass


@dataclass(frozen=True)
class Observation:
    series_id: str
    observation_date: date
    realtime_start: date
    realtime_end: date
    value: float | None


@dataclass(frozen=True)
class LogisticModel:
    mean: float
    standard_deviation: float
    intercept: float
    slope: float

    def predict(self, value: float) -> float:
        z = (value - self.mean) / self.standard_deviation
        return clip_probability(sigmoid(self.intercept + self.slope * z))


@dataclass(frozen=True)
class Forecast:
    claim: str
    origin: date
    candidate_probability: float
    climatology_probability: float
    final_label: int
    candidate_loss: float
    climatology_loss: float


class VintageIndex:
    def __init__(self, rows: Iterable[Observation]) -> None:
        self._rows: dict[tuple[str, date], list[Observation]] = {}
        self._dates: dict[str, set[date]] = {series_id: set() for series_id in SERIES}
        self._active_cache: dict[tuple[str, date, date], float | None] = {}
        self._monthly_cache: dict[tuple[str, date], date | None] = {}
        self._daily_cache: dict[date, date | None] = {}
        for row in rows:
            if row.series_id not in SERIES or row.realtime_start > row.realtime_end:
                raise PMO1ScienceError("observation identity differs")
            key = (row.series_id, row.observation_date)
            self._rows.setdefault(key, []).append(row)
            self._dates[row.series_id].add(row.observation_date)
        for intervals in self._rows.values():
            intervals.sort(key=lambda item: (item.realtime_start, item.realtime_end))

    def active(self, series_id: str, observed: date, cutoff: date) -> float | None:
        cache_key = (series_id, observed, cutoff)
        if cache_key in self._active_cache:
            return self._active_cache[cache_key]
        active = [
            row for row in self._rows.get((series_id, observed), ())
            if row.realtime_start <= cutoff <= row.realtime_end
        ]
        if len(active) > 1:
            raise PMO1ScienceError("overlapping vintage intervals")
        result = active[0].value if active else None
        self._active_cache[cache_key] = result
        return result

    def latest_monthly(self, series_id: str, cutoff: date) -> date | None:
        cache_key = (series_id, cutoff)
        if cache_key in self._monthly_cache:
            return self._monthly_cache[cache_key]
        for observed in sorted(self._dates[series_id], reverse=True):
            if observed <= cutoff and self.active(series_id, observed, cutoff) is not None:
                self._monthly_cache[cache_key] = observed
                return observed
        self._monthly_cache[cache_key] = None
        return None

    def latest_common_daily(self, cutoff: date) -> date | None:
        if cutoff in self._daily_cache:
            return self._daily_cache[cutoff]
        common = self._dates["DGS10"].intersection(self._dates["T10YIE"])
        for observed in sorted(common, reverse=True):
            if (
                observed <= cutoff
                and self.active("DGS10", observed, cutoff) is not None
                and self.active("T10YIE", observed, cutoff) is not None
            ):
                self._daily_cache[cutoff] = observed
                return observed
        self._daily_cache[cutoff] = None
        return None


def month_end(year: int, month: int) -> date:
    return date(year, month, monthrange(year, month)[1])


def shift_month(value: date, months: int) -> date:
    ordinal = value.year * 12 + value.month - 1 + months
    return month_end(ordinal // 12, ordinal % 12 + 1)


def shift_observation_month(value: date, months: int) -> date:
    ordinal = value.year * 12 + value.month - 1 + months
    year, month = ordinal // 12, ordinal % 12 + 1
    return date(year, month, min(value.day, monthrange(year, month)[1]))


def origin_sequence(start: date = FIRST_ORIGIN, end: date = LAST_ORIGIN) -> tuple[date, ...]:
    if start > end:
        return ()
    output = []
    current = month_end(start.year, start.month)
    while current <= end:
        output.append(current)
        current = shift_month(current, 1)
    return tuple(output)


def _ratio_change(current: float | None, prior: float | None) -> float | None:
    if current is None or prior is None or prior == 0.0:
        return None
    result = 100.0 * (current / prior - 1.0)
    return result if math.isfinite(result) else None


def _monthly_rate(index: VintageIndex, series_id: str, observed: date, cutoff: date) -> float | None:
    return _ratio_change(
        index.active(series_id, observed, cutoff),
        index.active(series_id, shift_observation_month(observed, -12), cutoff),
    )


def _real_yield(index: VintageIndex, observed: date, cutoff: date) -> float | None:
    nominal = index.active("DGS10", observed, cutoff)
    breakeven = index.active("T10YIE", observed, cutoff)
    if nominal is None or breakeven is None:
        return None
    result = nominal - breakeven
    return result if math.isfinite(result) else None


def feature(index: VintageIndex, claim: str, origin: date) -> float | None:
    if claim == "growth_lower":
        observed = index.latest_monthly("INDPRO", origin)
        return _monthly_rate(index, "INDPRO", observed, origin) if observed else None
    if claim == "inflation_higher":
        observed = index.latest_monthly("CPIAUCSL", origin)
        return _monthly_rate(index, "CPIAUCSL", observed, origin) if observed else None
    if claim == "real_yield_higher":
        observed = index.latest_common_daily(origin)
        return _real_yield(index, observed, origin) if observed else None
    raise PMO1ScienceError("claim differs")


def label(index: VintageIndex, claim: str, origin: date, knowledge_cutoff: date) -> int | None:
    if knowledge_cutoff < shift_month(origin, 12):
        return None
    if claim in {"growth_lower", "inflation_higher"}:
        series_id = "INDPRO" if claim == "growth_lower" else "CPIAUCSL"
        observed = index.latest_monthly(series_id, origin)
        if observed is None:
            return None
        target = shift_observation_month(observed, 12)
        if claim == "growth_lower":
            start_value = index.active(series_id, observed, knowledge_cutoff)
            target_value = index.active(series_id, target, knowledge_cutoff)
            if start_value is None or target_value is None:
                return None
            return int(target_value < start_value)
        start_rate = _monthly_rate(index, series_id, observed, knowledge_cutoff)
        target_rate = _monthly_rate(index, series_id, target, knowledge_cutoff)
        if start_rate is None or target_rate is None:
            return None
        return int(target_rate > start_rate)
    if claim == "real_yield_higher":
        observed = index.latest_common_daily(origin)
        target_cutoff = shift_month(origin, 12)
        target_observed = index.latest_common_daily(target_cutoff)
        if observed is None or target_observed is None or target_observed <= observed:
            return None
        start_value = _real_yield(index, observed, knowledge_cutoff)
        target_value = _real_yield(index, target_observed, knowledge_cutoff)
        if start_value is None or target_value is None:
            return None
        return int(target_value > start_value)
    raise PMO1ScienceError("claim differs")


def clip_probability(value: float) -> float:
    if not math.isfinite(value):
        raise PMO1ScienceError("probability is nonfinite")
    return min(1.0 - PROBABILITY_FLOOR, max(PROBABILITY_FLOOR, value))


def sigmoid(value: float) -> float:
    if not math.isfinite(value):
        raise PMO1ScienceError("linear predictor is nonfinite")
    if value >= 0.0:
        return 1.0 / (1.0 + math.exp(-value))
    exponential = math.exp(value)
    return exponential / (1.0 + exponential)


def climatology(labels: Sequence[int]) -> float:
    if not labels or any(type(item) is not int or item not in {0, 1} for item in labels):
        raise PMO1ScienceError("training labels differ")
    return clip_probability((math.fsum(labels) + 0.5) / (len(labels) + 1.0))


def fit_logistic(values: Sequence[float], labels: Sequence[int]) -> LogisticModel | None:
    if len(values) != len(labels) or not values or any(not math.isfinite(item) for item in values):
        raise PMO1ScienceError("training rows differ")
    null = climatology(labels)
    mean = math.fsum(values) / len(values)
    variance = math.fsum((item - mean) ** 2 for item in values) / len(values)
    if variance <= 0.0 or len(set(labels)) == 1:
        return None
    standard_deviation = math.sqrt(variance)
    standardized = [(item - mean) / standard_deviation for item in values]
    intercept = math.log(null / (1.0 - null))
    slope = 0.0
    for _ in range(NEWTON_MAX_ITERATIONS):
        probabilities = [sigmoid(intercept + slope * item) for item in standardized]
        weights = [item * (1.0 - item) for item in probabilities]
        g0 = math.fsum(p - y for p, y in zip(probabilities, labels))
        g1 = math.fsum((p - y) * z for p, y, z in zip(probabilities, labels, standardized)) + RIDGE_PENALTY * slope
        h00 = math.fsum(weights)
        h01 = math.fsum(w * z for w, z in zip(weights, standardized))
        h11 = math.fsum(w * z * z for w, z in zip(weights, standardized)) + RIDGE_PENALTY
        determinant = h00 * h11 - h01 * h01
        if not math.isfinite(determinant) or determinant < HESSIAN_DETERMINANT_FLOOR:
            raise PMO1ScienceError("logistic Hessian is singular")
        delta0 = (g0 * h11 - g1 * h01) / determinant
        delta1 = (h00 * g1 - h01 * g0) / determinant
        intercept -= delta0
        slope -= delta1
        if not all(math.isfinite(item) for item in (intercept, slope, delta0, delta1)):
            raise PMO1ScienceError("logistic fit is nonfinite")
        if max(abs(delta0), abs(delta1)) <= NEWTON_TOLERANCE:
            return LogisticModel(mean, standard_deviation, intercept, slope)
    raise PMO1ScienceError("logistic fit did not converge")


def binary_log_loss(probability: float, outcome: int) -> float:
    if type(outcome) is not int or outcome not in {0, 1}:
        raise PMO1ScienceError("outcome differs")
    probability = clip_probability(probability)
    return -(outcome * math.log(probability) + (1 - outcome) * math.log(1.0 - probability))


def bootstrap_interval(differences: Sequence[float]) -> tuple[float, float]:
    if not differences or any(not math.isfinite(item) for item in differences):
        raise PMO1ScienceError("bootstrap differences differ")
    rng = random.Random(BOOTSTRAP_SEED)
    count = len(differences)
    block_count = math.ceil(count / BOOTSTRAP_BLOCK_LENGTH)
    draws = []
    for _ in range(BOOTSTRAP_DRAWS):
        sample = []
        for _ in range(block_count):
            start = rng.randrange(count)
            sample.extend(differences[(start + offset) % count] for offset in range(BOOTSTRAP_BLOCK_LENGTH))
        draws.append(math.fsum(sample[:count]) / count)
    draws.sort()
    tail_alpha = FAMILY_ALPHA / len(CLAIMS) / 2.0
    lower = draws[math.floor(tail_alpha * (BOOTSTRAP_DRAWS - 1))]
    upper = draws[math.ceil((1.0 - tail_alpha) * (BOOTSTRAP_DRAWS - 1))]
    return lower, upper


def evaluate_claim(index: VintageIndex, claim: str, origins: Sequence[date]) -> dict[str, object]:
    forecasts: list[Forecast] = []
    for current_index, origin in enumerate(origins):
        current_feature = feature(index, claim, origin)
        if current_feature is None:
            continue
        training_values: list[float] = []
        training_labels: list[int] = []
        for prior in origins[:current_index]:
            prior_feature = feature(index, claim, prior)
            prior_label = label(index, claim, prior, origin)
            if prior_feature is not None and prior_label is not None:
                training_values.append(prior_feature)
                training_labels.append(prior_label)
        if len(training_labels) < MINIMUM_TRAINING_ROWS:
            continue
        final_label = label(index, claim, origin, ACQUISITION_CUTOFF)
        if final_label is None:
            continue
        null = climatology(training_labels)
        model = fit_logistic(training_values, training_labels)
        candidate = null if model is None else model.predict(current_feature)
        forecasts.append(Forecast(
            claim, origin, candidate, null, final_label,
            binary_log_loss(candidate, final_label), binary_log_loss(null, final_label),
        ))
    if not forecasts:
        raise PMO1ScienceError(f"no scoreable forecasts for {claim}")
    candidate_loss = math.fsum(row.candidate_loss for row in forecasts) / len(forecasts)
    climatology_loss = math.fsum(row.climatology_loss for row in forecasts) / len(forecasts)
    differences = [row.climatology_loss - row.candidate_loss for row in forecasts]
    lower, upper = bootstrap_interval(differences)
    return {
        "claim": claim,
        "observation_count": len(forecasts),
        "candidate_log_loss": candidate_loss,
        "climatology_log_loss": climatology_loss,
        "paired_difference": climatology_loss - candidate_loss,
        "bootstrap_fwer_95_lower": lower,
        "bootstrap_fwer_95_upper": upper,
        "decision": "candidate_pass" if candidate_loss < climatology_loss and lower > 0.0 else "climatology",
        "forecasts": [
            {
                "origin": row.origin.isoformat(),
                "candidate_probability": row.candidate_probability,
                "climatology_probability": row.climatology_probability,
                "final_label": row.final_label,
                "candidate_loss": row.candidate_loss,
                "climatology_loss": row.climatology_loss,
            }
            for row in forecasts
        ],
    }


def evaluate(rows: Iterable[Observation], origins: Sequence[date] | None = None) -> dict[str, object]:
    index = VintageIndex(rows)
    fixed_origins = tuple(origins) if origins is not None else origin_sequence()
    results = [evaluate_claim(index, claim, fixed_origins) for claim in CLAIMS]
    return {
        "schema_version": "1.0",
        "status": "research_only",
        "claims": results,
        "portfolio_authority": "none",
    }
