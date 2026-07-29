"""Tests for analyst_calibration.py — prediction recording, accuracy computation, calibration context."""
from __future__ import annotations

import json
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


# ---------------------------------------------------------------------------
# record_prediction
# ---------------------------------------------------------------------------

def test_record_prediction_saves_to_db(db_engine, monkeypatch):
    """record_prediction should insert a row into analyst_predictions."""
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine", lambda: db_engine)
    from app.engines.analyst_calibration import record_prediction

    ok = record_prediction(
        symbol="AAPL",
        predicted_target=200.0,
        predicted_view="POSITIVE",
        methodology_used=["revenue_dcf", "ev_regression"],
        conviction=75,
        sector="Technology",
        current_price=180.0,
        region="us",
    )
    assert ok is True

    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT symbol, predicted_target, predicted_view, methodology_used, conviction, sector "
            "FROM analyst_predictions WHERE symbol = 'AAPL'"
        )).fetchone()
    assert row is not None
    assert row[0] == "AAPL"
    assert float(row[1]) == 200.0
    assert row[2] == "POSITIVE"
    methods = json.loads(row[3])
    assert "revenue_dcf" in methods
    assert int(row[4]) == 75
    assert row[5] == "Technology"


def test_record_prediction_with_conn(db_engine, monkeypatch):
    """record_prediction should work when given an existing connection."""
    from app.engines.analyst_calibration import record_prediction

    with db_engine.connect() as conn:
        ok = record_prediction(
            symbol="MSFT",
            predicted_target=400.0,
            predicted_view="NEUTRAL",
            methodology_used=["peer_regression"],
            conviction=50,
            sector="Technology",
            current_price=380.0,
            conn=conn,
        )
        conn.commit()
    assert ok is True

    with db_engine.connect() as conn:
        count = conn.execute(text(
            "SELECT COUNT(*) FROM analyst_predictions WHERE symbol = 'MSFT'"
        )).scalar()
    assert count == 1


# ---------------------------------------------------------------------------
# Phase 7.6d — defensive int coercion for Opus tool-call malformation
# ---------------------------------------------------------------------------


def test_coerce_int_defensive_passes_clean_int():
    from app.engines.analyst_calibration import _coerce_int_defensive
    assert _coerce_int_defensive(75) == 75
    assert _coerce_int_defensive(0) == 0
    assert _coerce_int_defensive(-5) == -5
    assert _coerce_int_defensive(None) is None


def test_coerce_int_defensive_strips_xml_trailer():
    """Regression for the observed Opus failure: conviction arrived as
    `55</conviction_score>\\n<parameter name=\"risks\">[...`"""
    from app.engines.analyst_calibration import _coerce_int_defensive
    assert _coerce_int_defensive("55</conviction_score>\n<parameter>") == 55
    assert _coerce_int_defensive("72<EOF>") == 72
    assert _coerce_int_defensive("0garbage") == 0


def test_coerce_int_defensive_handles_float_strings():
    from app.engines.analyst_calibration import _coerce_int_defensive
    assert _coerce_int_defensive(75.6) == 75
    assert _coerce_int_defensive("75.6") == 75  # leading digits only


def test_coerce_int_defensive_returns_none_on_unparseable():
    from app.engines.analyst_calibration import _coerce_int_defensive
    assert _coerce_int_defensive("abc") is None
    assert _coerce_int_defensive("") is None
    assert _coerce_int_defensive([1, 2, 3]) is None


def test_record_prediction_accepts_malformed_conviction(db_engine, monkeypatch):
    """End-to-end: record_prediction must persist even when Opus 4.7 emits
    conviction as the XML-contaminated string that broke Phase 7.6a smoke."""
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine", lambda: db_engine)
    from app.engines.analyst_calibration import record_prediction

    # The exact shape that broke persistence in Phase 7.6a TSLA smoke
    malformed = '55</conviction_score>\n<parameter name="risks">["FSD regulatory timeline"]'
    ok = record_prediction(
        symbol="TSLA",
        predicted_target=307.0,
        predicted_view="NEGATIVE",
        methodology_used=["scenario_blended_multi_method"],
        conviction=malformed,  # pretend Opus emitted this
        sector="Consumer Cyclical",
        current_price=417.0,
        region="us",
    )
    assert ok is True

    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT conviction FROM analyst_predictions WHERE symbol = 'TSLA'"
        )).fetchone()
    assert row is not None
    # Should have extracted the leading 55
    assert int(row[0]) == 55


