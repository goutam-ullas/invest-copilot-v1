"""Regression tests for the submission-time cross-scenario monotonicity
check in _handle_propose_scenarios.

Before the fix, monotonicity for `forward_pe` / `peer_multiples` multiples
was only enforced at finalize_report (Stage 6). The AAPL force-accept
postmortem showed this caused mature mega-caps to chew through retries
rebuilding scenarios from scratch — and incidentally tripped over the
PT-citation regex bug on the rebuilds. Enforcing monotonicity at Stage 2
keeps the agent off the retry treadmill.

These tests directly call `_handle_propose_scenarios` with stub'd kwargs.
The validator path requires `run_overrides` (a mutable dict) + `symbol` +
`region` + `current_price`. We bypass the per-bundle calibrator/citation
validation by submitting bundles that satisfy the minimum schema —
catalyst (>=10 chars), rationale (>=50 chars), evidence_citations
(list of 2+ items). Independence enforcement is disabled via env so
tests stay deterministic.
"""
from __future__ import annotations

import os

import pytest

# Disable scenario-independence enforcement so tests don't need to thread
# a full evidence ledger through every bundle (it's an orthogonal gate).
os.environ.setdefault("LA_SCENARIO_REQUIRE_INDEPENDENT", "0")

from app.engines.analyst_tools import _handle_propose_scenarios  # noqa: E402


def _bundle(growth_cagr: float, *, forward_pe_multiple: float | None = None,
            peer_ev_ebitda: float | None = None, ev_ebitda_mode: str = "custom",
            forward_pe_mode: str = "custom") -> dict:
    """Build a minimum-valid scenario bundle the validator will accept.

    forward_pe / peer_multiples blocks are MANDATORY (Phase 7.6); set
    mode='auto' to skip the multiplier check while still meeting schema.
    """
    fpe: dict = {"mode": forward_pe_mode, "rationale": "x" * 40}
    if forward_pe_multiple is not None:
        fpe["multiple"] = forward_pe_multiple
        fpe["evidence_citations"] = ["sell_side_ratings.target_mean=320"]

    pmu: dict = {"mode": ev_ebitda_mode, "rationale": "x" * 40}
    if peer_ev_ebitda is not None:
        pmu["ev_ebitda_multiple"] = peer_ev_ebitda
        pmu["evidence_citations"] = ["comps_analysis.peer_median_multiples.ev_ebitda=18"]

    return {
        "catalyst": "valid named catalyst > 10 chars",
        "rationale": (
            "Justifies the growth and margin assumptions for this scenario " * 2
        ),
        "evidence_citations": [
            "consensus_estimates.eps_est_mean=8.5",
            "sell_side_ratings.target_mean=320",
        ],
        "growth_cagr": growth_cagr,
        "margin_y5": 0.30,
        "forward_pe": fpe,
        "peer_multiples": pmu,
    }


def _call(bear: dict, base: dict, bull: dict, *, modeling_frame: dict | None = None) -> dict:
    """Invoke _handle_propose_scenarios with a fresh run_overrides dict
    seeded with the supplied modeling_frame."""
    run_overrides: dict = {}
    if modeling_frame is not None:
        run_overrides["modeling_frame"] = modeling_frame
    return _handle_propose_scenarios(
        {"bear": bear, "base": base, "bull": bull},
        run_overrides=run_overrides,
        symbol="AAPL",
        region="us",
        current_price=308.82,
    )


def _errors(result: dict) -> list[str]:
    return list(result.get("errors") or [])


def _has_forward_pe_monotonicity_error(errors: list[str]) -> bool:
    return any("forward_pe custom multiples are non-monotonic" in e for e in errors)


def _has_peer_monotonicity_error(errors: list[str]) -> bool:
    return any("peer_multiples custom EV/EBITDA multiples are non-monotonic" in e for e in errors)


# ── forward_pe monotonicity ────────────────────────────────────────────


def test_forward_pe_non_monotonic_bear_above_base_errors():
    """The AAPL pattern: bear multiple (24.5x) > base multiple (20x).
    Must be rejected at submission, not at finalize."""
    bear = _bundle(growth_cagr=0.02, forward_pe_multiple=24.5, peer_ev_ebitda=15)
    base = _bundle(growth_cagr=0.05, forward_pe_multiple=20.0, peer_ev_ebitda=18)
    bull = _bundle(growth_cagr=0.10, forward_pe_multiple=28.0, peer_ev_ebitda=22)
    result = _call(bear, base, bull)
    assert result.get("ok") is False
    assert _has_forward_pe_monotonicity_error(_errors(result))


def test_forward_pe_monotonic_passes():
    """Same triad but multiples now bear ≤ base ≤ bull → no error."""
    bear = _bundle(growth_cagr=0.02, forward_pe_multiple=18.0, peer_ev_ebitda=15)
    base = _bundle(growth_cagr=0.05, forward_pe_multiple=22.0, peer_ev_ebitda=18)
    bull = _bundle(growth_cagr=0.10, forward_pe_multiple=28.0, peer_ev_ebitda=22)
    result = _call(bear, base, bull)
    assert not _has_forward_pe_monotonicity_error(_errors(result))


