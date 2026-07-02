# tests/test_conviction_accuracy.py
"""Tests for conviction_accuracy.py — compute_conviction_accuracy and compute_ops_data_freshness."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------

def _create_extra_tables(conn) -> None:
    """Create tables not in migrations (created dynamically by analyst/screener)."""
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS analyst_rankings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            analyst_view TEXT,
            conviction INTEGER,
            run_ts TEXT,
            checklist_json TEXT,
            price_snapshot TEXT,
            thesis TEXT,
            updated_at TEXT
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS market_price_daily (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            ts TEXT NOT NULL,
            close REAL,
            volume REAL,
            UNIQUE(symbol, ts)
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS screen_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            rank INTEGER,
            score_total REAL,
            run_ts TEXT
        )
    """))


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        _create_extra_tables(conn)
        conn.commit()
    return eng


def _ts_ago(days: float = 0, hours: float = 0) -> str:
    delta = timedelta(days=days, hours=hours)
    return (datetime.now(timezone.utc) - delta).isoformat()


def _date_ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")


def _seed_outcome(conn, symbol: str, conviction: int, days_ago: float,
                  realized_return: float, alpha: float | None = None,
                  view: str = "POSITIVE", region: str = "us",
                  horizon: int = 63, matured: bool = True):
    """PR-0.4: compute_conviction_accuracy reads matured verdict_outcomes."""
    conn.execute(text("""
        INSERT INTO verdict_outcomes
            (symbol, region, verdict_run_ts, model_version, view, conviction,
             horizon_days, entry_px, realized_return, benchmark_return, alpha,
             matured)
        VALUES (:sym, :region, :run_ts, 'lead_analyst:v1', :view, :conviction,
                :hz, 100.0, :ret, :bench, :alpha, :mat)
    """), {"sym": symbol, "region": region, "view": view,
           "conviction": conviction, "run_ts": _ts_ago(days=days_ago),
           "hz": horizon, "ret": realized_return,
           "bench": (realized_return - alpha) if alpha is not None else None,
           "alpha": alpha, "mat": matured})


# ---------------------------------------------------------------------------
# compute_conviction_accuracy — basic cases
# ---------------------------------------------------------------------------