def test_record_prediction_handles_none_methods(db_engine, monkeypatch):
    """record_prediction with methodology_used=None should store empty list."""
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine", lambda: db_engine)
    from app.engines.analyst_calibration import record_prediction

    ok = record_prediction(
        symbol="GOOG",
        predicted_target=150.0,
        predicted_view="NEGATIVE",
        methodology_used=None,
        conviction=30,
        sector="Communication Services",
        current_price=160.0,
    )
    assert ok is True

    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT methodology_used FROM analyst_predictions WHERE symbol = 'GOOG'"
        )).fetchone()
    methods = json.loads(row[0])
    assert methods == []


def test_record_prediction_returns_false_on_error(monkeypatch):
    """record_prediction should return False (not raise) on DB errors."""
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine",
                        lambda: (_ for _ in ()).throw(RuntimeError("no db")))
    from app.engines.analyst_calibration import record_prediction

    ok = record_prediction(
        symbol="FAIL",
        predicted_target=100.0,
        predicted_view="POSITIVE",
        methodology_used=[],
        conviction=50,
        sector="Test",
        current_price=90.0,
    )
    assert ok is False


# ---------------------------------------------------------------------------
# run_calibration_update
# ---------------------------------------------------------------------------

def test_run_calibration_disabled(monkeypatch):
    """When CALIBRATION_ENABLED=False, should skip."""
    monkeypatch.setattr("app.engines.analyst_calibration.CALIBRATION_ENABLED", False)
    from app.engines.analyst_calibration import run_calibration_update
    result = run_calibration_update()
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_run_calibration_empty_db(db_engine, monkeypatch):
    """Calibration on empty DB should succeed with 0 updates."""
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analyst_calibration.CALIBRATION_ENABLED", True)
    from app.engines.analyst_calibration import run_calibration_update
    result = run_calibration_update(region="us")
    assert result["ok"] is True
    assert result["predictions_updated"] == 0
    assert result["accuracy_records"] == 0


# ---------------------------------------------------------------------------
# _fill_actual_prices
# ---------------------------------------------------------------------------

def test_fill_actual_prices_with_data(db_engine, monkeypatch):
    """_fill_actual_prices should fill in actual prices for old enough predictions."""
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine", lambda: db_engine)
    from app.engines.analyst_calibration import _fill_actual_prices

    # Insert a prediction from 4 months ago (old enough for 3m horizon)
    old_ts = (datetime.now(timezone.utc) - timedelta(days=120)).isoformat()
    target_date = datetime.now(timezone.utc) - timedelta(days=120) + timedelta(days=91)

    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO analyst_predictions "
            "(symbol, region, run_ts, predicted_target, predicted_view, methodology_used, conviction, sector) "
            "VALUES ('AAPL', 'us', :ts, 200.0, 'POSITIVE', '[]', 75, 'Technology')"
        ), {"ts": old_ts})

        # Insert market price data around the target date
        for offset in range(-3, 4):
            d = target_date + timedelta(days=offset)
            conn.execute(text(
                "INSERT INTO market_price_daily (symbol, region, ts, close, volume) "
                "VALUES ('AAPL', 'us', :ts, 210.0, 1000000)"
            ), {"ts": d.strftime("%Y-%m-%d")})

        conn.commit()
        updated = _fill_actual_prices(conn, "us")
        conn.commit()

    assert updated >= 1

    # Verify the actual price was filled
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT actual_price_3m, error_3m FROM analyst_predictions WHERE symbol = 'AAPL'"
        )).fetchone()
    assert row[0] is not None  # actual_price_3m filled
    assert row[1] is not None  # error_3m computed


# ---------------------------------------------------------------------------
# _get_price_at_offset — regression cover for the prod-only resolver failure
#
# The resolver silently filled zero prices on Postgres for months. Two causes,
# both invisible to the SQLite suite:
#   (a) Postgres returns `datetime` for TIMESTAMPTZ (SQLite returns `str`), and
#       the old code called run_ts.replace("Z", "+00:00") unconditionally →
#       TypeError on a datetime, swallowed by a bare except.
#   (b) `:target::timestamp` is not parameterized by SQLAlchemy → Postgres
#       syntax error → aborted transaction → every later statement failed too.
# The test below pins (a) portably; (b) is gone because the query no longer
# uses dialect-specific casts.
# ---------------------------------------------------------------------------

