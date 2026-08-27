"""finalize_report takes its numbers from the recording, not the agent's echo.

Three consecutive MSFT runs failed reconciliation on transcription:

    run 1  quality_narrative missing, 3.9% price drift
    run 2  quality_narrative missing x2, 5.3% / 2.0% drift        -> force-accepted
    run 3  16.4% / 16.0% / 10.8% drift, then per_scenario_assumptions
           missing entirely                                       -> force-accepted

Run 3 persisted with NO assumptions at all, so the forecast ledger gained
nothing from a $4.50 run. Removing one required field (run 2 -> run 3) only
moved the failure to the next field, because the constraint is the size of the
object being transcribed rather than any field in it.

`propose_scenarios` and `run_scenario_valuation` already store every one of
those numbers in run_overrides. So the engine reads its own record and the agent
supplies only what the engine cannot: prose and judgement.
"""
from __future__ import annotations

import pytest

from app.engines.analyst_tools import _backfill_numerics_from_run

RUN = {
    "scenario_bear": {"growth_cagr": 0.09, "margin_y5": 0.515, "catalyst": "x"},
    "scenario_base": {"growth_cagr": 0.14, "margin_y5": 0.555, "catalyst": "y"},
    "scenario_bull": {"growth_cagr": 0.185, "margin_y5": 0.585, "catalyst": "z"},
    "scenario_valuation_bear": {"blended_price": 328.96, "dcf_price": 300.0,
                                "forward_pe_price": 350.0},
    "scenario_valuation_base": {"blended_price": 452.23, "dcf_price": 410.0,
                                "forward_pe_price": 490.0},
    "scenario_valuation_bull": {"blended_price": 613.69, "dcf_price": 580.0,
                                "forward_pe_price": 640.0},
}


def test_the_agent_omitting_assumptions_no_longer_loses_them():
    """Run 3's actual failure: the field was absent and the run persisted empty."""
    out = _backfill_numerics_from_run({"thesis": "..."}, RUN)
    assert out["per_scenario_assumptions"]["base"]["growth_cagr"] == 0.14
    assert set(out["per_scenario_assumptions"]) == {"bear", "base", "bull"}


def test_a_drifted_echo_is_replaced_by_the_recording():
    """Run 3 echoed 524.57 against a recorded 452.23 — a 16% drift that burned
    a retry. The recording wins; the drift becomes telemetry."""
    out = _backfill_numerics_from_run(
        {"per_scenario_blended_prices": {"bear": 382.89, "base": 524.57, "bull": 680.26}}, RUN)
    assert out["per_scenario_blended_prices"]["base"] == 452.23
    assert out["_agent_echo_drift"]["blended_base"] == pytest.approx(0.16, abs=0.01)


def test_targets_follow_the_recorded_prices():
    """target_* can no longer disagree with what the tools recorded, because
    both come from the same recording.

    They now follow the PRIMARY METHOD's prices rather than the blend. The
    blend averaged DCF + Forward P/E + consensus + peer on constants with no
    stated basis, and measured roughly three times the error of the components
    it averaged. See `_pick_primary_method`.
    """
    out = _backfill_numerics_from_run({"target_base": 999.0}, RUN)
    assert out["target_low"] == 300.0        # the DCF's bear, not the blend's
    assert out["target_base"] == 410.0
    assert out["target_high"] == 580.0
    assert out["triad_source"] == "single_method:dcf"
    # and the blend is still recorded, just not reported as the valuation
    assert out["per_scenario_blended_prices"]["base"] == 452.23


def test_per_method_prices_come_from_the_recording_too():
    out = _backfill_numerics_from_run({}, RUN)
    assert out["per_scenario_method_prices"]["base"]["dcf"] == 410.0
    assert out["per_scenario_method_prices"]["bull"]["forward_pe"] == 640.0


def test_no_drift_recorded_when_the_echo_agreed():
    out = _backfill_numerics_from_run(
        {"per_scenario_blended_prices": {"bear": 328.96, "base": 452.23, "bull": 613.69}}, RUN)
    assert "_agent_echo_drift" not in out or "blended_base" not in out["_agent_echo_drift"]


def test_prose_is_untouched():
    """The agent still owns everything the engine cannot compute."""
    p = {"thesis": "T", "quality_narrative": "Q", "variant_perception": "V",
         "conviction_score": 55}
    out = _backfill_numerics_from_run(p, RUN)
    for k, v in p.items():
        assert out[k] == v


def test_an_empty_pipeline_leaves_params_alone():
    """Nothing recorded means nothing to backfill — the pipeline-stage checks
    catch that separately, and they should still be able to."""
    p = {"thesis": "T"}
    assert _backfill_numerics_from_run(p, {}) == p
    assert _backfill_numerics_from_run(p, None) == p


def test_f12_stands_down_when_backfill_is_on():
    """Comparing a backfilled value to the recording it came from would compare
    a value to itself. F12's guarantee is met by construction instead."""
    from app.engines.analyst_tools import _echo_vs_recorded_errors, LA_BACKFILL_NUMERICS
    assert LA_BACKFILL_NUMERICS, "default should be on"
    assert _echo_vs_recorded_errors(
        {"per_scenario_blended_prices": {"base": 1.0}}, RUN) == []


def test_the_handler_backfills_before_it_validates():
    import inspect
    from app.engines import analyst_tools
    src = inspect.getsource(analyst_tools._handle_finalize_report)
    i, j = src.find("_backfill_numerics_from_run"), src.find("_validate_narrative_drivers")
    assert 0 < i < j, "backfill must run before validation, or validation sees the echo"
