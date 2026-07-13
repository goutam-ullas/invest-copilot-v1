# app/migrations/versions/v20260713_0224_v4_assumption_packets.py
"""Migration 0224: V4 analyst assumption packet audit cache.

The V4 path separates analyst authorship from deterministic pricing. This table
stores the typed packet, its stable hash, and the priced result that produced a
ship-dark forecast_ledger row. It is additive and does not switch production.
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
        CREATE TABLE IF NOT EXISTS v4_assumption_packets (
          id                    {pk},
          symbol                TEXT NOT NULL,
          region                TEXT NOT NULL DEFAULT 'us',
          anchor_date           TEXT NOT NULL,
          horizon_days          INTEGER NOT NULL,
          model_version         TEXT NOT NULL,
          source_model_version  TEXT,
          packet_hash           TEXT NOT NULL,
          packet_json           {json_type} NOT NULL,
          priced_json           {json_type},
          status                TEXT NOT NULL DEFAULT 'priced',
          errors_json           {json_type},
          created_at            {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_v4_assumption_packets_key "
        "ON v4_assumption_packets(symbol, region, anchor_date, horizon_days, "
        "model_version, packet_hash)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_v4_assumption_packets_symbol_anchor "
        "ON v4_assumption_packets(symbol, region, anchor_date)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_v4_assumption_packets_hash "
        "ON v4_assumption_packets(packet_hash)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS v4_assumption_packets")
