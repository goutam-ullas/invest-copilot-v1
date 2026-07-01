"""Phase 2 — conviction-loop eval dimension (ACC north star).

Fresh SQLite DB + migrations, then seed examined_conviction / acc_daily rows
directly for full control over provenance, grounding depth, revisit-condition
text, and timestamps. Covers: warming-skip below the sample floor, the
falsifiability bar on user revisit conditions, the anti-hollow / grounding
guard (brake B), price-trigger discipline (brake A), and acc_daily liveness.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.evals import conviction_loop_eval as cle


@pytest.fixture
def db(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(cle, "get_engine", lambda: eng)
    return eng


def _iso(days_ago: float = 0) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


def _add_conviction(eng, *, user_id="u1", symbol="NVDA", stance_action="hold",
                    reason="FCF margin durable; segment tailwind intact",
                    revisit_condition=None, trigger_provenance="pull",
                    grounded_signals=2, created_days_ago=1, region="us"):
    with eng.begin() as c:
        c.execute(text("""
            INSERT INTO examined_conviction
              (user_id, symbol, region, stance_action, reason, revisit_condition,
               trigger_provenance, grounded_signals, created_at)
            VALUES (:u,:s,:r,:sa,:rs,:rc,:tp,:gs,:ts)
        """), {"u": user_id, "s": symbol, "r": region, "sa": stance_action,
               "rs": reason, "rc": revisit_condition, "tp": trigger_provenance,
               "gs": grounded_signals, "ts": _iso(created_days_ago)})


def _add_acc_daily(eng, *, user_id="u1", snapshot_date, acc_weight_pct=60.0,
                   price_triggered_share=0.2):
    with eng.begin() as c:
        c.execute(text("""
            INSERT INTO acc_daily
              (user_id, snapshot_date, acc_weight_pct, price_triggered_share)
            VALUES (:u,:d,:a,:p)
        """), {"u": user_id, "d": snapshot_date, "a": acc_weight_pct,
               "p": price_triggered_share})


# ── revisit falsifiability ───────────────────────────────────────────────────

def test_revisit_falsifiability_warms_below_floor(db):
    _add_conviction(db, revisit_condition="hold unless growth slows")  # only 1
    r = cle.eval_revisit_falsifiability(min_conditions=8)
    assert r["skipped"] is True
    assert r["metrics"]["reason"] == "warming_insufficient_conditions"


def test_revisit_falsifiability_passes_on_testable_conditions(db):
    # Strong conditions: numeric threshold + temporal signal (score 2-3).
    for i in range(6):
        _add_conviction(
            db, symbol=f"S{i}",
            revisit_condition="exit if FCF margin drops below 22% for 2 consecutive quarters")
    r = cle.eval_revisit_falsifiability(min_conditions=4)
    assert r.get("skipped") is not True
    assert r["passed"] is True
    assert r["metrics"]["sample_median_score"] >= 2.0
    assert r["metrics"]["revisit_coverage"] == 1.0


def test_revisit_falsifiability_fails_on_vague_conditions(db):
    for i in range(6):
        _add_conviction(db, symbol=f"V{i}",
                        revisit_condition="revisit if the story changes")  # vague, score 0
    r = cle.eval_revisit_falsifiability(min_conditions=4)
    assert r["passed"] is False
    assert r["metrics"]["sample_median_score"] < 2.0
    assert r["failures"]


# ── capture grounding (brake B) ──────────────────────────────────────────────

def test_capture_grounding_flags_empty_reason(db):
    # Simulate a write-path bypass of the anti-hollow guard.
    for i in range(4):
        _add_conviction(db, symbol=f"G{i}", grounded_signals=2)
    _add_conviction(db, symbol="EMPTY", reason="", grounded_signals=2)
    r = cle.eval_capture_grounding(min_captures=4)
    assert r["passed"] is False
    assert r["metrics"]["reason_nonempty_rate"] < 1.0
    assert any("empty reason" in f for f in r["failures"])


def test_capture_grounding_flags_low_grounding(db):
    for i in range(6):
        _add_conviction(db, symbol=f"Z{i}", grounded_signals=0)
    r = cle.eval_capture_grounding(min_captures=4)
    assert r["passed"] is False
    assert r["metrics"]["median_grounding_depth"] < cle._GROUNDING_FLOOR


def test_capture_grounding_passes_when_grounded(db):
    for i in range(6):
        _add_conviction(db, symbol=f"Q{i}", grounded_signals=3)
    r = cle.eval_capture_grounding(min_captures=4)
    assert r["passed"] is True
    assert r["metrics"]["reason_nonempty_rate"] == 1.0


# ── price-trigger discipline (brake A) ───────────────────────────────────────

def test_price_trigger_discipline_fails_when_reactive(db):
    # 5 price-provenance holds (counted via the gate) + 1 pull → 83% price share.
    for i in range(5):
        _add_conviction(db, symbol=f"P{i}", trigger_provenance="price", stance_action="hold")
    _add_conviction(db, symbol="PULL", trigger_provenance="pull")
    r = cle.eval_price_trigger_discipline(min_counted=4)
    assert r["passed"] is False
    assert r["metrics"]["price_triggered_share"] > 0.35


def test_price_trigger_discipline_passes_when_considered(db):
    for i in range(6):
        _add_conviction(db, symbol=f"C{i}", trigger_provenance="pull")
    _add_conviction(db, symbol="ONEPRICE", trigger_provenance="price", stance_action="add")
    r = cle.eval_price_trigger_discipline(min_counted=4)
    assert r["passed"] is True
    assert r["metrics"]["price_triggered_share"] <= 0.35


def test_price_trigger_gate_excludes_price_trims(db):
    # A price-triggered TRIM is not counted at all (matches the ACC numerator gate).
    for i in range(5):
        _add_conviction(db, symbol=f"T{i}", trigger_provenance="price", stance_action="trim")
    r = cle.eval_price_trigger_discipline(min_counted=4)
    # Only 0 counted artifacts → warming skip, not a pass/fail.
    assert r["skipped"] is True
    assert r["metrics"]["counted"] == 0


# ── acc_daily health ─────────────────────────────────────────────────────────

def test_acc_snapshot_health_skips_when_empty(db):
    r = cle.eval_acc_snapshot_health()
    assert r["skipped"] is True


def test_acc_snapshot_health_flags_stale(db):
    old = (datetime.now(timezone.utc) - timedelta(days=10)).date().isoformat()
    _add_acc_daily(db, snapshot_date=old)
    r = cle.eval_acc_snapshot_health(max_age_days=2)
    assert r["passed"] is False
    assert r["metrics"]["age_days"] >= 10


def test_acc_snapshot_health_passes_when_fresh(db):
    today = datetime.now(timezone.utc).date().isoformat()
    _add_acc_daily(db, snapshot_date=today, acc_weight_pct=64.0)
    r = cle.eval_acc_snapshot_health(max_age_days=2)
    assert r["passed"] is True
    assert r["metrics"]["cohort_mean_acc_weight_pct"] == 64.0


# ── aggregate runner ─────────────────────────────────────────────────────────

def test_run_conviction_loop_evals_smoke(db, monkeypatch):
    from app.evals import falsifier_quality as fq
    monkeypatch.setattr(fq, "get_engine", lambda: db)
    out = cle.run_conviction_loop_evals()
    assert out["ok"] is True
    assert out["summary"]["total"] == 5
    assert set(out["evals"]) == {
        "eval_falsifier_quality", "eval_revisit_falsifiability",
        "eval_capture_grounding", "eval_price_trigger_discipline",
        "eval_acc_snapshot_health",
    }
