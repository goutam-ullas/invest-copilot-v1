"""regional_flow_proxy table — Phase 2 of news/macro plan.

Daily snapshot of regional ETF price/volume + derived relative-strength
vs SPY. Free-tier proxy for cross-region equity flow (the paid EPFR
feed is out of scope). One row per (region, asof_date).
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS regional_flow_proxy (
          region            TEXT NOT NULL,
          asof_date         TEXT NOT NULL,
          primary_etf       TEXT NOT NULL,
          close             REAL,
          return_30d_pct    REAL,
          return_90d_pct    REAL,
          return_ytd_pct    REAL,
          rs_vs_spx_30d     REAL,
          rs_vs_spx_90d     REAL,
          rs_vs_spx_ytd     REAL,
          volume_z_30d      REAL,
          data_json         {json_type},
          created_at        {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (region, asof_date)
        )
    """))

    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_regional_flow_proxy_date "
        "ON regional_flow_proxy(asof_date)"
    ))
