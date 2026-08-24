"""Saved mixes, and the policy statement a plan is committed as.

Two tables for two different lifetimes.

**`lab_mix` is a shelf, not a decision.** Exploring means trying a dozen
things and wanting three of them back. Without somewhere to put them the
loop only runs once — you build a mix, commit it, and every alternative
you considered is gone. Saving is cheap and reversible; committing is the
step that means something.

**`transition_ips` is the durable artifact.** The rebalancing path expires
— it is this quarter's execution against today's lots and today's prices.
The policy statement does not: what you hold, why, what would change it,
how you rebalance. It is the thing worth re-reading in two years, and it
is written by the user rather than produced for them, which is also why it
sits on the right side of the advice line.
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
        CREATE TABLE IF NOT EXISTS lab_mix (
          id            INTEGER PRIMARY KEY {pk},
          user_id       TEXT NOT NULL,
          plan_id       INTEGER,
          label         TEXT NOT NULL,
          weights_json  {json_type} NOT NULL,
          note          TEXT,
          from_preset   TEXT,
          archived_at   {ts_type},
          created_at    {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_lab_mix_user ON lab_mix(user_id, archived_at)"
    ))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS transition_ips (
          id                INTEGER PRIMARY KEY {pk},
          plan_id           INTEGER NOT NULL,
          user_id           TEXT NOT NULL,
          version           INTEGER NOT NULL DEFAULT 1,
          target_json       {json_type} NOT NULL,
          evidence_json     {json_type},
          rationale         TEXT NOT NULL,
          drift_band_pct    REAL,
          review_cadence    TEXT,
          revisit_json      {json_type},
          superseded_at     {ts_type},
          created_at        {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_transition_ips_plan "
        "ON transition_ips(plan_id, version)"
    ))
