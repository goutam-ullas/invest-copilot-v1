"""The operating metrics a company states in its earnings releases (fix plan,
step 1): one row per name, the merged list Seam A is constrained to."""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    js = "TEXT" if is_sqlite else "JSONB"
    now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_stated_kpis (
          id           {pk},
          symbol       TEXT NOT NULL,
          region       TEXT NOT NULL DEFAULT 'us',
          kpis_json    {js} NOT NULL,
          n_releases   INTEGER,
          computed_at  {ts} DEFAULT {now}
        )
    """))
    try:
        with conn.begin_nested():
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_driver_stated_kpis ON driver_stated_kpis(symbol, region)"))
    except Exception:
        pass
