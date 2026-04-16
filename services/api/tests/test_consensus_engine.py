# tests/test_consensus_engine.py
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.consensus_engine import (
    run_consensus_refresh,
    run_earnings_backfill,
    fetch_consensus_signals,
    compute_beat_streak,
    compute_revision_momentum,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ---------------------------------------------------------------------------
# run_consensus_refresh
# ---------------------------------------------------------------------------

def test_run_consensus_refresh_empty(db_engine, monkeypatch):
    """Empty symbol list returns ok=True, count=0."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    result = run_consensus_refresh([])
    assert result["ok"] is True
    assert result["count"] == 0
    assert result["errors"] == 0


def test_consensus_disabled_skips(db_engine, monkeypatch):
    """CONSENSUS_ENABLED=False returns skipped=True without touching DB."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.consensus_engine.CONSENSUS_ENABLED", False)
    result = run_consensus_refresh(["AAPL"])
    assert result.get("skipped") is True
    assert result["ok"] is True


def test_run_consensus_refresh_finnhub_empty(db_engine, monkeypatch):
    """When Finnhub returns empty data, no rows written but ok=True."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_eps_estimates", lambda *a, **kw: [])
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_earnings_surprises", lambda *a, **kw: [])
    result = run_consensus_refresh(["AAPL"])
    assert result["ok"] is True
    assert result["count"] == 1   # _fetch_and_store returns True even on empty data


# ---------------------------------------------------------------------------
# fetch_consensus_signals
# ---------------------------------------------------------------------------

def test_fetch_consensus_signals_missing(db_engine, monkeypatch):
    """No data in DB → returns None."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    result = fetch_consensus_signals("AAPL")
    assert result is None


def test_fetch_consensus_signals_found(db_engine, monkeypatch):
    """Seeded consensus_estimates row → fetch returns correct dict with ntm_eps_est populated."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda *a, **kw: None)
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_price_target", lambda *a, **kw: {"targetMean": 195.0, "targetHigh": 220.0, "targetLow": 170.0})

    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO consensus_estimates
              (symbol, region, period_type, period_end, eps_est_mean,
               eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at)
            VALUES ('AAPL', 'us', 'annual', '2027-09-30', 7.50, 8.00, 7.00, NULL, 12, '2026-02-28T00:00:00')
        """))
        conn.commit()

    result = fetch_consensus_signals("AAPL")
    assert result is not None
    assert result["symbol"] == "AAPL"
    assert result["ntm_eps_est"] == pytest.approx(7.50)
    assert result["num_analysts"] == 12
    assert result["sell_side_pt_mean"] == pytest.approx(195.0)
    assert result["beat_streak"] == 0          # no earnings_actuals seeded
    assert result["beat_rate_8q"] is None


# ---------------------------------------------------------------------------
# compute_beat_streak
# ---------------------------------------------------------------------------

def test_compute_beat_streak_all_beats(db_engine, monkeypatch):
    """4 consecutive beats → streak=4, direction='beat'."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        for i, qtr in enumerate(["2025-09-30", "2025-06-30", "2025-03-31", "2024-12-31"]):
            conn.execute(text("""
                INSERT INTO earnings_actuals
                  (symbol, period_end, actual_eps, estimated_eps, surprise_pct, surprise_dir, source)
                VALUES ('MSFT', :pe, 3.0, 2.8, 7.1, 'beat', 'finnhub')
            """), {"pe": qtr})
        conn.commit()

    with db_engine.connect() as conn:
        result = compute_beat_streak("MSFT", conn)

    assert result["streak"] == 4
    assert result["direction"] == "beat"
    assert result["beat_rate_8q"] == pytest.approx(1.0)


def test_compute_beat_streak_miss_then_beats(db_engine, monkeypatch):
    """Most recent quarter is a miss → streak should be negative."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        entries = [
            ("2025-09-30", "miss"),
            ("2025-06-30", "beat"),
            ("2025-03-31", "beat"),
        ]
        for pe, sd in entries:
            conn.execute(text("""
                INSERT INTO earnings_actuals
                  (symbol, period_end, actual_eps, estimated_eps, surprise_pct, surprise_dir, source)
                VALUES ('GOOG', :pe, 1.0, 1.2, -10.0, :sd, 'finnhub')
            """), {"pe": pe, "sd": sd})
        conn.commit()

    with db_engine.connect() as conn:
        result = compute_beat_streak("GOOG", conn)

    assert result["streak"] == -1
    assert result["direction"] == "beat"   # 2/3 overall are beats


# ---------------------------------------------------------------------------
# compute_revision_momentum
# ---------------------------------------------------------------------------

