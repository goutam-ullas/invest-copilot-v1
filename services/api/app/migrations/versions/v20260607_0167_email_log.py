"""Email send ledger (dedup/audit) + per-type digest opt-in.

email_log makes double-sends impossible (UNIQUE on email_lower+dedup_key) and
gives an audit trail for the live welcome/trial emails. digest_opt_in is a
per-type toggle for the weekly digest (global app_users.email_optout still
hard-gates ALL sends in email_sender._send).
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
    bool_true = "1" if is_sqlite else "TRUE"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS email_log (
          id          INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          email_lower TEXT NOT NULL,
          dedup_key   TEXT NOT NULL,
          email_type  TEXT,
          status      TEXT NOT NULL DEFAULT 'sent',
          created_at  {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_email_log_dedup "
        "ON email_log(email_lower, dedup_key)"
    ))

    # Per-type digest opt-in (default ON for signed-up users).
    _safe(conn, f"ALTER TABLE app_users ADD COLUMN digest_opt_in {bool_type} DEFAULT {bool_true}")
    _safe(conn, f"ALTER TABLE app_users ADD COLUMN digest_opt_in_at {ts_type}")
