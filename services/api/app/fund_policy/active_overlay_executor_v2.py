"""Fail-closed synthetic-only executor for the frozen active-overlay rules."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-active-overlay-executor-prereg-v2-2026-08-08.json"
ARTIFACT_SHA256 = "99d5fb9ce3a45340067a1977869568e52d82851e3603b8d2ef9cbd254b36d273"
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

_ANCHORS = (
    ("F1_defensive_25_equity", (0.25, 0.30, 0.15, 0.10, 0.05, 0.15)),
    ("F2_balanced_45_equity", (0.45, 0.20, 0.10, 0.10, 0.05, 0.10)),
    ("F3_growth_65_equity", (0.65, 0.15, 0.05, 0.05, 0.05, 0.05)),
    ("F4_aggressive_80_equity", (0.80, 0.10, 0.00, 0.05, 0.00, 0.05)),
    ("F5_maximum_liquid_growth_100_equity", (1.00, 0.00, 0.00, 0.00, 0.00, 0.00)),
)


@dataclass(frozen=True)
class SourceIdentity:
    dataset_kind: str
    dataset_id: str
    source_lineage_id: str
    source_lineage_version: str
    source_lineage_sha256: str


@dataclass(frozen=True)
class AnchorIdentity:
    static_frontier_artifact: str
    static_frontier_sha256: str
    anchor_id: str
    sleeve_order: tuple[str, ...]
    weights: tuple[float, ...]


@dataclass(frozen=True)
class RuleIdentity:
    rule_id: str
    trend_horizons: tuple[int, ...]
    hysteresis_confirmation_months: int
    ewma_lambda: float
    minimum_volatility_history: int
    volatility_cap: float
    one_way_cost_rate: float
    risk_mismatch_tolerance: float


@dataclass(frozen=True)
class CandidateIdentity:
    candidate_id: str
    role: str


@dataclass(frozen=True)
class AuthorityIdentity:
    real_outcomes_present: bool = False
    real_outcome_access_authorized: bool = False
    real_outcome_computation_authorized: bool = False
    capital_authority: bool = False
    capital_deployment_authorized: bool = False
    orders_authorized: bool = False
    trades_authorized: bool = False


SOURCE_IDENTITY = SourceIdentity(
    "synthetic_fixture",
    "stage4_active_overlay_executor_v2_synthetic_monthly_returns",
    "stage4_active_overlay_executor_v2_synthetic_generator_v1",
    "1.0",
    "bd120d94bd636e7d6b494adeab476b06e4cb78c6f05353bca2d46c24317f64bf",
)
RULE_IDENTITY = RuleIdentity(
    "active_overlay_trend_hysteresis_cost_matched_risk_v1_exact",
    (3, 6, 12),
    2,
    EWMA_LAMBDA,
    MINIMUM_VOLATILITY_HISTORY,
    VOLATILITY_CAP,
    ONE_WAY_COST_RATE,
    MATCH_TOLERANCE,
)
CANDIDATE_IDENTITIES = (
    CandidateIdentity(ACTIVE_NAME, "active"),
    CandidateIdentity(COMPARATOR_NAME, "static_matched_risk_comparator"),
)
AUTHORITY_IDENTITY = AuthorityIdentity()


@dataclass(frozen=True)
class MonthlyInput:
    month_end: date
    observation_completed_at: datetime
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
    observation_completed_at: datetime
    published_at: datetime
    execution_date: date
    active_states: tuple[tuple[str, str], ...]
    trend_scores: tuple[tuple[str, float], ...]
    common_target_volatility: float
    active_estimated_volatility: float
    comparator_estimated_volatility: float
    active_scale: float
    comparator_scale: float
    active_target: tuple[tuple[str, float], ...]
    comparator_target: tuple[tuple[str, float], ...]
    active_turnover: float
    comparator_turnover: float
    active_cost: float
    comparator_cost: float


@dataclass(frozen=True)
class ExecutionResult:
    valid: bool
    candidate_identities: tuple[CandidateIdentity, ...]
    anchor_identity: AnchorIdentity | None
    rule_identity: RuleIdentity
    source_identity: SourceIdentity
    authority_identity: AuthorityIdentity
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
    offset = (32 + 2 * e + 2 * i - h - k) % 7
    correction = (a + 11 * h + 22 * offset) // 451
    month = (h + offset - 7 * correction + 114) // 31
    day = (h + offset - 7 * correction + 114) % 31 + 1
    return date(year, month, day)


def is_target2_business_day(value: date) -> bool:
    easter = _easter_sunday(value.year)
    holidays = {
        date(value.year, 1, 1), easter - timedelta(days=2), easter + timedelta(days=1),
        date(value.year, 5, 1), date(value.year, 12, 25), date(value.year, 12, 26),
    }
    return value.weekday() < 5 and value not in holidays


def first_target2_day_strictly_after(month_end: date, published_at: datetime) -> date:
    candidate = max(month_end, published_at.astimezone(timezone.utc).date()) + timedelta(days=1)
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

    return sum(sign(horizon_total_return(values, horizon)) for horizon in (3, 6, 12)) / 3.0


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
    return sum(weights[sleeve] * (returns[sleeve] - returns[CASH]) for sleeve in RISKY)


def _valid_weights(weights: Mapping[str, float]) -> bool:
    return set(weights) == set(SLEEVES) and all(math.isfinite(value) and 0.0 <= value <= 1.0 for value in weights.values()) and abs(sum(weights.values()) - 1.0) <= 1e-12


def _anchor_identity(anchor_id: str) -> AnchorIdentity | None:
    for candidate_id, weights in _ANCHORS:
        if anchor_id == candidate_id:
            return AnchorIdentity(
                "stage4_static_risk_budget_frontier_prereg_v1",
                "75317a7b5984ede32bd16b6d49d06b4c75a5f7ca90a10ec615e38a26e048472e",
                candidate_id,
                SLEEVES,
                weights,
            )
    return None


def _result(valid: bool, anchor: AnchorIdentity | None, events: tuple[ExecutionEvent, ...], failures: Sequence[Failure]) -> ExecutionResult:
    return ExecutionResult(valid, CANDIDATE_IDENTITIES, anchor, RULE_IDENTITY, SOURCE_IDENTITY, AUTHORITY_IDENTITY, events, tuple(failures))


def _validate_boundary(observations: Sequence[MonthlyInput], anchor_id: str, source: SourceIdentity) -> tuple[AnchorIdentity | None, list[Failure]]:
    failures: list[Failure] = []
    if type(source) is not SourceIdentity or source != SOURCE_IDENTITY:
        failures.append(Failure("source_identity_mismatch", None, "exact synthetic dataset kind, id, and source lineage are required"))
    anchor = _anchor_identity(anchor_id)
    if anchor is None:
        failures.append(Failure("anchor_id_mismatch", None, "anchor_id is not an exact bound static-frontier anchor"))
    if not observations:
        failures.append(Failure("empty_input", None, "at least one monthly observation is required"))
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
        completion_aware = item.observation_completed_at.tzinfo is not None and item.observation_completed_at.utcoffset() is not None
        publication_aware = item.published_at.tzinfo is not None and item.published_at.utcoffset() is not None
        if not completion_aware:
            failures.append(Failure("observation_completion_timestamp_missing_or_naive", label, "completion timestamp must be timezone-aware"))
        elif item.observation_completed_at.astimezone(timezone.utc).date() != item.month_end:
            failures.append(Failure("observation_completion_not_on_month_end", label, "observation must complete on its labelled month-end"))
        if not publication_aware:
            failures.append(Failure("publication_timestamp_missing_or_naive", label, "publication timestamp must be timezone-aware"))
        elif item.published_at.astimezone(timezone.utc).date() != item.month_end:
            failures.append(Failure("publication_not_on_month_end", label, "publication must occur on its labelled month-end"))
        if completion_aware and publication_aware and item.published_at.astimezone(timezone.utc) <= item.observation_completed_at.astimezone(timezone.utc):
            failures.append(Failure("publication_not_after_observation_completion", label, "publication must be strictly after observation completion"))
        if set(item.eur_total_returns) != set(SLEEVES):
            failures.append(Failure("sleeve_set_mismatch", label, "return sleeves differ from the exact six-sleeve contract"))
            continue
        for sleeve, value in item.eur_total_returns.items():
            if value is None or isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                failures.append(Failure("missing_or_nonfinite_return", label, f"invalid return for {sleeve}"))
            elif value <= -1.0:
                failures.append(Failure("return_not_greater_than_minus_one", label, f"invalid return for {sleeve}"))
    return anchor, failures


def execute(observations: Sequence[MonthlyInput], *, anchor_id: str, source_identity: SourceIdentity) -> ExecutionResult:
    """Run only after all synthetic identity, anchor, timestamp, and row checks pass."""
    anchor_identity, failures = _validate_boundary(observations, anchor_id, source_identity)
    if failures or anchor_identity is None:
        return _result(False, anchor_identity, (), failures)
    anchor = dict(zip(anchor_identity.sleeve_order, anchor_identity.weights))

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
            states[sleeve], pending[sleeve], pending_count[sleeve] = advance_hysteresis(states[sleeve], pending[sleeve], pending_count[sleeve], desired)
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
            return _result(False, anchor_identity, tuple(events), failures)
        if abs(active_scale * active_vol - comparator_scale * comparator_vol) > MATCH_TOLERANCE:
            failures.append(Failure("risk_match_failure", item.month_end.isoformat(), "scaled ex-ante volatility differs"))
            return _result(False, anchor_identity, tuple(events), failures)
        active_turnover, active_cost = turnover_and_cost(active_pretrade, active_target)
        comparator_turnover, comparator_cost = turnover_and_cost(comparator_pretrade, comparator_target)
        execution_date = first_target2_day_strictly_after(item.month_end, item.published_at)
        if execution_date <= item.month_end or execution_date <= item.published_at.astimezone(timezone.utc).date():
            failures.append(Failure("execution_not_strictly_after_signal_and_publication", item.month_end.isoformat(), "execution timing invariant failed"))
            return _result(False, anchor_identity, tuple(events), failures)
        events.append(ExecutionEvent(
            item.month_end,
            item.observation_completed_at,
            item.published_at,
            execution_date,
            tuple((sleeve, states[sleeve]) for sleeve in RISKY),
            tuple((sleeve, scores[sleeve]) for sleeve in RISKY),
            target_vol,
            active_vol,
            comparator_vol,
            active_scale,
            comparator_scale,
            tuple((sleeve, active_target[sleeve]) for sleeve in SLEEVES),
            tuple((sleeve, comparator_target[sleeve]) for sleeve in SLEEVES),
            active_turnover,
            comparator_turnover,
            active_cost,
            comparator_cost,
        ))
        prior_active_target = active_target
        prior_comparator_target = comparator_target

    fatal = [failure for failure in failures if failure.code not in {"insufficient_signal_history", "insufficient_volatility_history"}]
    return _result(not fatal, anchor_identity, tuple(events), failures)


def _validate_payload(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    expected = {"schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose", "bindings", "synthetic_input_boundary", "static_anchor_binding", "timing", "frozen_rules", "lineage_output", "failure_boundary", "authority"}
    if set(payload) != expected:
        raise ValueError("active overlay v2 prereg schema differs")
    if (payload["schema_version"], payload["artifact"], payload["as_of_date"], payload["owner_profile_id"]) != ("2.0", "stage4_active_overlay_executor_prereg_v2", "2026-08-08", "pilot_project_owner_personal_fund"):
        raise ValueError("active overlay v2 prereg identity differs")
    for binding in payload["bindings"].values():
        if hashlib.sha256((repo_root / binding["path"]).read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("active overlay v2 bound artifact differs")
    source = payload["synthetic_input_boundary"]
    if tuple(source[key] for key in ("dataset_kind", "dataset_id", "source_lineage_id", "source_lineage_version", "source_lineage_sha256")) != (
        SOURCE_IDENTITY.dataset_kind, SOURCE_IDENTITY.dataset_id, SOURCE_IDENTITY.source_lineage_id, SOURCE_IDENTITY.source_lineage_version, SOURCE_IDENTITY.source_lineage_sha256,
    ) or source["real_outcomes_present"] is not False or source["real_outcome_access_authorized"] is not False:
        raise ValueError("synthetic source boundary differs")
    static = payload["static_anchor_binding"]
    if static["sleeve_order"] != list(SLEEVES) or static["anchor_ids_in_order"] != [item[0] for item in _ANCHORS] or static["weights_by_anchor"] != {key: list(weights) for key, weights in _ANCHORS}:
        raise ValueError("static anchor binding differs")
    rules = payload["frozen_rules"]
    if rules["rule_identity"] != RULE_IDENTITY.rule_id or rules["one_way_cost_rate"] != ONE_WAY_COST_RATE or rules["risk_mismatch_tolerance"] != MATCH_TOLERANCE:
        raise ValueError("frozen active rules differ")
    authority = payload["authority"]
    false_authorities = {key for key in authority if key not in {"methodology_remediation_declared", "synthetic_execution_authorized"}}
    if authority["methodology_remediation_declared"] is not True or authority["synthetic_execution_authorized"] is not True or any(authority[key] is not False for key in false_authorities):
        raise ValueError("active overlay v2 authority differs")
    return {"valid": True, "synthetic_only": True, "anchor_count": len(_ANCHORS), "real_outcome_access_authorized": False, "capital_authority": False}


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("active overlay v2 prereg exact artifact differs")
    payload = json.loads(raw.decode("ascii"))
    if not isinstance(payload, dict):
        raise ValueError("active overlay v2 prereg JSON object required")
    return _validate_payload(payload, repo_root=repo_root)


def load_and_validate(path: Path = DEFAULT_PATH) -> Mapping[str, Any]:
    return validate_raw(path.read_bytes())
