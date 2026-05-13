"""Phase Q8d (2026-05-13) — Forward-PE backtest engine tests.

Covers:
  1. score_la_row happy path → persists rows + computes relative_error
  2. score_la_row idempotent — re-scoring same (la_run_ts, scenario, window) is a no-op
  3. score_la_row skips windows that haven't elapsed yet
  4. aggregate_recent returns sensible buckets + worst_offenders ordering
  5. feature flag (FORWARD_PE_BACKTEST_ENABLED=0) short-circuits
  6. Missing realized data is logged as `skipped: no_realized_data`, no row inserted
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # `analyst_research` isn't created by run_migrations (it's a
    # legacy table from the v1 pipeline); other test files create
    # it inline via raw SQL. Mirror that pattern with the minimal
    # column set the backtest engine reads.
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                region TEXT,
                run_ts TIMESTAMP,
                model_version TEXT,
                view TEXT,
                conviction REAL,
                thesis TEXT,
                risks TEXT,
                checklist_json TEXT,
                user_id TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                sector TEXT,
                price REAL,
                market_cap REAL,
                run_ts TIMESTAMP
            )
        """))
        conn.commit()
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.forward_pe_backtest.get_engine", lambda: eng)
    # Keep Haiku judge disabled by default in tests — we exercise it
    # via the explicit `skip_judge=False` path in dedicated cases.
    monkeypatch.setattr(
        "app.engines.forward_pe_backtest._call_haiku_judge",
        lambda *a, **kw: (None, None),
    )
    return eng


def _insert_la_row(
    eng, symbol: str, la_run_ts: datetime,
    base_multiple: float = 26.0,
    bear_multiple: float = 22.0,
    bull_multiple: float = 30.0,
    market_pe: float | None = 28.0,
) -> None:
    """Insert a minimal analyst_research row with per_scenario_assumptions."""
    psa = {
        "bear": {
            "forward_pe": {
                "mode": "custom", "multiple": bear_multiple,
                "rationale": "Bear scenario tightening of multiple.",
                "evidence_citations": ["peer_low_reference"],
                "market_multiple_at_persist": market_pe,
            },
        },
        "base": {
            "forward_pe": {
                "mode": "custom", "multiple": base_multiple,
                "rationale": "Base scenario reflects peer median fit.",
                "evidence_citations": ["peer_median_~26x"],
                "market_multiple_at_persist": market_pe,
            },
        },
        "bull": {
            "forward_pe": {
                "mode": "custom", "multiple": bull_multiple,
                "rationale": "Bull scenario premium for upside catalyst.",
                "evidence_citations": ["peer_high_reference"],
                "market_multiple_at_persist": market_pe,
            },
        },
    }
    checklist = {"per_scenario_assumptions": psa}
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO analyst_research
              (symbol, region, run_ts, model_version, view, conviction,
               thesis, risks, checklist_json, user_id)
            VALUES (:s, 'us', :t, 'lead_analyst:v1', 'POSITIVE', 60,
                    'test thesis prose for backtest fixture', 'test risks',
                    :ck, 'default')
        """), {"s": symbol, "t": la_run_ts, "ck": json.dumps(checklist)})
        conn.commit()


def _insert_market_price(eng, symbol: str, ts: datetime, close: float) -> None:
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT INTO market_price_daily (symbol, region, ts, close) "
            "VALUES (:s, 'us', :t, :c)"
        ), {"s": symbol, "t": ts.isoformat(), "c": close})
        conn.commit()


def _insert_consensus_eps(eng, symbol: str, period_end: str, eps: float) -> None:
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT INTO consensus_estimates "
            "(symbol, region, period_end, eps_est_mean, num_analysts) "
            "VALUES (:s, 'us', :pe, :eps, 10)"
        ), {"s": symbol, "pe": period_end, "eps": eps})
        conn.commit()


def test_score_la_row_happy_path(db_engine, monkeypatch):
    """LA row 35 days old + market price + forward EPS available → at
    the 30d checkpoint we insert one row per scenario."""
    from app.engines.forward_pe_backtest import score_la_row

    la_run_ts = datetime.now(timezone.utc) - timedelta(days=35)
    _insert_la_row(db_engine, "AMZN", la_run_ts, base_multiple=26.0)
    # Market close 30 days after la_run_ts: $260
    target_ts = la_run_ts + timedelta(days=30)
    _insert_market_price(db_engine, "AMZN", target_ts, 260.0)
    # Forward EPS estimate published with a future period_end:
    # EPS = 10 → forward PE at target = 260/10 = 26.0 (matches base)
    future_period = (target_ts + timedelta(days=180)).date().isoformat()
    _insert_consensus_eps(db_engine, "AMZN", future_period, 10.0)

    result = score_la_row(
        "AMZN", la_run_ts, region="us",
        windows=(30,), skip_judge=True,
    )
    assert result["ok"]
    assert len(result["scored"]) == 3  # bear / base / bull
    base_entry = next(e for e in result["scored"] if e["scenario"] == "base")
    assert base_entry["agent_multiple"] == 26.0
    assert base_entry["realized_multiple"] == 26.0
    assert base_entry["relative_error"] == pytest.approx(0.0, abs=1e-3)

    # Persisted to DB
    with db_engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT COUNT(*) FROM forward_pe_backtest_runs WHERE symbol='AMZN'"
        )).fetchone()
        assert rows[0] == 3


def test_score_la_row_is_idempotent(db_engine, monkeypatch):
    """Re-running score_la_row on the same row at the same window
    must not double-insert. Uses the unique index."""
    from app.engines.forward_pe_backtest import score_la_row

    la_run_ts = datetime.now(timezone.utc) - timedelta(days=35)
    _insert_la_row(db_engine, "AMZN", la_run_ts)
    target_ts = la_run_ts + timedelta(days=30)
    _insert_market_price(db_engine, "AMZN", target_ts, 260.0)
    _insert_consensus_eps(
        db_engine, "AMZN",
        (target_ts + timedelta(days=180)).date().isoformat(),
        10.0,
    )

    # First run
    score_la_row("AMZN", la_run_ts, windows=(30,), skip_judge=True)
    # Second run — should detect existing rows and skip insert
    result2 = score_la_row("AMZN", la_run_ts, windows=(30,), skip_judge=True)
    # Result2's `scored` is empty because the inner loop skips existing
    assert len(result2["scored"]) == 0

    with db_engine.connect() as conn:
        count = conn.execute(text(
            "SELECT COUNT(*) FROM forward_pe_backtest_runs WHERE symbol='AMZN'"
        )).fetchone()[0]
        assert count == 3  # bear/base/bull, NOT 6


def test_score_la_row_skips_future_windows(db_engine, monkeypatch):
    """LA row from 10 days ago — only 30d window is requested but
    that hasn't elapsed yet, so no rows are inserted."""
    from app.engines.forward_pe_backtest import score_la_row

    la_run_ts = datetime.now(timezone.utc) - timedelta(days=10)
    _insert_la_row(db_engine, "AMZN", la_run_ts)
    result = score_la_row(
        "AMZN", la_run_ts, windows=(30, 90, 180), skip_judge=True,
    )
    # No scored entries because all windows are in the future
    assert result["scored"] == [] or all(
        e.get("skipped") for e in result["scored"]
    )
    with db_engine.connect() as conn:
        count = conn.execute(text(
            "SELECT COUNT(*) FROM forward_pe_backtest_runs"
        )).fetchone()[0]
        assert count == 0