def test_empty_table_returns_skipped(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals._verdict_reads.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.evals.conviction_accuracy.get_engine", lambda: db_engine)
    from app.evals.conviction_accuracy import compute_conviction_accuracy
    result = compute_conviction_accuracy(region="us", days=90)
    assert result["skipped"] is True
    assert result["total_calls"] == 0
    assert result["hit_rate"] is None


def test_no_mature_calls_returns_skipped(db_engine, monkeypatch):
    """Unmatured outcome rows must not count."""
    monkeypatch.setattr("app.evals.conviction_accuracy.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_outcome(conn, "AAPL", 75, days_ago=30, realized_return=0.1,
                      matured=False)  # horizon not elapsed yet
        conn.commit()
    from app.evals.conviction_accuracy import compute_conviction_accuracy
    result = compute_conviction_accuracy(region="us", days=90)
    assert result["skipped"] is True


def test_basic_hit_rate_no_spy(db_engine, monkeypatch):
    """3 wins + 2 losses, no benchmark leg → hit_rate=0.60 (return>0 fallback)."""
    monkeypatch.setattr("app.evals.conviction_accuracy.get_engine", lambda: db_engine)

    calls = [
        ("AAPL", 80, 0.20),   # +20% → beat
        ("MSFT", 75, 0.10),   # +10% → beat
        ("GOOG", 70, 0.05),   # +5%  → beat
        ("AMZN", 65, -0.10),  # -10% → miss
        ("META", 60, -0.15),  # -15% → miss
    ]
    with db_engine.connect() as conn:
        for sym, conv, ret in calls:
            _seed_outcome(conn, sym, conv, days_ago=100, realized_return=ret,
                          alpha=None)
        conn.commit()

    from app.evals.conviction_accuracy import compute_conviction_accuracy
    result = compute_conviction_accuracy(region="us", days=90)

    assert result["skipped"] is False
    assert result["effective_horizon_days"] == 63
    assert result["evaluated"] == 5
    assert result["buy_beat_sp500"] == 3
    assert abs(result["hit_rate"] - 0.60) < 0.001
    assert result["spy_available"] is False
    assert result["total_calls"] == 5


def test_hit_rate_with_spy_beats(db_engine, monkeypatch):
    """SPY returns 10%; calls with alpha > 0 beat, alpha < 0 miss."""
    monkeypatch.setattr("app.evals.conviction_accuracy.get_engine", lambda: db_engine)

    calls = [
        ("AAPL", 80, 0.25, 0.15),   # +25% vs SPY+10% → beat
        ("MSFT", 75, 0.15, 0.05),   # +15% vs SPY+10% → beat
        ("GOOG", 70, 0.12, 0.02),   # +12% vs SPY+10% → beat
        ("AMZN", 65, 0.08, -0.02),  # +8%  vs SPY+10% → miss
        ("META", 60, -0.10, -0.20), # -10% vs SPY+10% → miss
        ("NVDA", 72, 0.20, 0.10),   # +20% vs SPY+10% → beat
    ]
    with db_engine.connect() as conn:
        for sym, conv, ret, alpha in calls:
            _seed_outcome(conn, sym, conv, days_ago=100, realized_return=ret,
                          alpha=alpha)
        conn.commit()

    from app.evals.conviction_accuracy import compute_conviction_accuracy
    result = compute_conviction_accuracy(region="us", days=90)

    assert result["evaluated"] == 6
    assert result["buy_beat_sp500"] == 4  # AAPL, MSFT, GOOG, NVDA
    assert abs(result["hit_rate"] - (4 / 6)) < 0.01
    assert result["spy_available"] is True
    assert result["avg_alpha"] is not None


def test_conviction_buckets_populated(db_engine, monkeypatch):
    """Calls spread across 60-70 and 70-80 buckets show in by_conviction_bucket."""
    monkeypatch.setattr("app.evals.conviction_accuracy.get_engine", lambda: db_engine)

    calls_60_70 = [("A1", 62), ("A2", 64), ("A3", 66), ("A4", 68)]
    calls_70_80 = [("B1", 72), ("B2", 74), ("B3", 76)]

    with db_engine.connect() as conn:
        for sym, conv in calls_60_70 + calls_70_80:
            _seed_outcome(conn, sym, conv, days_ago=100, realized_return=0.10)
        conn.commit()

    from app.evals.conviction_accuracy import compute_conviction_accuracy
    result = compute_conviction_accuracy(region="us", days=90)

    buckets = result.get("by_conviction_bucket", {})
    assert "60-70" in buckets
    assert "70-80" in buckets
    assert buckets["60-70"]["calls"] == 4
    assert buckets["70-80"]["calls"] == 3
    assert buckets["60-70"]["hit_rate"] == 1.0  # all +10% wins


def test_non_buy_calls_excluded(db_engine, monkeypatch):
    """NEUTRAL and NEGATIVE calls must not be counted."""
    monkeypatch.setattr("app.evals.conviction_accuracy.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        _seed_outcome(conn, "AAPL", 80, days_ago=100, realized_return=0.10,
                      view="POSITIVE")
        _seed_outcome(conn, "MSFT", 75, days_ago=100, realized_return=0.10,
                      view="NEUTRAL")
        _seed_outcome(conn, "GOOG", 70, days_ago=100, realized_return=0.10,
                      view="NEGATIVE")
        conn.commit()

    from app.evals.conviction_accuracy import compute_conviction_accuracy
    result = compute_conviction_accuracy(region="us", days=90)

    # Only AAPL (POSITIVE) should count — but 1 < _MIN_CALLS so skipped
    assert result["total_calls"] == 1 or result["skipped"] is True


# ---------------------------------------------------------------------------
# compute_ops_data_freshness
# ---------------------------------------------------------------------------

def test_freshness_fresh_analyst(db_engine, monkeypatch):
    """analyst_rankings < 25h → analyst_rankings_fresh=True."""
    monkeypatch.setattr("app.evals.conviction_accuracy.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO analyst_rankings (symbol, region, analyst_view, conviction, run_ts)
            VALUES ('AAPL', 'us', 'POSITIVE', 80, :ts)
        """), {"ts": _ts_ago(hours=5)})
        conn.commit()

    from app.evals.conviction_accuracy import compute_ops_data_freshness
    result = compute_ops_data_freshness()
    assert result["analyst_rankings_fresh"] is True
    assert result["analyst_rankings_age_hours"] < 48


def test_freshness_stale_analyst(db_engine, monkeypatch):
    """analyst_rankings > 48h → analyst_rankings_fresh=False, in stale_components."""
    monkeypatch.setattr("app.evals.conviction_accuracy.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO analyst_rankings (symbol, region, analyst_view, conviction, run_ts)
            VALUES ('AAPL', 'us', 'POSITIVE', 80, :ts)
        """), {"ts": _ts_ago(hours=50)})
        conn.commit()

    from app.evals.conviction_accuracy import compute_ops_data_freshness
    result = compute_ops_data_freshness()
    assert result["analyst_rankings_fresh"] is False
    assert result["analyst_rankings_age_hours"] >= 49
    assert "analyst_rankings" in result["stale_components"]


