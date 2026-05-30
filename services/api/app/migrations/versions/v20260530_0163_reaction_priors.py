"""reaction_priors — per-symbol event-study reaction priors (Phase 1).

How this stock has historically reacted (market-adjusted idio %) to each
catalyst type, bucketed by event_type. Populated by event_study.run_reaction_priors;
read by quant_briefing.get_reaction_priors for the LA's ## HISTORICAL CATALYST
REACTIONS briefing block.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS reaction_priors (
          id                      INTEGER PRIMARY KEY {pk},
          symbol                  TEXT NOT NULL,
          region                  TEXT NOT NULL DEFAULT 'us',
          event_type              TEXT NOT NULL,
          n                       INTEGER NOT NULL DEFAULT 0,
          median_abs_idio_pct     REAL,
          median_signed_idio_pct  REAL,
          drove_rate              REAL,
          muted_rate              REAL,
          computed_at             {ts_type}
        )
    """))

    # one row per (symbol, region, event_type); the engine deletes+reinserts.
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_reaction_priors_key "
        "ON reaction_priors(symbol, region, event_type)"
    ))
