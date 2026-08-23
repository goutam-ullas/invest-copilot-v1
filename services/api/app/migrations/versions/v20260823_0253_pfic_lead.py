"""Email capture for the PFIC calculator.

A deliberate boundary runs through this migration. ``pfic_calculation`` (0252)
is anonymous by construction: a hash of the inputs, a magnitude band, nothing
identifying. ``pfic_lead`` holds an email address and therefore is not.

**The two are never joined.** There is no calculation id here and no email
there. Someone who gives us an address to hear about the tax rules has not
agreed to have their holdings filed against their name, and the cheapest way to
guarantee that is to make the join impossible rather than merely forbidden.

Consent is stored explicitly with the moment and wording it was given under, so
a later change of copy cannot retroactively reinterpret what anyone agreed to.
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
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    true_val = "1" if is_sqlite else "TRUE"
    false_val = "0" if is_sqlite else "FALSE"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS pfic_lead (
          id              INTEGER PRIMARY KEY {pk},
          email           TEXT NOT NULL,
          corridor        TEXT NOT NULL DEFAULT 'us',
          source_path     TEXT,
          scheme_code     TEXT,
          consent_given   {bool_type} NOT NULL DEFAULT {true_val},
          consent_text    TEXT NOT NULL,
          consent_at      {ts_type} DEFAULT {now_expr},
          confirmed       {bool_type} NOT NULL DEFAULT {false_val},
          unsubscribed    {bool_type} NOT NULL DEFAULT {false_val},
          unsubscribed_at {ts_type},
          created_at      {ts_type} DEFAULT {now_expr}
        )
    """))

    # One row per address: re-submitting updates rather than accumulating.
    _safe(conn, "CREATE UNIQUE INDEX IF NOT EXISTS ux_pfic_lead_email ON pfic_lead(LOWER(email))")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_pfic_lead_created ON pfic_lead(created_at)")
