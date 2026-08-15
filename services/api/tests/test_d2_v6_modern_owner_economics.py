from __future__ import annotations

import pytest

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import strategic_owner_economics_d2a as d2a
from app.fund_policy import v6_modern_seven_point as shared


POINT_IDS = shared.POINT_IDS
ORIGINS = shared.ORIGINS


from app.fund_policy import d2_v6_modern_owner_economics as subject  # noqa: E402


def hicp_panel(revised_growth: float = 1.0, first_growth: float = 1.0) -> dict:
    observations = []
    for index, month in enumerate(d2a._month_range("2015-11", 129)):
        observations.append({
            "observation_month": month,
            "revised": {"value": 100.0 * revised_growth ** index},
            "first_release": {"value": 100.0 * first_growth ** index},
        })
    return {
        "artifact": "stage4_netherlands_hicp_panel_export_v1",
        "schema_version": "1.0",
        "geography_code": "NL",
        "series_id": "prc_hicp_midx:NL:CP00",
        "first_month": "2015-11",
        "last_month": "2026-07",
        "observation_count_per_release": 129,
        "release_types": ["first_release", "revised"],
        "observations": observations,
        "authority": {
            "real_return_research_input": True,
            "candidate_selection_authorized": False,
            "allocation_or_deployment_authorized": False,
            "orders_or_trades_authorized": False,
        },
    }


def contexts() -> tuple[dict, dict, dict, dict]:
    tax = {
        "artifact": "provisional_nl_box3_tax_reserve",
        "assessment_year": 2026,
        "valuation_date": "2026-01-01",
        "calculation": {"mandate_nav_eur": 259270.17, "provisional_reserve_eur": 3036.01},
        "controls": {"tax_payment_source": "outside_mandate", "reserve_retained_within_mandate": True},
    }
    deployable = {
        "artifact": "stage_1_deployable_capital_calculation",
        "calculation": {
            "reconciled_net_broker_nav_eur": 307432.30,
            "deployable_capital_eur": 304396.29,
            "less_tax_reserve_eur": 3036.01,
        },
    }
    signed = {
        "artifact": "stage_1_signed_completion_envelope",
        "status": "passed_owner_signed",
        "deployable_capital": {"amount": 304396.29},
    }
    acceptance = {
        "decision": "accepted_for_stage2_provisional_research_measurement",
        "accepted_scope": {"after_tax_candidate_ranking": False},
        "accepted_measurement_evidence": {"provisional_reserve_eur": 3036.01},
    }
    return tax, deployable, signed, acceptance


def ledger(point_returns: tuple[float, ...] | None = None):
    returns = point_returns or tuple(0.001 + index * 0.0002 for index in range(7))
    records = []
    for point_id, point_return in zip(POINT_IDS, returns, strict=True):
        weights = [runtime.canonical_decimal_12(value) for value in shared.POINT_WEIGHTS[point_id]]
        for variant in runtime.CANONICAL_VARIANT_IDS:
            records.append({
                "completed_origin_count": len(ORIGINS),
                "failure_origin": None,
                "failure_reason": None,
                "fund_returns": [f"{point_return:.12f}"] * len(ORIGINS),
                "point_id": point_id,
                "target_weights": [weights] * len(ORIGINS),
                "trading_costs": ["0.000000000000"] * len(ORIGINS),
                "turnovers": ["0.000000000000"] * len(ORIGINS),
                "variant_id": variant,
            })
    return shared.V6ModernLedger(
        manifest={
            "artifact": "v6_modern_seven_point_ledger",
            "candidate_ids": list(POINT_IDS),
            "expected_path_records": shared.EXPECTED_PATH_RECORDS,
            "input_hashes": {
                "lineage_sha256": runtime.PRIVATE_LINEAGE_SHA256,
                "panel_sha256": runtime.PRIVATE_PANEL_SHA256,
            },
            "origins": list(ORIGINS),
            "schema_version": "1.0",
            "sleeve_order": list(runtime.POLICY_SLEEVES),
            "variant_ids": list(runtime.CANONICAL_VARIANT_IDS),
            "weight_fractions": {
                "R04": ["2/13", "12/65", "6/65", "4/65", "2/65", "31/65"],
                "R06": ["3/13", "18/65", "9/65", "6/65", "3/65", "14/65"],
                "R08": ["23/60", "7/30", "7/60", "1/10", "1/20", "7/60"],
                "R10": ["119/220", "39/220", "17/220", "17/220", "1/20", "17/220"],
                "R12": ["27/40", "17/120", "1/24", "1/20", "1/24", "1/20"],
                "R14": ["31/40", "13/120", "1/120", "1/20", "1/120", "1/20"],
                "R16": ["13/15", "1/15", "0/1", "1/30", "0/1", "1/30"],
            },
        },
        path_records=tuple(records),
    )


