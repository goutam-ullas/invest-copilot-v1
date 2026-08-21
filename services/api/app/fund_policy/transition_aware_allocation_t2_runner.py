"""Pure orchestration for the frozen one-shot T2 probability falsification."""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any, Mapping

import numpy as np

from app.fund_policy.transition_aware_allocation_t1_labels import STATE_ORDER, month_end, shift_month
from app.fund_policy.transition_aware_allocation_t2 import (
    T2Error, achieved_power, brier, bootstrap_summary, climatology,
    conditional_climatology, fit_binary, fit_multinomial, half_year_units,
    log_loss, mask_successor, predict, stratified_successor_bootstrap,
)


FEATURES = (
    "growth_12m", "growth_acceleration", "inflation_12m",
    "inflation_acceleration", "global_equity_momentum",
    "gold_relative_momentum", "commodity_momentum",
)
STATE_INDEX = {state: index for index, state in enumerate(STATE_ORDER)}


def _vector(row: Mapping[str, Any]) -> list[float]:
    values = [row.get(feature) for feature in FEATURES]
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not np.isfinite(value) for value in values):
        raise T2Error("feature vector is incomplete or nonfinite")
    return [float(value) for value in values]


def _one_hot(index: int) -> list[float]:
    return [1.0 if position == index else 0.0 for position in range(4)]


def _score(probability, null, label: int) -> dict[str, float]:
    candidate_loss = log_loss(probability, label)
    null_loss = log_loss(null, label)
    return {
        "candidate_log_loss": candidate_loss,
        "null_log_loss": null_loss,
        "paired_skill": null_loss - candidate_loss,
        "candidate_brier": brier(probability, label),
        "null_brier": brier(null, label),
    }


def _claim_summary(rows: list[dict[str, Any]], claim: str, evaluation_months: list[str]) -> dict[str, Any]:
    if not rows:
        missing = [] if claim == "successor_state_given_transition" else half_year_units([], evaluation_months)[1]
        return {
            "claim": claim, "status": "NO_SCORED_ROWS", "scored_rows": 0,
            "missing_half_year_blocks": missing, "pass": False,
        }
    mean_skill = float(np.mean([row["paired_skill"] for row in rows]))
    mean_null = float(np.mean([row["null_log_loss"] for row in rows]))
    relative = mean_skill / mean_null if mean_null > 0 else float("nan")
    if claim == "successor_state_given_transition":
        inference = stratified_successor_bootstrap(rows)
        missing_blocks: list[str] = []
    else:
        units, missing_blocks = half_year_units(rows, evaluation_months)
        inference = bootstrap_summary(units, observed_mean=mean_skill, seed_offset=0 if claim == "current_state" else 1)
    minimum_effect = 0.02 * mean_null
    unit_sd = inference.get("unit_standard_deviation", "UNDEFINED")
    power = "UNDEFINED" if unit_sd == "UNDEFINED" else achieved_power(
        int(inference.get("effective_n", 0)), float(unit_sd), minimum_effect,
    )
    passed = (
        inference.get("status") == "AVAILABLE"
        and float(inference["lower_bound"]) > 0.0
        and float(inference["bonferroni_p"]) < 0.05
        and relative >= 0.02
    )
    return {
        "claim": claim, "status": "SCORED", "scored_rows": len(rows),
        "mean_candidate_log_loss": float(np.mean([row["candidate_log_loss"] for row in rows])),
        "mean_null_log_loss": mean_null, "mean_paired_skill": mean_skill,
        "relative_log_loss_improvement": relative,
        "mean_candidate_brier": float(np.mean([row["candidate_brier"] for row in rows])),
        "mean_null_brier": float(np.mean([row["null_brier"] for row in rows])),
        "inference": inference, "missing_half_year_blocks": missing_blocks,
        "minimum_effect": minimum_effect, "achieved_power_optimistic": power,
        "pass": passed,
    }


