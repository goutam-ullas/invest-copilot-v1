"""Tests for eval_runner.py — orchestration, scoring, launch gate, improvement plan."""
from __future__ import annotations

import pytest


# ---------------------------------------------------------------------------
# Autouse fixture: stub G1/G6 direct DB calls in _check_launch_gates
# These functions make real DB calls that would break tests running without a DB.
# Tests that explicitly test G1/G6 behavior override these stubs via their own patches.
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _stub_conviction_accuracy_calls(monkeypatch):
    """Stub compute_conviction_accuracy and compute_ops_data_freshness to avoid real DB calls."""
    import app.evals.conviction_accuracy as ca_mod
    monkeypatch.setattr(
        ca_mod, "compute_conviction_accuracy",
        lambda **kw: {"skipped": True, "hit_rate": None},
    )
    monkeypatch.setattr(
        ca_mod, "compute_ops_data_freshness",
        lambda: {"overall_fresh": True, "stale_components": []},
    )


# ---------------------------------------------------------------------------
# _score_result
# ---------------------------------------------------------------------------

def test_score_result_ok_false():
    from app.evals.eval_runner import _score_result
    assert _score_result({"ok": False, "passed": False, "metrics": {}, "failures": []}) == 0.0


def test_score_result_skipped():
    from app.evals.eval_runner import _score_result
    assert _score_result({"ok": True, "passed": True, "skipped": True, "metrics": {}, "failures": []}) == 75.0


def test_score_result_passed():
    from app.evals.eval_runner import _score_result
    assert _score_result({"ok": True, "passed": True, "metrics": {}, "failures": []}) == 100.0


def test_score_result_failed_gets_partial_credit():
    from app.evals.eval_runner import _score_result
    # Failed but hit_rate is close to threshold (0.47 vs 0.50)
    result = {"ok": True, "passed": False, "metrics": {"hit_rate": 0.47}, "failures": ["below threshold"]}
    score = _score_result(result)
    assert 30.0 <= score <= 65.0, f"Expected partial credit in [30, 65], got {score}"


def test_score_result_failed_no_metrics():
    from app.evals.eval_runner import _score_result
    result = {"ok": True, "passed": False, "metrics": {}, "failures": ["something failed"]}
    score = _score_result(result)
    assert score >= 30.0  # at least base credit


# ---------------------------------------------------------------------------
# _check_launch_gates
# ---------------------------------------------------------------------------

