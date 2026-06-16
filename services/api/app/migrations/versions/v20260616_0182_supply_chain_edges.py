# app/migrations/versions/v20260616_0182_supply_chain_edges.py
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
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS supply_chain_edges (
          symbol              TEXT NOT NULL,
          as_of               {ts_type} NOT NULL,
          accession_no        TEXT,
          counterparty_name   TEXT NOT NULL,
          counterparty_symbol TEXT,
          relation_type       TEXT NOT NULL,
          concentration_pct   REAL,
          revenue_pct         REAL,
          peer_analog         TEXT,
          confidence          REAL,
          source_doc_ref      TEXT,
          extracted_json      {json_type},
          model_version       TEXT DEFAULT 'supply_v1',
          created_at          {ts_type} DEFAULT {now_expr}
        )
    """))

    # Composite unique constraint
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_supply_chain_edge "
        "ON supply_chain_edges(symbol, as_of, counterparty_name, relation_type)"
    )

    if is_sqlite:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_supply_chain_sym ON supply_chain_edges(symbol)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_supply_chain_sym ON supply_chain_edges(symbol, as_of DESC)")
