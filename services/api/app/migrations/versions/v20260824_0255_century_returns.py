"""Century-scale asset return history.

The transition product's whole claim is that it shows what an allocation
change would have cost and paid across regimes a modern backtest never
saw. That requires annual total returns going back far enough to contain
more than one monetary era, and until this table existed the warehouse
held macro *indicators* back to 1914 and no asset returns at all.

Three shape decisions, each of which is a refusal:

**Annual, not daily.** The deep history exists only at annual frequency.
Storing it at a finer grain would require interpolation, and interpolated
history is indistinguishable from real history once it is in a table.

**Nominal and real stored side by side, both computed at ingestion.** The
real return is derived from the nominal return and the same year's
inflation for the same country, so the pairing can never drift. Callers
that want real returns must not deflate nominal ones themselves with
whatever inflation series is nearest to hand.

**Provenance is not optional.** Every row carries its source and the
source's vintage. A century series is a scholarly artifact that gets
revised, and a number without its vintage cannot be reproduced later.
"""

from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS asset_return_annual (
          id              INTEGER PRIMARY KEY {pk},
          country_iso     TEXT NOT NULL,
          year            INTEGER NOT NULL,
          asset_class     TEXT NOT NULL,
          nominal_return  REAL,
          real_return     REAL,
          source          TEXT NOT NULL,
          source_vintage  TEXT NOT NULL,
          ingested_at     {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_asset_return_annual "
        "ON asset_return_annual(country_iso, year, asset_class, source_vintage)"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_asset_return_annual_lookup "
        "ON asset_return_annual(country_iso, asset_class, year)"
    ))

    # What a series *is* — kept apart from the observations so a caller can
    # discover the meaning of `bill` without reading the ingestion code.
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS asset_return_series (
          id              INTEGER PRIMARY KEY {pk},
          asset_class     TEXT NOT NULL,
          display_name    TEXT NOT NULL,
          definition      TEXT NOT NULL,
          is_total_return INTEGER NOT NULL DEFAULT 1,
          caveat          TEXT,
          created_at      {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_asset_return_series "
        "ON asset_return_series(asset_class)"
    ))
