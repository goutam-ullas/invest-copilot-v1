from __future__ import annotations

import copy
import hashlib
import json
import math
import statistics
from pathlib import Path

import pytest

from app.fund_policy.fiscal_stress_methodology_v2 import (
    AUTHORITY,
    PROPOSAL_CONTENT_HASH,
    PROPOSAL_FILE_SHA256,
    PROPOSAL_PATH,
    REPOSITORY_BINDINGS,
    SOURCE_METADATA,
    STATUS,
    V1_BINDINGS,
    calendar_month_lag,
    canonical_hash,
    compute_raw_component_ratios,
    fiscal_stress_composite_change,
    rolling_sample_zscore,
    select_latest_available_observation,
    select_observation_vintage,
    standardized_composite_level,
    trailing_twelve_common_flows,
    validate_fiscal_stress_proposal_v2,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
PROPOSAL = REPO_ROOT / PROPOSAL_PATH


def _proposal() -> dict:
    return json.loads(PROPOSAL.read_text(encoding="utf-8"))


def _row(
    observation_date: str,
    available_at: str,
    value: float,
    *,
    revision_id: str = "revision-1",
    source_payload_hash: str = "a" * 64,
) -> dict:
    return {
        "observation_date": observation_date,
        "available_at": available_at,
        "value": value,
        "revision_id": revision_id,
        "source_payload_hash": source_payload_hash,
    }


def test_exact_artifact_hash_and_validator_contract() -> None:
    raw = PROPOSAL.read_bytes()
    payload = json.loads(raw)

    assert hashlib.sha256(raw).hexdigest() == PROPOSAL_FILE_SHA256
    assert canonical_hash(payload) == PROPOSAL_CONTENT_HASH
    assert payload["preregistration"]["status"] == STATUS
    assert payload["scope"]["unit"] == "standard_score"
    assert payload["authority"] == AUTHORITY
    assert not any(payload["authority"].values())

    result = validate_fiscal_stress_proposal_v2(payload)
    assert result == {
        "valid": True,
        "methodology_version": "stage3-fiscal-stress-methodology:v2",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "content_hash": PROPOSAL_CONTENT_HASH,
        "status": STATUS,
        "historical_pit_authorized": False,
        "factor_admission_authorized": False,
        "sample_sufficiency_claimed": False,
    }


def test_v1_audit_files_and_repository_dependencies_are_exactly_bound() -> None:
    for binding in (*V1_BINDINGS.values(), *REPOSITORY_BINDINGS.values()):
        assert hashlib.sha256((REPO_ROOT / binding["path"]).read_bytes()).hexdigest() == binding[
            "file_sha256"
        ]


def test_exact_official_alfred_metadata_and_fiscaldata_exclusion() -> None:
    payload = _proposal()
    assert payload["source_metadata_evidence"]["series"] == SOURCE_METADATA
    assert [item["series_id"] for item in SOURCE_METADATA] == [
        "MTSR133FMS",
        "MTSDS133FMS",
        "GDP",
        "A091RC1Q027SBEA",
        "GFDEBTN",
    ]
    assert [item["first_available_alfred_vintage"] for item in SOURCE_METADATA] == [
        "2015-09-11",
        "2015-09-11",
        "1991-12-04",
        "2013-02-28",
        "1996-12-31",
    ]
    assert payload["scope"]["official_source_policy"] == "FRED_ALFRED_only"
    assert payload["scope"]["fiscaldata_inputs_permitted"] is False
    interest = next(
        item for item in payload["candidate_components"] if item["component_id"] == "interest_burden"
    )
    assert "eliminates_FiscalData_interest_category_aggregation_ambiguity" in interest[
        "source_choice_rationale"
    ]
    assert all("fiscaldata" not in blocker.lower() for blocker in payload["blockers"])


@pytest.mark.parametrize(
    ("mutator",),
    [
        (lambda p: p["scope"].__setitem__("unit", "z_score_change"),),
        (lambda p: p["preregistration"].__setitem__("status", "method_complete"),),
        (lambda p: p["vintage_selection"].__setitem__("vintage_cube_rule", "latest_vintage"),),
        (
            lambda p: p["vintage_selection"].__setitem__(
                "current_cutoff_reconstruction_of_prior_factor_months_permitted", True
            ),
        ),
        (lambda p: p["standardization"].__setitem__("window", "119_prior_months"),),
        (lambda p: p["weighting"].__setitem__("equal_weights", False),),
        (
            lambda p: p["frequency_and_staleness"]["quarterly_levels"].__setitem__(
                "maximum_observation_lag_calendar_months", 5
            ),
        ),
        (lambda p: p["authority"].__setitem__("factor_admission_authorized", True),),
        (
            lambda p: p["source_metadata_evidence"]["series"][0].__setitem__(
                "first_available_alfred_vintage", "2015-09-10"
            ),
        ),
        (
            lambda p: p["critical_sample_limitation"].__setitem__(
                "stage3_prereg_v2_threshold_changed_by_this_proposal", True
            ),
        ),
    ],
)
def test_any_contract_mutation_fails_exact_content_validation(mutator) -> None:
    payload = copy.deepcopy(_proposal())
    mutator(payload)
    with pytest.raises(ValueError):
        validate_fiscal_stress_proposal_v2(payload)


def test_recursive_empirical_result_smuggling_is_rejected() -> None:
    payload = copy.deepcopy(_proposal())
    payload["scope"]["nested"] = {"scenario_outcomes": [1.0]}
    with pytest.raises(ValueError, match="empirical result field is prohibited"):
        validate_fiscal_stress_proposal_v2(payload)


def test_vintage_selection_is_strictly_before_cutoff_and_diagonal_as_known() -> None:
    rows = [
        _row("2020-01-31", "2020-02-15T00:00:00Z", 100.0, revision_id="r1"),
        _row("2020-01-31", "2020-03-01T00:00:00Z", 150.0, revision_id="r2"),
        _row("2020-01-31", "2020-03-15T00:00:00Z", 200.0, revision_id="r3"),
    ]

    february_as_known = select_observation_vintage(
        rows, observation_date="2020-01-31", cutoff="2020-03-01T00:00:00Z"
    )
    march_as_known = select_observation_vintage(
        rows, observation_date="2020-01-31", cutoff="2020-04-01T00:00:00Z"
    )

    assert february_as_known is not None and february_as_known["value"] == 100.0
    assert march_as_known is not None and march_as_known["value"] == 200.0
    assert rows[1]["value"] == 150.0  # Equal-to-cutoff revisions are excluded.


def test_latest_monthly_and_quarterly_observation_staleness_is_fail_closed() -> None:
    quarterly = [
        _row("2025-03-31", "2025-04-30T12:00:00Z", 10.0),
        _row("2025-06-30", "2025-07-31T12:00:00Z", 20.0),
    ]
    assert select_latest_available_observation(
        quarterly, cutoff="2025-07-01T00:00:00Z", maximum_lag_months=4
    )["value"] == 10.0
    assert select_latest_available_observation(
        quarterly, cutoff="2025-08-01T00:00:00Z", maximum_lag_months=4
    )["value"] == 20.0
    assert (
        select_latest_available_observation(
            quarterly, cutoff="2025-09-01T00:00:00Z", maximum_lag_months=1
        )
        is None
    )

    monthly = [_row("2025-05-01", "2025-05-20T00:00:00Z", 1.0)]
    assert select_latest_available_observation(
        monthly, cutoff="2025-07-01T00:00:00Z", maximum_lag_months=2
    ) is not None
    assert select_latest_available_observation(
        monthly, cutoff="2025-08-01T00:00:00Z", maximum_lag_months=2
    ) is None
    assert calendar_month_lag("2025-05-01", "2025-07-01T00:00:00Z") == 2
    with pytest.raises(ValueError):
        select_latest_available_observation(
            monthly, cutoff="2025-07-01T00:00:00Z", maximum_lag_months=True
        )


def test_ttm_flows_require_twelve_consecutive_common_months_and_fresh_endpoint() -> None:
    months = [f"2024-{month:02d}" for month in range(1, 13)]
    receipts = {month: 100.0 for month in months}
    deficits = {month: -10.0 for month in months}

    selected = trailing_twelve_common_flows(
        receipts, deficits, cutoff="2025-02-01T00:00:00Z"
    )
    assert selected == {
        "endpoint_month": "2024-12",
        "receipts_ttm_usd_mn": 1200.0,
        "deficit_ttm_usd_mn": -120.0,
    }

    missing = dict(deficits)
    del missing["2024-06"]
    assert trailing_twelve_common_flows(receipts, missing, cutoff="2025-02-01T00:00:00Z") is None
    assert trailing_twelve_common_flows(
        receipts, deficits, cutoff="2025-04-01T00:00:00Z"
    ) is None


def test_component_ratio_formulas_and_signs_are_numerically_exact() -> None:
    ratios = compute_raw_component_ratios(
        interest_annual_rate_usd_bn=900.0,
        receipts_ttm_usd_mn=5_000_000.0,
        deficit_ttm_usd_mn=-1_000_000.0,
        gdp_usd_bn=30_000.0,
        debt_usd_mn=36_000_000.0,
    )
    assert ratios["interest_burden"] == pytest.approx(18.0)
    assert ratios["deficit_burden"] == pytest.approx(10.0 / 3.0)
    assert ratios["debt_burden"] == pytest.approx(120.0)

    surplus = compute_raw_component_ratios(
        interest_annual_rate_usd_bn=1.0,
        receipts_ttm_usd_mn=1000.0,
        deficit_ttm_usd_mn=1000.0,
        gdp_usd_bn=100.0,
        debt_usd_mn=1000.0,
    )
    assert surplus["deficit_burden"] < 0


def test_arithmetic_outputs_fail_closed_on_overflow() -> None:
    with pytest.raises(ValueError, match="flow sums must be finite"):
        trailing_twelve_common_flows(
            {f"2024-{month:02d}": 1e308 for month in range(1, 13)},
            {f"2024-{month:02d}": -1.0 for month in range(1, 13)},
            cutoff="2025-02-01T00:00:00Z",
        )
    with pytest.raises(ValueError, match="interest_burden must be finite"):
        compute_raw_component_ratios(
            interest_annual_rate_usd_bn=1e308,
            receipts_ttm_usd_mn=1e-300,
            deficit_ttm_usd_mn=-1.0,
            gdp_usd_bn=1.0,
            debt_usd_mn=1.0,
        )
    with pytest.raises(ValueError, match="standardized composite level must be finite"):
        standardized_composite_level({
            "interest_burden": 1e308,
            "deficit_burden": 1e308,
            "debt_burden": 1e308,
        })
    with pytest.raises(ValueError, match="fiscal stress composite change must be finite"):
        fiscal_stress_composite_change(1e308, -1e308)


@pytest.mark.parametrize(
    "overrides",
    [
        {"interest_annual_rate_usd_bn": -1.0},
        {"debt_usd_mn": -1.0},
        {"receipts_ttm_usd_mn": 0.0},
        {"gdp_usd_bn": 0.0},
        {"gdp_usd_bn": True},
        {"deficit_ttm_usd_mn": math.nan},
    ],
)
def test_component_ratios_reject_invalid_sign_type_and_finiteness(overrides) -> None:
    inputs = {
        "interest_annual_rate_usd_bn": 1.0,
        "receipts_ttm_usd_mn": 1000.0,
        "deficit_ttm_usd_mn": -100.0,
        "gdp_usd_bn": 100.0,
        "debt_usd_mn": 1000.0,
    }
    inputs.update(overrides)
    with pytest.raises(ValueError):
        compute_raw_component_ratios(**inputs)


def test_rolling_zscore_uses_exactly_120_prior_values_and_sample_sd() -> None:
    prior = list(range(1, 121))
    expected = (121.0 - statistics.mean(prior)) / statistics.stdev(prior)
    assert rolling_sample_zscore(prior, 121.0) == pytest.approx(expected)
    assert rolling_sample_zscore(prior[:-1], 121.0) is None
    assert rolling_sample_zscore([1.0] * 120, 1.0) is None
    with pytest.raises(ValueError):
        rolling_sample_zscore([1.0] * 119 + [True], 1.0)
    with pytest.raises(ValueError):
        rolling_sample_zscore(prior, math.inf)
    with pytest.raises(ValueError):
        rolling_sample_zscore(prior, 121.0, required_prior_months=True)
    with pytest.raises(ValueError):
        rolling_sample_zscore(prior[:-1], 121.0, required_prior_months=119)


def test_composite_and_change_abstain_on_any_missing_component() -> None:
    components = {"interest_burden": 1.0, "deficit_burden": 2.0, "debt_burden": 3.0}
    assert standardized_composite_level(components) == pytest.approx(2.0)
    assert fiscal_stress_composite_change(3.0, 2.0) == pytest.approx(1.0)

    assert standardized_composite_level({"interest_burden": 1.0}) is None
    missing = dict(components)
    missing["debt_burden"] = None
    assert standardized_composite_level(missing) is None
    assert fiscal_stress_composite_change(None, 2.0) is None
    assert fiscal_stress_composite_change(3.0, None) is None
    with pytest.raises(ValueError):
        standardized_composite_level({**components, "debt_burden": False})
    with pytest.raises(ValueError):
        fiscal_stress_composite_change(math.nan, 2.0)


def test_sample_limitation_and_successor_versioning_remain_explicit() -> None:
    payload = _proposal()
    limitation = payload["critical_sample_limitation"]
    assert limitation["first_jointly_limiting_alfred_vintage"] == "2015-09-11"
    assert limitation["fully_pit_unstandardized_component_history_begins_no_earlier_than"] == "2015-10"
    assert limitation["component_prior_months_required_for_first_standardized_level"] == 120
    assert limitation["prior_factor_months_required_by_stage3_prereg_v2"] == 120
    assert limitation["first_possible_standardized_composite_level_no_earlier_than_approximately"] == "2025-10"
    assert limitation["first_possible_composite_level_change_no_earlier_than_approximately"] == "2025-11"
    assert limitation["eligible_episode_selection_not_before_approximately"] == "2035-11"
    assert limitation["stage3_prereg_v2_threshold_changed_by_this_proposal"] is False
    assert limitation["sample_sufficiency_claimed"] is False
    assert payload["successor_semantic_versioning"][
        "exact_frozen_successor_required_for_implementation_or_binding_change"
    ] is True
    assert payload["preregistration"]["empirical_outcomes_inspected"] is False
    assert payload["preregistration"]["provider_data_retrieved_during_proposal"] is False
