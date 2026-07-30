"""Tests for conviction_calibrator — Platt fit, honest CV, and gated application."""
from __future__ import annotations

import math
import pytest
from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed(conn, symbol, conviction, view, excess, run_dt):
    conn.execute(text(
        "INSERT INTO analyst_predictions "
        "(symbol, region, run_ts, predicted_target, predicted_view, methodology_used, "
        " conviction, sector, actual_price_3m, error_3m, benchmark_return_3m, excess_return_3m) "
        "VALUES (:s,'us',:ts,100.0,:v,'[\"revenue_dcf\"]',:c,'Technology',110.0,0.1,0.04,:x)"
    ), {"s": symbol, "ts": run_dt.isoformat(), "v": view, "c": conviction, "x": excess})


# ---------------------------------------------------------------------------
# math primitives
# ---------------------------------------------------------------------------

def test_identity_map_roundtrips():
    """a=1, b=0 must leave a probability untouched."""
    from app.engines.conviction_calibrator import _apply
    for p in (0.1, 0.35, 0.5, 0.72, 0.95):
        assert _apply(1.0, 0.0, p) == pytest.approx(p, abs=1e-6)


def test_sigmoid_logit_are_stable_at_extremes():
    from app.engines.conviction_calibrator import _sigmoid, _logit
    assert 0.0 < _sigmoid(-800) < 1e-300 or _sigmoid(-800) == 0.0
    assert _sigmoid(800) == pytest.approx(1.0)
    assert math.isfinite(_logit(0.0)) and math.isfinite(_logit(1.0))


def test_platt_fit_recovers_a_known_overconfidence():
    """Given calls stated at 70% that actually land 40% of the time, the fitted
    map must pull 70 down toward 40 — the core job of recalibration."""
    from app.engines.conviction_calibrator import _fit_platt, _apply, _logit

    p_raw, ys = [], []
    for i in range(400):
        p_raw.append(0.70)
        ys.append(1.0 if i % 10 < 4 else 0.0)     # 40% realized
    a, b = _fit_platt([_logit(p) for p in p_raw], ys)
    calibrated = _apply(a, b, 0.70)

    assert calibrated == pytest.approx(0.40, abs=0.05)
    assert calibrated < 0.70


def test_platt_fit_preserves_ordering():
    """Higher stated conviction must still map to higher probability."""
    from app.engines.conviction_calibrator import _fit_platt, _apply, _logit

    p_raw, ys = [], []
    for i in range(300):
        p_raw.append(0.55); ys.append(1.0 if i % 100 < 30 else 0.0)   # 30%
    for i in range(300):
        p_raw.append(0.75); ys.append(1.0 if i % 100 < 50 else 0.0)   # 50%
    a, b = _fit_platt([_logit(p) for p in p_raw], ys)

    assert _apply(a, b, 0.55) < _apply(a, b, 0.75)


def test_platt_fit_survives_degenerate_input():
    """Constant conviction / all-same outcome must not blow up or return NaN."""
    from app.engines.conviction_calibrator import _fit_platt, _logit

    a, b = _fit_platt([_logit(0.6)] * 50, [1.0] * 50)
    assert math.isfinite(a) and math.isfinite(b)
    a2, b2 = _fit_platt([_logit(0.6)] * 50, [0.0] * 50)
    assert math.isfinite(a2) and math.isfinite(b2)


# ---------------------------------------------------------------------------
# fit + persistence
# ---------------------------------------------------------------------------

