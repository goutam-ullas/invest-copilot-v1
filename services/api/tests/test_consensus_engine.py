# tests/test_consensus_engine.py
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.consensus_engine import (
    run_consensus_refresh,
    run_earnings_backfill,
    fetch_consensus_signals,
    compute_beat_streak,
    compute_revision_momentum,
    _ct_rating_history,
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


def test_rating_history_does_not_repeat_one_snapshot_across_all_slots(db_engine):
    now = datetime(2026, 9, 15, tzinfo=timezone.utc)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO sell_side_ratings
              (symbol, region, buy_count, hold_count, sell_count,
               strong_buy_count, strong_sell_count, consensus_rating, source, run_ts)
            VALUES ('NVDA', 'us', 30, 9, 0, 12, 0, 4.5, 'fmp', '2026-07-01 00:00:00')
        """))
        conn.commit()
        history = _ct_rating_history(conn, "NVDA", "us", now)

    assert len(history) == 3
    assert history[2]["as_of"] == "2026-07-01"
    assert history[2]["buy"] == 30
    assert history[0]["partial"] is True and history[0]["buy"] == 0
    assert history[1]["partial"] is True and history[1]["buy"] == 0
    assert len({h["as_of"] for h in history}) == 3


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


def test_q8h_returns_none_when_only_truly_stale_past_period(db_engine, monkeypatch):
    """Phase Q8h (2026-05-15) — when no future-period row exists AND the
    most-recent past-period row is older than 180 days, return None
    rather than serving stale data.

    Replicates the SLV/PSLV/ETH case: commodity/crypto ETFs have no
    analyst EPS consensus so FMP only stores past-dated rows that drift
    further into the past as time passes. Previously the fallback would
    serve them; now it honestly returns None."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda *a, **kw: None)
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_price_target", lambda *a, **kw: None)

    # Insert a row with period_end 3 years in the past (way beyond the
    # 180d staleness floor).
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO consensus_estimates
              (symbol, region, period_type, period_end, eps_est_mean,
               eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at)
            VALUES ('SLV', 'us', 'annual', '2022-06-30', 0.50, 0.55, 0.45, NULL, 1, '2026-05-14T00:00:00')
        """))
        conn.commit()

    result = fetch_consensus_signals("SLV")
    # Old behavior: would return the stale 2022 row. New behavior: None.
    assert result is None, (
        f"SLV with only 4-year-old past-period row should return None; got {result}"
    )


def test_q8h_serves_recent_past_period_within_180d(db_engine, monkeypatch):
    """Phase Q8h — when no future-period row exists BUT the most-recent
    past-period row is within 180 days, we still serve it (graceful
    degradation for symbols mid-fiscal-year-transition where the next
    fiscal year hasn't been published yet)."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda *a, **kw: None)
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_price_target", lambda *a, **kw: None)

    # period_end 30 days in the past — within the 180d window
    from datetime import datetime, timezone, timedelta
    recent_past = (datetime.now(tz=timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
    with db_engine.connect() as conn:
        conn.execute(text(f"""
            INSERT INTO consensus_estimates
              (symbol, region, period_type, period_end, eps_est_mean,
               eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at)
            VALUES ('XYZ', 'us', 'annual', '{recent_past}', 5.00, 5.50, 4.50, NULL, 8, '2026-05-14T00:00:00')
        """))
        conn.commit()

    result = fetch_consensus_signals("XYZ")
    # Within the 180-day staleness window → still serve it.
    assert result is not None
    assert result["ntm_eps_est"] == pytest.approx(5.00)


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
    # Use revision dates relative to "now" so the 90-day lookback window in
    # compute_revision_momentum always contains them — hardcoded calendar
    # dates rot and silently fall out of the window over time.
    now = datetime.now(tz=timezone.utc)
    d1 = (now - timedelta(days=20)).strftime("%Y-%m-%d")
    d2 = (now - timedelta(days=5)).strftime("%Y-%m-%d")
    with db_engine.connect() as conn:
        conn.execute(text(f"""
            INSERT INTO estimate_revisions
              (symbol, period_end, revision_date, eps_est_before, eps_est_after, revision_pct, direction)
            VALUES ('NVDA', '2026-12-31', '{d1}', 5.0, 5.5, 10.0, 'up')
        """))
        conn.execute(text(f"""
            INSERT INTO estimate_revisions
              (symbol, period_end, revision_date, eps_est_before, eps_est_after, revision_pct, direction)
            VALUES ('NVDA', '2026-12-31', '{d2}', 5.5, 5.8, 5.45, 'up')
        """))
        conn.commit()

    with db_engine.connect() as conn:
        result = compute_revision_momentum("NVDA", conn, lookback_days=90)

    assert result is not None
    assert result == pytest.approx(15.45)


def test_compute_revision_momentum_single_revision_returns_none(db_engine, monkeypatch):
    """Fewer than 2 revisions → None."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    recent = (datetime.now(tz=timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%d")
    with db_engine.connect() as conn:
        conn.execute(text(f"""
            INSERT INTO estimate_revisions
              (symbol, period_end, revision_date, eps_est_before, eps_est_after, revision_pct, direction)
            VALUES ('AMD', '2026-12-31', '{recent}', 3.0, 3.1, 3.33, 'up')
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


# ---------------------------------------------------------------------------
# Phase 1A: EPS dispersion + consensus conviction
# ---------------------------------------------------------------------------

def test_eps_dispersion_computed(db_engine, monkeypatch):
    """When eps_est_high/low/mean are all present, dispersion is computed."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda *a, **kw: None)
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_price_target", lambda *a, **kw: None)

    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO consensus_estimates
              (symbol, region, period_type, period_end, eps_est_mean,
               eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at)
            VALUES ('GOOG', 'us', 'annual', '2027-12-31', 10.00, 12.00, 8.00, NULL, 15, '2026-06-01T00:00:00')
        """))
        conn.commit()

    result = fetch_consensus_signals("GOOG")
    assert result is not None
    assert result["eps_est_high"] == pytest.approx(12.00)
    assert result["eps_est_low"] == pytest.approx(8.00)
    # (12 - 8) / |10| = 0.4
    assert result["eps_dispersion"] == pytest.approx(0.4)
    assert result["dispersion_signal"] == "high"


def test_eps_dispersion_low(db_engine, monkeypatch):
    """Tight consensus → dispersion_signal = 'low'."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda *a, **kw: None)
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_price_target", lambda *a, **kw: None)

    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO consensus_estimates
              (symbol, region, period_type, period_end, eps_est_mean,
               eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at)
            VALUES ('MSFT', 'us', 'annual', '2027-06-30', 14.00, 14.50, 13.80, NULL, 20, '2026-06-01T00:00:00')
        """))
        conn.commit()

    result = fetch_consensus_signals("MSFT")
    assert result is not None
    # (14.5 - 13.8) / |14| = 0.05
    assert result["eps_dispersion"] == pytest.approx(0.05, abs=0.01)
    assert result["dispersion_signal"] == "low"


