"""Tests for the D4 consensus-delta gate in analyst_tools.

Behavior:
  |delta| <= 15%                            → pass (no error)
  |delta| > 15% AND conviction < 75        → require >=2 quantified anchors
  |delta| > 25%                             → require >=3 quantified anchors
  |delta| > 15% AND conviction >= 75       → pass (conviction signals confidence)
  consensus mean missing                    → pass (can't gate without baseline)
  flag off (LA_CONSENSUS_DELTA_GATE != 1)   → pass (no errors)
"""
from __future__ import annotations

import os

import pytest

from app.engines.analyst_tools import _consensus_delta_gate


@pytest.fixture(autouse=True)
def enable_gate(monkeypatch):
    """Force the gate ON for these tests."""
    monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE", "1")


@pytest.fixture(autouse=True)
def mock_consensus(monkeypatch):
    """Mock fetch_consensus_signals to return sell_side_pt_mean=$200."""
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: {"sell_side_pt_mean": 200.0},
    )


def test_within_15pct_passes():
    """target_base $215 vs consensus $200 → 7.5% above; should pass."""
    errors = _consensus_delta_gate(
        {"target_base": 215.0, "conviction_score": 60, "variant_perception": ""},
        symbol="AAPL",
    )
    assert errors == []


def test_above_15pct_low_conviction_with_2_anchors_passes():
    """20% above with conviction 60 + 2 quantified anchors → pass."""
    vp = (
        "Street is pricing the 12% FY27 EPS growth as a near-certainty, "
        "but our base case implies 4% reflecting 200bps margin compression "
        "and a $1.5B tariff drag."
    )  # contains: 12%, 4%, 200bps, $1.5B → 4 anchors
    errors = _consensus_delta_gate(
        {"target_base": 240.0, "conviction_score": 60, "variant_perception": vp},
        symbol="AAPL",
    )
    assert errors == []


def test_above_15pct_low_conviction_with_no_anchors_fails():
    """20% above with conviction 60 + no quantified anchors → fail."""
    vp = "Street is too optimistic on the services transformation."
    errors = _consensus_delta_gate(
        {"target_base": 240.0, "conviction_score": 60, "variant_perception": vp},
        symbol="AAPL",
    )
    assert len(errors) == 1
    assert "consensus-delta gate FAILED" in errors[0]
    assert "above" in errors[0]


def test_above_15pct_low_conviction_with_1_anchor_fails():
    """20% above with conviction 60 + only 1 quantified anchor → fail."""
    vp = "Street is too optimistic on the 30% margin assumption."
    errors = _consensus_delta_gate(
        {"target_base": 240.0, "conviction_score": 60, "variant_perception": vp},
        symbol="AAPL",
    )
    assert len(errors) == 1
    assert "2 are required" in errors[0]


def test_above_15pct_high_conviction_passes_without_anchors():
    """>15% off consensus + conviction >=75 → pass even without anchors.
    High conviction is itself a signal that the analytical evidence
    justifies divergence; the existing Phase 5.5 variant_perception
    text requirement still applies but it's checked elsewhere."""
    errors = _consensus_delta_gate(
        {"target_base": 240.0, "conviction_score": 80, "variant_perception": ""},
        symbol="AAPL",
    )
    assert errors == []


def test_above_25pct_high_conviction_requires_3_anchors():
    """At >25% off consensus, conviction doesn't escape the gate — agent
    must provide >=3 quantified anchors regardless."""
    # $260 vs $200 → 30% above (>25%)
    vp_two_anchors = "Street models 12% growth; our base case shows 4% reflecting tariff drag."
    errors = _consensus_delta_gate(
        {"target_base": 260.0, "conviction_score": 90, "variant_perception": vp_two_anchors},
        symbol="AAPL",
    )
    assert len(errors) == 1
    assert "3 are required" in errors[0]


