"""Phase 7.18c — tests for the rewritten G2 gate logic in
`_check_launch_gates` (eval_runner.py).

Covers the tiered held-critical + held-overall + insider-alive thresholds
and the early-stage floor benefit-of-doubt path. Only tests the gate
function in isolation (no DB), via raw eval-result fixtures.
"""
from __future__ import annotations

import pytest


pytestmark = pytest.mark.unit


def _passing_others() -> dict:
    """Minimal raw inputs for OTHER gates (G1, G3, G4, G5, G6...) to pass."""
    return {
        "eval_conviction_calibration": {
            "ok": True, "passed": True, "skipped": False,
            "metrics": {"overall": {"hit_rate": 0.62, "count": 50}},
            "failures": [],
        },
        "eval_narrative_grounding": {
            "ok": True, "passed": True, "skipped": False,
            "metrics": {"grounding_rate": 0.91},
            "failures": [],
        },
        "eval_api_latency": {
            "ok": True, "passed": True, "skipped": False,
            "metrics": {"endpoints": {"/engines/analyst/latest-bundle": {"p95_s": 1.2}}},
            "failures": [],
        },
        "eval_scheduler_stability": {
            "ok": True, "passed": True, "skipped": False,
            "metrics": {"failed_jobs": 0},
            "failures": [],
        },
    }


def _new_shape_freshness(*, held_c: float, held_o: float, n_held: int = 100,
                          failing_held: list[str] | None = None) -> dict:
    per_source: dict = {}
    for src in ("market_price_daily", "consensus_estimates",
                  "forensic_signals", "insider_signals", "filing_sentiment"):
        per_source[src] = {
            "held_failing_symbols": failing_held or [],
            "opp_failing_symbols": [],
        }
    return {
        "ok": True, "passed": True, "skipped": False,
        "metrics": {
            "n_held": n_held,
            "n_opportunities": 200,
            "held_critical_fresh_pct": held_c,
            "held_overall_score": held_o,
            "opportunities_critical_fresh_pct": 0.85,
            "per_source": per_source,
            "pass_rate": held_c,  # backward-compat
            "early_stage_floor_skipped": False,
        },
        "failures": [],
    }


