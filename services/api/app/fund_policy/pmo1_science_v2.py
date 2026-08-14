"""Terminal-snapshot-only successor adapter for PMO1 science v1."""

from __future__ import annotations

from datetime import date
import math
from typing import Iterable, Mapping, Sequence

from app.fund_policy import pmo1_science_v1 as v1


def terminal_cutoffs(rows: Sequence[v1.Observation]) -> dict[str, date]:
    result = {}
    for series_id in v1.SERIES:
        ends = [row.realtime_end for row in rows if row.series_id == series_id]
        if not ends:
            raise v1.PMO1ScienceError(f"terminal snapshot is missing for {series_id}")
        result[series_id] = min(max(ends), v1.ACQUISITION_CUTOFF)
    return result


def final_label(
    index: v1.VintageIndex,
    claim: str,
    origin: date,
    cutoffs: Mapping[str, date],
) -> int | None:
    if set(cutoffs) != set(v1.SERIES):
        raise v1.PMO1ScienceError("terminal snapshot universe differs")
    if claim == "growth_lower":
        cutoff = cutoffs["INDPRO"]
    elif claim == "inflation_higher":
        cutoff = cutoffs["CPIAUCSL"]
    elif claim == "real_yield_higher":
        cutoff = min(cutoffs["DGS10"], cutoffs["T10YIE"])
    else:
        raise v1.PMO1ScienceError("claim differs")
    return v1.label(index, claim, origin, cutoff)


def evaluate_claim(
    index: v1.VintageIndex,
    claim: str,
    origins: Sequence[date],
    cutoffs: Mapping[str, date],
) -> dict[str, object]:
    forecasts: list[v1.Forecast] = []
    for current_index, origin in enumerate(origins):
        current_feature = v1.feature(index, claim, origin)
        if current_feature is None:
            continue
        training_values: list[float] = []
        training_labels: list[int] = []
        for prior in origins[:current_index]:
            prior_feature = v1.feature(index, claim, prior)
            prior_label = v1.label(index, claim, prior, origin)
            if prior_feature is not None and prior_label is not None:
                training_values.append(prior_feature)
                training_labels.append(prior_label)
        if len(training_labels) < v1.MINIMUM_TRAINING_ROWS:
            continue
        outcome = final_label(index, claim, origin, cutoffs)
        if outcome is None:
            continue
        null = v1.climatology(training_labels)
        model = v1.fit_logistic(training_values, training_labels)
        candidate = null if model is None else model.predict(current_feature)
        forecasts.append(v1.Forecast(
            claim, origin, candidate, null, outcome,
            v1.binary_log_loss(candidate, outcome), v1.binary_log_loss(null, outcome),
        ))
    if not forecasts:
        raise v1.PMO1ScienceError(f"no scoreable forecasts for {claim}")
    candidate_loss = math.fsum(row.candidate_loss for row in forecasts) / len(forecasts)
    climatology_loss = math.fsum(row.climatology_loss for row in forecasts) / len(forecasts)
    differences = [row.climatology_loss - row.candidate_loss for row in forecasts]
    lower, upper = v1.bootstrap_interval(differences)
    return {
        "claim": claim,
        "observation_count": len(forecasts),
        "candidate_log_loss": candidate_loss,
        "climatology_log_loss": climatology_loss,
        "paired_difference": climatology_loss - candidate_loss,
        "bootstrap_fwer_95_lower": lower,
        "bootstrap_fwer_95_upper": upper,
        "decision": "candidate_pass" if candidate_loss < climatology_loss and lower > 0.0 else "climatology",
        "terminal_snapshot_date": (
            cutoffs["INDPRO"] if claim == "growth_lower"
            else cutoffs["CPIAUCSL"] if claim == "inflation_higher"
            else min(cutoffs["DGS10"], cutoffs["T10YIE"])
        ).isoformat(),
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


def evaluate(rows: Iterable[v1.Observation], origins: Sequence[date] | None = None) -> dict[str, object]:
    fixed_rows = tuple(rows)
    cutoffs = terminal_cutoffs(fixed_rows)
    index = v1.VintageIndex(fixed_rows)
    fixed_origins = tuple(origins) if origins is not None else v1.origin_sequence()
    return {
        "schema_version": "2.0",
        "status": "research_only",
        "terminal_cutoffs": {key: value.isoformat() for key, value in sorted(cutoffs.items())},
        "claims": [evaluate_claim(index, claim, fixed_origins, cutoffs) for claim in v1.CLAIMS],
        "portfolio_authority": "none",
    }

