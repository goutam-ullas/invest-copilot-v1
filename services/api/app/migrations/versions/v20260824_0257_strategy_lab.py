"""Monthly asset-class returns for the strategy lab.

The frontier answers "what did these seven researched mixes do". The lab
answers "what would *this* mix do", for a mix assembled from whatever asset
classes the user cares about. That needs per-asset return series that can
be combined arbitrarily, which the frontier artifacts do not provide —
they publish outcomes, not inputs.

Two shape decisions.

**Monthly, not daily.** The underlying files are daily closes, but a
portfolio rebalanced monthly is the thing being modelled, and monthly
keeps the arithmetic honest about what it can see. Drawdowns measured on
month-end values are a lower bound, which the engine says out loud rather
than letting a precise-looking number imply intra-month vision.

**Coverage lives with the asset, not in a footnote.** Each series carries
its own first and last month, because they differ enormously — a decade
for most, barely a year for managed futures. A lab that quietly evaluated
a mix over whatever window happened to overlap would produce a Sharpe
ratio from fourteen observations and render it to two decimals.
"""

from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS lab_asset (
          id              INTEGER PRIMARY KEY {pk},
          asset_id        TEXT NOT NULL,
          label           TEXT NOT NULL,
          family          TEXT NOT NULL,
          description     TEXT,
          instrument      TEXT,
          currency        TEXT,
          first_month     TEXT,
          last_month      TEXT,
          observations    INTEGER,
          caveat          TEXT,
          is_cash         INTEGER NOT NULL DEFAULT 0,
          source          TEXT,
          updated_at      {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_lab_asset ON lab_asset(asset_id)"
    ))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS lab_asset_return_monthly (
          id              INTEGER PRIMARY KEY {pk},
          asset_id        TEXT NOT NULL,
          month           TEXT NOT NULL,
          total_return    REAL NOT NULL,
          created_at      {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_lab_return ON lab_asset_return_monthly(asset_id, month)"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_lab_return_month ON lab_asset_return_monthly(month)"
    ))
