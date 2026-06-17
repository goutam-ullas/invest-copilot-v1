# tests/test_compare_symbols.py
"""Regression tests for the compare_symbols fan-out wiring.

Guards the three defects that made the LLY-vs-NVO comparison show "no data"
(fixed in commit 7e8c2b83, which shipped without a test):

  1. `_peer_comparison` imported `fetch_comps_analysis` from comps_engine
     (renamed to `fetch_comps`) → ImportError on every call.
  2. the compare valuation/momentum cells read fields valuation_deep_dive
     never returns (frontend; not covered here).
  3. the dimension→tool plan: valuation/momentum must map to
     valuation_deep_dive, quality/risk to forensic_check, and the dead
     peer_comparison call must NOT be in the fan-out; a tool shared across
     dimensions must be called once per symbol (deduped).
"""
from __future__ import annotations

import app.engines.copilot_tools as ct
from app.engines.copilot_tools import _compare_symbols


def test_compare_requires_two_distinct_symbols():
    assert "error" in _compare_symbols({"symbols": ["LLY"]})
    assert "error" in _compare_symbols({"symbols": ["LLY", "LLY"]})  # dedupes to 1


def test_compare_fans_out_correct_tools_and_drops_peer_comparison(monkeypatch):
    calls: list[tuple] = []

    def fake_run_tool(name, params, user_id=None):
        calls.append((params.get("symbol"), name))
        return {"ok": True, "tool": name, "result": {"type": name, "symbol": params.get("symbol")}}

    monkeypatch.setattr(ct, "run_tool", fake_run_tool)
    out = _compare_symbols(
        {"symbols": ["LLY", "NVO"], "dimensions": ["quality", "valuation", "momentum", "risk"]},
        user_id="u",
    )
    tools_called = {name for _, name in calls}
    assert "valuation_deep_dive" in tools_called   # valuation + momentum
    assert "forensic_check" in tools_called         # quality + risk
    assert "peer_comparison" not in tools_called     # the dropped dead call
    assert set(out["per_symbol"].keys()) == {"LLY", "NVO"}
    # results are unwrapped from run_tool's {ok, result} envelope
    assert out["per_symbol"]["NVO"]["tools"]["valuation_deep_dive"]["symbol"] == "NVO"


def test_compare_dedupes_shared_tool_per_symbol(monkeypatch):
    """valuation + momentum both map to valuation_deep_dive → called once per
    symbol (2 total for 2 symbols), not once per dimension (would be 4)."""
    calls: list[tuple] = []

    def fake_run_tool(name, params, user_id=None):
        calls.append((params.get("symbol"), name))
        return {"ok": True, "result": {}}

    monkeypatch.setattr(ct, "run_tool", fake_run_tool)
    _compare_symbols(
        {"symbols": ["LLY", "NVO"], "dimensions": ["valuation", "momentum"]}, user_id="u"
    )
    vdd = [c for c in calls if c[1] == "valuation_deep_dive"]
    assert len(vdd) == 2  # deduped across the two dimensions


def test_compare_unwraps_ok_and_error_results(monkeypatch):
    def fake_run_tool(name, params, user_id=None):
        if params.get("symbol") == "NVO":
            return {"ok": False, "error": "no data"}
        return {"ok": True, "result": {"type": name, "ok_data": 1}}

    monkeypatch.setattr(ct, "run_tool", fake_run_tool)
    out = _compare_symbols(
        {"symbols": ["LLY", "NVO"], "dimensions": ["valuation"]}, user_id="u"
    )
    assert out["per_symbol"]["LLY"]["tools"]["valuation_deep_dive"]["ok_data"] == 1
    assert out["per_symbol"]["NVO"]["tools"]["valuation_deep_dive"]["error"] == "no data"


def test_fetch_comps_import_exists():
    """Guards bug #1: comps_engine exposes `fetch_comps` (the import
    _peer_comparison crashed on when it was `fetch_comps_analysis`)."""
    from app.engines.comps_engine import fetch_comps
    assert callable(fetch_comps)
