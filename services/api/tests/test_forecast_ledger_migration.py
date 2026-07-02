# tests/test_forecast_ledger_migration.py
"""PR-0.1 — forecast ledger migration applies cleanly and enforces its keys."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def test_tables_exist(db_engine):
    with db_engine.connect() as conn:
        for tbl in ("forecast_ledger", "forecast_scores", "source_scoreboard"):
            row = conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=:t"
            ), {"t": tbl}).fetchone()
            assert row is not None, f"missing table {tbl}"


def test_ledger_insert_and_unique_key(db_engine):
    now = datetime.now(timezone.utc)
    resolve = now + timedelta(days=252)
    params = {
        "sym": "AAPL", "reg": "us", "rts": now.isoformat(),
        "mv": "lead_analyst:v1", "ot": "price_quantiles",
        "pj": '{"p10": 150, "p50": 200, "p90": 250}',
        "hz": 252, "ra": resolve.isoformat(),
        "cs": '{"target_mean": 210}', "spot": 190.0, "iv": 0.32,
    }
    insert_sql = text("""
        INSERT INTO forecast_ledger
          (symbol, region, run_ts, model_version, object_type, payload_json,
           horizon_days, resolve_at, consensus_snapshot_json,
           spot_at_publish, idio_vol_at_publish)
        VALUES (:sym, :reg, :rts, :mv, :ot, :pj, :hz, :ra, :cs, :spot, :iv)
    """)
    with db_engine.begin() as conn:
        conn.execute(insert_sql, params)
    # Same key again → unique index rejects
    with pytest.raises(Exception):
        with db_engine.begin() as conn:
            conn.execute(insert_sql, params)
    # Different horizon → fine
    with db_engine.begin() as conn:
        conn.execute(insert_sql, {**params, "hz": 63})
        n = conn.execute(text("SELECT COUNT(*) FROM forecast_ledger")).scalar()
    assert n == 2


def test_scores_unique_per_ledger_metric(db_engine):
    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO forecast_scores (ledger_id, metric, value)
            VALUES (1, 'pinball', 0.12)
        """))
    with pytest.raises(Exception):
        with db_engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO forecast_scores (ledger_id, metric, value)
                VALUES (1, 'pinball', 0.99)
            """))


def test_scoreboard_upsert_key(db_engine):
    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO source_scoreboard (source_id, sector, horizon_days, metric, n_resolved, score)
            VALUES ('baseline:uniform:v1', 'ALL', 252, 'rps', 10, 0.16)
        """))
        conn.execute(text("""
            INSERT INTO source_scoreboard (source_id, sector, horizon_days, metric, n_resolved, score)
            VALUES ('baseline:uniform:v1', 'ALL', 252, 'rps', 12, 0.15)
            ON CONFLICT (source_id, sector, horizon_days, metric)
            DO UPDATE SET n_resolved = excluded.n_resolved, score = excluded.score
        """))
        row = conn.execute(text(
            "SELECT n_resolved, score FROM source_scoreboard"
        )).fetchone()
    assert row[0] == 12
    assert abs(row[1] - 0.15) < 1e-9
