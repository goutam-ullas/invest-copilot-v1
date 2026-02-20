from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    json_type = "TEXT" if is_sqlite else "JSONB"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS user_recommendation_feedback (
              feedback_id TEXT PRIMARY KEY,
              user_id TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              run_id TEXT NULL,
              recommendation_id TEXT NULL,
              symbol TEXT NULL,
              verdict TEXT NOT NULL,
              reason_tags_json {json_type} NULL,
              note TEXT NULL,
              context_json {json_type} NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_user_recommendation_feedback_scope_time
            ON user_recommendation_feedback (user_id, region, created_at DESC)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_user_recommendation_feedback_run_time
            ON user_recommendation_feedback (run_id, created_at DESC)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_user_recommendation_feedback_rec_time
            ON user_recommendation_feedback (recommendation_id, created_at DESC)
            """
        )
    )

    if not is_sqlite:
        existing = {
            str(r[0])
            for r in conn.execute(
                text(
                    """
                    SELECT conname
                    FROM pg_constraint
                    """
                )
            ).all()
        }
        if "ck_user_recommendation_feedback_user_id_nonempty" not in existing:
            conn.execute(
                text(
                    """
                    ALTER TABLE user_recommendation_feedback
                    ADD CONSTRAINT ck_user_recommendation_feedback_user_id_nonempty
                    CHECK (length(btrim(user_id)) > 0) NOT VALID
                    """
                )
            )
        if "ck_user_recommendation_feedback_region_scope" not in existing:
            conn.execute(
                text(
                    """
                    ALTER TABLE user_recommendation_feedback
                    ADD CONSTRAINT ck_user_recommendation_feedback_region_scope
                    CHECK (lower(region) IN ('us', 'india')) NOT VALID
                    """
                )
            )
        if "ck_user_recommendation_feedback_verdict" not in existing:
            conn.execute(
                text(
                    """
                    ALTER TABLE user_recommendation_feedback
                    ADD CONSTRAINT ck_user_recommendation_feedback_verdict
                    CHECK (lower(verdict) IN ('agree', 'disagree', 'not_sure')) NOT VALID
                    """
                )
            )