def _seed_price(conn, symbol, when, close):
    conn.execute(text(
        "INSERT INTO market_price_daily (symbol, region, ts, close, volume) "
        "VALUES (:s, 'us', :ts, :c, 1000000)"
    ), {"s": symbol, "ts": when.strftime("%Y-%m-%d"), "c": close})


def test_get_price_at_offset_accepts_datetime_run_ts(db_engine):
    """A datetime run_ts (what Postgres hands back) must resolve, not silently
    return None. Before the fix this raised TypeError internally → None."""
    from app.engines.analyst_calibration import _get_price_at_offset

    run_dt = datetime.now(timezone.utc) - timedelta(days=120)
    target_date = run_dt + timedelta(days=91)
    with db_engine.connect() as conn:
        _seed_price(conn, "MSFT", target_date, 321.0)
        conn.commit()
        # pass a real datetime, not an ISO string
        px = _get_price_at_offset(conn, "MSFT", run_dt, 63, "us")

    assert px == 321.0


def test_get_price_at_offset_picks_closest_not_latest(db_engine):
    """Must return the price nearest the target date. The old SQLite fallback
    ordered by `ts DESC` and returned the LATEST row in the ±5d window, biasing
    every resolved price toward the far edge."""
    from app.engines.analyst_calibration import _get_price_at_offset

    run_dt = datetime.now(timezone.utc) - timedelta(days=120)
    target_date = run_dt + timedelta(days=91)
    with db_engine.connect() as conn:
        _seed_price(conn, "NVDA", target_date, 100.0)                        # exact target
        _seed_price(conn, "NVDA", target_date + timedelta(days=4), 999.0)    # latest in window
        conn.commit()
        px = _get_price_at_offset(conn, "NVDA", run_dt, 63, "us")

    assert px == 100.0, "should pick the closest price, not the most recent"


def test_get_price_at_offset_returns_none_outside_window(db_engine):
    """No price near the horizon → None (the prediction stays unresolved)."""
    from app.engines.analyst_calibration import _get_price_at_offset

    run_dt = datetime.now(timezone.utc) - timedelta(days=120)
    with db_engine.connect() as conn:
        # only a price far outside the ±5d window around run_ts+91d
        _seed_price(conn, "TSLA", run_dt + timedelta(days=40), 250.0)
        conn.commit()
        px = _get_price_at_offset(conn, "TSLA", run_dt, 63, "us")

    assert px is None


def test_get_price_at_offset_handles_unparseable_run_ts(db_engine):
    """Garbage run_ts must return None rather than raise."""
    from app.engines.analyst_calibration import _get_price_at_offset

    with db_engine.connect() as conn:
        assert _get_price_at_offset(conn, "AAPL", "not-a-date", 63, "us") is None
        assert _get_price_at_offset(conn, "AAPL", None, 63, "us") is None


# ---------------------------------------------------------------------------
# _compute_methodology_accuracy
# ---------------------------------------------------------------------------

def test_compute_methodology_accuracy_min_sample(db_engine, monkeypatch):
    """Groups with fewer than MIN_SAMPLE predictions should be skipped."""
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analyst_calibration._MIN_SAMPLE_SIZE", 10)
    from app.engines.analyst_calibration import _compute_methodology_accuracy

    # Insert only 3 predictions with filled actuals (below min sample of 10)
    with db_engine.connect() as conn:
        for i in range(3):
            conn.execute(text(
                "INSERT INTO analyst_predictions "
                "(symbol, region, run_ts, predicted_target, predicted_view, "
                "methodology_used, conviction, sector, actual_price_3m, error_3m) "
                "VALUES (:sym, 'us', :ts, 200.0, 'POSITIVE', :methods, 75, 'Technology', 210.0, 0.05)"
            ), {
                "sym": f"SYM{i}",
                "ts": datetime.now(timezone.utc).isoformat(),
                "methods": json.dumps(["revenue_dcf"]),
            })
        conn.commit()
        records = _compute_methodology_accuracy(conn)
        conn.commit()

    assert records == 0  # Below min sample — no accuracy records written


