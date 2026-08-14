"""Exact validator and pure calculations for fiscal-stress methodology v2."""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence


METHODOLOGY_VERSION = "stage3-fiscal-stress-methodology:v2"
STATUS = "candidate_methodology_specification_frozen_implementation_and_pit_archives_pending"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
PROPOSAL_PATH = "docs/fund/stage3-fiscal-stress-method-proposal-v2-2026-08-06.json"
PROPOSAL_FILE_SHA256 = "ca01fc7302eaaa3154d815970ae4cd34bca3432f3ef35dce6376f7718a2500c2"
PROPOSAL_CONTENT_HASH = "58dce432f582b540423a3805264e7a59bae8187183b870266074665dec17ccd3"
REPO_ROOT = Path(__file__).resolve().parents[4]
REQUIRED_PRIOR_MONTHS = 120
COMPONENT_IDS = ("interest_burden", "deficit_burden", "debt_burden")

V1_BINDINGS = {
    "proposal": {
        "path": "docs/fund/stage3-fiscal-stress-method-proposal-2026-08-06.json",
        "file_sha256": "8fbdfd1448bbd06a0052597eaa1f21af2f5b4cc865087d539535da9061e5549b",
    },
    "validator": {
        "path": "services/api/app/fund_policy/fiscal_stress_methodology.py",
        "file_sha256": "460cc98538b2d278b540bd41eeb516da882c84adf5ed844d8a495a8e9ef0f0b3",
    },
    "test": {
        "path": "services/api/tests/test_fiscal_stress_methodology.py",
        "file_sha256": "0cf05f4361ae5d70e4cfccc523bc0df3cb038ec3710df49dbc17c79f979ed683",
    },
}
REPOSITORY_BINDINGS = {
    "alfred_vintage_client": {
        "path": "services/api/app/fund_policy/fred_vintages.py",
        "file_sha256": "3c9231d26a0687e336faf745cd6c642713aa5740cd7cf9e8accebe2dbed4eebc",
    },
    "macro_vintage_manifest": {
        "path": "services/api/app/fund_policy/macro_vintage_manifest.py",
        "file_sha256": "c0fc4f737e2660b9b097db0f5e249b3f3a52c2e4e1995111abb11c2c3d28bb5f",
    },
}
SOURCE_METADATA = [
    {
        "series_id": "MTSR133FMS",
        "role": "monthly_federal_receipts",
        "frequency": "monthly",
        "unit": "USD_millions",
        "seasonal_adjustment": "not_seasonally_adjusted",
        "first_available_alfred_vintage": "2015-09-11",
    },
    {
        "series_id": "MTSDS133FMS",
        "role": "monthly_federal_surplus_or_deficit",
        "frequency": "monthly",
        "unit": "USD_millions_surplus_positive_deficit_negative",
        "seasonal_adjustment": "not_seasonally_adjusted",
        "first_available_alfred_vintage": "2015-09-11",
    },
    {
        "series_id": "GDP",
        "role": "quarterly_nominal_gdp",
        "frequency": "quarterly",
        "unit": "USD_billions_seasonally_adjusted_annual_rate",
        "seasonal_adjustment": "seasonally_adjusted_annual_rate",
        "first_available_alfred_vintage": "1991-12-04",
    },
    {
        "series_id": "A091RC1Q027SBEA",
        "role": "quarterly_federal_interest_payments",
        "frequency": "quarterly",
        "unit": "USD_billions_seasonally_adjusted_annual_rate",
        "seasonal_adjustment": "seasonally_adjusted_annual_rate",
        "first_available_alfred_vintage": "2013-02-28",
    },
    {
        "series_id": "GFDEBTN",
        "role": "quarterly_end_of_period_federal_debt",
        "frequency": "quarterly",
        "unit": "USD_millions",
        "seasonal_adjustment": "not_seasonally_adjusted",
        "first_available_alfred_vintage": "1996-12-31",
    },
]
AUTHORITY = {
    "historical_pit_authorized": False,
    "scenario_outcomes_authorized": False,
    "calibration_authorized": False,
    "factor_admission_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}
EXPECTED_TOP_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "methodology_version",
    "additive_versioning",
    "scope",
    "repository_bindings",
    "source_metadata_evidence",
    "vintage_selection",
    "candidate_components",
    "frequency_and_staleness",
    "weighting",
    "standardization",
    "composite_and_factor",
    "missingness",
    "critical_sample_limitation",
    "unavailable_archives_and_manifests",
    "preregistration",
    "successor_semantic_versioning",
    "blockers",
    "authority",
}
_FORBIDDEN_RESULT_KEYS = {
    "account_results",
    "calibration_estimates",
    "empirical_outcomes",
    "episode_returns",
    "factor_outcomes",
    "portfolio_losses",
    "scenario_magnitudes",
    "scenario_outcomes",
    "trade_recommendations",
}


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            payload,
            allow_nan=False,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _strict_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def _finite_result(value: float, name: str) -> float:
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    return value