def test_fit_skips_below_min_sample(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.conviction_calibrator.get_engine", lambda: db_engine)
    from app.engines import conviction_calibrator as cc

    run_dt = datetime.now(timezone.utc) - timedelta(days=120)
    with db_engine.connect() as conn:
        for i in range(10):
            _seed(conn, f"S{i}", 70, "POSITIVE", 0.02, run_dt)
        conn.commit()

    result = cc.fit_conviction_calibration()
    assert result["ok"] is True
    assert result["skipped"] is True
    assert result["reason"] == "insufficient_sample"


def test_adjacent_weeks_are_one_cohort_not_three(db_engine, monkeypatch):
    """Regression: predictions made in consecutive weeks of the same month share a
    regime. An earlier gate counted ISO weeks and let a single April batch present
    as three cohorts, clearing a check meant to require different tape."""
    monkeypatch.setattr("app.engines.conviction_calibrator.get_engine", lambda: db_engine)
    from app.engines import conviction_calibrator as cc

    with db_engine.connect() as conn:
        for i in range(300):
            # three consecutive weeks, all April 2026 — one regime
            day = 8 + (i % 3) * 7
            _seed(conn, f"SYM{i % 40}", 70, "POSITIVE",
                  0.02 if i % 20 < 7 else -0.03,
                  datetime(2026, 4, day, tzinfo=timezone.utc))
        conn.commit()

    result = cc.fit_conviction_calibration()
    assert result["ok"] is True
    assert result["cohorts"] == 1, "one calendar month is one cohort"
    assert result["span_days"] < cc.MIN_SPAN_DAYS
    assert result["activated"] is False, "a single regime must never activate"


def test_fit_activates_only_with_months_and_span(db_engine, monkeypatch):
    """Enough calendar months AND a real span -> activation, and any older active
    map for the same region/horizon is retired."""
    monkeypatch.setattr("app.engines.conviction_calibrator.get_engine", lambda: db_engine)
    from app.engines import conviction_calibrator as cc

    with db_engine.connect() as conn:
        # a stale active map that must be superseded
        conn.execute(text("""
            INSERT INTO conviction_calibration_map
                (version, method, region, time_horizon_days, param_a, param_b,
                 fit_n, fit_cohorts, cv_grouping, is_active, created_at)
            VALUES ('conviction_calibration:v1','platt','us',63,1.0,0.0,10,1,'symbol',1,
                    '2026-01-01T00:00:00+00:00')
        """))
        # four distinct months spanning >90 days
        for i in range(400):
            month = 1 + (i % 4) * 2          # Jan, Mar, May, Jul
            _seed(conn, f"SYM{i % 50}", 70, "POSITIVE",
                  0.02 if i % 20 < 7 else -0.03,
                  datetime(2026, month, 10, tzinfo=timezone.utc))
        conn.commit()

    result = cc.fit_conviction_calibration()
    assert result["cohorts"] >= cc.MIN_COHORTS
    assert result["span_days"] >= cc.MIN_SPAN_DAYS
    assert result["activated"] is True

    with db_engine.connect() as conn:
        actives = conn.execute(text(
            "SELECT COUNT(*) FROM conviction_calibration_map WHERE is_active = 1"
        )).fetchone()[0]
    assert actives == 1, "exactly one active map per region/horizon"


def test_fit_persists_map_with_provenance_and_does_not_activate_single_cohort(db_engine, monkeypatch):
    """A single-cohort fit must be stored (so it is inspectable) but NOT activated
    — one regime is not evidence of generalization."""
    monkeypatch.setattr("app.engines.conviction_calibrator.get_engine", lambda: db_engine)
    from app.engines import conviction_calibrator as cc

    run_dt = datetime(2026, 4, 15, tzinfo=timezone.utc)
    with db_engine.connect() as conn:
        for i in range(300):
            # stated 70, realized ~35% -> overconfident
            _seed(conn, f"SYM{i % 40}", 70, "POSITIVE", 0.02 if i % 20 < 7 else -0.03, run_dt)
        conn.commit()

    result = cc.fit_conviction_calibration()
    assert result["ok"] is True
    assert result["n"] == 300
    assert result["cohorts"] == 1
    assert result["activated"] is False, "one cohort must not auto-activate"
    # the honest metrics are all present
    for k in ("brier_raw", "brier_const50", "brier_calibrated_insample", "brier_calibrated_cv"):
        assert result[k] is not None
    # calibration should improve on the raw (overconfident) number
    assert result["brier_calibrated_insample"] < result["brier_raw"]
    # and the map pulls a stated 70 downward
    assert result["raw_to_calibrated"]["70"] < 70

    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT version, method, fit_n, fit_cohorts, cv_grouping, is_active, "
            "brier_raw, brier_calibrated_cv FROM conviction_calibration_map"
        )).fetchone()
    assert row[0] == cc.MODEL_VERSION
    assert row[1] == "platt"
    assert row[2] == 300
    assert row[3] == 1
    assert row[4] == "symbol"
    assert not row[5]                      # inactive
    assert row[6] is not None and row[7] is not None


# ---------------------------------------------------------------------------
# application is gated
# ---------------------------------------------------------------------------

def test_calibrate_is_identity_when_disabled(db_engine, monkeypatch):
    """Default OFF: the raw conviction passes through untouched."""
    monkeypatch.setattr("app.engines.conviction_calibrator.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.conviction_calibrator.CONVICTION_CALIBRATION_ENABLED", False)
    from app.engines.conviction_calibrator import calibrate_conviction

    assert calibrate_conviction(70) == 70.0


def test_calibrate_is_identity_when_no_active_map(db_engine, monkeypatch):
    """Enabled but nothing activated -> still passes through, never guesses."""
    monkeypatch.setattr("app.engines.conviction_calibrator.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.conviction_calibrator.CONVICTION_CALIBRATION_ENABLED", True)
    from app.engines.conviction_calibrator import calibrate_conviction

    assert calibrate_conviction(70) == 70.0


def test_calibrate_applies_an_activated_map(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.conviction_calibrator.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.conviction_calibrator.CONVICTION_CALIBRATION_ENABLED", True)
    from app.engines.conviction_calibrator import calibrate_conviction

    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO conviction_calibration_map
                (version, method, region, time_horizon_days, param_a, param_b,
                 fit_n, fit_cohorts, cv_grouping, is_active, created_at)
            VALUES ('conviction_calibration:v1','platt','us',63, 1.0, -1.0,
                    500, 4, 'symbol', 1, '2026-07-30T00:00:00+00:00')
        """))
        conn.commit()

    out = calibrate_conviction(70)
    assert out is not None and out < 70.0        # b = -1 shifts it down


def test_calibrate_handles_garbage_conviction(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.conviction_calibrator.get_engine", lambda: db_engine)
    from app.engines.conviction_calibrator import calibrate_conviction

    assert calibrate_conviction(None) is None
    assert calibrate_conviction("not-a-number") is None
    assert calibrate_conviction("75") == 75.0     # numeric strings still work
