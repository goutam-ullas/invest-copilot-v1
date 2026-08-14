"""Exact validator for the no-results market-liquidity method proposal."""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

METHODOLOGY_VERSION = "stage3-market-liquidity-methodology:v1"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
REPO_ROOT = Path(__file__).resolve().parents[4]
PROPOSAL_PATH = "docs/fund/stage3-market-liquidity-method-proposal-2026-08-06.json"
EXPECTED_CANONICAL_HASH = (
    "ce91550c79a76c9e51e909c5e0cb43b5602fede326aeb048e17b73003fb89809"
)
EXPECTED_STATUS = "candidate_specification_frozen_sources_pit_and_integration_blocked"

REPOSITORY_BINDINGS = {
    "decision_memo": {
        "path": "docs/fund/stage3-market-liquidity-and-market-lineage-decision-memo-2026-08-06.md",
        "file_sha256": "827b492ecc20eb36167d3d66e363733dd79a7e0414f6146f92dcac66a982ed07",
    },
    "ibkr_acquisition_summary": {
        "path": "docs/fund/stage2-ibkr-market-data-acquisition-2026-08-05.json",
        "file_sha256": "69736d0365bf8ee8cd5b73cf8385a66c6be32dd36e420984a3132ceb4d81fa1a",
    },
    "ibkr_personal_data_policy": {
        "path": "docs/fund/ibkr-personal-market-data-policy-2026-08-05.json",
        "file_sha256": "607091239c7f0892cba1a3c2f4a6144dbbd235dad6a4b1e39098a1fd748c7f08",
    },
    "owner_market_data_roster": {
        "path": "services/api/config/fund_market_data/pilot_project_owner_personal_fund.json",
        "file_sha256": "0ea2dd6dea34ad234b8d6cc1d6adc1ee1fb9f80b8c7ba8c5cd57f72f34fbcf49",
    },
    "factor_binding_v2": {
        "path": "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-v2.json",
        "file_sha256": "bddc5e3e63bf33196364ea83c26430917a0d73d8c7ce50d9fc004c7ef3b559bc",
    },
}

ROSTER = [
    {
        "instrument_id": "global-equity-spdr-acwi-imi-acc",
        "sleeve": "global_equity",
        "isin": "IE00B3YLTY66",
        "con_id": 89384965,
        "symbol": "SPYI",
        "primary_exchange": "IBIS2",
    },
    {
        "instrument_id": "cash-xtrackers-eur-overnight-1c",
        "sleeve": "cash",
        "isin": "LU0290358497",
        "con_id": 46041702,
        "symbol": "XEON",
        "primary_exchange": "IBIS2",
    },
    {
        "instrument_id": "inflation-bonds-ishares-eur-linked",
        "sleeve": "inflation_linked_bonds",
        "isin": "IE00B0M62X26",
        "con_id": 37036668,
        "symbol": "IBCI",
        "primary_exchange": "AEB",
    },
    {
        "instrument_id": "nominal-government-bonds-ishares-core-eur",
        "sleeve": "nominal_government_bonds",
        "isin": "IE00B4WXJJ64",
        "con_id": 68490077,
        "symbol": "EUNH",
        "primary_exchange": "IBIS2",
    },
    {
        "instrument_id": "gold-ishares-physical-gold-etc",
        "sleeve": "gold",
        "isin": "IE00B4ND3602",
        "con_id": 257200855,
        "symbol": "EGLN",
        "primary_exchange": "LSEETF",
    },
    {
        "instrument_id": "commodities-ishares-diversified-swap-de",
        "sleeve": "broad_commodities",
        "isin": "DE000A0H0728",
        "con_id": 49954111,
        "symbol": "EXXY",
        "primary_exchange": "IBIS",
    },
]

