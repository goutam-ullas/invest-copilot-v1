# app/migrations/versions/v20260518_0133_macro_panel.py
"""
Migration 0133: Macro-overlay tables.

Three tables, all part of the macro-overlay feature (see
${PROJECT_ROOT}

  1. macro_panel — daily spot values for ~25 indicators across
     rates / credit / inflation / growth / labor / consumer / debt /
     activity / cross-asset / cycle / geopolitics. Complements
     macro_outlook (which holds forecast-horizon data) — this is
     for the daily spot panel used by WACC + regime classification.

  2. macro_regime — daily regime classification derived from the
     panel (expansion / late_cycle / recession / recovery + active
     signals). One row per day.

  3. geopolitics_state — daily output of the Haiku geopolitics
     engine: stress score, active themes, regions in focus. Audit
     trail of the headlines used.

All three use (asof_date, ...) as the dedup key so re-runs are
idempotent. Read-paths use indexes for "latest value per indicator"
and "latest regime".
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    num_type = "REAL" if is_sqlite else "DOUBLE PRECISION"
    int_type = "INTEGER"
    json_type = "TEXT" if is_sqlite else "JSONB"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    # ── macro_panel ────────────────────────────────────────────────
    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS macro_panel (
          asof_date    TEXT NOT NULL,
          indicator    TEXT NOT NULL,
          value        {num_type} NOT NULL,
          source       TEXT NOT NULL,
          category     TEXT NOT NULL,
          created_at   {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (asof_date, indicator)
        )
    """)
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS idx_macro_panel_indicator "
        "ON macro_panel(indicator, asof_date DESC)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS idx_macro_panel_category "
        "ON macro_panel(category, asof_date DESC)"
    )

    # ── macro_regime ───────────────────────────────────────────────
    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS macro_regime (
          asof_date         TEXT PRIMARY KEY,
          regime            TEXT NOT NULL,
          recession_prob    {num_type},
          expansion_score   {num_type},
          rate_trend        TEXT,
          active_signals    {json_type},
          generated_at      {ts_type} DEFAULT {now_expr}
        )
    """)

    # ── geopolitics_state ──────────────────────────────────────────
    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS geopolitics_state (
          asof_date     TEXT PRIMARY KEY,
          stress_score  {int_type},
          gpr_index     {num_type},
          active_themes {json_type},
          raw_headlines {json_type},
          model_version TEXT,
          generated_at  {ts_type} DEFAULT {now_expr}
        )
    """)


def downgrade(conn) -> None:
    _safe(conn, "DROP INDEX IF EXISTS idx_macro_panel_category")
    _safe(conn, "DROP INDEX IF EXISTS idx_macro_panel_indicator")
    _safe(conn, "DROP TABLE IF EXISTS macro_panel")
    _safe(conn, "DROP TABLE IF EXISTS macro_regime")
    _safe(conn, "DROP TABLE IF EXISTS geopolitics_state")
