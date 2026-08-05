"""Horizon-matched joint historical calibration for Stage 3 research.

The module only constructs a deterministic calibration candidate. It does not
select scenarios, calculate account outcomes, persist data, or accept evidence.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date
from typing import Any, Mapping, Sequence


METHODOLOGY_VERSION = "horizon-matched-joint-historical-changes:v2"
_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_SERIES_KINDS = {"level", "return"}
_LEVEL_CHANGE_METHODS = {"difference", "relative_change"}


def _canonical_bytes(payload: Any) -> bytes:
    try:
        return json.dumps(
            payload,
            allow_nan=False,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("calibration inputs must be canonically JSON serializable") from exc


def _content_hash(payload: Any) -> str:
    return hashlib.sha256(_canonical_bytes(payload)).hexdigest()


def _observations(
    factor: str, raw: Any
) -> tuple[list[str], list[float]]:
    if isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence):
        raise ValueError(f"observations must be a sequence for factor {factor}")
    dates: list[str] = []
    values: list[float] = []
    for row in raw:
        if not isinstance(row, Mapping) or set(row) != {"date", "value"}:
            raise ValueError(f"observation rows must contain only date and value for factor {factor}")
        raw_date = row["date"]
        if not isinstance(raw_date, str):
            raise ValueError(f"observation date must be an ISO date for factor {factor}")
        try:
            parsed_date = date.fromisoformat(raw_date)
        except ValueError as exc:
            raise ValueError(f"observation date must be an ISO date for factor {factor}") from exc
        if parsed_date.isoformat() != raw_date:
            raise ValueError(f"observation date must be canonical ISO for factor {factor}")
        try:
            value = float(row["value"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"observation value must be numeric for factor {factor}") from exc
        if not math.isfinite(value):
            raise ValueError(f"observation value must be finite for factor {factor}")
        dates.append(raw_date)
        values.append(value)
    if dates != sorted(dates) or len(dates) != len(set(dates)):
        raise ValueError(f"observation dates must be unique and increasing for factor {factor}")
    return dates, values


def _normalize_series(
    factor_series: Mapping[str, Mapping[str, Any]],
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    if not isinstance(factor_series, Mapping) or len(factor_series) < 2:
        raise ValueError("joint calibration requires at least two factor series")
    if any(not isinstance(factor, str) or not factor for factor in factor_series):
        raise ValueError("factor names must be non-empty strings")

    normalized: dict[str, dict[str, Any]] = {}
    shared_dates: list[str] | None = None
    for factor in sorted(factor_series):
        spec = factor_series[factor]
        if not isinstance(spec, Mapping):
            raise ValueError(f"factor specification must be a mapping for factor {factor}")
        kind = spec.get("series_kind")
        if kind not in _SERIES_KINDS:
            raise ValueError(f"series_kind must be level or return for factor {factor}")
        method = spec.get("change_method")
        expected_methods = _LEVEL_CHANGE_METHODS if kind == "level" else {"compound_return"}
        if method not in expected_methods:
            raise ValueError(f"invalid change_method for {kind} factor {factor}")
        unit = spec.get("unit")
        if not isinstance(unit, str) or not unit:
            raise ValueError(f"unit is required for factor {factor}")
        lineage = spec.get("lineage")
        if not isinstance(lineage, Mapping) or not lineage:
            raise ValueError(f"lineage is required for factor {factor}")
        source_hash = lineage.get("source_content_hash")
        source_id = lineage.get("source_id")
        source_vintage = lineage.get("source_vintage")
        if (
            not isinstance(source_hash, str)
            or not _HASH_PATTERN.fullmatch(source_hash)
            or not isinstance(source_id, str)
            or not source_id.strip()
            or not isinstance(source_vintage, str)
            or not isinstance(lineage.get("point_in_time"), bool)
            or not isinstance(lineage.get("semantic_measure"), str)
            or not lineage.get("semantic_measure")
        ):
            raise ValueError(f"complete source lineage is required for factor {factor}")
        try:
            parsed_vintage = date.fromisoformat(source_vintage)
        except ValueError as exc:
            raise ValueError(f"canonical source_vintage is required for factor {factor}") from exc
        if parsed_vintage.isoformat() != source_vintage:
            raise ValueError(f"canonical source_vintage is required for factor {factor}")
        _canonical_bytes(lineage)

        dates, values = _observations(factor, spec.get("observations"))
        if shared_dates is None:
            shared_dates = dates
        elif dates != shared_dates:
            raise ValueError("factor observation dates are misaligned")
        if kind == "return" and any(value <= -1.0 for value in values):
            raise ValueError(f"period returns must be greater than -1 for factor {factor}")
        normalized[factor] = {
            "series_kind": kind,
            "change_method": method,
            "unit": unit,
            "observations": [
                {"date": observed_at, "value": value}
                for observed_at, value in zip(dates, values)
            ],
            "lineage": dict(lineage),
        }
    return shared_dates or [], normalized


def _window_change(
    spec: Mapping[str, Any], start_index: int, end_index: int
) -> float:
    values = [float(row["value"]) for row in spec["observations"]]
    if spec["series_kind"] == "return":
        compounded = math.prod(1.0 + value for value in values[start_index + 1:end_index + 1]) - 1.0
        if not math.isfinite(compounded):
            raise ValueError("non-finite compounded return")
        return 0.0 if compounded == 0.0 else compounded
    start_value, end_value = values[start_index], values[end_index]
    if spec["change_method"] == "relative_change":
        if start_value == 0.0:
            raise ValueError("relative level change requires non-zero window start")
        change = end_value / start_value - 1.0
    else:
        change = end_value - start_value
    if not math.isfinite(change):
        raise ValueError("non-finite level change")
    return 0.0 if change == 0.0 else change


def _validate_monthly_cadence(dates: Sequence[str]) -> None:
    month_indices = []
    for observed_at in dates:
        parsed = date.fromisoformat(observed_at)
        month_indices.append(parsed.year * 12 + parsed.month)
    if any(current - previous != 1 for previous, current in zip(month_indices, month_indices[1:])):
        raise ValueError("monthly observations must cover consecutive calendar months")


def build_horizon_matched_joint_calibration(
    factor_series: Mapping[str, Mapping[str, Any]],
    *,
    horizon_periods: int,
    observation_frequency: str,
    minimum_windows: int = 30,
) -> dict[str, Any]:
    """Build shared-window factor changes without accepting the calibration.

    Return observations are interpreted as the return ending on their date. A
    window from date ``t`` to date ``t+h`` therefore compounds return rows
    ``t+1`` through ``t+h``. Level series use the same two endpoints.
    """
    if isinstance(horizon_periods, bool) or not isinstance(horizon_periods, int) or horizon_periods < 1:
        raise ValueError("horizon_periods must be a positive integer")
    if isinstance(minimum_windows, bool) or not isinstance(minimum_windows, int) or minimum_windows < 2:
        raise ValueError("minimum_windows must be an integer of at least two")
    if not isinstance(observation_frequency, str) or observation_frequency.strip() != "monthly":
        raise ValueError("observation_frequency must be monthly")

    dates, normalized = _normalize_series(factor_series)
    _validate_monthly_cadence(dates)
    available_windows = len(dates) - horizon_periods
    if available_windows < minimum_windows:
        raise ValueError(
            f"insufficient shared history: {available_windows} windows available; "
            f"{minimum_windows} required"
        )

    factor_order = sorted(normalized)
    windows = []
    for end_index in range(horizon_periods, len(dates)):
        start_index = end_index - horizon_periods
        windows.append({
            "window_start": dates[start_index],
            "window_end": dates[end_index],
            "changes": {
                factor: _window_change(normalized[factor], start_index, end_index)
                for factor in factor_order
            },
        })

    source_lineage = {
        factor: normalized[factor]["lineage"] for factor in factor_order
    }
    factor_definitions = {
        factor: {
            "series_kind": normalized[factor]["series_kind"],
            "change_method": normalized[factor]["change_method"],
            "unit": normalized[factor]["unit"],
            "semantic_measure": normalized[factor]["lineage"]["semantic_measure"],
        }
        for factor in factor_order
    }
    normalized_input = {
        "factor_series": {factor: normalized[factor] for factor in factor_order},
        "horizon_periods": horizon_periods,
        "observation_frequency": observation_frequency.strip(),
        "minimum_windows": minimum_windows,
    }
    result = {
        "schema_version": "1.0",
        "methodology_version": METHODOLOGY_VERSION,
        "calibration_role": "historical_joint_change_candidate",
        "calibration_accepted": False,
        "acceptance_status": "pending_independent_review_and_owner_governance",
        "horizon": {
            "periods": horizon_periods,
            "observation_frequency": observation_frequency.strip(),
            "window_count": len(windows),
        },
        "factor_order": factor_order,
        "observation_alignment": {
            "required": "exact_shared_dates",
            "observation_count": len(dates),
            "first_date": dates[0],
            "last_date": dates[-1],
        },
        "joint_windows": windows,
        "provenance": {
            "source_lineage": source_lineage,
            "source_lineage_content_hash": _content_hash(source_lineage),
            "factor_definitions": factor_definitions,
            "normalized_input_content_hash": _content_hash(normalized_input),
            "window_construction": "shared_endpoints_no_marginal_recombination",
            "cadence_validation": "consecutive_calendar_months",
        },
        "controls": {
            "database_write_performed": False,
            "account_results_generated": False,
            "scenario_selection_performed": False,
            "capital_deployment_authorized": False,
        },
    }
    result["content_hash"] = _content_hash(result)
    return result