def patch_cash_and_context(monkeypatch, cash: float = 0.0001) -> None:
    monkeypatch.setattr(
        subject.d2b,
        "build_monthly_cash_returns",
        lambda _eonia, _estr: (d2a._month_range("2015-12", 128), [cash] * 128),
    )


def test_linear_summaries_drawdown_and_underwater_conventions():
    summary = subject.numeric_summary([4.0, 1.0, 3.0, 2.0])
    assert summary == {
        "count": 4,
        "minimum": 1.0,
        "p25": 1.75,
        "median": 2.5,
        "p75": 3.25,
        "maximum": 4.0,
    }
    drawdown, underwater = subject.drawdown_magnitude_and_underwater_months([0.10, -0.20, 0.05, 0.20])
    assert drawdown == pytest.approx(0.20)
    assert underwater == 2


def test_adjacent_regret_uses_two_levels_release_treatments_and_exact_tie_rule():
    months = d2a._month_range("2015-12", 128)
    low = [[0.001] * 128, [0.001] * 128]
    high = [[0.001] * 128, [0.001] * 128]
    levels = d2a.validate_hicp_panel(hicp_panel(first_growth=1.0001))
    result = subject.calculate_adjacent_regret(low, high, levels, [0.0002] * 128, ["v0", "v1"], months)

    revised = result["release_treatments"]["revised"]
    assert revised["wealth_difference_per_100"]["variant_count"] == 2
    assert revised["wealth_difference_per_100"]["observations_per_variant"] == 9
    assert revised["tie"]["descriptive_total_share"] == 1.0
    assert revised["underperformance"]["descriptive_total_share"] == 0.0
    assert revised["global_worst_wealth_observation"] == {
        "wealth_difference_per_100": 0.0,
        "variant_id": "v0",
        "window_start": "2015-12",
        "window_end": "2025-11",
    }
    assert "drawdown_magnitude_difference" in revised
    assert "drawdown_magnitude_difference" not in result["release_treatments"]["first_release"]
    assert result["maintained_weight_reserve_sensitivity"]["revised"]["tie"]["descriptive_total_share"] == 1.0


def test_adjacent_regret_exact_wealth_break_even_sign_and_reserve_formula():
    months = d2a._month_range("2015-12", 128)
    low = [[0.001] * 128]
    high = [[0.002] * 128]
    levels = d2a.validate_hicp_panel(hicp_panel())
    cash = [0.0005] * 128
    result = subject.calculate_adjacent_regret(low, high, levels, cash, ["v0"], months)
    revised = result["release_treatments"]["revised"]
    expected_difference = 100.0 * ((1.002 ** 120) - (1.001 ** 120))
    expected_break_even = ((1.001 ** 120) / (1.002 ** 120)) ** 0.1 - 1.0
    assert revised["wealth_difference_per_100"]["across_variant_statistics"]["minimum"]["minimum"] == pytest.approx(expected_difference)
    assert revised["break_even_annual_premium"]["across_variant_statistics"]["minimum"]["minimum"] == pytest.approx(expected_break_even)
    assert revised["underperformance"]["descriptive_total_share"] == 0.0

    reserve = result["maintained_weight_reserve_sensitivity"]["revised"]
    low_month = subject.DEPLOYABLE_FRACTION * 0.001 + subject.RESERVE_FRACTION * 0.0005
    high_month = subject.DEPLOYABLE_FRACTION * 0.002 + subject.RESERVE_FRACTION * 0.0005
    expected_reserve = 100.0 * ((1.0 + high_month) ** 120 - (1.0 + low_month) ** 120)
    assert reserve["wealth_difference_per_100"]["across_variant_statistics"]["minimum"]["minimum"] == pytest.approx(expected_reserve)


