from __future__ import annotations

import pytest

from app.fund_policy import d4g_global_feasibility as d4g
from scripts import run_d4g_stage0_feasibility as runner


ISOS = ("USA", "JPN", "GBR", "NLD", "AUS", "BEL", "CHE", "DNK", "FRA")


def _rows(*, missing_event: bool = False, first_year: int = 1870, extra_missing_years=()):
    anchors = {"USA": 1.0, "JPN": 380.0, "GBR": 0.4177632954913997, "NLD": 3.596999999}
    rows = []
    for iso in ISOS:
        for year in range(first_year, 1971):
            missing = iso == "BEL" and ((missing_event and year == 1940) or year in extra_missing_years)
            rows.append({
                "iso": iso,
                "country": iso,
                "year": year,
                "xrusd": anchors.get(iso, 2.0) if year == 1970 else (1.0 if iso == "USA" else 2.0),
                "cpi": 100.0 + year - 1870,
                "eq_tr": None if missing else 0.05,
                "bond_tr": 0.02,
                "bill_rate": 0.01,
            })
    return rows


def test_full_feasibility_without_attrition():
    result = d4g.assess(_rows())
    assert result["status"] == "FEASIBLE"
    assert result["exchange_rate_semantics"]["anchors_pass"] is True
    assert result["lagged_investability"]["selected_then_missing_event_count"] == 0


def test_attrition_forces_bounded_successor():
    result = d4g.assess(_rows(missing_event=True))
    assert result["status"] == "FEASIBLE_WITH_BOUNDED_PERIOD_AND_ATTRITION_SENSITIVITY"
    assert result["lagged_investability"]["selected_then_missing_events"] == [{"iso": "BEL", "year": 1940, "missing_fields": ["eq_tr"]}]
    assert result["lagged_investability"]["longest_clean_minimum_8_country_segment"] == {"first_year": 1871, "last_year": 1939, "year_count": 69}


def test_anchor_failure_fails_closed():
    rows = _rows()
    next(row for row in rows if row["iso"] == "JPN" and row["year"] == 1970)["xrusd"] = 379.0
    assert d4g.assess(rows)["status"] == "NOT_FEASIBLE"


def test_duplicate_and_schema_fail_closed():
    rows = _rows()
    with pytest.raises(d4g.D4GFeasibilityError, match="duplicate"):
        d4g.assess([*rows, rows[0]])
    bad = dict(rows[0])
    bad["extra"] = 1
    with pytest.raises(d4g.D4GFeasibilityError, match="fields"):
        d4g.assess([bad])


def test_no_outcome_or_investment_authority():
    result = d4g.assess(_rows(missing_event=True))
    assert set(result["authority"].values()) == {False}
    assert "points" not in result and "returns" not in result


def test_exact_availability_and_clean_segment_boundaries():
    assert d4g.assess(_rows())["cross_section"]["threshold_coverage"]["8"]["longest_consecutive_run"]["year_count"] == 100
    assert d4g.assess(_rows(first_year=1871))["status"] == "NOT_FEASIBLE"
    exactly_fifty = d4g.assess(_rows(extra_missing_years=(1921,)))
    assert exactly_fifty["lagged_investability"]["longest_clean_minimum_8_country_segment"]["year_count"] == 50
    assert exactly_fifty["status"] == "FEASIBLE_WITH_BOUNDED_PERIOD_AND_ATTRITION_SENSITIVITY"
    below_fifty = d4g.assess(_rows(extra_missing_years=(1920, 1969)))
    assert below_fifty["lagged_investability"]["longest_clean_minimum_8_country_segment"]["year_count"] == 49
    assert below_fifty["status"] == "NOT_FEASIBLE"


def test_memo_branches_follow_computed_status():
    feasible = d4g.assess(_rows())
    bounded = d4g.assess(_rows(missing_event=True))
    failed = d4g.assess(_rows(first_year=1871))
    feasible_memo = runner._memo(feasible, "a" * 64)
    bounded_memo = runner._memo(bounded, "b" * 64)
    failed_memo = runner._memo(failed, "c" * 64)
    assert "passes the frozen full-history" in feasible_memo
    assert "not an unqualified full-history" in bounded_memo
    assert "Stage 1 is blocked" in failed_memo
    assert "Stage 1 may" not in failed_memo


def test_dutch_numeraire_disappearance_is_diagnosed():
    rows = _rows()
    next(row for row in rows if row["iso"] == "NLD" and row["year"] == 1940)["cpi"] = None
    result = d4g.assess(rows)
    current_events = [event for event in result["lagged_investability"]["selected_then_missing_events"] if event["year"] == 1940]
    prior_events = [event for event in result["lagged_investability"]["selected_then_missing_events"] if event["year"] == 1941]
    assert len(current_events) == len(ISOS)
    assert len(prior_events) == len(ISOS)
    assert all("NLD_xrusd_or_cpi" in event["missing_fields"] for event in current_events)
    assert all("NLD_prior_xrusd_or_cpi" in event["missing_fields"] for event in prior_events)
    assert result["status"] == "NOT_FEASIBLE"
