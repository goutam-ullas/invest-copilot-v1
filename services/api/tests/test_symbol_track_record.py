"""M2.3 — per-symbol track record for the verdict trust line.

compute_symbol_track_record reuses the aggregate fetch/hit logic, post-filtered
to one symbol. Returns None when there are no EVALUATED predictions (so the UI
shows an honest 'building track record' state, not a fake hit-rate).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import track_record_engine as tre


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    return eng


def _seed(eng, symbol, days_ago, entry, actual, view="POSITIVE", target=120.0):
    run_ts = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
    with eng.begin() as conn:
        conn.execute(
            text("INSERT INTO market_price_daily (symbol, region, ts, close, volume) "
                 "VALUES (:s, 'us', :ts, :c, 1)"),
            {"s": symbol, "ts": run_ts, "c": entry},
        )
        conn.execute(
            text("INSERT INTO analyst_predictions "
                 "(symbol, region, run_ts, predicted_view, predicted_target, conviction, actual_price_12m) "
                 "VALUES (:s, 'us', :ts, :v, :t, 70, :a)"),
            {"s": symbol, "ts": run_ts, "v": view, "t": target, "a": actual},
        )


def test_none_when_no_predictions(db_engine):
    assert tre.compute_symbol_track_record("ZZZZ") is None


def test_positive_call_that_worked_is_a_hit(db_engine):
    # POSITIVE call, price +30% → directional hit + reached the $120 target.
    _seed(db_engine, "NVDA", days_ago=400, entry=100.0, actual=130.0, view="POSITIVE", target=120.0)
    r = tre.compute_symbol_track_record("NVDA")
    assert r is not None
    assert r["symbol"] == "NVDA"
    assert r["evaluated_count"] == 1
    assert r["hits"] == 1
    assert r["hit_rate"] == 1.0
    assert r["view"] == "POSITIVE"
    assert r["reached_target_rate"] == 1.0


def test_positive_call_that_failed_is_a_miss(db_engine):
    # POSITIVE call but price fell 20% → miss.
    _seed(db_engine, "BAD", days_ago=400, entry=100.0, actual=80.0, view="POSITIVE", target=120.0)
    r = tre.compute_symbol_track_record("BAD")
    assert r is not None
    assert r["evaluated_count"] == 1
    assert r["hits"] == 0
    assert r["hit_rate"] == 0.0


def test_mixed_record_aggregates(db_engine):
    # Two evaluated POSITIVE calls for the same symbol: one hit, one miss → 1/2.
    _seed(db_engine, "MIX", days_ago=500, entry=100.0, actual=140.0, view="POSITIVE", target=120.0)
    _seed(db_engine, "MIX", days_ago=420, entry=100.0, actual=95.0, view="POSITIVE", target=120.0)
    r = tre.compute_symbol_track_record("MIX")
    assert r is not None
    assert r["evaluated_count"] == 2
    assert r["hits"] == 1
    assert r["hit_rate"] == 0.5


def test_unevaluated_prediction_returns_none(db_engine):
    # A prediction with no actual_price_12m yet is not evaluated → None.
    run_ts = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    with db_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO analyst_predictions (symbol, region, run_ts, predicted_view, conviction) "
                 "VALUES ('NEW', 'us', :ts, 'POSITIVE', 65)"),
            {"ts": run_ts},
        )
    assert tre.compute_symbol_track_record("NEW") is None