def test_freshness_empty_tables(db_engine, monkeypatch):
    """Empty tables → all None ages → all stale, overall_fresh=False."""
    monkeypatch.setattr("app.evals.conviction_accuracy.get_engine", lambda: db_engine)
    from app.evals.conviction_accuracy import compute_ops_data_freshness
    result = compute_ops_data_freshness()
    assert result["analyst_rankings_fresh"] is False
    assert result["overall_fresh"] is False
    assert "analyst_rankings" in result["stale_components"]


def test_freshness_returns_all_keys(db_engine, monkeypatch):
    """Result always contains the expected keys."""
    monkeypatch.setattr("app.evals.conviction_accuracy.get_engine", lambda: db_engine)
    from app.evals.conviction_accuracy import compute_ops_data_freshness
    result = compute_ops_data_freshness()
    assert "analyst_rankings_age_hours" in result
    assert "analyst_rankings_fresh" in result
    assert "screener_age_hours" in result
    assert "screener_fresh" in result
    assert "earnings_events_age_hours" in result
    assert "earnings_events_fresh" in result
    assert "overall_fresh" in result
    assert "stale_components" in result


# ---------------------------------------------------------------------------
# eval_runner G1 and G6 gate integration
# ---------------------------------------------------------------------------

def _all_skipped_raw() -> dict:
    skipped = {"ok": True, "passed": True, "skipped": True, "metrics": {}, "failures": []}
    return {
        "eval_conviction_calibration": {"ok": True, "passed": True, "skipped": True,
                                        "metrics": {"overall": {"count": 0}}, "failures": []},
        "eval_data_freshness": skipped,
        "eval_narrative_grounding": skipped,
        "eval_api_latency": skipped,
        "eval_scheduler_stability": skipped,
    }


def test_g1_passes_when_conviction_accuracy_skipped(monkeypatch):
    """G1 passes (no data) when compute_conviction_accuracy returns skipped."""
    import app.evals.conviction_accuracy as ca_mod
    monkeypatch.setattr(ca_mod, "compute_conviction_accuracy",
                        lambda **kw: {"skipped": True, "hit_rate": None})
    monkeypatch.setattr(ca_mod, "compute_ops_data_freshness",
                        lambda: {"overall_fresh": True, "stale_components": []})
    from app.evals.eval_runner import _check_launch_gates
    _, gates, blockers = _check_launch_gates(_all_skipped_raw())
    assert gates["G1"] is True


