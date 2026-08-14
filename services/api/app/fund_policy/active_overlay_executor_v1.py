"""Results-blind pure executor for the preregistered active-overlay methodology."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-active-overlay-executor-prereg-v1-2026-08-08.json"
ARTIFACT_SHA256 = "4273a8962e956dcb023543d1a48ef464eff81252cb91a41c67f03ad637432cea"
SLEEVES = (
    "global_public_equity",
    "eur_high_quality_nominal_bonds",
    "global_inflation_linked_bonds_eur_hedged",
    "gold",
    "broad_commodities",
    "eur_cash_and_short_sovereigns",
)
CASH = SLEEVES[-1]
RISKY = SLEEVES[:-1]
EWMA_LAMBDA = 0.94
MINIMUM_VOLATILITY_HISTORY = 12
VOLATILITY_CAP = 0.10
ONE_WAY_COST_RATE = 0.003
MATCH_TOLERANCE = 1e-12
ACTIVE_NAME = "long_cash_trend_two_month_hysteresis_common_lagged_ewma"
COMPARATOR_NAME = "same_anchor_static_monthly_rebalanced_matched_lagged_ewma"


@dataclass(frozen=True)
class MonthlyInput:
    month_end: date
    published_at: datetime
    eur_total_returns: Mapping[str, float | None]


@dataclass(frozen=True)
class Failure:
    code: str
    month_end: str | None
    detail: str


@dataclass(frozen=True)
class ExecutionEvent:
    signal_month_end: date
    execution_date: date
    active_states: Mapping[str, str]
    trend_scores: Mapping[str, float]
    common_target_volatility: float
    active_estimated_volatility: float
    comparator_estimated_volatility: float
    active_scale: float
    comparator_scale: float
    active_target: Mapping[str, float]
    comparator_target: Mapping[str, float]
    active_turnover: float
    comparator_turnover: float
    active_cost: float
    comparator_cost: float


@dataclass(frozen=True)
class ExecutionResult:
    valid: bool
    active_name: str
    comparator_name: str
    events: tuple[ExecutionEvent, ...]
    failures: tuple[Failure, ...]


def _month_end(year: int, month: int) -> date:
    next_month = date(year + (month == 12), 1 if month == 12 else month + 1, 1)
    return next_month - timedelta(days=1)


def _next_month(value: date) -> date:
    return _month_end(value.year + (value.month == 12), 1 if value.month == 12 else value.month + 1)


def _easter_sunday(year: int) -> date:
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def is_target2_business_day(value: date) -> bool:
    easter = _easter_sunday(value.year)
    holidays = {
        date(value.year, 1, 1),
        easter - timedelta(days=2),
        easter + timedelta(days=1),
        date(value.year, 5, 1),
        date(value.year, 12, 25),
        date(value.year, 12, 26),
    }
    return value.weekday() < 5 and value not in holidays


def first_target2_day_after(value: datetime) -> date:
    candidate = value.astimezone(timezone.utc).date() + timedelta(days=1)
    while not is_target2_business_day(candidate):
        candidate += timedelta(days=1)
    return candidate


def horizon_total_return(values: Sequence[float], horizon: int) -> float:
    if horizon <= 0 or len(values) < horizon:
        raise ValueError("insufficient horizon history")
    wealth = 1.0
    for value in values[-horizon:]:
        wealth *= 1.0 + value
    return wealth - 1.0


def trend_score(values: Sequence[float]) -> float:
    def sign(value: float) -> int:
        return 1 if value > 0.0 else (-1 if value < 0.0 else 0)

    returns = (horizon_total_return(values, 3), horizon_total_return(values, 6), horizon_total_return(values, 12))
    return sum(sign(value) for value in returns) / 3.0


def advance_hysteresis(effective: str, pending: str | None, count: int, desired: str) -> tuple[str, str | None, int]:
    if effective not in {"full", "half"} or desired not in {"full", "half"}:
        raise ValueError("unknown trend state")
    if desired == effective:
        return effective, None, 0
    next_count = count + 1 if pending == desired else 1
    if next_count == 2:
        return desired, None, 0
    return effective, desired, next_count


def ewma_volatility(values: Sequence[float], decay: float = EWMA_LAMBDA) -> float:
    if len(values) < MINIMUM_VOLATILITY_HISTORY:
        raise ValueError("insufficient volatility history")
    if not 0.0 < decay < 1.0 or any(not math.isfinite(value) for value in values):
        raise ValueError("invalid EWMA input")
    newest_first = list(reversed(values))
    weights = [decay**index for index in range(len(newest_first))]
    weight_sum = sum(weights)
    mean = sum(weight * value for weight, value in zip(weights, newest_first)) / weight_sum
    variance = sum(weight * (value - mean) ** 2 for weight, value in zip(weights, newest_first)) / weight_sum
    return math.sqrt(12.0 * variance)


def matched_risk_scales(active_volatility: float, comparator_volatility: float) -> tuple[float, float, float]:
    if any(not math.isfinite(value) or value < 0.0 for value in (active_volatility, comparator_volatility)):
        raise ValueError("invalid volatility")
    target = min(VOLATILITY_CAP, active_volatility, comparator_volatility)
    active_scale = 0.0 if active_volatility == 0.0 else min(1.0, target / active_volatility)
    comparator_scale = 0.0 if comparator_volatility == 0.0 else min(1.0, target / comparator_volatility)
    return target, active_scale, comparator_scale


def scaled_target(raw: Mapping[str, float], scale: float) -> dict[str, float]:
    if not 0.0 <= scale <= 1.0:
        raise ValueError("scale outside [0,1]")
    target = {sleeve: raw[sleeve] * scale for sleeve in RISKY}
    target[CASH] = 1.0 - sum(target.values())
    return target


def drift_weights(weights: Mapping[str, float], returns: Mapping[str, float]) -> dict[str, float]:
    notionals = {sleeve: weights[sleeve] * (1.0 + returns[sleeve]) for sleeve in SLEEVES}
    nav = sum(notionals.values())
    if nav <= 0.0 or not math.isfinite(nav):
        raise ValueError("nonpositive post-return NAV")
    return {sleeve: notionals[sleeve] / nav for sleeve in SLEEVES}


def turnover_and_cost(pretrade: Mapping[str, float], target: Mapping[str, float]) -> tuple[float, float]:
    turnover = 0.5 * sum(abs(target[sleeve] - pretrade[sleeve]) for sleeve in SLEEVES)
    return turnover, turnover * ONE_WAY_COST_RATE


def net_return_after_cost(gross_return: float, entry_cost: float) -> float:
    if not math.isfinite(gross_return) or gross_return <= -1.0:
        raise ValueError("invalid gross return")
    if not math.isfinite(entry_cost) or not 0.0 <= entry_cost < 1.0:
        raise ValueError("invalid entry cost")
    return (1.0 - entry_cost) * (1.0 + gross_return) - 1.0


def _portfolio_excess(weights: Mapping[str, float], returns: Mapping[str, float]) -> float:
    cash_return = returns[CASH]
    return sum(weights[sleeve] * (returns[sleeve] - cash_return) for sleeve in RISKY)


def _valid_weights(weights: Mapping[str, float]) -> bool:
    return set(weights) == set(SLEEVES) and all(math.isfinite(value) and 0.0 <= value <= 1.0 for value in weights.values()) and abs(sum(weights.values()) - 1.0) <= 1e-12


def _validate_inputs(observations: Sequence[MonthlyInput], anchor: Mapping[str, float]) -> list[Failure]:
    failures: list[Failure] = []
    if not observations:
        failures.append(Failure("empty_input", None, "at least one monthly observation is required"))
    if not _valid_weights(anchor):
        failures.append(Failure("anchor_invalid", None, "anchor must contain six nonnegative weights summing to one"))
    seen: set[date] = set()
    previous: date | None = None
    for item in observations:
        label = item.month_end.isoformat()
        if item.month_end != _month_end(item.month_end.year, item.month_end.month):
            failures.append(Failure("invalid_month_end", label, "label is not the last calendar day"))
        if item.month_end in seen:
            failures.append(Failure("duplicate_month", label, "month label occurs more than once"))
        if previous is not None and item.month_end != _next_month(previous):
            failures.append(Failure("nonconsecutive_month", label, "observations must be ordered consecutive months"))
        seen.add(item.month_end)
        previous = item.month_end
        if item.published_at.tzinfo is None or item.published_at.utcoffset() is None:
            failures.append(Failure("publication_timestamp_missing_or_naive", label, "publication timestamp must be timezone-aware"))
        elif item.published_at.astimezone(timezone.utc) > datetime.combine(item.month_end, time(23, 59, 59), timezone.utc):
            failures.append(Failure("publication_after_cutoff", label, "publication is after 23:59:59 UTC on month-end"))
        if set(item.eur_total_returns) != set(SLEEVES):
            failures.append(Failure("sleeve_set_mismatch", label, "return sleeves differ from the exact six-sleeve contract"))
            continue
        for sleeve, value in item.eur_total_returns.items():
            if value is None or not isinstance(value, (int, float)) or not math.isfinite(value):
                failures.append(Failure("missing_or_nonfinite_return", label, f"invalid return for {sleeve}"))
            elif value <= -1.0:
                failures.append(Failure("return_not_greater_than_minus_one", label, f"invalid return for {sleeve}"))
    return failures


def execute(observations: Sequence[MonthlyInput], anchor: Mapping[str, float]) -> ExecutionResult:
    """Run the frozen research state machine without reading outcomes or placing trades."""
    failures = _validate_inputs(observations, anchor)
    if failures:
        return ExecutionResult(False, ACTIVE_NAME, COMPARATOR_NAME, (), tuple(failures))

    returns_by_sleeve: dict[str, list[float]] = {sleeve: [] for sleeve in SLEEVES}
    states = {sleeve: "full" for sleeve in RISKY}
    pending: dict[str, str | None] = {sleeve: None for sleeve in RISKY}
    pending_count = {sleeve: 0 for sleeve in RISKY}
    raw_active = dict(anchor)
    raw_comparator = dict(anchor)
    active_excess_history: list[float] = []
    comparator_excess_history: list[float] = []
    prior_active_target = {sleeve: (1.0 if sleeve == CASH else 0.0) for sleeve in SLEEVES}
    prior_comparator_target = dict(prior_active_target)
    events: list[ExecutionEvent] = []

    for index, item in enumerate(observations):
        month_returns = {sleeve: float(item.eur_total_returns[sleeve]) for sleeve in SLEEVES}
        for sleeve in SLEEVES:
            returns_by_sleeve[sleeve].append(month_returns[sleeve])
        active_pretrade = drift_weights(prior_active_target, month_returns)
        comparator_pretrade = drift_weights(prior_comparator_target, month_returns)
        active_excess_history.append(_portfolio_excess(raw_active, month_returns))
        comparator_excess_history.append(_portfolio_excess(raw_comparator, month_returns))

        if index < 11:
            failures.append(Failure("insufficient_signal_history", item.month_end.isoformat(), "12 complete months required"))
            continue

        scores = {sleeve: trend_score(returns_by_sleeve[sleeve]) for sleeve in RISKY}
        for sleeve, score in scores.items():
            desired = "full" if score > 0.0 else "half"
            states[sleeve], pending[sleeve], pending_count[sleeve] = advance_hysteresis(
                states[sleeve], pending[sleeve], pending_count[sleeve], desired
            )

        raw_active = {sleeve: anchor[sleeve] * (1.0 if states[sleeve] == "full" else 0.5) for sleeve in RISKY}
        raw_active[CASH] = 1.0 - sum(raw_active.values())
        raw_comparator = dict(anchor)
        if len(active_excess_history) < MINIMUM_VOLATILITY_HISTORY:
            failures.append(Failure("insufficient_volatility_history", item.month_end.isoformat(), "12 lagged returns required"))
            continue

        active_vol = ewma_volatility(active_excess_history)
        comparator_vol = ewma_volatility(comparator_excess_history)
        target_vol, active_scale, comparator_scale = matched_risk_scales(active_vol, comparator_vol)
        active_target = scaled_target(raw_active, active_scale)
        comparator_target = scaled_target(raw_comparator, comparator_scale)
        if not _valid_weights(active_target) or not _valid_weights(comparator_target):
            failures.append(Failure("portfolio_invariant_failure", item.month_end.isoformat(), "scaled target violated long-only fully-invested constraints"))
            return ExecutionResult(False, ACTIVE_NAME, COMPARATOR_NAME, tuple(events), tuple(failures))
        if abs(active_scale * active_vol - comparator_scale * comparator_vol) > MATCH_TOLERANCE:
            failures.append(Failure("risk_match_failure", item.month_end.isoformat(), "scaled ex-ante volatility differs"))
            return ExecutionResult(False, ACTIVE_NAME, COMPARATOR_NAME, tuple(events), tuple(failures))

        active_turnover, active_cost = turnover_and_cost(active_pretrade, active_target)
        comparator_turnover, comparator_cost = turnover_and_cost(comparator_pretrade, comparator_target)
        events.append(ExecutionEvent(
            signal_month_end=item.month_end,
            execution_date=first_target2_day_after(item.published_at),
            active_states=dict(states),
            trend_scores=scores,
            common_target_volatility=target_vol,
            active_estimated_volatility=active_vol,
            comparator_estimated_volatility=comparator_vol,
            active_scale=active_scale,
            comparator_scale=comparator_scale,
            active_target=active_target,
            comparator_target=comparator_target,
            active_turnover=active_turnover,
            comparator_turnover=comparator_turnover,
            active_cost=active_cost,
            comparator_cost=comparator_cost,
        ))
        prior_active_target = active_target
        prior_comparator_target = comparator_target

    fatal = [failure for failure in failures if failure.code not in {"insufficient_signal_history", "insufficient_volatility_history"}]
    return ExecutionResult(not fatal, ACTIVE_NAME, COMPARATOR_NAME, tuple(events), tuple(failures))


def _validate_payload(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    expected_keys = {"schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose", "bindings", "input_contract", "trend_rule", "timing", "matched_risk", "portfolio_and_accounting", "failure_ledger", "results_blind_boundary", "authority"}
    if set(payload) != expected_keys:
        raise ValueError("active overlay prereg schema differs")
    if (payload["schema_version"], payload["artifact"], payload["as_of_date"], payload["owner_profile_id"]) != ("1.0", "stage4_active_overlay_executor_prereg_v1", "2026-08-08", "pilot_project_owner_personal_fund"):
        raise ValueError("active overlay prereg identity differs")
    for binding in payload["bindings"].values():
        path = repo_root / binding["path"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("active overlay bound artifact differs")
    if payload["input_contract"]["sleeve_order"] != list(SLEEVES):
        raise ValueError("active overlay sleeves differ")
    if payload["matched_risk"]["comparator_name"] != COMPARATOR_NAME or payload["matched_risk"]["minimum_history"] != MINIMUM_VOLATILITY_HISTORY or payload["matched_risk"]["risk_mismatch_tolerance"] != MATCH_TOLERANCE:
        raise ValueError("matched-risk contract differs")
    if payload["portfolio_and_accounting"]["one_way_cost_rate"] != ONE_WAY_COST_RATE or payload["portfolio_and_accounting"]["shorts_permitted"] is not False or payload["portfolio_and_accounting"]["leverage_permitted"] is not False:
        raise ValueError("portfolio accounting differs")
    if payload["results_blind_boundary"] != {"real_outcomes_present": False, "outcome_access_authorized": False, "backtest_or_calibration_authorized": False, "empirical_selection_authorized": False, "synthetic_unit_tests_only": True}:
        raise ValueError("results-blind boundary differs")
    if any(payload["authority"][key] is not False for key in ("policy_weights_approved", "active_overlay_approved", "instrument_selection_authorized", "allocation_authorized", "capital_deployment_authorized", "orders_authorized", "trades_authorized")):
        raise ValueError("active overlay authority differs")
    return {"valid": True, "results_blind": True, "comparator": COMPARATOR_NAME, "allocation_authorized": False, "trades_authorized": False}


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("active overlay prereg exact artifact differs")
    payload = json.loads(raw.decode("ascii"))
    if not isinstance(payload, dict):
        raise ValueError("active overlay prereg JSON object required")
    return _validate_payload(payload, repo_root=repo_root)


def load_and_validate(path: Path = DEFAULT_PATH) -> Mapping[str, Any]:
    return validate_raw(path.read_bytes())