def select_distinct_successor_episodes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    selected: dict[str, dict[str, Any]] = {}
    for row in rows:
        episode_id = f"{row['episode_start_month']}__{row['successor_state']}"
        if row["origin_month"] >= row["episode_start_month"]:
            raise T2Error("successor issue is not strictly before episode start")
        candidate = {**row, "episode_id": episode_id, "selected_issue_month": row["origin_month"]}
        current = selected.get(episode_id)
        if current is None or candidate["origin_month"] > current["origin_month"]:
            selected[episode_id] = candidate
    return [selected[key] for key in sorted(selected)]


def run_probability_falsification(panel: Mapping[str, Any], census: Mapping[str, Any]) -> dict[str, Any]:
    feature_rows = {row["month"]: row for row in panel["rows"] if row["complete"]}
    label_rows = {row["state_month"]: row for row in census["label_rows"] if row["resolved"]}
    origin_rows = {row["origin_month"]: row for row in census["origin_rows"] if row["resolved"]}
    months = sorted(feature_rows)
    scores = {"current_state": [], "transition_hazard_6m": [], "successor_state_given_transition": []}
    evaluation_months = {claim: [] for claim in scores}
    abstentions = Counter()

    for month in months:
        information_cutoff = date.fromisoformat(feature_rows[month]["information_cutoff"][:10])
        current_training_months = [
            prior for prior in months if prior < month and prior in label_rows
            and date.fromisoformat(label_rows[prior]["cutoff"]) <= information_cutoff
        ]
        if month in label_rows and len(current_training_months) >= 120:
            evaluation_months["current_state"].append(month)
            try:
                training_x = [_vector(feature_rows[prior]) for prior in current_training_months]
                training_y = [STATE_INDEX[label_rows[prior]["state"]] for prior in current_training_months]
                null = climatology(training_y, 4)
                candidate = null if len(set(training_y)) == 1 else predict(fit_multinomial(training_x, training_y, 4), _vector(feature_rows[month]))
                label = STATE_INDEX[label_rows[month]["state"]]
                scores["current_state"].append({
                    "origin_month": month, "label": label,
                    "candidate_probability": candidate.tolist(), "null_probability": null.tolist(),
                    **_score(candidate, null, label),
                })
            except T2Error as exc:
                abstentions[f"current_state:{exc}"] += 1

        transition_training_months = [
            prior for prior in months if prior < month and prior in origin_rows
            and month_end(prior, 11) <= information_cutoff
        ]
        if month in origin_rows and len(current_training_months) >= 120:
            evaluation_months["transition_hazard_6m"].append(month)
            origin_state = STATE_INDEX[origin_rows[month]["origin_state"]]
            train_states = [STATE_INDEX[origin_rows[prior]["origin_state"]] for prior in transition_training_months]
            train_y = [1 if origin_rows[prior]["transition"] else 0 for prior in transition_training_months]
            if transition_training_months:
                matching = [value for state, value in zip(train_states, train_y) if state == origin_state]
                if matching:
                    null = conditional_climatology(matching, classes=2)
                    try:
                        train_x = [_vector(feature_rows[prior]) + _one_hot(state) for prior, state in zip(transition_training_months, train_states)]
                        current_x = _vector(feature_rows[month]) + _one_hot(origin_state)
                        candidate = null if len(set(train_y)) == 1 else predict(fit_binary(train_x, train_y), current_x)
                        label = 1 if origin_rows[month]["transition"] else 0
                        scores["transition_hazard_6m"].append({
                            "origin_month": month, "origin_state_index": origin_state, "label": label,
                            "candidate_probability": candidate.tolist(), "null_probability": null.tolist(),
                            **_score(candidate, null, label),
                        })
                    except T2Error as exc:
                        abstentions[f"transition_hazard_6m:{exc}"] += 1

            transition_events = [prior for prior in transition_training_months if origin_rows[prior]["transition"]]
            from_counts = Counter(STATE_INDEX[origin_rows[prior]["origin_state"]] for prior in transition_events)
            to_counts = Counter(STATE_INDEX[origin_rows[prior]["successor_state"]] for prior in transition_events)
            gates = len(transition_events) >= 60 and all(from_counts[index] >= 8 and to_counts[index] >= 8 for index in range(4))
            if origin_rows[month]["transition"] and gates:
                evaluation_months["successor_state_given_transition"].append(month)
                try:
                    train_states = [STATE_INDEX[origin_rows[prior]["origin_state"]] for prior in transition_events]
                    train_y = [STATE_INDEX[origin_rows[prior]["successor_state"]] for prior in transition_events]
                    train_x = [_vector(feature_rows[prior]) + _one_hot(state) for prior, state in zip(transition_events, train_states)]
                    candidate = predict(fit_multinomial(train_x, train_y, 4), _vector(feature_rows[month]) + _one_hot(origin_state))
                    candidate = mask_successor(candidate, origin_state)
                    matching = [label for state, label in zip(train_states, train_y) if state == origin_state]
                    null = mask_successor(climatology(matching, 4), origin_state)
                    label = STATE_INDEX[origin_rows[month]["successor_state"]]
                    episode_start = shift_month(month, int(origin_rows[month]["transition_start_offset"]))
                    scores["successor_state_given_transition"].append({
                        "origin_month": month, "origin_state_index": origin_state, "label": label,
                        "successor_state": origin_rows[month]["successor_state"],
                        "episode_start_month": episode_start,
                        "candidate_probability": candidate.tolist(), "null_probability": null.tolist(),
                        **_score(candidate, null, label),
                    })
                except T2Error as exc:
                    abstentions[f"successor_state_given_transition:{exc}"] += 1

    scores["successor_state_given_transition"] = select_distinct_successor_episodes(
        scores["successor_state_given_transition"]
    )
    summaries = {
        claim: _claim_summary(rows, claim, evaluation_months[claim])
        for claim, rows in scores.items()
    }
    statuses = [summary["status"] for summary in summaries.values()]
    if any(status != "SCORED" for status in statuses):
        disposition = "INSUFFICIENT_HISTORICAL_EVIDENCE_CONTINUE_ZERO_WEIGHT_PROSPECTIVE_LEDGER"
    elif all(summary["pass"] for summary in summaries.values()):
        disposition = "HISTORICAL_FALSIFICATION_PASSED_NOT_ADMITTED_CONTINUE_ZERO_WEIGHT_PROSPECTIVE_LEDGER"
    elif any(
        summary["mean_paired_skill"] <= 0.0
        or (isinstance(summary["achieved_power_optimistic"], float)
            and summary["achieved_power_optimistic"] >= 0.80 and not summary["pass"])
        for summary in summaries.values()
    ):
        disposition = "RETIRE_CANDIDATE_HISTORICAL_PRIMARY_CLAIM_FAILURE"
    else:
        disposition = "INSUFFICIENT_POWER_CONTINUE_ZERO_WEIGHT_PROSPECTIVE_LEDGER"
    return {
        "summaries": summaries, "score_rows": scores,
        "abstentions": dict(sorted(abstentions.items())),
        "portfolio_family": {"status": "ABSTAIN", "reason": "D3_D7_COST_PACKAGE_UNAVAILABLE"},
        "external_validity_diagnostics": {
            "US_vs_ex_US_equity": "UNAVAILABLE_NOT_IN_AUTHENTICATED_T1_INPUT",
            "US_vs_euro_rates": "UNAVAILABLE_NOT_IN_AUTHENTICATED_T1_INPUT",
            "USD_to_EUR": "APPLIED_IN_MARKET_FEATURE_CONSTRUCTION_NO_STANDALONE_DIAGNOSTIC_IN_AUTHENTICATED_T1_INPUT",
            "selection_or_rescue_authority": False,
        },
        "historical_disposition": disposition,
    }
