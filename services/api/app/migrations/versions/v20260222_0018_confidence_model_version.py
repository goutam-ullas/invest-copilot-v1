from __future__ import annotations

from sqlalchemy import text


def _table_exists(conn, table_name: str) -> bool:
    if conn.engine.dialect.name == "sqlite":
        row = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name=:t"),
            {"t": table_name},
        ).first()
        return bool(row)
    row = conn.execute(
        text(
            """
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema='public' AND table_name=:t
            LIMIT 1
            """
        ),
        {"t": table_name},
    ).first()
    return bool(row)


def _column_exists(conn, table_name: str, column_name: str) -> bool:
    if conn.engine.dialect.name == "sqlite":
        cols = conn.execute(text(f"PRAGMA table_info({table_name})")).all()
        return any(str(c[1]) == column_name for c in cols)
    row = conn.execute(
        text(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema='public' AND table_name=:t AND column_name=:c
            LIMIT 1
            """
        ),
        {"t": table_name, "c": column_name},
    ).first()
    return bool(row)


def upgrade(conn) -> None:
    if not _table_exists(conn, "user_recommendations"):
        return

    is_sqlite = conn.engine.dialect.name == "sqlite"
    if not _column_exists(conn, "user_recommendations", "confidence_model_version"):
        if is_sqlite:
            conn.execute(text("ALTER TABLE user_recommendations ADD COLUMN confidence_model_version TEXT"))
        else:
            conn.execute(text("ALTER TABLE user_recommendations ADD COLUMN IF NOT EXISTS confidence_model_version TEXT"))

    if is_sqlite:
        conn.execute(
            text(
                """
                UPDATE user_recommendations
                SET confidence_model_version='legacy_v0'
                WHERE confidence_model_version IS NULL OR TRIM(confidence_model_version)=''
                """
            )
        )
    else:
        conn.execute(
            text(
                """
                UPDATE user_recommendations
                SET confidence_model_version='legacy_v0'
                WHERE confidence_model_version IS NULL OR btrim(confidence_model_version)=''
                """
            )
        )

    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_user_recommendations_model_scope_time
            ON user_recommendations (region, confidence_model_version, created_at DESC)
            """
        )
    )