def test_g1_passes_when_hit_rate_meets_threshold(monkeypatch):
    """G1 passes when hit_rate >= 0.50."""
    import app.evals.conviction_accuracy as ca_mod
    monkeypatch.setattr(ca_mod, "compute_conviction_accuracy",
                        lambda **kw: {"skipped": False, "hit_rate": 0.60,
                                      "buy_beat_sp500": 30, "evaluated": 50,
                                      "spy_available": True})
    monkeypatch.setattr(ca_mod, "compute_ops_data_freshness",
                        lambda: {"overall_fresh": True, "stale_components": []})
    from app.evals.eval_runner import _check_launch_gates
    _, gates, blockers = _check_launch_gates(_all_skipped_raw())
    assert gates["G1"] is True
    assert not any("G1" in b for b in blockers)


def test_g1_fails_when_hit_rate_below_threshold(monkeypatch):
    """G1 fails and adds blocker when hit_rate < 0.50."""
    import app.evals.conviction_accuracy as ca_mod
    monkeypatch.setattr(ca_mod, "compute_conviction_accuracy",
                        lambda **kw: {"skipped": False, "hit_rate": 0.40,
                                      "buy_beat_sp500": 8, "evaluated": 20,
                                      "spy_available": True})
    monkeypatch.setattr(ca_mod, "compute_ops_data_freshness",
                        lambda: {"overall_fresh": True, "stale_components": []})
    from app.evals.eval_runner import _check_launch_gates
    _, gates, blockers = _check_launch_gates(_all_skipped_raw())
    assert gates["G1"] is False
    assert any("G1" in b for b in blockers)


def test_g6_passes_when_all_fresh(monkeypatch):
    """G6 passes when analyst_rankings is fresh."""
    import app.evals.conviction_accuracy as ca_mod
    monkeypatch.setattr(ca_mod, "compute_conviction_accuracy",
                        lambda **kw: {"skipped": True, "hit_rate": None})
    monkeypatch.setattr(ca_mod, "compute_ops_data_freshness",
                        lambda: {"overall_fresh": True, "stale_components": [],
                                 "analyst_rankings_fresh": True,
                                 "analyst_rankings_age_hours": 5.0})
    from app.evals.eval_runner import _check_launch_gates
    _, gates, blockers = _check_launch_gates(_all_skipped_raw())
    assert gates["G6"] is True


def test_g6_fails_when_analyst_stale(monkeypatch):
    """G6 fails when analyst_rankings > 25h."""
    import app.evals.conviction_accuracy as ca_mod
    monkeypatch.setattr(ca_mod, "compute_conviction_accuracy",
                        lambda **kw: {"skipped": True, "hit_rate": None})
    monkeypatch.setattr(ca_mod, "compute_ops_data_freshness",
                        lambda: {"overall_fresh": False,
                                 "stale_components": ["analyst_rankings"],
                                 "analyst_rankings_fresh": False,
                                 "analyst_rankings_age_hours": 36.0})
    from app.evals.eval_runner import _check_launch_gates
    _, gates, blockers = _check_launch_gates(_all_skipped_raw())
    assert gates["G6"] is False
    assert any("G6" in b for b in blockers)


def test_g6_present_in_holistic_report(monkeypatch):
    """run_all_evals quick=True must include G6 in the gates dict."""
    skipped = {"ok": True, "passed": True, "skipped": True, "metrics": {}, "failures": []}
    monkeypatch.setattr("app.evals.eval_runner._run_eval", lambda name: skipped)
    import app.evals.conviction_accuracy as ca_mod
    monkeypatch.setattr(ca_mod, "compute_conviction_accuracy",
                        lambda **kw: {"skipped": True, "hit_rate": None})
    monkeypatch.setattr(ca_mod, "compute_ops_data_freshness",
                        lambda: {"overall_fresh": True, "stale_components": []})
    from app.evals.eval_runner import run_all_evals
    report = run_all_evals(quick=True)
    assert "G6" in report.gates
