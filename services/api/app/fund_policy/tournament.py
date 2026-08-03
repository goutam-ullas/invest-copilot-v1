"""Conservative portfolio-selection tournament for the lean fund.

The tournament ranks predeclared strategic allocations on supplied monthly
total-return data. It does not optimize weights, select securities, create
orders, or turn a retrospective ranking into an implementation approval.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Mapping, Sequence


TOURNAMENT_VERSION = "portfolio-selection-tournament:v1"
_TOLERANCE = 1e-9


@dataclass(frozen=True)
class TournamentCandidate:
    candidate_id: str
    label: str
    weights: Mapping[str, float]
    hypothesis: str
    exact_policy_candidate: bool = False


@dataclass(frozen=True)
class TournamentConfig:
    annual_rebalance_month: int = 1
    transaction_cost_bps: float = 8.0
    minimum_months: int = 180
    minimum_folds: int = 4
    target_folds: int = 5
    minimum_regimes: int = 4
    volatility_ceiling: float = 0.10
    drawdown_review_limit: float = 0.20
    dominance_margin: float = 0.005
    primary_objective: str = "maximize_after_cost_after_tax_real_geometric_return"
    objective_currency: str = "EUR"
    cash_hurdle_reference: str = "policy_currency_cash_or_short_government_bills"
    cash_hurdle_spread: float = 0.025
    inflation_hurdle_reference: str = "owner_residence_or_policy_currency_inflation"
    inflation_hurdle_spread: float = 0.03
    evaluation_rolling_years: int = 7
    evaluate_complete_market_cycles: bool = True


def default_candidates() -> tuple[TournamentCandidate, ...]:
    """Frozen research proxies; these are allocations, not ETF recommendations."""
    return (
        TournamentCandidate(
            "master_plan_v3_covered_proxy",
            "Master plan v3 covered proxy",
            {
                "global_equity": 0.55,
                "short_treasury": 0.15,
                "intermediate_treasury": 0.10,
                "aggregate_bonds": 0.10,
                "gold": 0.075,
                "commodities": 0.025,
            },
            "Diversified growth with productive liquidity and explicit inflation hedges.",
            exact_policy_candidate=False,
        ),
        TournamentCandidate(
            "balanced_60_40",
            "Global equity / aggregate bond 60/40",
            {"global_equity": 0.60, "aggregate_bonds": 0.40},
            "A simple balanced portfolio is hard for added complexity to beat after costs.",
        ),
        TournamentCandidate(
            "growth_70_30",
            "Growth-oriented 70/30",
            {"global_equity": 0.70, "aggregate_bonds": 0.30},
            "A higher equity allocation may maximize decade-scale compounding within the risk limits.",
        ),
        TournamentCandidate(
            "permanent_proxy",
            "Permanent-portfolio proxy",
            {
                "global_equity": 0.25,
                "short_treasury": 0.25,
                "long_treasury": 0.25,
                "gold": 0.25,
            },
            "Four economic-state exposures may preserve capital across inflation and deflation shocks.",
        ),
        TournamentCandidate(
            "all_weather_proxy",
            "Unlevered all-weather proxy",
            {
                "global_equity": 0.30,
                "short_treasury": 0.05,
                "intermediate_treasury": 0.20,
                "long_treasury": 0.15,
                "aggregate_bonds": 0.15,
                "gold": 0.10,
                "commodities": 0.05,
            },
            "Broader economic-risk balance may improve drawdown-adjusted returns without leverage.",
        ),
        TournamentCandidate(
            "defensive_diversified",
            "Defensive diversified",
            {
                "global_equity": 0.40,
                "short_treasury": 0.20,
                "intermediate_treasury": 0.15,
                "aggregate_bonds": 0.10,
                "gold": 0.10,
                "commodities": 0.05,
            },
            "Lower equity beta plus real-asset hedges may best satisfy the fund risk limits.",
        ),
    )


def _validate_candidates(candidates: Sequence[TournamentCandidate]) -> None:
    if len(candidates) < 2:
        raise ValueError("at least two candidates are required")
    ids = [candidate.candidate_id for candidate in candidates]
    if len(ids) != len(set(ids)):
        raise ValueError("candidate ids must be unique")
    for candidate in candidates:
        raw_weights = list(candidate.weights.values())
        if (
            not raw_weights
            or any(
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not math.isfinite(value)
                for value in raw_weights
            )
        ):
            raise ValueError(f"candidate {candidate.candidate_id} has invalid weights")
        weights = [float(value) for value in raw_weights]
        if any(value < 0 for value in weights):
            raise ValueError(f"candidate {candidate.candidate_id} has invalid weights")
        if abs(sum(weights) - 1.0) > _TOLERANCE:
            raise ValueError(f"candidate {candidate.candidate_id} weights must sum to 100%")


def _common_months(
    returns: Mapping[str, Mapping[str, float]], candidates: Sequence[TournamentCandidate]
) -> tuple[list[str], list[str]]:
    required = sorted({asset for candidate in candidates for asset in candidate.weights})
    missing = [asset for asset in required if not returns.get(asset)]
    if missing:
        return [], missing
    common = set(returns[required[0]])
    for asset in required[1:]:
        common &= set(returns[asset])
    return sorted(common), []


def _simulate(
    candidate: TournamentCandidate,
    returns: Mapping[str, Mapping[str, float]],
    months: Sequence[str],
    config: TournamentConfig,
) -> list[float]:
    target = {asset: float(weight) for asset, weight in candidate.weights.items()}
    weights = dict(target)
    net_returns: list[float] = []
    previous_year: int | None = None
    for month in months:
        year, month_number = int(month[:4]), int(month[5:7])
        cost = 0.0
        if previous_year is not None and year != previous_year and month_number >= config.annual_rebalance_month:
            turnover = 0.5 * sum(abs(target.get(asset, 0.0) - weights.get(asset, 0.0)) for asset in target)
            cost = turnover * config.transaction_cost_bps / 10_000.0
            weights = dict(target)
        asset_returns = {asset: float(returns[asset][month]) for asset in target}
        gross = sum(weights[asset] * asset_returns[asset] for asset in target)
        net_returns.append(gross - cost)
        denominator = 1.0 + gross
        if denominator <= 0:
            weights = dict(target)
        else:
            weights = {
                asset: weights[asset] * (1.0 + asset_returns[asset]) / denominator
                for asset in target
            }
        previous_year = year
    return net_returns


def _metrics(values: Sequence[float], inflation: Sequence[float] | None = None) -> dict[str, float | None]:
    if not values:
        return {key: None for key in (
            "annualized_return", "annualized_real_return", "annualized_volatility",
            "maximum_drawdown", "downside_deviation", "monthly_expected_shortfall_5pct",
            "return_over_drawdown",
        )}
    n = len(values)
    wealth = 1.0
    peak = 1.0
    maximum_drawdown = 0.0
    for value in values:
        wealth *= 1.0 + value
        peak = max(peak, wealth)
        maximum_drawdown = min(maximum_drawdown, wealth / peak - 1.0)
    annualized_return = wealth ** (12.0 / n) - 1.0 if wealth > 0 else -1.0
    mean = sum(values) / n
    variance = sum((value - mean) ** 2 for value in values) / max(n - 1, 1)
    annualized_volatility = math.sqrt(variance * 12.0)
    downside = [min(value, 0.0) for value in values]
    downside_deviation = math.sqrt(sum(value * value for value in downside) / n * 12.0)
    tail_count = max(1, math.ceil(n * 0.05))
    expected_shortfall = sum(sorted(values)[:tail_count]) / tail_count
    annualized_real_return = None
    if inflation is not None and len(inflation) == n:
        real_wealth = 1.0
        for nominal, cpi in zip(values, inflation):
            real_wealth *= (1.0 + nominal) / (1.0 + cpi)
        annualized_real_return = real_wealth ** (12.0 / n) - 1.0 if real_wealth > 0 else -1.0
    return {
        "annualized_return": round(annualized_return, 8),
        "annualized_real_return": round(annualized_real_return, 8) if annualized_real_return is not None else None,
        "annualized_volatility": round(annualized_volatility, 8),
        "maximum_drawdown": round(maximum_drawdown, 8),
        "downside_deviation": round(downside_deviation, 8),
        "monthly_expected_shortfall_5pct": round(expected_shortfall, 8),
        "return_over_drawdown": round(annualized_return / abs(maximum_drawdown), 8) if maximum_drawdown else None,
    }


def _folds(months: Sequence[str], config: TournamentConfig) -> list[list[str]]:
    count = min(config.target_folds, len(months) // 36)
    if count < 1:
        return []
    base, remainder = divmod(len(months), count)
    result: list[list[str]] = []
    start = 0
    for index in range(count):
        size = base + (1 if index < remainder else 0)
        result.append(list(months[start:start + size]))
        start += size
    return result


def _score(metrics: Mapping[str, float | None]) -> float:
    annualized_return = float(
        metrics["annualized_return"] if metrics["annualized_return"] is not None else -1.0
    )
    volatility = float(
        metrics["annualized_volatility"]
        if metrics["annualized_volatility"] is not None else 1.0
    )
    drawdown = abs(float(
        metrics["maximum_drawdown"] if metrics["maximum_drawdown"] is not None else -1.0
    ))
    expected_shortfall = abs(float(
        metrics["monthly_expected_shortfall_5pct"]
        if metrics["monthly_expected_shortfall_5pct"] is not None else -1.0
    ))
    return annualized_return - 0.35 * volatility - 0.40 * drawdown - 0.50 * expected_shortfall


def _annualized(values: Sequence[float]) -> float:
    wealth = 1.0
    for value in values:
        wealth *= 1.0 + value
    if not values or wealth <= 0:
        return -1.0
    return wealth ** (12.0 / len(values)) - 1.0


def _months_are_contiguous(months: Sequence[str]) -> bool:
    if not months:
        return False
    try:
        parsed = [(int(month[:4]), int(month[5:7])) for month in months]
    except (TypeError, ValueError):
        return False
    if any(len(month) != 7 or month[4] != "-" or not 1 <= value[1] <= 12 for month, value in zip(months, parsed)):
        return False
    for previous, current in zip(parsed, parsed[1:]):
        expected = (previous[0] + 1, 1) if previous[1] == 12 else (previous[0], previous[1] + 1)
        if current != expected:
            return False
    return True


def _valid_return_values(values: Sequence[float]) -> bool:
    return all(
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > -1.0
        for value in values
    )


def _validate_cycles(
    cycles: Sequence[Mapping[str, str]], months: Sequence[str]
) -> bool:
    if not cycles:
        return False
    month_index = {month: index for index, month in enumerate(months)}
    labels: set[str] = set()
    boundaries: set[tuple[str, str]] = set()
    for cycle in cycles:
        if not isinstance(cycle, Mapping):
            return False
        label = cycle.get("label")
        start = cycle.get("start")
        end = cycle.get("end")
        source = cycle.get("source")
        if any(not isinstance(value, str) or not value.strip() for value in (label, start, end, source)):
            return False
        if label in labels or (start, end) in boundaries:
            return False
        if start not in month_index or end not in month_index:
            return False
        if month_index[end] - month_index[start] + 1 < 12:
            return False
        labels.add(label)
        boundaries.add((start, end))
    return True


def _hurdle_assessment(
    months: Sequence[str],
    candidate_returns: Sequence[float],
    cash_returns: Sequence[float],
    inflation_returns: Sequence[float],
    complete_cycle_windows: Sequence[Mapping[str, str]],
    config: TournamentConfig,
) -> dict[str, Any]:
    rolling_months = config.evaluation_rolling_years * 12
    windows: list[tuple[str, str, str, int, int]] = []
    for end_index in range(rolling_months, len(months) + 1):
        start_index = end_index - rolling_months
        windows.append((
            "rolling",
            months[start_index],
            months[end_index - 1],
            start_index,
            end_index,
        ))
    month_index = {month: index for index, month in enumerate(months)}
    for cycle in complete_cycle_windows:
        start = cycle.get("start")
        end = cycle.get("end")
        windows.append((
            str(cycle.get("label") or "complete_cycle"),
            str(start),
            str(end),
            month_index[start],
            month_index[end] + 1,
        ))
    assessments = []
    for label, start, end, left, right in windows:
        candidate_return = _annualized(candidate_returns[left:right])
        cash_return = _annualized(cash_returns[left:right])
        inflation_return = _annualized(inflation_returns[left:right])
        cash_excess = candidate_return - cash_return - config.cash_hurdle_spread
        real_return = (1.0 + candidate_return) / (1.0 + inflation_return) - 1.0
        inflation_excess = real_return - config.inflation_hurdle_spread
        assessments.append({
            "window": label,
            "start": start,
            "end": end,
            "cash_hurdle_excess": round(cash_excess, 8),
            "inflation_hurdle_excess": round(inflation_excess, 8),
            "passed": cash_excess >= 0 and inflation_excess >= 0,
        })
    complete_cycle_count = sum(1 for item in assessments if item["window"] != "rolling")
    rolling_window_count = sum(1 for item in assessments if item["window"] == "rolling")
    return {
        "passed": (
            bool(assessments)
            and all(item["passed"] for item in assessments)
            and rolling_window_count > 0
            and (not config.evaluate_complete_market_cycles or complete_cycle_count == len(complete_cycle_windows))
        ),
        "rolling_window_count": rolling_window_count,
        "complete_cycle_count": complete_cycle_count,
        "minimum_cash_hurdle_excess": min(
            (item["cash_hurdle_excess"] for item in assessments), default=None
        ),
        "minimum_inflation_hurdle_excess": min(
            (item["inflation_hurdle_excess"] for item in assessments), default=None
        ),
        "failed_windows": [item for item in assessments if not item["passed"]],
    }


def run_tournament(
    returns: Mapping[str, Mapping[str, float]],
    *,
    candidates: Sequence[TournamentCandidate] | None = None,
    inflation_returns: Mapping[str, float] | None = None,
    regime_labels: Mapping[str, str] | None = None,
    evidence: Mapping[str, Any] | None = None,
    config: TournamentConfig | None = None,
    candidate_after_tax_policy_currency_returns: Mapping[str, Mapping[str, float]] | None = None,
    cash_hurdle_returns: Mapping[str, float] | None = None,
    policy_inflation_returns: Mapping[str, float] | None = None,
    complete_cycle_windows: Sequence[Mapping[str, str]] | None = None,
    hurdle_evidence_manifest: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Rank candidates and state whether the evidence permits policy selection."""
    selected = tuple(candidates or default_candidates())
    cfg = config or TournamentConfig()
    _validate_candidates(selected)
    months, missing_assets = _common_months(returns, selected)
    base_evidence = dict(evidence or {})
    gaps: list[str] = []
    if missing_assets:
        gaps.append("missing_required_asset_returns:" + ",".join(missing_assets))
    if len(months) < cfg.minimum_months:
        gaps.append(f"common_history_below_{cfg.minimum_months}_months")
    if months and not _months_are_contiguous(months):
        gaps.append("common_monthly_calendar_not_contiguous")
    invalid_asset_returns = bool(months) and any(
        not _valid_return_values([returns[asset][month] for month in months])
        for asset in sorted({asset for candidate in selected for asset in candidate.weights})
    )
    if invalid_asset_returns:
        gaps.append("invalid_asset_return_values")
    inflation_valid = (
        inflation_returns is not None
        and all(month in inflation_returns for month in months)
        and _valid_return_values([inflation_returns[month] for month in months])
    )
    if inflation_returns is None or any(month not in inflation_returns for month in months):
        gaps.append("complete_point_in_time_inflation_returns_unavailable")
    elif not inflation_valid:
        gaps.append("invalid_point_in_time_inflation_returns")
    if not base_evidence.get("exact_policy_sleeves_covered", False):
        gaps.append("exact_policy_sleeves_not_covered")
    if not base_evidence.get("starting_portfolio_returns_covered", False):
        gaps.append("starting_portfolio_not_comparable")
    if not base_evidence.get("candidate_set_preregistered_before_evaluation", False):
        gaps.append("candidate_set_not_prospectively_preregistered")
    after_tax = dict(candidate_after_tax_policy_currency_returns or {})
    if any(
        candidate.candidate_id not in after_tax
        or any(month not in after_tax[candidate.candidate_id] for month in months)
        for candidate in selected
    ):
        gaps.append("after_tax_policy_currency_candidate_returns_unavailable")
    elif any(
        not _valid_return_values([after_tax[candidate.candidate_id][month] for month in months])
        for candidate in selected
    ):
        gaps.append("invalid_after_tax_policy_currency_returns")
    if cash_hurdle_returns is None or any(month not in cash_hurdle_returns for month in months):
        gaps.append("exact_cash_hurdle_returns_unavailable")
    elif not _valid_return_values([cash_hurdle_returns[month] for month in months]):
        gaps.append("invalid_cash_hurdle_returns")
    if policy_inflation_returns is None or any(month not in policy_inflation_returns for month in months):
        gaps.append("exact_policy_inflation_returns_unavailable")
    elif not _valid_return_values([policy_inflation_returns[month] for month in months]):
        gaps.append("invalid_policy_inflation_returns")
    cycles = tuple(complete_cycle_windows or ())
    cycles_valid = _validate_cycles(cycles, months)
    if cfg.evaluate_complete_market_cycles and not cycles_valid:
        gaps.append("valid_complete_market_cycle_windows_unavailable")
    manifest = dict(hurdle_evidence_manifest or {})
    required_manifest = {"version", "policy_currency", "tax_method", "cash_series", "inflation_series"}
    if (
        not required_manifest.issubset(manifest)
        or any(not isinstance(manifest.get(key), str) or not manifest[key].strip() for key in required_manifest)
        or manifest.get("policy_currency") != cfg.objective_currency
    ):
        gaps.append("versioned_hurdle_evidence_manifest_unavailable")

    if missing_assets or not months or invalid_asset_returns:
        return {
            "tournament_version": TOURNAMENT_VERSION,
            "status": "blocked_insufficient_evidence",
            "candidate_clears_model_gates": False,
            "selection_authorized": False,
            "owner_approval_required": True,
            "candidate_registry": [asdict(candidate) for candidate in selected],
            "coverage": {"common_months": 0, "missing_assets": missing_assets},
            "rankings": [],
            "evidence_gaps": gaps,
            "execution": {"orders_generated": False, "trade_execution_authorized": False},
        }

    fold_months = _folds(months, cfg)
    if len(fold_months) < cfg.minimum_folds:
        gaps.append(f"chronological_folds_below_{cfg.minimum_folds}")
    labels = dict(regime_labels or {})
    covered_regimes = sorted({labels[month] for month in months if month in labels})
    if len(covered_regimes) < cfg.minimum_regimes:
        gaps.append(f"named_regimes_below_{cfg.minimum_regimes}")

    results = []
    for candidate in selected:
        nominal_values = _simulate(candidate, returns, months, cfg)
        has_after_tax = (
            candidate.candidate_id in after_tax
            and all(month in after_tax[candidate.candidate_id] for month in months)
            and _valid_return_values(
                [after_tax[candidate.candidate_id][month] for month in months]
            )
        )
        values = (
            [float(after_tax[candidate.candidate_id][month]) for month in months]
            if has_after_tax else nominal_values
        )
        inflation = (
            [float(inflation_returns[month]) for month in months]
            if inflation_valid else None
        )
        full = _metrics(values, inflation)
        fold_results = []
        cursor = 0
        for fold in fold_months:
            fold_values = values[cursor:cursor + len(fold)]
            fold_metric = _metrics(fold_values)
            fold_results.append({
                "start": fold[0],
                "end": fold[-1],
                "months": len(fold),
                "metrics": fold_metric,
                "score": round(_score(fold_metric), 8),
            })
            cursor += len(fold)
        regime_results = {}
        for regime in covered_regimes:
            subset = [value for month, value in zip(months, values) if labels.get(month) == regime]
            regime_results[regime] = _metrics(subset)
        fold_scores = sorted(float(item["score"]) for item in fold_results)
        median_fold_score = fold_scores[len(fold_scores) // 2] if fold_scores else _score(full)
        hard_limits_pass = (
            float(
                full["annualized_volatility"]
                if full["annualized_volatility"] is not None else 1.0
            ) <= cfg.volatility_ceiling
            and abs(float(
                full["maximum_drawdown"]
                if full["maximum_drawdown"] is not None else -1.0
            )) <= cfg.drawdown_review_limit
        )
        hurdle_inputs_complete = (
            has_after_tax
            and cash_hurdle_returns is not None
            and policy_inflation_returns is not None
            and all(month in cash_hurdle_returns for month in months)
            and all(month in policy_inflation_returns for month in months)
            and _valid_return_values(values)
            and _valid_return_values([cash_hurdle_returns[month] for month in months])
            and _valid_return_values([policy_inflation_returns[month] for month in months])
            and (not cfg.evaluate_complete_market_cycles or cycles_valid)
        )
        hurdle_assessment = (
            _hurdle_assessment(
                months,
                values,
                [float(cash_hurdle_returns[month]) for month in months],
                [float(policy_inflation_returns[month]) for month in months],
                cycles,
                cfg,
            )
            if hurdle_inputs_complete else {
                "passed": False,
                "rolling_window_count": 0,
                "complete_cycle_count": 0,
                "minimum_cash_hurdle_excess": None,
                "minimum_inflation_hurdle_excess": None,
                "failed_windows": [],
            }
        )
        results.append({
            "candidate_id": candidate.candidate_id,
            "label": candidate.label,
            "weights": dict(candidate.weights),
            "exact_policy_candidate": candidate.exact_policy_candidate,
            "full_period": full,
            "chronological_folds": fold_results,
            "named_regimes": regime_results,
            "median_fold_score": round(median_fold_score, 8),
            "hard_limits_pass": hard_limits_pass,
            "mandate_hurdles": hurdle_assessment,
        })

    results.sort(
        key=lambda item: (
            item["hard_limits_pass"],
            item["mandate_hurdles"]["passed"],
            item["median_fold_score"],
        ),
        reverse=True,
    )
    for rank, result in enumerate(results, start=1):
        result["rank"] = rank
    leader = results[0]
    runner_up = results[1]
    robust_margin = float(leader["median_fold_score"]) - float(runner_up["median_fold_score"])
    if robust_margin < cfg.dominance_margin:
        gaps.append("leader_does_not_clear_predeclared_dominance_margin")
    if not leader["hard_limits_pass"]:
        gaps.append("leader_breaches_portfolio_risk_limits")
    if not leader["mandate_hurdles"]["passed"]:
        gaps.append("leader_fails_or_lacks_mandate_hurdles")
    if not leader["exact_policy_candidate"]:
        gaps.append("leader_is_not_an_exact_policy_candidate")

    candidate_clears_model_gates = not gaps
    return {
        "tournament_version": TOURNAMENT_VERSION,
        "status": "model_winner_identified" if candidate_clears_model_gates else "provisional_ranking",
        "candidate_clears_model_gates": candidate_clears_model_gates,
        "selection_authorized": False,
        "owner_approval_required": True,
        "leader": leader["candidate_id"],
        "leader_margin": round(robust_margin, 8),
        "candidate_registry": [asdict(candidate) for candidate in selected],
        "coverage": {
            "start": months[0],
            "end": months[-1],
            "common_months": len(months),
            "chronological_folds": len(fold_months),
            "named_regimes": covered_regimes,
            "return_basis": "monthly_total_return",
        },
        "method": {
            "weights": "predeclared_static_allocations_no_weight_optimization",
            "rebalance": f"annual_month_{cfg.annual_rebalance_month}",
            "transaction_cost_bps": cfg.transaction_cost_bps,
            "ranking": "hard_limits_then_mandate_hurdles_then_median_chronological_fold_penalized_score",
            "return_series_for_ranking": "candidate_after_tax_policy_currency_returns_when_complete",
            "score": "return - 0.35*volatility - 0.40*abs(drawdown) - 0.50*abs(monthly_ES5)",
            "anti_overfit": "frozen candidates; common panel; chronological folds; named regimes; dominance gate",
            "mandate_objective": {
                "primary": cfg.primary_objective,
                "currency": cfg.objective_currency,
                "cash_hurdle": cfg.cash_hurdle_reference,
                "cash_hurdle_spread": cfg.cash_hurdle_spread,
                "inflation_hurdle": cfg.inflation_hurdle_reference,
                "inflation_hurdle_spread": cfg.inflation_hurdle_spread,
                "rolling_years": cfg.evaluation_rolling_years,
                "complete_market_cycles": cfg.evaluate_complete_market_cycles,
            },
        },
        "rankings": results,
        "evidence_gaps": sorted(set(gaps)),
        "interpretation": (
            "Retrospective model evidence only. A provisional leader is not the most optimal future allocation, "
            "an IPS approval, a security recommendation, or a trade instruction."
        ),
        "execution": {
            "orders_generated": False,
            "security_selection_performed": False,
            "trade_execution_authorized": False,
        },
    }
