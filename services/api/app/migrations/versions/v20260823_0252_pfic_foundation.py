"""Foundation tables for the PFIC calculator.

Three tables, all supporting the free cross-border tax calculator that is the
product's acquisition wedge:

- ``amfi_scheme``     the Indian mutual fund universe, from AMFI's public feed
- ``amfi_nav_daily``  daily NAV history per scheme
- ``pfic_calculation`` anonymous funnel records — no PII, inputs hashed

``pfic_calculation`` deliberately stores no identifying information. The
calculator is public and requires no account; measuring conversion must not
become a reason to retain personal financial data about people who have not
signed up for anything.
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
    date_type = "TEXT" if is_sqlite else "DATE"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    # ---- scheme universe -------------------------------------------------
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS amfi_scheme (
          id             INTEGER PRIMARY KEY {pk},
          scheme_code    TEXT NOT NULL,
          scheme_name    TEXT NOT NULL,
          slug           TEXT,
          amc_name       TEXT,
          scheme_category TEXT,
          scheme_type    TEXT,
          isin_growth    TEXT,
          isin_reinvest  TEXT,
          is_active      {"INTEGER" if is_sqlite else "BOOLEAN"} DEFAULT {"1" if is_sqlite else "TRUE"},
          first_nav_date {date_type},
          last_nav_date  {date_type},
          created_at     {ts_type} DEFAULT {now_expr},
          updated_at     {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn, "CREATE UNIQUE INDEX IF NOT EXISTS ux_amfi_scheme_code ON amfi_scheme(scheme_code)")
    _safe(conn, "CREATE UNIQUE INDEX IF NOT EXISTS ux_amfi_scheme_slug ON amfi_scheme(slug)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_amfi_scheme_name ON amfi_scheme(scheme_name)")

    # ---- NAV history -----------------------------------------------------
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS amfi_nav_daily (
          id          INTEGER PRIMARY KEY {pk},
          scheme_code TEXT NOT NULL,
          nav_date    {date_type} NOT NULL,
          nav         REAL NOT NULL,
          created_at  {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(
        conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_amfi_nav_scheme_date "
        "ON amfi_nav_daily(scheme_code, nav_date)",
    )
    if is_sqlite:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_amfi_nav_date ON amfi_nav_daily(nav_date)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_amfi_nav_date ON amfi_nav_daily(nav_date DESC)")

    # ---- anonymous funnel record ----------------------------------------
    # No PII. inputs_hash lets us count repeat runs of the same scenario
    # without storing the scenario.
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS pfic_calculation (
          id                INTEGER PRIMARY KEY {pk},
          inputs_hash       TEXT NOT NULL,
          scheme_code       TEXT,
          corridor          TEXT NOT NULL DEFAULT 'us',
          holding_years     REAL,
          gain_magnitude_band TEXT,
          share_of_gain_consumed REAL,
          engine_version    TEXT NOT NULL,
          result_json       {json_type},
          created_at        {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_pfic_calc_created ON pfic_calculation(created_at)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_pfic_calc_hash ON pfic_calculation(inputs_hash)",
    )