def test_build_reports_exact_horizons_cash_hicp_reserve_and_closed_authority(monkeypatch):
    patch_cash_and_context(monkeypatch, cash=0.0001)
    result = subject.build_owner_economics(ledger(), hicp_panel(first_growth=1.0001), b"eonia", b"estr", *contexts())

    assert result["point_order"] == list(POINT_IDS)
    assert result["adjacent_pair_order"] == [f"{low}__{high}" for low, high in zip(POINT_IDS, POINT_IDS[1:])]
    assert result["horizons"] == {
        "full_period": {"months": 128, "window_count_per_variant": 1},
        "rolling_84m": {"months": 84, "window_count_per_variant": 45},
        "rolling_120m": {"months": 120, "window_count_per_variant": 9},
    }
    r04 = result["point_results"][0]
    assert r04["status"] == "AVAILABLE"
    assert r04["annualized_nominal_return"]["rolling_120m"]["observations_per_variant"] == 9
    assert r04["cash_plus_2_5_additive_percentage_points"]["d4_multiplicative_bill_comparison_reconciled"] is False
    revised = r04["release_treatments"]["revised"]["annualized_real_return"]["full_period"]["median"]
    first = r04["release_treatments"]["first_release"]["annualized_real_return"]["full_period"]["median"]
    assert first < revised
    assert r04["maintained_weight_reserve_opportunity_cost"]["full_period"]["median"] > 0
    assert result["owner_tax_context"]["tax_deducted_from_returns"] is False
    assert result["owner_tax_context"]["pairwise_tax_regret_eur"] == 0.0
    assert result["portfolio_authority"] == "none"
    assert result["allocation_authorized"] is False
    assert result["trades_authorized"] is False


def test_incomplete_path_keeps_every_point_and_pair_visible_without_survivor_result(monkeypatch):
    patch_cash_and_context(monkeypatch)
    broken = ledger()
    records = list(broken.path_records)
    first_r08 = 2 * runtime.CANONICAL_VARIANT_COUNT
    row = records[first_r08]
    records[first_r08] = {
        **row,
        "completed_origin_count": len(ORIGINS) - 1,
        "failure_origin": ORIGINS[-1],
        "failure_reason": "static_per_rebalance_turnover_breach",
        "fund_returns": row["fund_returns"][:-1],
        "target_weights": row["target_weights"][:-1],
        "trading_costs": row["trading_costs"][:-1],
        "turnovers": row["turnovers"][:-1],
    }
    broken = shared.V6ModernLedger(broken.manifest, tuple(records))

    result = subject.build_owner_economics(broken, hicp_panel(), b"eonia", b"estr", *contexts())
    assert len(result["point_results"]) == 7
    assert len(result["adjacent_regret_120m"]) == 6
    r08 = result["point_results"][2]
    assert r08["status"] == "UNAVAILABLE_INCOMPLETE_PATHS"
    assert r08["survivor_only_result_published"] is False
    pair_status = {row["pair_id"]: row["status"] for row in result["adjacent_regret_120m"]}
    assert pair_status["R06__R08"] == "UNAVAILABLE_INCOMPLETE_PATHS"
    assert pair_status["R08__R10"] == "UNAVAILABLE_INCOMPLETE_PATHS"
    assert pair_status["R10__R12"] == "AVAILABLE"


def test_invalid_complete_path_fails_closed(monkeypatch):
    patch_cash_and_context(monkeypatch)
    broken = ledger()
    records = list(broken.path_records)
    records[0] = {**records[0], "fund_returns": list(records[0]["fund_returns"])}
    records[0]["fund_returns"][10] = "NaN"
    broken = shared.V6ModernLedger(broken.manifest, tuple(records))
    with pytest.raises(ValueError, match="numeric text|fund return"):
        subject.build_owner_economics(broken, hicp_panel(), b"eonia", b"estr", *contexts())