def test_score_la_row_skips_missing_realized_data(db_engine, monkeypatch):
    """No market_price_daily row at target_ts → entry marked
    skipped/no_realized_data; no DB insert."""
    from app.engines.forward_pe_backtest import score_la_row

    la_run_ts = datetime.now(timezone.utc) - timedelta(days=35)
    _insert_la_row(db_engine, "FOO", la_run_ts)
    # NO market_price_daily insert
    result = score_la_row(
        "FOO", la_run_ts, windows=(30,), skip_judge=True,
    )
    # Each scenario produces a skipped entry
    assert all(
        e.get("skipped") == "no_realized_data" for e in result["scored"]
    )
    with db_engine.connect() as conn:
        count = conn.execute(text(
            "SELECT COUNT(*) FROM forward_pe_backtest_runs"
        )).fetchone()[0]
        assert count == 0


def test_aggregate_recent_returns_buckets_and_worst_offenders(db_engine, monkeypatch):
    """Persist a mix of low/high-error rows and verify the aggregate
    payload returns the histogram + sorted worst offenders."""
    from app.engines.forward_pe_backtest import score_la_row, aggregate_recent

    # Three symbols with different error magnitudes
    cases = [
        ("LOW",  26.0, 260.0, 10.0),   # err = 0 (agent 26, realized 26)
        ("MID",  20.0, 260.0, 10.0),   # err = 23% (agent 20, realized 26)
        ("HIGH", 50.0, 260.0, 10.0),   # err = 92% (agent 50, realized 26)
    ]
    base_la_ts = datetime.now(timezone.utc) - timedelta(days=35)
    for sym, mult, close, eps in cases:
        _insert_la_row(db_engine, sym, base_la_ts,
                       base_multiple=mult, bear_multiple=mult - 4,
                       bull_multiple=mult + 4)
        _insert_market_price(db_engine, sym, base_la_ts + timedelta(days=30), close)
        _insert_consensus_eps(
            db_engine, sym,
            (base_la_ts + timedelta(days=180)).date().isoformat(),
            eps,
        )
        score_la_row(sym, base_la_ts, windows=(30,), skip_judge=True)

    agg = aggregate_recent(days=30, region="us")
    assert agg["ok"]
    # 3 symbols × 3 scenarios = 9 rows
    assert agg["n_scored"] == 9
    # Worst offender first
    worst = agg["worst_offenders"]
    assert worst[0]["symbol"] == "HIGH"
    # Error buckets populated
    buckets = agg["error_buckets"]
    total_buckets = sum(buckets.values())
    assert total_buckets == 9


