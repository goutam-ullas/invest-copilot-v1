"""Results-blind geometry for the Program A cross-market rates extension."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Iterable

from app.fund_policy.v15_rates_score_power import evaluation_origins


@dataclass(frozen=True)
class MarketCoverage:
    market: str
    first_feature_origin: str
    last_outcome_month: str
    feature_source: str
    source_authority: str
    unresolved_contracts: tuple[str, ...]


def market_geometry(
    coverage: MarketCoverage,
    *,
    resolved_training_labels: int = 60,
    horizon_months: int = 12,
) -> dict[str, object]:
    origins = evaluation_origins(
        first_feature_origin=coverage.first_feature_origin,
        last_outcome_month=coverage.last_outcome_month,
        resolved_training_labels=resolved_training_labels,
        horizon_months=horizon_months,
        spacing_months=12,
    )
    return {
        **asdict(coverage),
        "annual_evaluation_origins": origins,
        "annual_origin_count": len(origins),
        "first_evaluation_origin": origins[0] if origins else None,
        "last_evaluation_origin": origins[-1] if origins else None,
    }


def cross_market_geometry(
    coverages: Iterable[MarketCoverage],
    *,
    resolved_training_labels: int = 60,
    horizon_months: int = 12,
) -> dict[str, object]:
    markets = [
        market_geometry(
            coverage,
            resolved_training_labels=resolved_training_labels,
            horizon_months=horizon_months,
        )
        for coverage in coverages
    ]
    if not markets:
        raise ValueError("at least one market is required")
    years = {
        int(origin[:4])
        for market in markets
        for origin in market["annual_evaluation_origins"]
    }
    raw_market_year_cells = sum(int(market["annual_origin_count"]) for market in markets)
    return {
        "resolved_training_labels": resolved_training_labels,
        "horizon_months": horizon_months,
        "markets": markets,
        "raw_market_year_cells": raw_market_year_cells,
        "unique_calendar_year_blocks": len(years),
        "calendar_years": sorted(years),
        "conservative_power_block_count": len(years),
        "dependence_rule": (
            "Count each calendar year once across all markets for the feasibility power gate; "
            "market-year cells may be used later only in a market-clustered model and never "
            "represented as independent histories."
        ),
    }


__all__ = ("MarketCoverage", "cross_market_geometry", "market_geometry")
