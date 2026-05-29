"""WS2 — sell-side analysts must CO-AUTHOR the scenarios.

`_handle_propose_scenarios` runs a triad-level rule (gated by
LA_SCENARIO_REQUIRE_SELLSIDE, default on): across bear/base/bull at least one
scenario must cite a sell-side analyst signal (estimate revision, rating
change, dispersion, beat rate) — not merely the consensus price target.

These tests only assert presence/absence of that specific error string; the
incomplete bundles below also trip other validators, which is irrelevant here.
"""
from __future__ import annotations

from app.engines.analyst_tools import _handle_propose_scenarios

_SS_ERR = "must cite a SELL-SIDE ANALYST signal"


def _bundle(cites):
    return {"evidence_citations": list(cites)}


def _run(params):
    run_overrides: dict = {}
    return _handle_propose_scenarios(
        params, run_overrides=run_overrides, symbol="AAPL", region="us"
    )


def test_rejects_when_no_analyst_citation(monkeypatch):
    monkeypatch.setenv("LA_SCENARIO_REQUIRE_SELLSIDE", "1")
    params = {
        "bear": _bundle(["10-K risk factor: supply concentration"]),
        "base": _bundle(["Installed base of 2.2B active devices"]),
        "bull": _bundle(["Services gross margin expansion in MD&A"]),
    }
    out = _run(params)
    errs = out.get("errors") or []
    assert any(_SS_ERR in e for e in errs), f"sell-side rule should fire; got {errs!r}"


def test_passes_when_one_scenario_cites_analyst_revision(monkeypatch):
    monkeypatch.setenv("LA_SCENARIO_REQUIRE_SELLSIDE", "1")
    params = {
        "bear": _bundle(["10-K risk factor: supply concentration"]),
        "base": _bundle([
            "Sell-side estimate revisions turned positive over the last 90d; "
            "two upgrades this quarter",
        ]),
        "bull": _bundle(["Services gross margin expansion in MD&A"]),
    }
    out = _run(params)
    errs = out.get("errors") or []
    assert not any(_SS_ERR in e for e in errs), f"sell-side rule should not fire; got {errs!r}"


def test_disabled_flag_skips_rule(monkeypatch):
    monkeypatch.setenv("LA_SCENARIO_REQUIRE_SELLSIDE", "0")
    params = {
        "bear": _bundle(["10-K risk factor only"]),
        "base": _bundle(["filing-derived base point"]),
        "bull": _bundle(["filing-derived bull point"]),
    }
    out = _run(params)
    errs = out.get("errors") or []
    assert not any(_SS_ERR in e for e in errs)
