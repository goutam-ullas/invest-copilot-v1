"""Minimal authenticated usage activity ledger.

This is deliberately narrower than client analytics: one row per authenticated
API request with route template + status only. It gives beta operators a
cookie-independent "last seen / feature used" signal without storing request
bodies, response bodies, query strings, raw IP addresses, or emails.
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
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGSERIAL PRIMARY KEY"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    bool_default = "0" if is_sqlite else "FALSE"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS app_user_activity (
                id             {pk},
                ts             {ts_type} NOT NULL DEFAULT {now_expr},
                user_id        TEXT NOT NULL,
                feature        TEXT NOT NULL,
                route_template TEXT NOT NULL,
                method         TEXT NOT NULL,
                status_code    INTEGER,
                geo_country    TEXT,
                geo_region     TEXT,
                geo_city       TEXT,
                runtime_region TEXT,
                is_demo        {bool_type} NOT NULL DEFAULT {bool_default}
            )
            """
        )
    )
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_app_user_activity_user_ts ON app_user_activity(user_id, ts)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_app_user_activity_feature_ts ON app_user_activity(feature, ts)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_app_user_activity_ts ON app_user_activity(ts)")


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS app_user_activity")