def test_above_25pct_with_3_anchors_passes():
    """30% above + 3 anchors → pass."""
    vp = (
        "Street models 12% growth; our 4% base case reflects 200bps margin "
        "compression from tariffs plus $1.5B India ramp cost."
    )  # 12%, 4%, 200bps, $1.5B → 4 anchors
    errors = _consensus_delta_gate(
        {"target_base": 260.0, "conviction_score": 60, "variant_perception": vp},
        symbol="AAPL",
    )
    assert errors == []


def test_below_consensus_works_too():
    """Gate is symmetric — works for downside divergence."""
    # $150 vs $200 → -25% below
    vp = "Bullish bias overestimates 10% growth; we expect 2% with $500M restructuring."
    errors = _consensus_delta_gate(
        {"target_base": 150.0, "conviction_score": 60, "variant_perception": vp},
        symbol="AAPL",
    )
    assert errors == []  # 3 anchors → passes (boundary: -25% requires 3)


def test_below_consensus_no_anchors_fails():
    """Symmetric on downside."""
    errors = _consensus_delta_gate(
        {"target_base": 150.0, "conviction_score": 50, "variant_perception": "Too bullish"},
        symbol="AAPL",
    )
    assert len(errors) == 1
    assert "below" in errors[0]


def test_consensus_missing_skips_gate(monkeypatch):
    """No stored consensus → gate is a no-op."""
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: {"sell_side_pt_mean": None},
    )
    errors = _consensus_delta_gate(
        {"target_base": 500.0, "conviction_score": 50, "variant_perception": ""},
        symbol="AAPL",
    )
    assert errors == []


def test_gate_disabled_by_default(monkeypatch):
    """When LA_CONSENSUS_DELTA_GATE != 1, gate returns []."""
    monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE", "0")
    errors = _consensus_delta_gate(
        {"target_base": 500.0, "conviction_score": 50, "variant_perception": ""},
        symbol="AAPL",
    )
    assert errors == []


def test_no_target_base_skips_gate():
    """Missing target_base → gate skipped (other validators handle it)."""
    errors = _consensus_delta_gate(
        {"conviction_score": 60, "variant_perception": ""},
        symbol="AAPL",
    )
    assert errors == []


def test_no_symbol_skips_gate():
    """No symbol → can't fetch consensus → skip."""
    errors = _consensus_delta_gate(
        {"target_base": 240.0, "conviction_score": 60, "variant_perception": ""},
        symbol=None,
    )
    assert errors == []


# ---------------------------------------------------------------------------
# Gate-rollout (2026-05-21): dry-run mode + symbol-scoping
# ---------------------------------------------------------------------------

def test_dry_run_mode_evaluates_but_returns_empty(monkeypatch):
    """LA_CONSENSUS_DELTA_GATE=2 (dry_run) → gate would have rejected but
    returns [] so the agent's submission passes through unblocked. Used
    for empirical fire-rate measurement before universe flip."""
    monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE", "2")
    # Same input that fails under enforced mode
    errors = _consensus_delta_gate(
        {"target_base": 240.0, "conviction_score": 60, "variant_perception": "Too bullish."},
        symbol="AAPL",
    )
    assert errors == []  # dry_run never rejects


def test_dry_run_mode_writes_telemetry(monkeypatch):
    """Dry-run still captures telemetry — that's the whole point."""
    monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE", "2")
    writes: list[dict] = []

    def _capture(**kwargs):
        writes.append(kwargs)

    monkeypatch.setattr(
        "app.engines.analyst_tools._write_gate_telemetry", _capture
    )
    errors = _consensus_delta_gate(
        {"target_base": 240.0, "conviction_score": 60, "variant_perception": ""},
        symbol="AAPL",
    )
    assert errors == []  # dry_run never rejects
    assert len(writes) == 1
    assert writes[0]["mode"] == "dry_run"
    assert writes[0]["symbol"] == "AAPL"
    assert writes[0]["quant_anchor_count"] == 0
    assert writes[0]["required_anchor_count"] == 2  # 20% off + conv<75


