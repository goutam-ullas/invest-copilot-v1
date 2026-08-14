from __future__ import annotations

import pytest
from types import SimpleNamespace

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import strategic_owner_economics_d2a as d2a
from app.fund_policy import strategic_owner_economics_d2c as d2c


def contexts():
    tax = {"artifact": "provisional_nl_box3_tax_reserve", "assessment_year": 2026, "valuation_date": "2026-01-01", "calculation": {"mandate_nav_eur": 259270.17, "provisional_reserve_eur": 3036.01}, "controls": {"tax_payment_source": "outside_mandate", "reserve_retained_within_mandate": True}}
    deploy = {"artifact": "stage_1_deployable_capital_calculation", "calculation": {"reconciled_net_broker_nav_eur": 307432.30, "deployable_capital_eur": 304396.29, "less_tax_reserve_eur": 3036.01}}
    signed = {"artifact": "stage_1_signed_completion_envelope", "status": "passed_owner_signed", "deployable_capital": {"amount": 304396.29}}
    acceptance = {"decision": "accepted_for_stage2_provisional_research_measurement", "accepted_scope": {"after_tax_candidate_ranking": False}, "accepted_measurement_evidence": {"provisional_reserve_eur": 3036.01}}
    return tax, deploy, signed, acceptance


def test_context_reconciles_dated_navs_without_tax_double_counting():
    result = d2c.validate_context(*contexts())
    assert result["reserve_fraction"] == pytest.approx(0.00987537744082193)
    assert result["deployable_fraction"] + result["reserve_fraction"] == pytest.approx(1.0)
    assert result["tax_fraction_of_tax_valuation_nav"] == pytest.approx(3036.01 / 259270.17)
    broken = list(contexts())
    broken[1]["calculation"]["deployable_capital_eur"] = 1
    with pytest.raises(d2c.StrategicOwnerEconomicsD2CError, match="amount"):
        d2c.validate_context(*broken)


def test_reserve_sensitivity_applies_to_every_candidate_and_can_be_benefit():
    months = d2a._month_range(d2a.FIRST_RETURN_MONTH, d2a.RETURN_COUNT)
    paths = [{"completed_origin_count": 128, "fund_returns": ["0.005000000000"] * 128} for _ in runtime.CANONICAL_VARIANT_IDS]
    q = float(d2c.RESERVE / d2c.MANDATE_NAV)
    result = d2c.analyze_candidate("candidate", paths, months, [0.001] * 128, 1 - q, q)
    assert result["reserve_binds_every_variant"] is True
    assert result["reserve_opportunity_cost_full_period"]["lower"] > 0
    benefit = d2c.analyze_candidate("candidate", paths, months, [0.01] * 128, 1 - q, q)
    assert benefit["reserve_opportunity_cost_full_period"]["upper"] < 0


def test_incomplete_path_fails_closed():
    months = d2a._month_range(d2a.FIRST_RETURN_MONTH, d2a.RETURN_COUNT)
    paths = [{"completed_origin_count": 128, "fund_returns": ["0.0"] * 128} for _ in runtime.CANONICAL_VARIANT_IDS]
    paths[0]["completed_origin_count"] = 127
    with pytest.raises(d2c.StrategicOwnerEconomicsD2CError, match="incomplete"):
        d2c.analyze_candidate("candidate", paths, months, [0.0] * 128, 0.99, 0.01)


def test_top_level_build_preserves_universe_counts_limits_and_authority(monkeypatch):
    monkeypatch.setattr(d2c.ledger_api, "validate_ledger", lambda ledger: None)
    monkeypatch.setattr(d2c.ledger_api, "ORIGINS", tuple(d2a._month_range("2012-09", 167)))
    monkeypatch.setattr(d2c.ledger_api, "CANDIDATE_IDS", tuple(f"candidate_{index}" for index in range(10)))
    monkeypatch.setattr(d2c.d2b, "build_monthly_cash_returns", lambda _e, _s: (d2a._month_range(d2a.FIRST_RETURN_MONTH, 128), [0.001] * 128))
    records = []
    for candidate_index in range(10):
        for _variant in runtime.CANONICAL_VARIANT_IDS:
            count = 100 if candidate_index == 9 else 167
            records.append({"completed_origin_count": count, "fund_returns": ["0.005000000000"] * count})
    result = d2c.build_owner_economics(SimpleNamespace(path_records=tuple(records)), b"e", b"s", *contexts())
    assert len(result["candidate_results"]) == 9
    assert result["ineligible_candidates"] == [{"candidate_id": "candidate_9", "reason": "incomplete_variant_paths"}]
    assert result["period"]["month_count"] == 128
    assert result["rolling_window_count_per_variant"] == 45
    assert result["variant_window_count_per_candidate"] == 6075
    assert result["owner_tax_context"]["tax_deducted_from_candidate_returns"] is False
    assert result["portfolio_authority"] == "none"
    assert "no_after_tax_candidate_return_ranking_selection_or_frontier_recomputation" in result["limitations"]