def _timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"invalid timestamp: {value}") from exc
    if parsed.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        parsed = date.fromisoformat(str(value))
    except ValueError as exc:
        raise ValueError(f"invalid observation date: {value}") from exc
    if parsed.isoformat() != str(value):
        raise ValueError(f"invalid observation date: {value}")
    return parsed


def _monthly_cutoff(value: Any) -> datetime:
    parsed = _timestamp(value)
    if parsed.day != 1 or any((parsed.hour, parsed.minute, parsed.second, parsed.microsecond)):
        raise ValueError("monthly cutoff must be first calendar day at 00:00:00")
    return parsed


def select_observation_vintage(
    rows: Sequence[Mapping[str, Any]], *, observation_date: str, cutoff: str | datetime
) -> dict[str, Any] | None:
    """Select the deterministic latest revision available strictly before cutoff."""
    target = _date(observation_date)
    boundary = _monthly_cutoff(cutoff)
    candidates = []
    for row in rows:
        if _date(row.get("observation_date")) != target:
            continue
        available = _timestamp(row.get("available_at"))
        if available >= boundary:
            continue
        value = _strict_number(row.get("value"), "vintage value")
        candidates.append((
            available,
            str(row.get("revision_id") or ""),
            str(row.get("source_payload_hash") or ""),
            {**dict(row), "value": value},
        ))
    return max(candidates, key=lambda item: item[:3])[3] if candidates else None


def calendar_month_lag(observation_date: str | date, cutoff: str | datetime) -> int:
    observation = _date(observation_date)
    boundary = _monthly_cutoff(cutoff)
    lag = (boundary.year - observation.year) * 12 + boundary.month - observation.month
    if lag < 0:
        raise ValueError("observation cannot follow monthly cutoff")
    return lag


def select_latest_available_observation(
    rows: Sequence[Mapping[str, Any]],
    *,
    cutoff: str | datetime,
    maximum_lag_months: int,
) -> dict[str, Any] | None:
    if isinstance(maximum_lag_months, bool) or not isinstance(maximum_lag_months, int):
        raise ValueError("maximum_lag_months must be an integer")
    if maximum_lag_months < 0:
        raise ValueError("maximum_lag_months cannot be negative")
    observation_dates = sorted({_date(row.get("observation_date")) for row in rows}, reverse=True)
    for observation in observation_dates:
        selected = select_observation_vintage(
            rows, observation_date=observation.isoformat(), cutoff=cutoff
        )
        if selected is None:
            continue
        if calendar_month_lag(observation, cutoff) > maximum_lag_months:
            return None
        return selected
    return None


def _previous_month(month: str) -> str:
    parsed = date.fromisoformat(month + "-01")
    prior = parsed.replace(day=1)
    prior = date(prior.year - 1, 12, 1) if prior.month == 1 else date(prior.year, prior.month - 1, 1)
    return prior.strftime("%Y-%m")


def trailing_twelve_common_flows(
    receipts_by_month: Mapping[str, Any],
    deficit_by_month: Mapping[str, Any],
    *,
    cutoff: str | datetime,
    maximum_endpoint_lag_months: int = 2,
) -> dict[str, float | str] | None:
    boundary = _monthly_cutoff(cutoff)
    common = sorted(
        month for month in set(receipts_by_month) & set(deficit_by_month)
        if date.fromisoformat(month + "-01") < boundary.date()
    )
    if not common:
        return None
    endpoint = common[-1]
    if calendar_month_lag(endpoint + "-01", boundary) > maximum_endpoint_lag_months:
        return None
    required = [endpoint]
    for _ in range(11):
        required.append(_previous_month(required[-1]))
    required.reverse()
    if any(month not in receipts_by_month or month not in deficit_by_month for month in required):
        return None
    receipts = [_strict_number(receipts_by_month[month], "monthly receipts") for month in required]
    deficits = [_strict_number(deficit_by_month[month], "monthly surplus or deficit") for month in required]
    try:
        receipts_ttm = math.fsum(receipts)
        deficit_ttm = math.fsum(deficits)
    except OverflowError as exc:
        raise ValueError("trailing twelve-month flow sums must be finite") from exc
    return {
        "endpoint_month": endpoint,
        "receipts_ttm_usd_mn": _finite_result(receipts_ttm, "TTM receipts"),
        "deficit_ttm_usd_mn": _finite_result(deficit_ttm, "TTM deficit"),
    }


def compute_raw_component_ratios(
    *,
    interest_annual_rate_usd_bn: Any,
    receipts_ttm_usd_mn: Any,
    deficit_ttm_usd_mn: Any,
    gdp_usd_bn: Any,
    debt_usd_mn: Any,
) -> dict[str, float]:
    interest = _strict_number(interest_annual_rate_usd_bn, "interest annual rate")
    receipts = _strict_number(receipts_ttm_usd_mn, "TTM receipts")
    deficit = _strict_number(deficit_ttm_usd_mn, "TTM surplus or deficit")
    gdp = _strict_number(gdp_usd_bn, "nominal GDP")
    debt = _strict_number(debt_usd_mn, "federal debt")
    if interest < 0 or debt < 0:
        raise ValueError("interest and debt inputs cannot be negative")
    if receipts <= 0 or gdp <= 0:
        raise ValueError("receipt and GDP denominators must be positive")
    interest_ratio = _finite_result(interest / receipts, "interest_burden")
    deficit_ratio = _finite_result(-deficit / gdp, "deficit_burden")
    debt_ratio = _finite_result(debt / gdp, "debt_burden")
    return {
        "interest_burden": _finite_result(interest_ratio * 100_000.0, "interest_burden"),
        "deficit_burden": _finite_result(deficit_ratio * 0.1, "deficit_burden"),
        "debt_burden": _finite_result(debt_ratio * 0.1, "debt_burden"),
    }