def test_enforced_mode_writes_telemetry_on_fail(monkeypatch):
    """Enforced mode writes telemetry AND returns the error."""
    monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE", "1")
    writes: list[dict] = []
    monkeypatch.setattr(
        "app.engines.analyst_tools._write_gate_telemetry",
        lambda **kw: writes.append(kw),
    )
    errors = _consensus_delta_gate(
        {"target_base": 260.0, "conviction_score": 60, "variant_perception": ""},
        symbol="AAPL",
    )
    assert len(errors) == 1
    assert len(writes) == 1
    assert writes[0]["mode"] == "enforced"


def test_enforced_mode_writes_telemetry_on_pass(monkeypatch):
    """Telemetry is written when the gate engages (delta >15%), whether
    the agent's variant_perception passes or fails the anchor check."""
    monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE", "1")
    writes: list[dict] = []
    monkeypatch.setattr(
        "app.engines.analyst_tools._write_gate_telemetry",
        lambda **kw: writes.append(kw),
    )
    # 30% above + 3 anchors → passes
    vp = "Street models 12% growth; our 4% base case reflects 200bps margin compression."
    errors = _consensus_delta_gate(
        {"target_base": 260.0, "conviction_score": 60, "variant_perception": vp},
        symbol="AAPL",
    )
    assert errors == []
    assert len(writes) == 1
    assert writes[0]["quant_anchor_count"] >= 3


def test_high_conviction_escape_still_writes_telemetry(monkeypatch):
    """conviction>=75 + delta>15% → no error, but we still want to know
    the gate engaged. required_anchor_count=0 marks the escape path."""
    monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE", "1")
    writes: list[dict] = []
    monkeypatch.setattr(
        "app.engines.analyst_tools._write_gate_telemetry",
        lambda **kw: writes.append(kw),
    )
    errors = _consensus_delta_gate(
        {"target_base": 240.0, "conviction_score": 80, "variant_perception": ""},
        symbol="AAPL",
    )
    assert errors == []
    assert len(writes) == 1
    assert writes[0]["required_anchor_count"] == 0


def test_symbol_scoping_excludes_off_list_symbols(monkeypatch):
    """LA_CONSENSUS_DELTA_GATE_SYMBOLS=MSFT,NVDA → AAPL is out of scope
    and the gate becomes a no-op for it."""
    monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE", "1")
    monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE_SYMBOLS", "MSFT,NVDA")
    errors = _consensus_delta_gate(
        {"target_base": 260.0, "conviction_score": 60, "variant_perception": ""},
        symbol="AAPL",
    )
    assert errors == []  # AAPL skipped — out of smoke list


def test_symbol_scoping_includes_listed_symbols(monkeypatch):
    """Symbols ON the smoke list still get gated."""
    monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE", "1")
    monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE_SYMBOLS", "AAPL,MSFT")
    errors = _consensus_delta_gate(
        {"target_base": 260.0, "conviction_score": 60, "variant_perception": ""},
        symbol="AAPL",
    )
    assert len(errors) == 1  # AAPL is in scope


def test_symbol_scoping_empty_means_universe(monkeypatch):
    """Empty LA_CONSENSUS_DELTA_GATE_SYMBOLS → universe scope (legacy)."""
    monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE", "1")
    monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE_SYMBOLS", "")
    errors = _consensus_delta_gate(
        {"target_base": 260.0, "conviction_score": 60, "variant_perception": ""},
        symbol="AAPL",
    )
    assert len(errors) == 1  # universe-scope


def test_gate_mode_resolution(monkeypatch):
    """_gate_mode resolves env var to one of three states."""
    from app.engines.analyst_tools import _gate_mode

    for val, expected in [
        ("0", "off"), ("", "off"), ("false", "off"),
        ("1", "enforced"), ("true", "enforced"), ("yes", "enforced"), ("on", "enforced"),
        ("2", "dry_run"), ("dry_run", "dry_run"), ("DRYRUN", "dry_run"),
    ]:
        monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE", val)
        assert _gate_mode() == expected, f"value {val!r} → expected {expected}"