FIXED_COLLATERAL_CLASSES = [
    {
        "class_id": "corporates_investment_grade",
        "exact_workbook_label": "Corporates Investment Grade",
        "weight": {"numerator": 1, "denominator": 3},
    },
    {
        "class_id": "corporates_non_investment_grade",
        "exact_workbook_label": "Corporates Non Investment Grade",
        "weight": {"numerator": 1, "denominator": 3},
    },
    {
        "class_id": "equities",
        "exact_workbook_label": "Equities",
        "weight": {"numerator": 1, "denominator": 3},
    },
]

UNAVAILABLE_DATA_ARCHIVES = [
    "IBKR_historical_BID_ASK_actual_available_at_lineage_not_established",
    "exact_primary_venue_calendar_archive_not_sealed",
    "NYFed_pre_and_post_November_2025_raw_workbooks_not_retrieved_or_hash_sealed",
    "NYFed_exact_historical_publication_timestamps_release_revisions_and_payload_hashes_not_sealed",
    "retrieved_NYFed_workbooks_and_reported_continuity_not_hash_bound_in_this_proposal",
]

BLOCKERS = [
    "IBKR_market_data_is_owner_only_nonportable_and_not_reusable_for_other_mandates",
    "IBKR_historical_BID_ASK_actual_available_at_lineage_not_established",
    "IBKR_daily_BID_ASK_bars_do_not_establish_simultaneous_executable_quotes_or_depth",
    "exact_primary_venue_calendar_archive_not_sealed",
    "NYFed_pre_and_post_November_2025_raw_workbooks_not_retrieved_or_hash_sealed",
    "NYFed_exact_historical_publication_timestamps_release_revisions_and_payload_hashes_not_sealed",
    "retrieved_NYFed_workbooks_and_reported_continuity_not_hash_bound_in_this_proposal",
    "November_2025_population_break_requires_120_post_break_prior_months_under_this_no_bridge_v1_contract",
    "method_not_integrated_into_a_new_stage3_preregistration_version",
    "independent_review_and_owner_acceptance_absent",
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

_FORBIDDEN_RESULT_KEYS = {
    "account_results",
    "calibration_estimates",
    "empirical_outcomes",
    "episode_returns",
    "factor_outcomes",
    "portfolio_losses",
    "prepared_factor_values",
    "scenario_magnitudes",
    "scenario_outcomes",
    "trade_recommendations",
}

QUOTE_BAR_FIELDS = frozenset(
    {
        "instrument_id",
        "observation_date",
        "series",
        "close",
        "bar_size",
        "use_rth",
        "timezone",
        "session_label",
    }
)
PANEL_SPREAD_FIELDS = frozenset(
    {"instrument_id", "observation_date", "proportional_spread"}
)
MONTHLY_SPREAD_FIELDS = frozenset({"observation_date", "full_panel_spread"})
PRIOR_LEVEL_FIELDS = frozenset({"month", "level"})
ANCHOR_INSTRUMENT_IDS = tuple(item["instrument_id"] for item in ROSTER)
HAIRCUT_LABELS = tuple(
    item["exact_workbook_label"] for item in FIXED_COLLATERAL_CLASSES
)
NOVEMBER_2025_REGIME_START = "2025-11"
STANDARDIZED_LEG_IDS = ("quote_spread_leg", "financing_haircut_leg")


def _require_exact_mapping(
    value: Any, expected_fields: frozenset[str], name: str
) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{name} must be a mapping")
    if set(value) != expected_fields:
        raise ValueError(f"{name} schema is not exact")
    return value


def _parse_date(value: Any, name: str) -> date:
    if type(value) is not str:
        raise TypeError(f"{name} must be an ISO calendar date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an ISO calendar date") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{name} must use canonical ISO calendar-date form")
    return parsed


def _month_index(value: Any, name: str) -> int:
    if type(value) is not str or len(value) != 7:
        raise TypeError(f"{name} must be a canonical YYYY-MM month")
    try:
        parsed = date.fromisoformat(f"{value}-01")
    except ValueError as exc:
        raise ValueError(f"{name} must be a canonical YYYY-MM month") from exc
    if f"{parsed.year:04d}-{parsed.month:02d}" != value:
        raise ValueError(f"{name} must be a canonical YYYY-MM month")
    return parsed.year * 12 + parsed.month - 1


def _finite_number(value: Any) -> float | None:
    if type(value) not in {int, float}:
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def _finite_output(value: float) -> float | None:
    return value if math.isfinite(value) else None


def paired_proportional_quote_spread(
    bid_bar: Mapping[str, Any], ask_bar: Mapping[str, Any]
) -> float | None:
    """Calculate one paired daily spread, abstaining on unusable quote data."""

    bid = _require_exact_mapping(bid_bar, QUOTE_BAR_FIELDS, "BID bar")
    ask = _require_exact_mapping(ask_bar, QUOTE_BAR_FIELDS, "ASK bar")

    if bid["series"] != "BID" or ask["series"] != "ASK":
        raise ValueError("paired quote series must be exact BID then ASK")
    for side, bar in (("BID", bid), ("ASK", ask)):
        if (
            type(bar["instrument_id"]) is not str
            or bar["instrument_id"] not in ANCHOR_INSTRUMENT_IDS
        ):
            raise ValueError(f"{side} bar instrument is not a fixed anchor")
        _parse_date(bar["observation_date"], f"{side} observation_date")
        for field in ("bar_size", "timezone", "session_label"):
            if type(bar[field]) is not str or not bar[field]:
                raise ValueError(f"{side} bar {field} is invalid")
        if type(bar["use_rth"]) is not bool:
            raise TypeError(f"{side} bar use_rth must be boolean")

    pair_fields = (
        "instrument_id",
        "observation_date",
        "bar_size",
        "use_rth",
        "timezone",
        "session_label",
    )
    if any(bid[field] != ask[field] for field in pair_fields):
        return None

    bid_close = _finite_number(bid["close"])
    ask_close = _finite_number(ask["close"])
    if bid_close is None or ask_close is None or bid_close <= 0 or ask_close <= 0:
        return None
    if ask_close <= bid_close:
        return None

    midpoint = (ask_close + bid_close) / 2.0
    if not math.isfinite(midpoint) or midpoint <= 0:
        return None
    return _finite_output((ask_close - bid_close) / midpoint)


def fixed_six_panel_daily_median(
    spread_records: Sequence[Mapping[str, Any]],
) -> float | None:
    """Return the daily six-anchor median only for one complete unique panel."""

    if isinstance(spread_records, (str, bytes)):
        raise TypeError("daily panel records must be a sequence of mappings")
    if len(spread_records) != len(ANCHOR_INSTRUMENT_IDS):
        return None

    seen: set[str] = set()
    observation_date: str | None = None
    values: list[float] = []
    for index, raw_record in enumerate(spread_records):
        record = _require_exact_mapping(
            raw_record, PANEL_SPREAD_FIELDS, f"daily panel record {index}"
        )
        instrument_id = record["instrument_id"]
        if type(instrument_id) is not str or instrument_id not in ANCHOR_INSTRUMENT_IDS:
            return None
        if instrument_id in seen:
            return None
        seen.add(instrument_id)

        parsed_date = _parse_date(
            record["observation_date"], f"daily panel record {index} observation_date"
        ).isoformat()
        if observation_date is None:
            observation_date = parsed_date
        elif parsed_date != observation_date:
            return None

        spread = _finite_number(record["proportional_spread"])
        if spread is None or spread <= 0 or spread >= 2:
            return None
        values.append(spread)

    if seen != set(ANCHOR_INSTRUMENT_IDS):
        return None
    return _finite_output(float(statistics.median(values)))


def monthly_full_panel_median(
    daily_records: Sequence[Mapping[str, Any]], expected_common_dates: Sequence[str]
) -> float | None:
    """Aggregate unique full-panel days with the exact count and coverage gates."""

    if isinstance(daily_records, (str, bytes)) or isinstance(
        expected_common_dates, (str, bytes)
    ):
        raise TypeError("monthly inputs must be sequences")
    if not expected_common_dates:
        return None

    expected_parsed = [
        _parse_date(value, f"expected_common_dates[{index}]")
        for index, value in enumerate(expected_common_dates)
    ]
    expected_set = {value.isoformat() for value in expected_parsed}
    if len(expected_set) != len(expected_parsed):
        return None
    expected_months = {(value.year, value.month) for value in expected_parsed}
    if len(expected_months) != 1:
        return None

    seen_dates: set[str] = set()
    values: list[float] = []
    for index, raw_record in enumerate(daily_records):
        record = _require_exact_mapping(
            raw_record, MONTHLY_SPREAD_FIELDS, f"monthly spread record {index}"
        )
        observation_date = _parse_date(
            record["observation_date"],
            f"monthly spread record {index} observation_date",
        ).isoformat()
        if observation_date in seen_dates or observation_date not in expected_set:
            return None
        seen_dates.add(observation_date)
        spread = _finite_number(record["full_panel_spread"])
        if spread is None or spread <= 0 or spread >= 2:
            return None
        values.append(spread)

    valid_days = len(values)
    if valid_days < 15 or valid_days * 5 < len(expected_set) * 4:
        return None
    return _finite_output(float(statistics.median(values)))


def fixed_three_class_haircut_level(
    class_medians: Mapping[str, Any],
) -> float | None:
    """Equal-weight the three exact NY Fed median-haircut labels."""

    medians = _require_exact_mapping(
        class_medians, frozenset(HAIRCUT_LABELS), "NY Fed class medians"
    )
    values: list[float] = []
    for label in HAIRCUT_LABELS:
        value = _finite_number(medians[label])
        if value is None or value < 0:
            return None
        values.append(value)
    return _finite_output(sum(values) / 3.0)


def same_regime_prior_window_permitted(
    current_month: str, prior_months: Sequence[str], *, leg_id: str
) -> bool:
    """Require 120 unique consecutive prior months wholly within one regime."""

    if isinstance(prior_months, (str, bytes)) or len(prior_months) != 120:
        return False
    current_index = _month_index(current_month, "current_month")
    prior_indices = [
        _month_index(value, f"prior_months[{index}]")
        for index, value in enumerate(prior_months)
    ]
    if len(set(prior_indices)) != 120:
        return False
    if prior_indices != list(range(current_index - 120, current_index)):
        return False

    if leg_id not in STANDARDIZED_LEG_IDS:
        raise ValueError("standardized leg id is not exact")
    if leg_id == "quote_spread_leg":
        return True

    break_index = _month_index(NOVEMBER_2025_REGIME_START, "regime start")
    if current_index >= break_index:
        return prior_indices[0] >= break_index
    return prior_indices[-1] < break_index


def prior_month_sample_zscore(
    current_month: str,
    current_level: Any,
    prior_observations: Sequence[Mapping[str, Any]],
    *,
    leg_id: str,
) -> float | None:
    """Standardize one leg against exactly 120 prior same-regime months."""

    if isinstance(prior_observations, (str, bytes)):
        raise TypeError("prior observations must be a sequence of mappings")
    if len(prior_observations) != 120:
        return None

    months: list[str] = []
    levels: list[float] = []
    for index, raw_observation in enumerate(prior_observations):
        observation = _require_exact_mapping(
            raw_observation, PRIOR_LEVEL_FIELDS, f"prior observation {index}"
        )
        _month_index(observation["month"], f"prior observation {index} month")
        months.append(observation["month"])
        level = _finite_number(observation["level"])
        if level is None:
            return None
        levels.append(level)

    current = _finite_number(current_level)
    if current is None or not same_regime_prior_window_permitted(
        current_month, months, leg_id=leg_id
    ):
        return None
    sample_sd = statistics.stdev(levels)
    if not math.isfinite(sample_sd) or sample_sd <= 0:
        return None
    return _finite_output((current - statistics.mean(levels)) / sample_sd)


def equal_two_leg_composite(
    quote_spread_z: Any, financing_haircut_z: Any
) -> float | None:
    """Equal-weight two available finite standardized legs without fallback."""

    quote = _finite_number(quote_spread_z)
    haircut = _finite_number(financing_haircut_z)
    if quote is None or haircut is None:
        return None
    return _finite_output((quote + haircut) / 2.0)


def composite_level_change(current_level: Any, prior_level: Any) -> float | None:
    """Return the finite month-on-month change in standardized composite level."""

    current = _finite_number(current_level)
    prior = _finite_number(prior_level)
    if current is None or prior is None:
        return None
    return _finite_output(current - prior)


def canonical_hash(payload: Any) -> str:
    """Hash JSON with strict types, deterministic ordering, and no NaN values."""

    return hashlib.sha256(
        json.dumps(
            payload,
            allow_nan=False,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _reject_results(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, nested in value.items():
            normalized = str(key).lower()
            if (
                normalized in _FORBIDDEN_RESULT_KEYS or "outcome" in normalized
            ) and normalized not in {
                "empirical_outcomes_inspected",
                "scenario_results_accessed",
                "scenario_outcomes_authorized",
                "outcome_selected_weights_permitted",
            }:
                raise ValueError(f"empirical result field is prohibited: {key}")
            _reject_results(nested)
    elif isinstance(value, list):
        for nested in value:
            _reject_results(nested)


def validate_repository_bindings(root: Path = REPO_ROOT) -> None:
    """Fail if any pre-existing governed artifact changed after this proposal."""

    for name, binding in REPOSITORY_BINDINGS.items():
        path = root / binding["path"]
        if not path.is_file():
            raise ValueError(f"market-liquidity repository binding missing: {name}")
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != binding["file_sha256"]:
            raise ValueError(f"market-liquidity repository binding changed: {name}")


def validate_market_liquidity_proposal(
    payload: Mapping[str, Any], *, verify_repository_artifacts: bool = True
) -> dict[str, Any]:
    """Validate the exact no-results proposal and preserve every authority blocker."""

    if not isinstance(payload, Mapping):
        raise TypeError("market-liquidity proposal must be a mapping")
    _reject_results(payload)

    content_hash = canonical_hash(dict(payload))
    if content_hash != EXPECTED_CANONICAL_HASH:
        raise ValueError(
            "market-liquidity proposal differs from the exact no-results contract"
        )

    source_audit = payload.get("source_audit")
    if not isinstance(source_audit, Mapping):
        raise TypeError("market-liquidity source audit is invalid")
    if source_audit.get("repository_bindings") != REPOSITORY_BINDINGS:
        raise ValueError("market-liquidity repository bindings are not exact")
    if payload.get("quote_spread_leg", {}).get("roster") != ROSTER:
        raise ValueError("market-liquidity owner roster is not exact")
    if (
        payload.get("financing_haircut_leg", {}).get("fixed_collateral_classes")
        != FIXED_COLLATERAL_CLASSES
    ):
        raise ValueError("market-liquidity collateral classes are not exact")
    if payload.get("unavailable_data_archives") != UNAVAILABLE_DATA_ARCHIVES:
        raise ValueError("market-liquidity unavailable archives are not exact")
    if payload.get("blockers") != BLOCKERS:
        raise ValueError("market-liquidity blockers are not exact")
    if payload.get("authority") != AUTHORITY:
        raise ValueError("market-liquidity authority is not exact")

    if verify_repository_artifacts:
        validate_repository_bindings()

    return {
        "valid": True,
        "methodology_version": METHODOLOGY_VERSION,
        "owner_profile_id": OWNER_PROFILE_ID,
        "content_hash": content_hash,
        "status": EXPECTED_STATUS,
        "admission_authorized": False,
        "historical_pit_authorized": False,
        "provider_data_retrieved": False,
        "database_mutated": False,
        "blockers": list(BLOCKERS),
    }
