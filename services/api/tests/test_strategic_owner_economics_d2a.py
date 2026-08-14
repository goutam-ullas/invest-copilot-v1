from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import strategic_owner_economics_d2a as d2a


def months(first: str, count: int) -> list[str]:
    return d2a._month_range(first, count)


def panel(levels: list[float] | None = None):
    values = levels or [100.0] * d2a.LEVEL_COUNT
    observations = []
    for month, value in zip(months(d2a.FIRST_LEVEL_MONTH, d2a.LEVEL_COUNT), values, strict=True):
        observations.append({
            "observation_month": month,
            "first_release": {"value": value},
            "revised": {"value": value},
        })
    return {
        "artifact": "stage4_netherlands_hicp_panel_export_v1",
        "schema_version": "1.0",
        "geography_code": "NL",
        "series_id": "prc_hicp_midx:NL:CP00",
        "first_month": d2a.FIRST_LEVEL_MONTH,
        "last_month": d2a.LAST_MONTH,
        "observation_count_per_release": d2a.LEVEL_COUNT,
        "release_types": ["first_release", "revised"],
        "observations": observations,
        "authority": {
            "real_return_research_input": True,
            "candidate_selection_authorized": False,
            "allocation_or_deployment_authorized": False,
            "orders_or_trades_authorized": False,
        },
    }


def paths(monthly: str = "0.003000000000"):
    return [
        {"completed_origin_count": d2a.RETURN_COUNT, "fund_returns": [monthly] * d2a.RETURN_COUNT}
        for _ in range(runtime.CANONICAL_VARIANT_COUNT)
    ]


def test_hicp_panel_validation_fails_closed_on_identity_coverage_and_authority():
    assert len(d2a.validate_hicp_panel(panel())["revised"]) == 129
    changed = panel()
    changed["series_id"] = "other"
    with pytest.raises(d2a.StrategicOwnerEconomicsD2AError, match="identity"):
        d2a.validate_hicp_panel(changed)
    changed = panel()
    changed["observations"][1]["observation_month"] = "2020-01"
    with pytest.raises(d2a.StrategicOwnerEconomicsD2AError, match="coverage"):
        d2a.validate_hicp_panel(changed)
    changed = panel()
    changed["authority"]["candidate_selection_authorized"] = True
    with pytest.raises(d2a.StrategicOwnerEconomicsD2AError, match="authority"):
        d2a.validate_hicp_panel(changed)


def test_real_return_math_hurdle_and_exact_window_counts():
    origins = months(d2a.FIRST_RETURN_MONTH, d2a.RETURN_COUNT)
    levels = d2a.validate_hicp_panel(panel())
    result = d2a.analyze_candidate("candidate", runtime.CANONICAL_VARIANT_IDS, origins, paths(), levels)
    expected = (1.003 ** 12) - 1
    assert result["full_period_nominal_annualized_geometric_return"]["lower"] == pytest.approx(expected)
    revised = result["release_treatments"]["revised"]
    assert revised["full_period_real_return"]["lower"] == pytest.approx(expected)
    assert revised["full_period_hurdle_excess"]["lower"] == pytest.approx(expected - 0.03)
    assert revised["full_period_hurdle_cleared_by_every_variant"] is True
    assert revised["every_rolling_84m_window_cleared_by_every_variant"] is True
    assert revised["worst_rolling_84m_window_start"] == "2015-12"
    assert revised["worst_rolling_84m_window_end"] == "2022-11"
    assert result["first_release_minus_revised_real_return_sensitivity"]["rolling_84m"] == {"lower": 0.0, "upper": 0.0}


def test_inflation_is_compounded_and_release_treatments_remain_separate():
    growth = 1.002
    inflation_levels = [100.0 * growth ** index for index in range(d2a.LEVEL_COUNT)]
    hicp = panel(inflation_levels)
    for row in hicp["observations"]:
        row["first_release"]["value"] *= 1.0001 ** months(d2a.FIRST_LEVEL_MONTH, d2a.LEVEL_COUNT).index(row["observation_month"])
    result = d2a.analyze_candidate(
        "candidate", runtime.CANONICAL_VARIANT_IDS,
        months(d2a.FIRST_RETURN_MONTH, d2a.RETURN_COUNT), paths("0.005000000000"),
        d2a.validate_hicp_panel(hicp),
    )
    revised = result["release_treatments"]["revised"]["full_period_real_return"]["lower"]
    first = result["release_treatments"]["first_release"]["full_period_real_return"]["lower"]
    assert revised == pytest.approx(((1.005 / growth) ** 12) - 1)
    assert first < revised
    assert result["first_release_minus_revised_real_return_sensitivity"]["full_period"]["upper"] < 0


def test_invalid_paths_and_nonfinite_values_fail_closed():
    origins = months(d2a.FIRST_RETURN_MONTH, d2a.RETURN_COUNT)
    levels = d2a.validate_hicp_panel(panel())
    incomplete = paths()
    incomplete[0]["completed_origin_count"] -= 1
    with pytest.raises(d2a.StrategicOwnerEconomicsD2AError, match="incomplete"):
        d2a.analyze_candidate("candidate", runtime.CANONICAL_VARIANT_IDS, origins, incomplete, levels)
    invalid = paths()
    invalid[0]["fund_returns"][0] = "NaN"
    with pytest.raises(d2a.StrategicOwnerEconomicsD2AError, match="value"):
        d2a.analyze_candidate("candidate", runtime.CANONICAL_VARIANT_IDS, origins, invalid, levels)


def test_build_preserves_universe_and_closed_authority(monkeypatch):
    monkeypatch.setattr(d2a.ledger_api, "validate_ledger", lambda _ledger: None)
    monkeypatch.setattr(d2a.ledger_api, "ORIGINS", tuple(months("2012-09", 167)))
    monkeypatch.setattr(d2a.ledger_api, "CANDIDATE_IDS", tuple(f"candidate_{index}" for index in range(10)))
    complete = []
    for candidate_index in range(10):
        for _ in runtime.CANONICAL_VARIANT_IDS:
            count = 100 if candidate_index == 9 else 167
            complete.append({"completed_origin_count": count, "fund_returns": ["0.003000000000"] * count})
    ledger = SimpleNamespace(path_records=tuple(complete))
    result = d2a.build_owner_economics(ledger, panel())
    assert len(result["candidate_results"]) == 9
    assert result["ineligible_candidates"] == [{"candidate_id": "candidate_9", "reason": "incomplete_variant_paths"}]
    assert result["variant_window_count_per_candidate"] == 6075
    assert result["portfolio_authority"] == "none"
    assert "no_ranking_selection_or_frontier_recomputation" in result["limitations"]
