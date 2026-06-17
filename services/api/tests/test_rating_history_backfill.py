# tests/test_rating_history_backfill.py
"""Tests for backfilling monthly sell_side_ratings from FMP grades-historical."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _recent_months(n: int) -> list[str]:
    """First-of-month 'YYYY-MM-DD' strings for the last n months, newest-first."""
    now = datetime.now(tz=timezone.utc)
    out = []
    y, m = now.year, now.month
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}-01")
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    return out


def _fake_grades(symbol: str, n: int = 5):
    rows = []
    for i, date in enumerate(_recent_months(n)):
        rows.append({
            "symbol": symbol, "date": date,
            "analystRatingsStrongBuy": 10 + i,
            "analystRatingsBuy": 12,
            "analystRatingsHold": 6,
            "analystRatingsSell": 1,
            "analystRatingsStrongSell": 0,
        })
    return rows


def test_backfill_inserts_monthly_rows(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr(
        "app.engines.consensus_engine.fmp_client._get",
        lambda path, params=None: _fake_grades(params["symbol"]) if path == "grades-historical" else None,
    )

    from app.engines.consensus_engine import backfill_rating_history
    res = backfill_rating_history(["TEST"])
    assert res["ok"] is True
    assert res["inserted"] == 5
    assert res["covered"] == 1

    with db_engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT buy_count, hold_count, sell_count, strong_buy_count,
                   strong_sell_count, consensus_rating, source, target_mean
            FROM sell_side_ratings
            WHERE symbol = 'TEST' AND source = 'fmp-grades-hist'
            ORDER BY run_ts ASC
        """)).fetchall()
    assert len(rows) == 5
    for r in rows:
        total = r[0] + r[1] + r[2] + r[3] + r[4]
        expected = (r[3] * 5 + r[0] * 4 + r[1] * 3 + r[2] * 2 + r[4] * 1) / total
        assert abs(float(r[5]) - expected) < 1e-6
        assert r[6] == "fmp-grades-hist"
        assert r[7] is None  # no historical targets on this path


def test_backfill_is_idempotent(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr(
        "app.engines.consensus_engine.fmp_client._get",
        lambda path, params=None: _fake_grades(params["symbol"]) if path == "grades-historical" else None,
    )
    from app.engines.consensus_engine import backfill_rating_history

    first = backfill_rating_history(["TEST"])
    assert first["inserted"] == 5
    second = backfill_rating_history(["TEST"])
    assert second["inserted"] == 0  # all months already present

    with db_engine.connect() as conn:
        count = conn.execute(text(
            "SELECT COUNT(*) FROM sell_side_ratings WHERE symbol='TEST' AND source='fmp-grades-hist'"
        )).scalar()
    assert count == 5


def test_count_guard_skips_fetch_when_enough_months(db_engine, monkeypatch):
    """A symbol with ≥3 distinct months already present makes no FMP call."""
    # Seed 3 distinct recent months from a different source.
    months = _recent_months(3)
    with db_engine.connect() as conn:
        for d in months:
            conn.execute(text("""
                INSERT INTO sell_side_ratings
                  (symbol, region, buy_count, hold_count, sell_count,
                   strong_buy_count, strong_sell_count, consensus_rating, source, run_ts)
                VALUES ('SEED', 'us', 10, 5, 0, 5, 0, 4.2, 'fmp', :ts)
            """), {"ts": f"{d} 00:00:00"})
        conn.commit()

    calls = {"n": 0}

    def _spy(path, params=None):
        calls["n"] += 1
        return _fake_grades(params["symbol"])

    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client._get", _spy)

    from app.engines.consensus_engine import backfill_rating_history
    res = backfill_rating_history(["SEED"])
    assert res["inserted"] == 0
    assert calls["n"] == 0  # count-guard short-circuited before the fetch


def test_backfill_no_data_is_safe(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr(
        "app.engines.consensus_engine.fmp_client._get",
        lambda path, params=None: None,
    )
    from app.engines.consensus_engine import backfill_rating_history
    res = backfill_rating_history(["NODATA"])
    assert res["ok"] is True
    assert res["inserted"] == 0
    assert res["covered"] == 0


def test_backfill_skips_zero_total_and_old_months(db_engine, monkeypatch):
    def grades(path, params=None):
        if path != "grades-historical":
            return None
        sym = params["symbol"]
        return [
            {"symbol": sym, "date": _recent_months(1)[0],
             "analystRatingsStrongBuy": 0, "analystRatingsBuy": 0, "analystRatingsHold": 0,
             "analystRatingsSell": 0, "analystRatingsStrongSell": 0},  # zero total → skip
            {"symbol": sym, "date": "2018-01-01",
             "analystRatingsStrongBuy": 5, "analystRatingsBuy": 5, "analystRatingsHold": 1,
             "analystRatingsSell": 0, "analystRatingsStrongSell": 0},  # too old → skip
            {"symbol": sym, "date": _recent_months(2)[1],
             "analystRatingsStrongBuy": 3, "analystRatingsBuy": 4, "analystRatingsHold": 2,
             "analystRatingsSell": 0, "analystRatingsStrongSell": 0},  # valid
        ]
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client._get", grades)
    from app.engines.consensus_engine import backfill_rating_history
    res = backfill_rating_history(["MIX"])
    assert res["inserted"] == 1
