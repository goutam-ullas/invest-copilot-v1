"""The plan — the single object the whole product is a view of.

The existing product is a set of tools behind tabs, and the complaint that
started this fork was that they are disjointed. The fix is structural
rather than visual: one row per user per plan, carrying the stage it has
reached, and every screen renders that row at its current stage. A user
re-enters where they left off because there is somewhere to leave off
from.

Two fields deserve explanation.

**`snapshot_json` is frozen at creation.** The position a plan was authored
against is part of the plan. If it tracked the live portfolio, then a plan
made in March would silently re-interpret itself in June, and the record
of what the user was looking at when they decided would be gone.

**`target_json` has no default and no suggestion.** The perimeter rule is
that the user authors the target; the system computes consequences. A
schema default here would be the product proposing an allocation, which is
the one thing it must never do. NULL until the user writes it.
"""

from __future__ import annotations

from sqlalchemy import text

STAGES = ("position", "choices", "compare", "target", "path", "tracking")


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS transition_plan (
          id             INTEGER PRIMARY KEY {pk},
          user_id        TEXT NOT NULL,
          account_id     TEXT,
          name           TEXT NOT NULL DEFAULT 'My transition',
          stage          TEXT NOT NULL DEFAULT 'position',
          residence      TEXT,
          base_currency  TEXT NOT NULL DEFAULT 'USD',
          snapshot_json  {json_type},
          target_json    {json_type},
          rationale      TEXT,
          archived_at    {ts_type},
          created_at     {ts_type} DEFAULT {now_expr},
          updated_at     {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_transition_plan_user "
        "ON transition_plan(user_id, archived_at)"
    ))

    # The path: an ordered set of steps from the current position toward the
    # authored target, each carrying its own tax consequence. Written by the
    # engine, never by the user — but the *target* it moves toward is theirs.
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS transition_step (
          id               INTEGER PRIMARY KEY {pk},
          plan_id          INTEGER NOT NULL,
          step_index       INTEGER NOT NULL,
          tax_year         INTEGER,
          symbol           TEXT NOT NULL,
          action           TEXT NOT NULL,
          quantity         REAL,
          proceeds         REAL,
          realised_gain    REAL,
          gain_treatment   TEXT,
          tax_estimate     REAL,
          detail_json      {json_type},
          created_at       {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_transition_step_plan "
        "ON transition_step(plan_id, step_index)"
    ))