def rolling_sample_zscore(
    prior_values: Sequence[Any], current_value: Any, *, required_prior_months: int = REQUIRED_PRIOR_MONTHS
) -> float | None:
    if isinstance(required_prior_months, bool) or not isinstance(required_prior_months, int):
        raise ValueError("required_prior_months must be an integer")
    if required_prior_months != REQUIRED_PRIOR_MONTHS:
        raise ValueError("required prior-month gate differs from the frozen methodology")
    if len(prior_values) != required_prior_months or any(value is None for value in prior_values):
        return None
    prior = [_strict_number(value, "prior component value") for value in prior_values]
    current = _strict_number(current_value, "current component value")
    sample_sd = statistics.stdev(prior)
    if not math.isfinite(sample_sd) or sample_sd <= 0:
        return None
    return _finite_result(
        (current - statistics.mean(prior)) / sample_sd,
        "standardized component value",
    )


def standardized_composite_level(component_zscores: Mapping[str, Any]) -> float | None:
    if set(component_zscores) != set(COMPONENT_IDS):
        return None
    if any(component_zscores[key] is None for key in COMPONENT_IDS):
        return None
    values = [_strict_number(component_zscores[key], key) for key in COMPONENT_IDS]
    try:
        level = math.fsum(values) / 3.0
    except OverflowError as exc:
        raise ValueError("standardized composite level must be finite") from exc
    return _finite_result(level, "standardized composite level")


def fiscal_stress_composite_change(current_level: Any, prior_level: Any) -> float | None:
    if current_level is None or prior_level is None:
        return None
    change = _strict_number(current_level, "current composite level") - _strict_number(
        prior_level, "prior composite level"
    )
    return _finite_result(change, "fiscal stress composite change")


def _reject_results(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, nested in value.items():
            if str(key).lower() in _FORBIDDEN_RESULT_KEYS:
                raise ValueError(f"empirical result field is prohibited: {key}")
            _reject_results(nested)
    elif isinstance(value, list):
        for nested in value:
            _reject_results(nested)


def validate_repository_bindings() -> None:
    for name, binding in {**V1_BINDINGS, **REPOSITORY_BINDINGS}.items():
        actual = hashlib.sha256((REPO_ROOT / binding["path"]).read_bytes()).hexdigest()
        if actual != binding["file_sha256"]:
            raise ValueError(f"fiscal v2 repository binding changed: {name}")


def validate_fiscal_stress_proposal_v2(payload: Mapping[str, Any]) -> dict[str, Any]:
    _reject_results(payload)
    if set(payload) != EXPECTED_TOP_KEYS:
        raise ValueError("fiscal v2 proposal top-level fields differ from the exact contract")
    if canonical_hash(payload) != PROPOSAL_CONTENT_HASH:
        raise ValueError("fiscal v2 proposal differs from the exact frozen content hash")
    if payload.get("schema_version") != "2.0" or payload.get("methodology_version") != METHODOLOGY_VERSION:
        raise ValueError("fiscal v2 proposal version mismatch")
    if payload.get("source_metadata_evidence", {}).get("series") != SOURCE_METADATA:
        raise ValueError("fiscal v2 ALFRED metadata evidence mismatch")
    if payload.get("authority") != AUTHORITY or any(payload["authority"].values()):
        raise ValueError("fiscal v2 authority must remain exactly false")
    if payload.get("preregistration", {}).get("status") != STATUS:
        raise ValueError("fiscal v2 status is not the frozen candidate status")
    if payload.get("scope", {}).get("unit") != "standard_score":
        raise ValueError("fiscal v2 unit must match the standard_score factor contract")
    vintage = payload.get("vintage_selection", {})
    if vintage.get("vintage_cube_rule") != (
        "diagonal_as_known_each_historical_factor_month_is_computed_using_that_months_own_information_cutoff_and_vintages"
    ) or vintage.get("current_cutoff_reconstruction_of_prior_factor_months_permitted") is not False:
        raise ValueError("fiscal v2 diagonal vintage-cube rule changed")
    validate_repository_bindings()
    return {
        "valid": True,
        "methodology_version": METHODOLOGY_VERSION,
        "owner_profile_id": OWNER_PROFILE_ID,
        "content_hash": PROPOSAL_CONTENT_HASH,
        "status": STATUS,
        "historical_pit_authorized": False,
        "factor_admission_authorized": False,
        "sample_sufficiency_claimed": False,
    }
