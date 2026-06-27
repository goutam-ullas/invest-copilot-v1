"""Macro history substrate — regime episodes, transition matrix, base rates (Macro Desk Phase 0a).

The long-term cycle/regime substrate the Macro Research Desk is built on. We
walk decades of FRED history, re-classify each point with the LIVE
`macro_regime.classify_regime` ruleset (so history is consistent with the
current regime), then compute three durable, evidence-grounded artifacts an
LLM can't fake:

  • `macro_regime_episodes`    — one row per contiguous historical regime period
                                 (regime, start/end, duration) → duration stats.
  • `macro_regime_transitions` — P(next regime | current regime) transition matrix.
  • `macro_base_rates`         — conditional base rates, e.g.
                                 P(recession within 12m | yield curve inverted ≥N months),
                                 computed as real numerator/denominator over history.

Downstream Phases 0c (regime-conditional outcomes) and 0d (the Dawo Macro View)
depend on these tables. Additive; dual-dialect (SQLite + Postgres).
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    # ── Episodes: one row per contiguous historical regime period ──────
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS macro_regime_episodes (
          id            INTEGER PRIMARY KEY {pk},
          region        TEXT NOT NULL DEFAULT 'us',
          regime        TEXT NOT NULL,
          start_date    TEXT NOT NULL,        -- ISO date 'YYYY-MM-DD'
          end_date      TEXT NOT NULL,        -- ISO date 'YYYY-MM-DD'
          duration_days INTEGER NOT NULL,
          created_at    {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_macro_episodes_region_regime "
        "ON macro_regime_episodes(region, regime)"))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_macro_episodes_region_start "
        "ON macro_regime_episodes(region, start_date)"))

    # ── Transition matrix: P(to_regime | from_regime) ─────────────────
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS macro_regime_transitions (
          id          INTEGER PRIMARY KEY {pk},
          region      TEXT NOT NULL DEFAULT 'us',
          from_regime TEXT NOT NULL,
          to_regime   TEXT NOT NULL,
          count       INTEGER NOT NULL DEFAULT 0,
          prob        REAL,                   -- P(to | from), 0..1
          created_at  {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_macro_transitions_region_from "
        "ON macro_regime_transitions(region, from_regime)"))

    # ── Conditional base rates ────────────────────────────────────────
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS macro_base_rates (
          id             INTEGER PRIMARY KEY {pk},
          region         TEXT NOT NULL DEFAULT 'us',
          condition      TEXT NOT NULL,       -- e.g. 'curve_inverted_3m->recession_12m'
          numerator      INTEGER NOT NULL DEFAULT 0,
          denominator    INTEGER NOT NULL DEFAULT 0,
          prob           REAL,                -- numerator / denominator, 0..1
          lookback_years REAL,
          created_at     {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_macro_base_rates_region_cond "
        "ON macro_base_rates(region, condition)"))


def downgrade(conn) -> None:
    return  # additive; not reversed (house style)
