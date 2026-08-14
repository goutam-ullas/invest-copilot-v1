"""Freshness-gated successor to the superseded PMO1 Stage 0 constructor."""

from __future__ import annotations

from calendar import monthrange
from datetime import date
from typing import Sequence

from app.fund_policy import pmo1_feature_stage0_v1 as core


MONTHLY_MAX_AGE_DAYS = 62
DAILY_MAX_AGE_DAYS = 7
OWNER_REJECTED_MODULES = frozenset({"M_credit_HYOAS"})


def _monthly_is_fresh(origin: date, components: Sequence[core.VintageRow]) -> bool:
    if len(components) != 4:
        raise core.PMO1FeatureError("monthly component cardinality differs")
    latest = components[0].observation_date
    reference_end = date(latest.year, latest.month, monthrange(latest.year, latest.month)[1])
    age = (origin - reference_end).days
    return 0 <= age <= MONTHLY_MAX_AGE_DAYS


def _daily_is_fresh(origin: date, components: Sequence[core.VintageRow]) -> bool:
    if not components:
        raise core.PMO1FeatureError("daily component cardinality differs")
    dates = {item.observation_date for item in components}
    if len(dates) != 1:
        raise core.PMO1FeatureError("daily components do not share an observation date")
    age = (origin - next(iter(dates))).days
    return 0 <= age <= DAILY_MAX_AGE_DAYS


def construct_private_features(rows: Sequence[core.VintageRow]) -> list[dict[str, object]]:
    output = []
    for origin in core.forecast_origins():
        candidates = {
            "M_growth_INDPRO": core._monthly_acceleration(rows, "INDPRO", origin),
            "M_inflation_CPI": core._monthly_acceleration(rows, "CPIAUCSL", origin),
            "M_credit_HYOAS": None,
            "M_real_yield": core._real_yield(rows, origin),
        }
        for module_id in core.MODULES:
            candidate = candidates[module_id]
            fresh = False
            if candidate is not None:
                components = candidate[2]
                fresh = (
                    _monthly_is_fresh(origin, components)
                    if module_id in {"M_growth_INDPRO", "M_inflation_CPI"}
                    else _daily_is_fresh(origin, components)
                )
            if candidate is None or not fresh:
                output.append({
                    "origin": origin.isoformat(), "module_id": module_id,
                    "status": "ABSTAIN", "reference_period": None,
                    "value": None, "component_identity_hash": None,
                })
                continue
            value, reference_period, components = candidate
            identities = [{
                "series_id": item.series_id,
                "observation_date": item.observation_date.isoformat(),
                "available_at": item.available_at.isoformat(),
                "realtime_end": item.realtime_end.isoformat(),
                "revision_id": item.revision_id,
            } for item in components]
            output.append({
                "origin": origin.isoformat(), "module_id": module_id,
                "status": "AVAILABLE", "reference_period": reference_period,
                "value": core._feature_text(value),
                "component_identity_hash": core.sha256(core.canonical_bytes(identities)),
            })
    if len(output) != len(core.forecast_origins()) * len(core.MODULES):
        raise core.PMO1FeatureError("feature panel cardinality differs")
    return output


__all__ = [
    "DAILY_MAX_AGE_DAYS", "MONTHLY_MAX_AGE_DAYS", "OWNER_REJECTED_MODULES",
    "construct_private_features",
]
