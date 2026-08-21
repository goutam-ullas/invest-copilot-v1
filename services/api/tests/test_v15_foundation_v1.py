from copy import deepcopy

import pytest

from app.fund_policy.v15_foundation_v1 import (
    ORIGINS,
    assess_origins,
    choose_robust_candidate,
    stage_weights,
    validate_candidates,
    validate_no_authority,
    validate_product_sources,
)


def origin_rows():
    return [
        {
            "origin": origin,
            "macro_vintage": "EXACT_PIT",
            "equity_starting_conditions_vintage": "EXACT_PIT",
            "rates_and_inflation_vintage": "EXACT_PIT",
            "six_sleeve_successor_outcomes": "EXACT_PIT",
        }
        for origin in ORIGINS
    ]


def candidate():
    return {
        "candidate_id": "eur_ig_credit",
        "family": "credit",
        "role": "return_and_diversification",
        "economic_exposure": "investment_grade_credit_spread_and_duration",
        "base_overlap": "nominal_duration_plus_new_credit_spread",
        "local_evidence": "none",
        "data_readiness": "partial",
        "vehicle_readiness": "class_available_exact_product_pending",
        "disposition": "ADVANCE_CHEAP_RESEARCH",
        "next_test": "spread_default_duration_decomposition",
        "blockers": ["pit_spread_history"],
    }


def test_origin_assessment_requires_every_exact_field():
    rows = origin_rows()
    assert assess_origins(rows)["ready_origin_count"] == 5
    rows[2]["equity_starting_conditions_vintage"] = "MISSING"
    assert assess_origins(rows)["ready_origin_count"] == 4


def test_origin_order_fails_closed():
    rows = origin_rows()
    rows.reverse()
    with pytest.raises(ValueError, match="origins"):
        assess_origins(rows)


def test_candidate_schema_and_disposition_are_strict():
    counts = validate_candidates([candidate()])
    assert counts["ADVANCE_CHEAP_RESEARCH"] == 1
    broken = deepcopy(candidate())
    broken["disposition"] = "ADMIT"
    with pytest.raises(ValueError, match="disposition"):
        validate_candidates([broken])


def test_authority_must_be_empty():
    authority = {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False}
    validate_no_authority(authority)
    authority["allocation"] = True
    with pytest.raises(ValueError, match="authority"):
        validate_no_authority(authority)


def test_robust_candidate_must_improve_every_view_at_matched_risk():
    anchor = {"equity": .5, "bonds": .5}
    covariance = [[.04, 0], [0, .01]]
    candidates = [
        {"equity": .51, "bonds": .49},
        {"equity": .49, "bonds": .51},
    ]
    conflicting = [{"equity": .10, "bonds": .02}, {"equity": -.10, "bonds": .04}]
    result = choose_robust_candidate(anchor, candidates, conflicting, covariance)
    assert result["status"] == "ABSTAIN_NO_ROBUST_IMPROVEMENT"
    supportive = [{"equity": .10, "bonds": .02}, {"equity": .06, "bonds": .02}]
    result = choose_robust_candidate(anchor, candidates, supportive, covariance)
    assert result["status"] == "ROBUST_CANDIDATE_IDENTIFIED"
    assert result["best_candidate"]["candidate_index"] == 0


def test_unmatched_risk_abstains_and_staging_is_bounded():
    anchor = {"equity": .5, "bonds": .5}
    result = choose_robust_candidate(
        anchor,
        [{"equity": .8, "bonds": .2}],
        [{"equity": .1, "bonds": .02}],
        [[.04, 0], [0, .01]],
    )
    assert result["status"] == "ABSTAIN_NO_MATCHED_RISK_CANDIDATE"
    assert stage_weights(anchor, {"equity": .6, "bonds": .4}) == {"equity": .525, "bonds": .475}


def test_product_source_validation_does_not_permit_admission():
    product = {
        "candidate_id": "sovereign_duration_buckets",
        "product_name": "Example",
        "isin": "IE00B3VTMJ91",
        "source_url": "https://example.test/product",
        "source_grade": "OFFICIAL_PRODUCT_PAGE",
        "share_class_currency": "EUR",
        "ucits": True,
        "economic_role": "short_eur_sovereign_duration",
        "established_facts": ["identity"],
        "unresolved_checks": ["total_return_history"],
        "research_status": "EXPRESSION_EXISTS_NOT_ADMITTED",
    }
    assert validate_product_sources([product])["OFFICIAL_PRODUCT_PAGE"] == 1
    admitted = deepcopy(product)
    admitted["research_status"] = "ADMITTED"
    with pytest.raises(ValueError, match="unsupported admission"):
        validate_product_sources([admitted])
