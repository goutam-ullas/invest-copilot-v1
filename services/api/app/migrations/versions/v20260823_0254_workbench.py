"""Workbench: pre-registered studies, their runs, and the admitted universe.

Three tables, each carrying one of the properties that make this backtester
different from every other one.

``workbench_instrument`` exists because our price history is **close only** —
there is no adjusted close and no dividend series anywhere in the warehouse. A
price-return backtest of a distributing fund silently omits the entire income
stream, which over twenty years at a 1.8% yield loses roughly forty percent of
terminal wealth. The universe is therefore restricted to *accumulating* share
classes, where reinvestment happens inside the fund and price return and total
return coincide by construction. Anything else is refused by name.

``workbench_study`` seals the hypothesis before any result exists. It also
records which *family* a study belongs to — the underlying question being
asked — and its index within that family, because the twentieth variant of an
idea needs a much higher bar than the first and the count is the only way to
know.

``workbench_run`` records what happened, including both halves of the split and
the multiplicity-adjusted threshold that applied. Runs are append-only: a study
that has been tried four times says so permanently.

No user id anywhere. Studies are keyed by an anonymous client session, matching
the calculator's posture.
"""

from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    false_val = "0" if is_sqlite else "FALSE"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    # ---- the admitted universe ------------------------------------------
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS workbench_instrument (
          id                  INTEGER PRIMARY KEY {pk},
          symbol              TEXT NOT NULL,
          region              TEXT NOT NULL DEFAULT 'us',
          display_name        TEXT,
          currency            TEXT,
          asset_class         TEXT,
          distribution_policy TEXT NOT NULL DEFAULT 'unknown',
          admitted            {bool_type} NOT NULL DEFAULT {false_val},
          refusal_reason      TEXT,
          created_at          {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(
        conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_workbench_instrument "
        "ON workbench_instrument(symbol, region)",
    )

    # ---- pre-registered studies -----------------------------------------
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS workbench_study (
          id               INTEGER PRIMARY KEY {pk},
          study_hash       TEXT NOT NULL,
          session_key      TEXT NOT NULL,
          family_key       TEXT NOT NULL,
          variant_index    INTEGER NOT NULL DEFAULT 1,
          hypothesis_json  {json_type} NOT NULL,
          success_criterion TEXT NOT NULL,
          preregistered_at {ts_type} DEFAULT {now_expr},
          created_at       {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn, "CREATE UNIQUE INDEX IF NOT EXISTS ux_workbench_study_hash ON workbench_study(study_hash)")
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_workbench_study_family "
        "ON workbench_study(session_key, family_key)",
    )

    # ---- runs (append-only) ---------------------------------------------
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS workbench_run (
          id                INTEGER PRIMARY KEY {pk},
          study_id          INTEGER NOT NULL,
          engine_version    TEXT NOT NULL,
          in_sample_json    {json_type},
          out_of_sample_json {json_type},
          nominal_p         REAL,
          adjusted_threshold REAL,
          passed            {bool_type} NOT NULL DEFAULT {false_val},
          variants_at_run   INTEGER NOT NULL DEFAULT 1,
          run_at            {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_workbench_run_study ON workbench_run(study_id)")