def test_score_la_row_uses_period_matched_eps_when_present(db_engine, monkeypatch):
    """Q8a-followup (2026-05-13) — when the LA row was persisted with
    `consensus_eps_at_la_run` in its checklist, the realized PE calc
    must use THAT EPS as the basis (period-matched), not today's
    eps_est_mean. Prevents the TSLA-style proxy inflation."""
    from app.engines.forward_pe_backtest import score_la_row

    la_run_ts = datetime.now(timezone.utc) - timedelta(days=35)
    target_ts = la_run_ts + timedelta(days=30)

    # LA row stored with eps_at_la_run = 5.0 (period-matched basis)
    psa = {
        "base": {
            "forward_pe": {
                "mode": "custom", "multiple": 26.0,
                "rationale": "Base reflects peer median.",
                "evidence_citations": ["peer_~26x"],
            },
        },
    }
    checklist = {
        "per_scenario_assumptions": psa,
        "consensus_eps_at_la_run": 5.0,  # period-matched basis
    }
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO analyst_research
              (symbol, region, run_ts, model_version, view, conviction,
               thesis, risks, checklist_json, user_id)
            VALUES ('TSLA', 'us', :t, 'lead_analyst:v1', 'POSITIVE', 60,
                    'test thesis', 'test risks', :ck, 'default')
        """), {"t": la_run_ts, "ck": json.dumps(checklist)})
        conn.commit()
    _insert_market_price(db_engine, "TSLA", target_ts, 250.0)
    # Insert a DIFFERENT (smaller) current eps_est_mean so we can
    # distinguish the period-matched path from the legacy path.
    _insert_consensus_eps(
        db_engine, "TSLA",
        (target_ts + timedelta(days=180)).date().isoformat(),
        1.0,  # today's hammered-down estimate
    )

    result = score_la_row(
        "TSLA", la_run_ts, region="us", windows=(30,), skip_judge=True,
    )
    assert result["ok"]
    assert len(result["scored"]) == 1
    entry = result["scored"][0]
    # Realized PE should be 250 / 5.0 = 50.0 (period-matched), NOT
    # 250 / 1.0 = 250 (legacy proxy inflation).
    assert entry["realized_multiple"] == 50.0


def test_feature_flag_off_short_circuits(db_engine, monkeypatch):
    """FORWARD_PE_BACKTEST_ENABLED=0 → score_la_row returns
    feature_disabled and no rows are written."""
    monkeypatch.setenv("FORWARD_PE_BACKTEST_ENABLED", "0")
    # Reload the engine module so it picks up the new flag value
    import importlib
    from app.engines import forward_pe_backtest as _fb
    importlib.reload(_fb)
    # Re-wire the patched get_engine because reload reset the binding
    monkeypatch.setattr("app.engines.forward_pe_backtest.get_engine", lambda: db_engine)

    la_run_ts = datetime.now(timezone.utc) - timedelta(days=35)
    _insert_la_row(db_engine, "AMZN", la_run_ts)
    target_ts = la_run_ts + timedelta(days=30)
    _insert_market_price(db_engine, "AMZN", target_ts, 260.0)
    _insert_consensus_eps(
        db_engine, "AMZN",
        (target_ts + timedelta(days=180)).date().isoformat(),
        10.0,
    )

    result = _fb.score_la_row(
        "AMZN", la_run_ts, windows=(30,), skip_judge=True,
    )
    assert result.get("skipped")
    assert result.get("reason") == "feature_disabled"
    with db_engine.connect() as conn:
        count = conn.execute(text(
            "SELECT COUNT(*) FROM forward_pe_backtest_runs"
        )).fetchone()[0]
        assert count == 0