def test_compute_revision_momentum_positive(db_engine, monkeypatch):
    """Two upward revisions → positive momentum sum."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO estimate_revisions
              (symbol, period_end, revision_date, eps_est_before, eps_est_after, revision_pct, direction)
            VALUES ('NVDA', '2026-12-31', '2026-02-01', 5.0, 5.5, 10.0, 'up')
        """))
        conn.execute(text("""
            INSERT INTO estimate_revisions
              (symbol, period_end, revision_date, eps_est_before, eps_est_after, revision_pct, direction)
            VALUES ('NVDA', '2026-12-31', '2026-02-15', 5.5, 5.8, 5.45, 'up')
        """))
        conn.commit()

    with db_engine.connect() as conn:
        result = compute_revision_momentum("NVDA", conn, lookback_days=90)

    assert result is not None
    assert result == pytest.approx(15.45)


def test_compute_revision_momentum_single_revision_returns_none(db_engine, monkeypatch):
    """Fewer than 2 revisions → None."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO estimate_revisions
              (symbol, period_end, revision_date, eps_est_before, eps_est_after, revision_pct, direction)
            VALUES ('AMD', '2026-12-31', '2026-02-01', 3.0, 3.1, 3.33, 'up')
        """))
        conn.commit()

    with db_engine.connect() as conn:
        result = compute_revision_momentum("AMD", conn, lookback_days=90)

    assert result is None


# ---------------------------------------------------------------------------
# Earnings backfill — lookback_quarters plumbing + batch helper
# ---------------------------------------------------------------------------


def test_fetch_and_store_threads_lookback_into_finnhub(db_engine, monkeypatch):
    """`_fetch_and_store(sym, conn, lookback_quarters=N)` must pass `limit=N`
    to `finnhub.get_earnings_surprises`. Without this plumbing, the Level-4
    feedback loop is starved — it needs 8 rows per symbol, which was the
    hardcoded prior default."""
    from app.engines import consensus_engine as ce

    captured: dict[str, int] = {}

    def fake_surprises(sym, limit=8, **kw):
        captured["limit"] = limit
        return []

    # Route FMP through Finnhub for simplicity (FMP path shares the same
    # underlying surprise fetcher).
    monkeypatch.setattr(ce, "CONSENSUS_SOURCE", "finnhub")
    monkeypatch.setattr(ce.finnhub, "get_eps_estimates", lambda *a, **kw: [])
    monkeypatch.setattr(ce.finnhub, "get_earnings_surprises", fake_surprises)

    with db_engine.connect() as conn:
        ok = ce._fetch_and_store("AAPL", conn, lookback_quarters=16)
        conn.commit()

    assert ok is True
    assert captured["limit"] == 16


def test_fetch_and_store_defaults_lookback_to_eight(db_engine, monkeypatch):
    """Regression guard: nightly scheduler callers don't pass the kwarg, so
    the default must stay at 8."""
    from app.engines import consensus_engine as ce

    captured: dict[str, int] = {}

    def fake_surprises(sym, limit=8, **kw):
        captured["limit"] = limit
        return []

    monkeypatch.setattr(ce, "CONSENSUS_SOURCE", "finnhub")
    monkeypatch.setattr(ce.finnhub, "get_eps_estimates", lambda *a, **kw: [])
    monkeypatch.setattr(ce.finnhub, "get_earnings_surprises", fake_surprises)

    with db_engine.connect() as conn:
        ce._fetch_and_store("AAPL", conn)
        conn.commit()

    assert captured["limit"] == 8


def test_run_earnings_backfill_happy_path(db_engine, monkeypatch):
    """Backfill helper commits and returns count/errors — no raising on
    mixed success/failure per symbol."""
    from app.engines import consensus_engine as ce

    calls: list[tuple[str, int]] = []

    def fake_surprises(sym, limit=8, **kw):
        calls.append((sym, limit))
        return []

    monkeypatch.setattr(ce, "get_engine", lambda: db_engine)
    monkeypatch.setattr(ce, "CONSENSUS_SOURCE", "finnhub")
    monkeypatch.setattr(ce.finnhub, "get_eps_estimates", lambda *a, **kw: [])
    monkeypatch.setattr(ce.finnhub, "get_earnings_surprises", fake_surprises)

    result = run_earnings_backfill(["NVDA", "AAPL", "MSFT"], lookback_quarters=16)
    assert result["ok"] is True
    assert result["count"] == 3
    assert result["errors"] == 0
    assert calls == [("NVDA", 16), ("AAPL", 16), ("MSFT", 16)]


def test_run_earnings_backfill_empty_list(db_engine, monkeypatch):
    """Empty input → zero work, still ok."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    result = run_earnings_backfill([])
    assert result == {"ok": True, "count": 0, "errors": 0}