def test_forward_pe_method_limits_escape_hatch():
    """Same non-monotonic triad as the first test, but forward_pe is in
    modeling_frame.method_limits → submission-time check skipped."""
    bear = _bundle(growth_cagr=0.02, forward_pe_multiple=24.5, peer_ev_ebitda=15)
    base = _bundle(growth_cagr=0.05, forward_pe_multiple=20.0, peer_ev_ebitda=18)
    bull = _bundle(growth_cagr=0.10, forward_pe_multiple=28.0, peer_ev_ebitda=22)
    mf = {
        "method_limits": [
            {"method": "forward_pe", "rationale": "structurally broken for this name"}
        ]
    }
    result = _call(bear, base, bull, modeling_frame=mf)
    assert not _has_forward_pe_monotonicity_error(_errors(result))


def test_forward_pe_auto_mode_skips_monotonicity():
    """Auto-approved sector-median path doesn't have custom multiples to
    cross-check — must not false-positive."""
    bear = _bundle(growth_cagr=0.02, forward_pe_mode="auto", peer_ev_ebitda=15)
    base = _bundle(growth_cagr=0.05, forward_pe_mode="auto", peer_ev_ebitda=18)
    bull = _bundle(growth_cagr=0.10, forward_pe_mode="auto", peer_ev_ebitda=22)
    result = _call(bear, base, bull)
    assert not _has_forward_pe_monotonicity_error(_errors(result))


def test_forward_pe_one_percent_tolerance():
    """Within ±1% tolerance — must not error (matches finalize check)."""
    bear = _bundle(growth_cagr=0.02, forward_pe_multiple=20.10, peer_ev_ebitda=15)
    base = _bundle(growth_cagr=0.05, forward_pe_multiple=20.00, peer_ev_ebitda=18)  # 0.5% inversion
    bull = _bundle(growth_cagr=0.10, forward_pe_multiple=24.00, peer_ev_ebitda=22)
    result = _call(bear, base, bull)
    assert not _has_forward_pe_monotonicity_error(_errors(result))


# ── peer_multiples monotonicity ────────────────────────────────────────


def test_peer_multiples_non_monotonic_errors():
    bear = _bundle(growth_cagr=0.02, forward_pe_multiple=18.0, peer_ev_ebitda=22)
    base = _bundle(growth_cagr=0.05, forward_pe_multiple=22.0, peer_ev_ebitda=18)
    bull = _bundle(growth_cagr=0.10, forward_pe_multiple=28.0, peer_ev_ebitda=20)
    result = _call(bear, base, bull)
    assert _has_peer_monotonicity_error(_errors(result))


def test_peer_multiples_method_limits_escape_hatch():
    bear = _bundle(growth_cagr=0.02, forward_pe_multiple=18.0, peer_ev_ebitda=22)
    base = _bundle(growth_cagr=0.05, forward_pe_multiple=22.0, peer_ev_ebitda=18)
    bull = _bundle(growth_cagr=0.10, forward_pe_multiple=28.0, peer_ev_ebitda=20)
    mf = {"method_limits": [{"method": "peer_multiples", "rationale": "peer set thin"}]}
    result = _call(bear, base, bull, modeling_frame=mf)
    assert not _has_peer_monotonicity_error(_errors(result))


def test_peer_multiples_auto_mode_skips():
    bear = _bundle(growth_cagr=0.02, forward_pe_multiple=18.0, ev_ebitda_mode="auto")
    base = _bundle(growth_cagr=0.05, forward_pe_multiple=22.0, ev_ebitda_mode="auto")
    bull = _bundle(growth_cagr=0.10, forward_pe_multiple=28.0, ev_ebitda_mode="auto")
    result = _call(bear, base, bull)
    assert not _has_peer_monotonicity_error(_errors(result))


# ── End-to-end: clean monotonic triad surfaces zero monotonicity errors


def test_clean_triad_no_monotonicity_errors():
    """A perfectly-built triad: monotonic forward_pe AND peer_multiples,
    increasing growth, decreasing WACC risk premium. No monotonicity errors.

    (Note: this test only asserts our new check is silent — the bundles
    may still fail unrelated gates like assumption caps; we don't claim
    ok=True here.)"""
    bear = _bundle(growth_cagr=0.02, forward_pe_multiple=18.0, peer_ev_ebitda=15)
    base = _bundle(growth_cagr=0.05, forward_pe_multiple=22.0, peer_ev_ebitda=18)
    bull = _bundle(growth_cagr=0.10, forward_pe_multiple=28.0, peer_ev_ebitda=22)
    result = _call(bear, base, bull)
    errors = _errors(result)
    assert not _has_forward_pe_monotonicity_error(errors)
    assert not _has_peer_monotonicity_error(errors)
