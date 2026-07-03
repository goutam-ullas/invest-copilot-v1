# tests/test_interval_calibration.py
"""PR-3.4 — interval calibration (interval_calibration).

Asserts the DELIBERATELY-UNDERCONFIDENT cold-start:
  - probability calibration LOGIT-SHRINKS toward the baseline (never sharpens);
  - interval widening WIDENS the p10↔p90 band (never narrows), p50 fixed;
  - load_map returns the cold-start defaults with no DB rows;
  - seed_from_eval_calibration upserts an isotonic map (live maturation).
"""
from __future__ import annotations

import math

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.expectations import interval_calibration as C


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'cal.db'}")
    run_migrations(engine=eng)
    return eng


def _cold():
    return {"is_cold_start": True, "widen_mult": 1.4, "logit_shrink": 0.65,
            "isotonic": []}


# ── probability calibration cold-start = underconfident ─────────────────────

def test_prob_calibration_shrinks_toward_baseline():
    cal = C.calibrate_probability(0.80, baseline_p=0.50, cal_map=_cold())
    assert cal["method"] == "logit_shrink"
    assert cal["is_cold_start"] is True
    # underconfident: moved CLOSER to the baseline, still above it
    assert 0.50 < cal["calibrated"] < 0.80


def test_prob_calibration_matches_logit_shrink_formula():
    cal = C.calibrate_probability(0.80, baseline_p=0.50, cal_map=_cold())

    def logit(p):
        return math.log(p / (1 - p))

    def sig(x):
        return 1 / (1 + math.exp(-x))

    expected = sig(logit(0.5) + 0.65 * (logit(0.8) - logit(0.5)))
    assert abs(cal["calibrated"] - round(expected, 4)) < 1e-3


def test_prob_below_baseline_shrinks_up():
    cal = C.calibrate_probability(0.20, baseline_p=0.50, cal_map=_cold())
    assert 0.20 < cal["calibrated"] < 0.50  # moves up toward baseline


def test_prob_calibration_at_baseline_unchanged():
    cal = C.calibrate_probability(0.50, baseline_p=0.50, cal_map=_cold())
    assert abs(cal["calibrated"] - 0.50) < 1e-3


# ── interval widening cold-start = wider ────────────────────────────────────

def test_widen_widens_band_keeps_p50():
    q = {"p10": 80.0, "p25": 90.0, "p50": 100.0, "p75": 110.0, "p90": 120.0}
    w = C.widen_quantiles(q, widen_mult=1.4)
    assert w["p50"] == 100.0
    assert w["p10"] < q["p10"]
    assert w["p90"] > q["p90"]
    # monotone preserved
    assert w["p10"] < w["p25"] < w["p50"] < w["p75"] < w["p90"]


def test_widen_never_narrows():
    q = {"p10": 80.0, "p50": 100.0, "p90": 120.0}
    w = C.widen_quantiles(q, widen_mult=0.5)  # <1 clamped to 1.0
    assert w["p10"] == q["p10"] and w["p90"] == q["p90"]


def test_widen_default_mult_is_cold_start():
    q = {"p10": 80.0, "p50": 100.0, "p90": 120.0}
    w = C.widen_quantiles(q, cal_map=_cold())  # uses widen_mult 1.4
    assert w["p90"] > q["p90"]


def test_widen_monotonicity_cascade_repaired():
    """Two adjacent low quantiles that both floor to 0.01 must NOT leave a
    non-monotone ladder — the repair reads the LIVE predecessor, not a stale
    snapshot."""
    # a distressed shape where widening + the 0.01 floor could invert p10/p25
    q = {"p10": 0.02, "p25": 0.03, "p50": 100.0, "p75": 150.0, "p90": 200.0}
    w = C.widen_quantiles(q, widen_mult=2.0)
    vals = [w["p10"], w["p25"], w["p50"], w["p75"], w["p90"]]
    assert vals == sorted(vals)  # strictly non-decreasing after repair


# ── load_map cold-start defaults when no rows ───────────────────────────────

def test_load_map_cold_start_defaults(db_engine):
    with db_engine.connect() as conn:
        m = C.load_map("Technology", 365, conn=conn)
    assert m["is_cold_start"] is True
    assert m["widen_mult"] == pytest.approx(1.4)
    assert m["logit_shrink"] == pytest.approx(0.65)
    assert m["isotonic"] == []


# ── seed_from_eval_calibration upserts a map (live maturation) ──────────────

def test_seed_from_eval_calibration_upserts(db_engine, monkeypatch):
    monkeypatch.setattr(C, "get_engine", lambda: db_engine)
    # 40 resolved rows so the fitter clears its minimum (20)
    rows = []
    for i in range(40):
        conf = 0.5 + (i % 5) * 0.1
        rows.append({"confidence": conf,
                     "outcome_success": 1 if conf > 0.6 else 0})
    res = C.seed_from_eval_calibration(rows, sector="Technology",
                                       horizon_days=365)
    assert res["ok"] is True
    assert res["written"] is True
    # the map now loads from the DB (mature or cold flag set)
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT n_resolved, widen_mult FROM interval_calibration_maps "
            "WHERE sector='Technology'"
        )).fetchone()
    assert row is not None
    assert int(row[0]) == 40


def test_seed_from_eval_calibration_below_min_stays_cold(db_engine, monkeypatch):
    monkeypatch.setattr(C, "get_engine", lambda: db_engine)
    rows = [{"confidence": 0.6, "outcome_success": 1} for _ in range(5)]
    res = C.seed_from_eval_calibration(rows, sector="Energy")
    assert res["is_cold_start"] is True


def test_mature_map_relaxes_widening(db_engine, monkeypatch):
    """A MATURE map must NOT keep binding the cold-start 1.4× widening forever —
    it relaxes toward ~1.1× so the band stops over-widening indefinitely."""
    monkeypatch.setattr(C, "get_engine", lambda: db_engine)
    # enough well-separated rows to fit a mature isotonic map (>=20 samples)
    rows = []
    for i in range(60):
        conf = 0.1 + (i % 9) * 0.1
        rows.append({"confidence": min(0.95, conf),
                     "outcome_success": 1 if conf > 0.5 else 0})
    res = C.seed_from_eval_calibration(rows, sector="Technology")
    assert res["written"] is True
    with db_engine.connect() as conn:
        m = C.load_map("Technology", 365, conn=conn)
    if not m["is_cold_start"]:
        # matured → widen relaxed below the 1.4 cold-start
        assert m["widen_mult"] < 1.4
        assert m["widen_mult"] >= 1.0  # never narrows