def test_compute_methodology_accuracy_sufficient_sample(db_engine, monkeypatch):
    """Groups meeting MIN_SAMPLE should produce accuracy records."""
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analyst_calibration._MIN_SAMPLE_SIZE", 3)
    from app.engines.analyst_calibration import _compute_methodology_accuracy

    # Insert 5 predictions with filled actuals (above min sample of 3).
    # PR-0.4 hit definition: predicted direction vs ENTRY price — seed an
    # entry price row per symbol so the direction is judgeable.
    with db_engine.connect() as conn:
        run_ts = datetime.now(timezone.utc)
        for i in range(5):
            target = 200.0
            entry = 195.0
            actual = 210.0 if i < 3 else 190.0  # 3 up-moves, 2 down-moves
            error = (actual - target) / target
            conn.execute(text(
                "INSERT INTO analyst_predictions "
                "(symbol, region, run_ts, predicted_target, predicted_view, "
                "methodology_used, conviction, sector, actual_price_3m, error_3m) "
                "VALUES (:sym, 'us', :ts, :target, 'POSITIVE', :methods, 75, 'Technology', :actual, :error)"
            ), {
                "sym": f"SYM{i}",
                "ts": run_ts.isoformat(),
                "methods": json.dumps(["revenue_dcf"]),
                "target": target,
                "actual": actual,
                "error": error,
            })
            conn.execute(text(
                "INSERT INTO market_price_daily (symbol, region, ts, close) "
                "VALUES (:sym, 'us', :ts, :close)"
            ), {"sym": f"SYM{i}",
                "ts": (run_ts - timedelta(days=1)).isoformat(),
                "close": entry})
        conn.commit()
        records = _compute_methodology_accuracy(conn)
        conn.commit()

    assert records >= 1  # At least one (methodology, sector) group written


# ---------------------------------------------------------------------------
# fetch_calibration_context
# ---------------------------------------------------------------------------

def test_fetch_calibration_context_no_data(db_engine, monkeypatch):
    """With no accuracy data, should return None."""
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine", lambda: db_engine)
    from app.engines.analyst_calibration import fetch_calibration_context
    result = fetch_calibration_context("Technology")
    assert result is None


def test_fetch_calibration_context_none_sector():
    """None sector should return None immediately."""
    from app.engines.analyst_calibration import fetch_calibration_context
    assert fetch_calibration_context(None) is None


def test_fetch_calibration_context_with_data(db_engine, monkeypatch):
    """With accuracy data, should return formatted context string."""
    monkeypatch.setattr("app.engines.analyst_calibration.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analyst_calibration._MIN_SAMPLE_SIZE", 1)

    # Seed methodology_accuracy directly
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO methodology_accuracy "
            "(methodology, sector, time_horizon_days, hit_rate, mape, sample_size, updated_at) "
            "VALUES ('revenue_dcf', 'Technology', 63, 0.72, 0.12, 34, :ts)"
        ), {"ts": datetime.now(timezone.utc).isoformat()})
        conn.commit()

    from app.engines.analyst_calibration import fetch_calibration_context
    result = fetch_calibration_context("Technology")
    assert result is not None
    assert "Technology" in result
    assert "revenue_dcf" in result
    assert "72%" in result
    assert "N=34" in result


# ---------------------------------------------------------------------------
# DIRECTION_MAP
# ---------------------------------------------------------------------------

def test_direction_map_covers_both_formats():
    """Both legacy (BUY/HOLD/SELL) and v2 (POSITIVE/NEUTRAL/NEGATIVE) should be mapped."""
    from app.engines.analyst_calibration import _DIRECTION_MAP
    assert _DIRECTION_MAP["BUY"] == 1
    assert _DIRECTION_MAP["POSITIVE"] == 1
    assert _DIRECTION_MAP["HOLD"] == 0
    assert _DIRECTION_MAP["NEUTRAL"] == 0
    assert _DIRECTION_MAP["SELL"] == -1
    assert _DIRECTION_MAP["NEGATIVE"] == -1


# ---------------------------------------------------------------------------
# HORIZON_DAYS
# ---------------------------------------------------------------------------

def test_horizon_days_values():
    """Verify trading day offsets for evaluation windows."""
    from app.engines.analyst_calibration import _HORIZON_DAYS
    assert _HORIZON_DAYS["3m"] == 63
    assert _HORIZON_DAYS["6m"] == 126
    assert _HORIZON_DAYS["12m"] == 252
