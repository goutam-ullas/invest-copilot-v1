# app/migrations/versions/v20260805_0243_macro_expectations.py
"""Dalio-engine Phase 5: the expectations layer (what's discounted).

`macro_expectations`: vintage-keyed consensus/official forecast panel. Each row
is one (region, subject, target_period) forecast AS PUBLISHED at vintage_date —
a dated document, hence genuinely point-in-time (unlike realized macro series,
whose current-vintage histories the governance rightly refuses for PIT use).
First source: IMF WEO editions via DBnomics (2008-04+, all countries, 2/yr).
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS macro_expectations (
          id            {pk},
          region        TEXT NOT NULL,
          source        TEXT NOT NULL,
          subject       TEXT NOT NULL,
          target_period {ts_type} NOT NULL,
          vintage_date  {ts_type} NOT NULL,
          value         REAL,
          payload_json  {json_type},
          created_at    {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_macro_expectations_scope "
        "ON macro_expectations(region, source, subject, target_period, vintage_date)"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_macro_expectations_vintage "
        "ON macro_expectations(source, subject, vintage_date)"
    ))


def downgrade(conn) -> None:
    return None
