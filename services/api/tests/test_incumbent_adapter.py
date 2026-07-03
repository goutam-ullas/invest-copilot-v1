# tests/test_incumbent_adapter.py
"""PR-0.3 — mapping persisted lead_analyst:v1 verdicts into forecast_ledger."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.engines.expectations import common, incumbent_adapter
from app.migrations.runner import run_migrations

NOW = datetime.now(timezone.utc)


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                run_ts TEXT,
                model_version TEXT,
                view TEXT,
                conviction INTEGER,
                upside_pct REAL,
                target_range TEXT,
                checklist_json TEXT,
                price_snapshot TEXT
            )
        """))
    monkeypatch.setattr(common, "get_engine", lambda: eng)
    monkeypatch.setenv("XE_INCUMBENT_LEDGER_ENABLED", "1")
    return eng


def _seed_verdict(conn, symbol="AAPL", days_ago=10, view="POSITIVE",
                  conviction=72, model_version="lead_analyst:v1",
                  target_range=None, checklist=None, price=100.0,
                  hours_offset=0, at=None):
    # `at` pins an absolute run_ts so same-calendar-day dedup tests can't
    # straddle midnight (hours_offset math is wall-clock dependent).
    run_ts = at if at is not None else NOW - timedelta(days=days_ago, hours=hours_offset)
    tr = target_range if target_range is not None else {
        "available": True, "target_low": 80.0, "target_base": 115.0,
        "target_high": 140.0,
    }
    cl = checklist if checklist is not None else {
        "scenario_probabilities": {"bull": 0.35, "base": 0.45, "bear": 0.20},
        "stress_summary": {"expected_price": 112.5},
    }
    conn.execute(text("""
        INSERT INTO analyst_research
          (symbol, region, run_ts, model_version, view, conviction, upside_pct,
           target_range, checklist_json, price_snapshot)
        VALUES (:s, 'us', :ts, :mv, :v, :c, :u, :tr, :cl, :ps)
    """), {"s": symbol, "ts": run_ts.isoformat(), "mv": model_version,
           "v": view, "c": conviction, "u": 0.15,
           "tr": json.dumps(tr), "cl": json.dumps(cl),
           "ps": json.dumps({"price": price}) if price else None})
    return run_ts


def _ledger_rows(conn, symbol=None):
    q = ("SELECT symbol, model_version, object_type, horizon_days, payload_json, "
         "spot_at_publish, resolve_at, run_ts FROM forecast_ledger")
    if symbol:
        q += f" WHERE symbol = '{symbol}'"
    return conn.execute(text(q)).fetchall()


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("XE_INCUMBENT_LEDGER_ENABLED", raising=False)
    result = incumbent_adapter.run_incumbent_backfill()
    assert result["ok"] is True and result.get("skipped") is True


def test_backfill_writes_both_objects(db_engine):
    with db_engine.begin() as conn:
        _seed_verdict(conn)
    result = incumbent_adapter.run_incumbent_backfill()
    assert result["ok"] is True
    assert result["rows_written"] == 2

    with db_engine.connect() as conn:
        rows = _ledger_rows(conn, "AAPL")
    by_type = {r[2]: r for r in rows}
    assert set(by_type) == {"price_quantiles", "event_prob"}

    pq = json.loads(by_type["price_quantiles"][4])
    assert pq["quantiles"] == {"p10": 80.0, "p50": 115.0, "p90": 140.0}
    # expected price resolved from stress_summary (the gotcha path)
    assert pq["expected_price"] == 112.5
    # 12-month target → 365 CALENDAR days (the ledger's horizon unit)
    assert by_type["price_quantiles"][3] == 365
    assert by_type["price_quantiles"][5] == 100.0  # spot from price_snapshot

    ep = json.loads(by_type["event_prob"][4])
    events = {e["key"]: e for e in ep["events"]}
    assert events["bull"]["p"] == 0.35
    assert events["bull"]["kind"] == "return_above"
    assert events["bear"]["threshold"] == -0.10
    assert events["base"]["kind"] == "return_within"


def test_expected_price_top_level_wins(db_engine):
    with db_engine.begin() as conn:
        _seed_verdict(conn, symbol="MSFT", checklist={
            "expected_price": 250.0,
            "stress_summary": {"expected_price": 240.0},
            "scenario_probabilities": {"bull": 0.3, "base": 0.5, "bear": 0.2},
        }, target_range={"available": True, "target_low": 200.0,
                         "target_base": 250.0, "target_high": 300.0})
    incumbent_adapter.run_incumbent_backfill()
    with db_engine.connect() as conn:
        rows = _ledger_rows(conn, "MSFT")
    pq = next(json.loads(r[4]) for r in rows if r[2] == "price_quantiles")
    assert pq["expected_price"] == 250.0


def test_idempotent_rerun(db_engine):
    with db_engine.begin() as conn:
        _seed_verdict(conn)
    r1 = incumbent_adapter.run_incumbent_backfill()
    r2 = incumbent_adapter.run_incumbent_backfill()
    assert r1["rows_written"] == 2
    assert r2["rows_written"] == 0