def test_eps_dispersion_none_when_mean_zero(db_engine, monkeypatch):
    """eps_est_mean near zero → dispersion is None (avoid divide by zero)."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda *a, **kw: None)
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_price_target", lambda *a, **kw: None)

    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO consensus_estimates
              (symbol, region, period_type, period_end, eps_est_mean,
               eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at)
            VALUES ('SNAP', 'us', 'annual', '2027-12-31', 0.005, 0.10, -0.10, NULL, 8, '2026-06-01T00:00:00')
        """))
        conn.commit()

    result = fetch_consensus_signals("SNAP")
    assert result is not None
    assert result["eps_dispersion"] is None


def test_consensus_conviction_high(db_engine, monkeypatch):
    """High coverage + tight spread + strong beat rate → conviction = high."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda *a, **kw: None)
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_price_target", lambda *a, **kw: None)

    with db_engine.connect() as conn:
        # Tight spread (low dispersion), 15 analysts
        conn.execute(text("""
            INSERT INTO consensus_estimates
              (symbol, region, period_type, period_end, eps_est_mean,
               eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at)
            VALUES ('AAPL', 'us', 'annual', '2027-09-30', 7.50, 7.80, 7.30, NULL, 15, '2026-06-01T00:00:00')
        """))
        # Seed 8 beats for a high beat rate
        for qtr in ["2025-09-30", "2025-06-30", "2025-03-31", "2024-12-31",
                     "2024-09-30", "2024-06-30", "2024-03-31", "2023-12-31"]:
            conn.execute(text("""
                INSERT INTO earnings_actuals
                  (symbol, period_end, actual_eps, estimated_eps, surprise_pct, surprise_dir, source)
                VALUES ('AAPL', :pe, 2.0, 1.8, 11.0, 'beat', 'finnhub')
            """), {"pe": qtr})
        conn.commit()

    result = fetch_consensus_signals("AAPL")
    assert result is not None
    assert result["consensus_conviction"] == "high"
