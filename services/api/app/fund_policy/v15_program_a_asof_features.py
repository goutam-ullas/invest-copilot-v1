"""Pure as-of transformations for Program A rate features."""

from __future__ import annotations

from calendar import monthrange
from datetime import date
from typing import Iterable


def _next_month_end(value: date) -> date:
    if value.month == 12:
        year, month = value.year + 1, 1
    else:
        year, month = value.year, value.month + 1
    return date(year, month, monthrange(year, month)[1])


def build_lagged_linker_features(
    rows: Iterable[dict[str, str]],
) -> list[dict[str, object]]:
    """Make each month-end quote usable only from the next calendar month."""
    ordered = sorted(rows, key=lambda row: row["observation_date"])
    output: list[dict[str, object]] = []
    prior_isin: str | None = None
    prior_nominal_left: str | None = None
    prior_nominal_right: str | None = None
    prior_date: date | None = None
    for row in ordered:
        observed = date.fromisoformat(row["observation_date"])
        if prior_date is not None and observed <= prior_date:
            raise ValueError("linker observations must be unique and strictly increasing")
        isin = row["linker_isin"]
        nominal_left = row["nominal_left_isin"]
        nominal_right = row["nominal_right_isin"]
        left_years = float(row["nominal_left_years"])
        right_years = float(row["nominal_right_years"])
        linker_years = float(row["linker_residual_years"])
        span = right_years - left_years
        if span < 0 or not left_years <= linker_years <= right_years:
            raise ValueError("nominal interpolation bracket is invalid")
        weight = 0.0 if span == 0 else (linker_years - left_years) / span
        forecast_origin = _next_month_end(observed)
        output.append(
            {
                "forecast_origin_month": forecast_origin.strftime("%Y-%m"),
                "forecast_origin_not_before": forecast_origin.isoformat(),
                "source_observation_date": observed.isoformat(),
                "lag_rule": "following_month_end",
                "linker_isin": isin,
                "linker_switch": int(prior_isin is not None and isin != prior_isin),
                "linker_residual_years": linker_years,
                "nearest_linker_real_yield_percent": float(row["real_yield_percent"]),
                "nominal_left_isin": nominal_left,
                "nominal_left_switch": int(
                    prior_nominal_left is not None and nominal_left != prior_nominal_left
                ),
                "nominal_left_residual_years": left_years,
                "nominal_right_isin": nominal_right,
                "nominal_right_switch": int(
                    prior_nominal_right is not None and nominal_right != prior_nominal_right
                ),
                "nominal_right_residual_years": right_years,
                "nominal_interpolation_span_years": span,
                "nominal_interpolation_weight": weight,
                "matched_nominal_yield_percent": float(row["matched_nominal_yield_percent"]),
                "nominal_real_yield_spread_percent": float(row["derived_breakeven_percent"]),
            }
        )
        prior_isin = isin
        prior_nominal_left = nominal_left
        prior_nominal_right = nominal_right
        prior_date = observed
    return output


__all__ = ("build_lagged_linker_features",)