def test_day_dedupe_keeps_latest(db_engine):
    # A fixed calendar day (midnight-safe) so the two intraday runs cannot
    # straddle a date boundary regardless of the current wall-clock.
    day = (NOW - timedelta(days=5)).replace(hour=0, minute=0, second=0, microsecond=0)
    with db_engine.begin() as conn:
        # two runs on the same day → only the latest maps
        _seed_verdict(conn, symbol="NVDA", at=day + timedelta(hours=6), price=95.0)
        _seed_verdict(conn, symbol="NVDA", at=day + timedelta(hours=20), price=100.0)
    result = incumbent_adapter.run_incumbent_backfill()
    assert result["rows_written"] == 2  # one verdict × two object types
    with db_engine.connect() as conn:
        rows = _ledger_rows(conn, "NVDA")
    assert all(r[5] == 100.0 for r in rows)  # latest run's spot won


def test_second_sweep_same_day_not_duplicated(db_engine):
    """Cross-sweep symbol-day dedup: a symbol swept once and then
    RE-ANALYZED later the same day (event-driven reanalysis — new run_ts,
    so the ledger unique key would not fire) must NOT gain a second ledger
    row for that day on the next sweep."""
    day = (NOW - timedelta(days=5)).replace(hour=0, minute=0, second=0, microsecond=0)
    with db_engine.begin() as conn:
        _seed_verdict(conn, symbol="NVDA", at=day + timedelta(hours=8), price=95.0)
    r1 = incumbent_adapter.run_incumbent_backfill()
    assert r1["rows_written"] == 2
    # event-driven re-analysis later the same calendar day (new run_ts, so the
    # ledger unique key would not fire — cross-sweep symbol-day dedup must)
    with db_engine.begin() as conn:
        _seed_verdict(conn, symbol="NVDA", at=day + timedelta(hours=18), price=100.0)
    r2 = incumbent_adapter.run_incumbent_backfill()
    assert r2["rows_written"] == 0
    with db_engine.connect() as conn:
        rows = _ledger_rows(conn, "NVDA")
    # one row per (symbol-day, object_type) — the first sweep's rows kept
    assert len(rows) == 2
    assert all(r[5] == 95.0 for r in rows)


def test_unavailable_target_range_skipped(db_engine):
    with db_engine.begin() as conn:
        _seed_verdict(conn, symbol="TSLA",
                      target_range={"available": False},
                      checklist={})  # no scenario probs either
    result = incumbent_adapter.run_incumbent_backfill()
    assert result["rows_written"] == 0
    assert result["skipped_no_data"] == 1


def test_degenerate_target_ordering_rejected(db_engine):
    with db_engine.begin() as conn:
        _seed_verdict(conn, symbol="AMD", target_range={
            "available": True, "target_low": 150.0, "target_base": 115.0,
            "target_high": 140.0,  # low > base → not a valid quantile triple
        }, checklist={})
    result = incumbent_adapter.run_incumbent_backfill()
    assert result["rows_written"] == 0


def test_legacy_model_versions_excluded(db_engine):
    with db_engine.begin() as conn:
        _seed_verdict(conn, symbol="KO", model_version="analyst.py:v5")
    result = incumbent_adapter.run_incumbent_backfill()
    assert result["rows_seen"] == 0
    assert result["rows_written"] == 0


def test_sweep_since_filter(db_engine):
    with db_engine.begin() as conn:
        _seed_verdict(conn, symbol="OLD1", days_ago=40)
        _seed_verdict(conn, symbol="NEW1", days_ago=2)
    result = incumbent_adapter.run_incumbent_sweep(lookback_days=7)
    assert result["ok"] is True
    with db_engine.connect() as conn:
        rows = _ledger_rows(conn)
    syms = {r[0] for r in rows}
    assert syms == {"NEW1"}


def test_resolver_scores_adapted_rows(db_engine, monkeypatch):
    """End-to-end: adapted verdict rows are scoreable by the resolver."""
    from app.engines.expectations import forecast_resolver
    monkeypatch.setenv("XE_FORECAST_RESOLUTION_ENABLED", "1")
    with db_engine.begin() as conn:
        run_ts = _seed_verdict(conn, symbol="AAPL", days_ago=372)
        # entry + exit prices around the 365d (calendar) horizon
        conn.execute(text(
            "INSERT INTO market_price_daily (symbol, region, ts, close) "
            "VALUES ('AAPL', 'us', :t, 100.0)"), {"t": run_ts.isoformat()})
        conn.execute(text(
            "INSERT INTO market_price_daily (symbol, region, ts, close) "
            "VALUES ('AAPL', 'us', :t, 130.0)"),
            {"t": (run_ts + timedelta(days=362)).isoformat()})
    incumbent_adapter.run_incumbent_backfill()
    result = forecast_resolver.run_forecast_resolution()
    assert result["resolved"] == 2
    with db_engine.connect() as conn:
        metrics = {r[0] for r in conn.execute(text(
            "SELECT metric FROM forecast_scores")).fetchall()}
    assert {"pinball", "crps", "coverage_hit", "brier"} <= metrics
