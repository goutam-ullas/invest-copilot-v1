"""Equity grants (RSU / option / ESPP) for unvested-concentration awareness.

The single biggest gap for tech-worker portfolios: a holder with $200K of GOOGL
vesting annually has far higher *real* concentration than the broker-reported
number. We store user-entered grants in a SIBLING table (NOT columns on
`portfolio_positions`) because positions are broker-synced and OVERWRITTEN on
every SnapTrade refresh — co-locating grants there would lose them on each sync.
Only the UNVESTED portion (total - vested) feeds the "true exposure" view; the
vested portion is assumed already present in broker holdings.
"""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS equity_grants (
          id            INTEGER PRIMARY KEY {pk},
          user_id       TEXT NOT NULL,
          symbol        TEXT NOT NULL,
          account_id    TEXT DEFAULT 'PRIMARY',
          grant_type    TEXT DEFAULT 'rsu',
          total_shares  REAL,
          vested_shares REAL DEFAULT 0,
          grant_date    TEXT,
          vest_end_date TEXT,
          vest_schedule_json {json_type},
          strike_price  REAL,
          notes         TEXT,
          created_at    {ts_type} DEFAULT {now_expr},
          updated_at    {ts_type} DEFAULT {now_expr}
        )
    """))

    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_equity_grants_user_sym "
        "ON equity_grants(user_id, symbol)"
    ))