def _all_passing_raw() -> dict:
    """Build a minimal all_raw dict that passes all 5 gates."""
    return {
        "eval_conviction_calibration": {
            "ok": True, "passed": True, "skipped": False,
            "metrics": {"overall": {"hit_rate": 0.62, "count": 50}},
            "failures": [],
        },
        "eval_data_freshness": {
            "ok": True, "passed": True, "skipped": False,
            "metrics": {"overall_freshness_rate": 0.97},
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


def test_launch_gate_all_pass():
    from app.evals.eval_runner import _check_launch_gates
    all_raw = _all_passing_raw()
    launch_ready, gates, blockers = _check_launch_gates(all_raw)
    assert launch_ready is True
    # Phase 7.21e: gate values are tri-state objects {passed, status, reason}
    assert all(g.get("passed") for g in gates.values())
    assert len(blockers) == 0


def test_launch_gate_g1_fails_stale_data():
    """Phase 7.21: G1 is held data freshness. Stale rate → fail."""
    from app.evals.eval_runner import _check_launch_gates
    all_raw = _all_passing_raw()
    # The legacy `_all_passing_raw` seeds overall_freshness_rate=0.97.
    # Drop it below 0.90 to trip the legacy-compat path.
    all_raw["eval_data_freshness"]["metrics"]["overall_freshness_rate"] = 0.72
    launch_ready, gates, blockers = _check_launch_gates(all_raw)
    assert launch_ready is False
    # Phase 7.21e: tri-state {passed, status, reason}
    assert gates["G1"]["passed"] is False
    assert gates["G1"]["status"] == "fail"
    assert any("G1" in b for b in blockers)


def test_launch_gate_g1_skipped_does_not_block():
    """Phase 7.21: skipped G1 eval → benefit of doubt (amber, not green)."""
    from app.evals.eval_runner import _check_launch_gates
    all_raw = _all_passing_raw()
    all_raw["eval_data_freshness"]["skipped"] = True
    all_raw["eval_data_freshness"]["metrics"] = {"reason": "no_active_coverage"}
    launch_ready, gates, blockers = _check_launch_gates(all_raw)
    assert gates["G1"]["passed"] is True
    assert gates["G1"]["status"] == "skipped"  # amber on dashboard


def test_launch_gate_g5_api_latency_wired():
    """Phase 7.21: G5 is API latency. p95 >= 3s → fail."""
    from app.evals.eval_runner import _check_launch_gates
    all_raw = _all_passing_raw()
    all_raw["eval_api_latency"] = {
        "ok": True, "passed": False, "skipped": False,
        "metrics": {"endpoints": {"/engines/analyst/latest-bundle": {"p95_s": 4.2}}},
        "failures": [],
    }
    launch_ready, gates, blockers = _check_launch_gates(all_raw)
    assert launch_ready is False
    assert gates["G5"]["passed"] is False
    assert gates["G5"]["status"] == "fail"
    assert any("G5" in b for b in blockers)


def test_launch_gate_scheduler_no_longer_a_gate():
    """Phase 7.21: eval_scheduler_stability is observational only, NOT a gate."""
    from app.evals.eval_runner import _check_launch_gates
    all_raw = _all_passing_raw()
    all_raw["eval_scheduler_stability"]["passed"] = False
    all_raw["eval_scheduler_stability"]["failures"] = ["job failed"]
    launch_ready, gates, blockers = _check_launch_gates(all_raw)
    # Scheduler failures no longer gate launch; launch_ready should still be True
    # since all 13 new gates pass (or skip benefit-of-doubt).
    assert launch_ready is True


# ---------------------------------------------------------------------------
# _get_improvements
# ---------------------------------------------------------------------------

def test_get_improvements_sorted_by_priority():
    from app.evals.eval_runner import _get_improvements, EvalResult, DimensionResult

    # Create dimension with two failing evals: one low priority, one critical
    dim = DimensionResult(
        name="test_dim",
        display_name="Test",
        weight=0.5,
        score=50.0,
        evals=[
            EvalResult(
                name="eval_news_sentiment_accuracy",
                ok=True, passed=False, score=30.0,
                metrics={}, failures=["below threshold"], skipped=False,
            ),
            EvalResult(
                name="eval_recommendation_pnl",
                ok=True, passed=False, score=30.0,
                metrics={}, failures=["negative returns"], skipped=False,
            ),
        ],
        key_failures=["below threshold", "negative returns"],
    )

    improvements = _get_improvements([dim])
    assert len(improvements) >= 2
    # critical (recommendation_pnl) should come before low (news_sentiment)
    priorities = [imp["priority"] for imp in improvements]
    critical_idx = next(i for i, p in enumerate(priorities) if p == "critical")
    low_idx = next(i for i, p in enumerate(priorities) if p == "low")
    assert critical_idx < low_idx


def test_get_improvements_skipped_evals_excluded():
    """Skipped evals should not appear in the improvement list."""
    from app.evals.eval_runner import _get_improvements, EvalResult, DimensionResult

    dim = DimensionResult(
        name="test_dim", display_name="Test", weight=0.5, score=75.0,
        evals=[
            EvalResult(
                name="eval_conviction_calibration",
                ok=True, passed=False, score=30.0,
                metrics={}, failures=["not enough data"], skipped=True,  # skipped!
            ),
        ],
        key_failures=[],
    )
    improvements = _get_improvements([dim])
    assert len(improvements) == 0  # skipped evals excluded


# ---------------------------------------------------------------------------
# run_all_evals (quick mode, no DB)
# ---------------------------------------------------------------------------

def test_run_all_evals_quick_returns_report(monkeypatch):
    """Quick mode returns a valid HolisticReport even if all evals fail (no DB)."""
    # Monkeypatch all eval functions that quick mode runs to return skipped results
    skipped = {"ok": True, "passed": True, "skipped": True, "metrics": {}, "failures": []}

    def _patched_run_eval(name: str) -> dict:
        return skipped

    monkeypatch.setattr("app.evals.eval_runner._run_eval", _patched_run_eval)

    from app.evals.eval_runner import run_all_evals
    report = run_all_evals(quick=True)

    assert report.mode == "quick"
    assert isinstance(report.overall_score, float)
    assert 0.0 <= report.overall_score <= 100.0
    assert isinstance(report.launch_ready, bool)
    assert isinstance(report.gates, dict)
    assert isinstance(report.blockers, list)
    assert isinstance(report.dimensions, list)
    # Phase 7.12a added scenario_rigor (6th); Phase 2 added
    # authored_conviction_loop (7th).
    assert len(report.dimensions) == 7
    assert isinstance(report.top_improvements, list)


def test_run_all_evals_full_returns_report(monkeypatch):
    """Full mode returns a valid HolisticReport with all 7 dimensions
    (Phase 7.12a added scenario_rigor; Phase 2 added authored_conviction_loop)."""
    skipped = {"ok": True, "passed": True, "skipped": True, "metrics": {}, "failures": []}

    monkeypatch.setattr("app.evals.eval_runner._run_eval", lambda name: skipped)

    from app.evals.eval_runner import run_all_evals
    report = run_all_evals(quick=False)
    assert report.mode == "full"
    assert len(report.dimensions) == 7
    # All skipped → overall score should be 75 (neutral)
    assert report.overall_score == 75.0


def test_holistic_report_all_passing_launches_ready(monkeypatch):
    """When all evals pass, launch_ready should be True and no blockers."""
    passing = {"ok": True, "passed": True, "skipped": False,
               "metrics": {
                   "overall": {"hit_rate": 0.65, "count": 50},
                   "overall_freshness_rate": 0.98,
                   "grounding_rate": 0.92,
                   "endpoints": {"/engines/analyst/latest-bundle": {"p95_s": 0.8}},
                   "failed_jobs": 0,
                   "directional_accuracy": 0.70,
               },
               "failures": []}

    monkeypatch.setattr("app.evals.eval_runner._run_eval", lambda name: passing)

    from app.evals.eval_runner import run_all_evals
    report = run_all_evals(quick=False)
    assert report.overall_score == 100.0
    assert report.launch_ready is True
    assert len(report.blockers) == 0
