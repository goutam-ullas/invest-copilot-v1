"""Phase 7.16c — add failure-tracking columns to `data_freshness`.

Before 7.16c, `data_freshness` only recorded SUCCESSES. Failed refreshes
(provider 429, schema change, delisted symbol) left no trace — indistinguishable
from "never attempted" in the health route. This blocked operators from
telling "silently starved symbol" from "legitimately never-tried symbol".

Adds two columns:
  - last_failure_at TIMESTAMPTZ NULL  — last failed refresh attempt
  - consecutive_failures INT NOT NULL DEFAULT 0
     — counter resets to 0 on success; increments on each failure.
     After N>=5 the dashboard surfaces the symbol as "refresh failing".

Additive. Zero-risk.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    nested = conn.begin_nested()
    try:
        conn.execute(text(sql))
        nested.commit()
    except Exception:
        nested.rollback()


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    _safe(conn, f"ALTER TABLE data_freshness ADD COLUMN last_failure_at {ts_type}")
    # INT with default 0. SQLite requires `DEFAULT 0` in the ALTER; Postgres
    # also accepts. Wrap each in its own savepoint so the ADD COLUMN
    # idempotence holds on reruns.
    _safe(conn, "ALTER TABLE data_freshness ADD COLUMN consecutive_failures INTEGER NOT NULL DEFAULT 0")


def downgrade(conn) -> None:
    return