def _insider(passed: bool, skipped: bool = False) -> dict:
    return {
        "ok": True, "passed": passed, "skipped": skipped,
        "metrics": {"latest_refreshed": "2026-04-20"},
        "failures": [] if passed else ["pipeline dead"],
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_g2_passes_when_held_critical_and_overall_above_thresholds():
    from app.evals.eval_runner import _check_launch_gates
    raw = _passing_others()
    raw["eval_data_freshness"] = _new_shape_freshness(held_c=0.96, held_o=0.87)
    raw["eval_insider_pipeline_health"] = _insider(passed=True)
    _, gates, blockers = _check_launch_gates(raw)
    assert gates["G1"]["passed"] is True
    assert not any("G1" in b for b in blockers)


def test_g2_fails_when_held_critical_below_95():
    from app.evals.eval_runner import _check_launch_gates
    raw = _passing_others()
    raw["eval_data_freshness"] = _new_shape_freshness(held_c=0.94, held_o=0.87)
    raw["eval_insider_pipeline_health"] = _insider(passed=True)
    _, gates, blockers = _check_launch_gates(raw)
    assert gates["G1"]["passed"] is False
    g1_blocker = next((b for b in blockers if "G1" in b), None)
    assert g1_blocker is not None
    assert "94%" in g1_blocker
    assert "Held critical-signal freshness" in g1_blocker


def test_g2_fails_when_held_overall_below_0_85():
    from app.evals.eval_runner import _check_launch_gates
    raw = _passing_others()
    raw["eval_data_freshness"] = _new_shape_freshness(held_c=0.96, held_o=0.80)
    raw["eval_insider_pipeline_health"] = _insider(passed=True)
    _, gates, blockers = _check_launch_gates(raw)
    assert gates["G1"]["passed"] is False
    g1_blocker = next((b for b in blockers if "G1" in b), None)
    # Phase 7.21 blocker text: "Held overall score 0.80 (need ≥0.85)"
    assert "Held overall score 0.80" in g1_blocker


def test_g2_fails_when_insider_pipeline_dead():
    """Even with held_c=1.0 and held_o=1.0, dead insider cron blocks."""
    from app.evals.eval_runner import _check_launch_gates
    raw = _passing_others()
    raw["eval_data_freshness"] = _new_shape_freshness(held_c=1.0, held_o=1.0)
    raw["eval_insider_pipeline_health"] = _insider(passed=False)
    _, gates, blockers = _check_launch_gates(raw)
    assert gates["G1"]["passed"] is False
    g1_blocker = next((b for b in blockers if "G1" in b), None)
    assert "insider_signals pipeline dead" in g1_blocker


def test_g2_passes_when_early_stage_floor_skipped():
    """early_stage_floor_skipped → G2 always passes (benefit of doubt)."""
    from app.evals.eval_runner import _check_launch_gates
    raw = _passing_others()
    eval_out = _new_shape_freshness(held_c=0.50, held_o=0.50, n_held=5)
    eval_out["metrics"]["early_stage_floor_skipped"] = True
    raw["eval_data_freshness"] = eval_out
    raw["eval_insider_pipeline_health"] = _insider(passed=False)  # would block
    _, gates, blockers = _check_launch_gates(raw)
    # Floor skip path: gate passes regardless of held metrics OR insider
    assert gates["G1"]["passed"] is True


def test_g2_passes_when_no_active_coverage():
    """Empty universe → benefit of doubt, gate passes."""
    from app.evals.eval_runner import _check_launch_gates
    raw = _passing_others()
    raw["eval_data_freshness"] = {
        "ok": True, "passed": False, "skipped": False,
        "metrics": {"reason": "no_active_coverage", "n_held": 0, "n_opportunities": 0},
        "failures": [],
    }
    raw["eval_insider_pipeline_health"] = _insider(passed=True)
    _, gates, _ = _check_launch_gates(raw)
    assert gates["G1"]["passed"] is True


def test_g2_legacy_shape_backward_compat():
    """Old eval shape (only `pass_rate`/`overall_freshness_rate`, no
    held_critical_fresh_pct) — gate falls back to fresh_rate >= 0.90."""
    from app.evals.eval_runner import _check_launch_gates
    raw = _passing_others()
    raw["eval_data_freshness"] = {
        "ok": True, "passed": True, "skipped": False,
        "metrics": {"overall_freshness_rate": 0.95},  # legacy field
        "failures": [],
    }
    raw["eval_insider_pipeline_health"] = _insider(passed=True)
    _, gates, _ = _check_launch_gates(raw)
    assert gates["G1"]["passed"] is True

    # Same shape but failing legacy threshold
    raw["eval_data_freshness"]["metrics"]["overall_freshness_rate"] = 0.72
    _, gates, blockers = _check_launch_gates(raw)
    assert gates["G1"]["passed"] is False
    assert any("G1" in b for b in blockers)


def test_g1_blocker_cites_specific_failing_held_symbols():
    """When held symbols have consecutive_failures>=5, blocker names them."""
    from app.evals.eval_runner import _check_launch_gates
    raw = _passing_others()
    raw["eval_data_freshness"] = _new_shape_freshness(
        held_c=0.92, held_o=0.84,
        failing_held=["AAPL", "NVDA", "TSLA"],
    )
    raw["eval_insider_pipeline_health"] = _insider(passed=True)
    _, gates, blockers = _check_launch_gates(raw)
    assert gates["G1"]["passed"] is False
    g2 = next(b for b in blockers if "G1" in b)
    assert "AAPL" in g2 and "NVDA" in g2 and "TSLA" in g2
    assert "actively failing refresh" in g2
