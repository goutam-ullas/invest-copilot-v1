# app/migrations/versions/v20260702_0209_forecast_ledger.py
"""Expectations Engine Phase 0 (PR-0.1) — the forward-only forecast ledger.

Three tables:

  forecast_ledger    — immutable, timestamped predictions. One row per
                       (symbol, model_version, object_type, horizon, run_ts).
                       Everything needed to score the row later is frozen at
                       publish time (consensus snapshot, spot, idio vol) so
                       resolution never needs a look-behind join. No UPDATE
                       path except the resolution columns (resolved_at).
  forecast_scores    — proper-scoring results per resolved ledger row
                       (pinball / crps / rps / brier / coverage_hit), each
                       with the frozen-baseline comparison computed from the
                       SAME row's publish-time snapshot.
  source_scoreboard  — rolling per-source skill aggregates (source_id =
                       model_version), feeding future seat weights.

Written by: app/engines/expectations/ (baselines, incumbent_adapter,
resolver) — all ship-dark behind XE_* flags.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGSERIAL PRIMARY KEY"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS forecast_ledger (
          id                       {pk},
          symbol                   TEXT NOT NULL,
          region                   TEXT NOT NULL DEFAULT 'us',
          run_ts                   {ts_type} NOT NULL,
          model_version            TEXT NOT NULL,
          object_type              TEXT NOT NULL,
          payload_json             {json_type} NOT NULL,
          horizon_days             INTEGER NOT NULL,
          resolve_at               {ts_type} NOT NULL,
          consensus_snapshot_json  {json_type},
          spot_at_publish          REAL,
          idio_vol_at_publish      REAL,
          resolved_at              {ts_type},
          created_at               {ts_type} DEFAULT {now_expr}
        )
    """))

    # Idempotency key: one forecast per (symbol, source, object, horizon, publish-instant).
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_forecast_ledger_key "
        "ON forecast_ledger(symbol, region, model_version, object_type, horizon_days, run_ts)"
    )
    # Resolver scan: matured-but-unscored rows.
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_forecast_ledger_resolve "
        "ON forecast_ledger(resolve_at, resolved_at)"
    )
    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_forecast_ledger_sym "
            "ON forecast_ledger(symbol, region, run_ts)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_forecast_ledger_sym "
            "ON forecast_ledger(symbol, region, run_ts DESC)"
        )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS forecast_scores (
          id                 {pk},
          ledger_id          INTEGER NOT NULL,
          metric             TEXT NOT NULL,
          value              REAL,
          baseline_uniform   REAL,
          baseline_consensus REAL,
          baseline_naive     REAL,
          resolved_at        {ts_type},
          created_at         {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_forecast_scores_key "
        "ON forecast_scores(ledger_id, metric)"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS source_scoreboard (
          id            {pk},
          source_id     TEXT NOT NULL,
          sector        TEXT NOT NULL DEFAULT 'ALL',
          horizon_days  INTEGER NOT NULL,
          metric        TEXT NOT NULL,
          n_resolved    INTEGER,
          score         REAL,
          weight        REAL,
          updated_at    {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_source_scoreboard_key "
        "ON source_scoreboard(source_id, sector, horizon_days, metric)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS source_scoreboard")
    _safe(conn, "DROP TABLE IF EXISTS forecast_scores")
    _safe(conn, "DROP TABLE IF EXISTS forecast_ledger")
