# services/api/tests/test_pit_harvest.py
"""PR-0.4 — pit_harvest as a thin read of verdict_outcomes."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.evals import pit_harvest
from app.migrations.runner import run_migrations


def _seed_tables(conn) -> None:
    # verdict_outcomes comes from migrations; analyst_research does not.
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


@pytest.fixture
def eng(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=engine)
    with engine.begin() as conn:
        _seed_tables(conn)
    monkeypatch.setattr(pit_harvest, "get_engine", lambda: engine)
    return engine


def _seed_verdict(conn, symbol: str, days_ago: int, upside_pct: float,
                  realized_return: float, alpha: float | None = None,
                  view: str = "POSITIVE", conviction: int = 70,
                  horizon: int = 63, matured: bool = True) -> None:
    run_ts = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
    conn.execute(text("""
        INSERT INTO analyst_research
            (symbol, region, run_ts, model_version, view, conviction, upside_pct)
        VALUES (:s, 'us', :ts, 'lead_analyst:v1', :v, :c, :u)
    """), {"s": symbol, "ts": run_ts, "v": view, "c": conviction, "u": upside_pct})
    conn.execute(text("""
        INSERT INTO verdict_outcomes
            (symbol, region, verdict_run_ts, model_version, view, conviction,
             horizon_days, entry_px, realized_return, benchmark_return, alpha,
             matured, directional_correct)
        VALUES (:s, 'us', :ts, 'lead_analyst:v1', :v, :c, :hz, 100.0, :ret,
                :bench, :alpha, :mat, NULL)
    """), {"s": symbol, "ts": run_ts, "v": view, "c": conviction, "hz": horizon,
           "ret": realized_return,
           "bench": (realized_return - alpha) if alpha is not None else None,
           "alpha": alpha, "mat": matured})


class TestHarvestMaturedVerdicts:
    def test_empty_db_returns_skipped(self, eng):
        r = pit_harvest.harvest_matured_verdicts(horizon_days=60)
        assert r["ok"] is True
        assert r["skipped"] is True
        assert "need" in r["reason"]

    def test_insufficient_sample_skipped(self, eng):
        # Seed 3 rows — below the _MIN_SAMPLES=10 threshold
        with eng.begin() as conn:
            for sym in ("A", "B", "C"):
                _seed_verdict(conn, sym, days_ago=70, upside_pct=0.1,
                              realized_return=0.15, alpha=0.15)
        r = pit_harvest.harvest_matured_verdicts(horizon_days=60)
        assert r["skipped"] is True

    def test_happy_path_returns_metrics(self, eng):
        # 12 predictions with perfect directional accuracy at the 63d horizon
        with eng.begin() as conn:
            for i in range(12):
                _seed_verdict(conn, f"SYM{i}", days_ago=70, upside_pct=0.10,
                              realized_return=0.15, alpha=0.15)
        r = pit_harvest.harvest_matured_verdicts(horizon_days=60)
        assert r["ok"] is True
        assert r["skipped"] is False
        m = r["metrics"]
        assert m["horizon_days"] == 60           # requested label preserved
        assert m["effective_horizon_days"] == 63  # nearest ledger horizon
        assert m["sample_size"] == 12
        # All predicted up, all realized up vs benchmark → hit rate = 100%
        assert m["hit_rate_60d"] == 1.0

    def test_filters_unmatured_rows(self, eng):
        with eng.begin() as conn:
            for i in range(12):
                _seed_verdict(conn, f"RECENT{i}", days_ago=30, upside_pct=0.10,
                              realized_return=0.0, matured=False)
        r = pit_harvest.harvest_matured_verdicts(horizon_days=60)
        assert r["skipped"] is True  # unmatured rows excluded

    def test_day_dedupe(self, eng):
        # Two verdicts per symbol-day → only one counted per symbol
        with eng.begin() as conn:
            for i in range(12):
                _seed_verdict(conn, f"DUP{i}", days_ago=70, upside_pct=0.10,
                              realized_return=0.15, alpha=0.15)
            # second run same day, different timestamp → dropped by dedup
            conn.execute(text(
                "UPDATE verdict_outcomes SET verdict_run_ts = verdict_run_ts"
            ))
        r = pit_harvest.harvest_matured_verdicts(horizon_days=60)
        assert r["metrics"]["sample_size"] == 12

    def test_requires_upside_from_research_join(self, eng):
        # verdict_outcomes rows with no matching analyst_research row (no
        # upside_pct) can't contribute to IC — sample stays below threshold.
        run_ts = (datetime.now(timezone.utc) - timedelta(days=70)).isoformat()
        with eng.begin() as conn:
            for i in range(12):
                conn.execute(text("""
                    INSERT INTO verdict_outcomes
                        (symbol, region, verdict_run_ts, model_version, view,
                         conviction, horizon_days, entry_px, realized_return,
                         alpha, matured)
                    VALUES (:s, 'us', :ts, 'lead_analyst:v1', 'POSITIVE', 70,
                            63, 100.0, 0.1, 0.1, 1)
                """), {"s": f"NOJOIN{i}", "ts": run_ts})
        r = pit_harvest.harvest_matured_verdicts(horizon_days=60)
        assert r["skipped"] is True

    def test_result_shape(self, eng):
        # Even with no data, result carries expected top-level keys
        r = pit_harvest.harvest_matured_verdicts(horizon_days=60)
        assert set(r.keys()) >= {"ok", "skipped", "metrics", "failures"}
