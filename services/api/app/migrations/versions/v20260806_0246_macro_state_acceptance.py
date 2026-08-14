"""Owner-scoped, hash-bound acceptance for macro state consumption."""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS macro_cycle_state_acceptance (
          id                        {pk},
          owner_profile_id          TEXT NOT NULL,
          region                    TEXT NOT NULL,
          state_content_hash        TEXT NOT NULL,
          model_content_hash        TEXT NOT NULL,
          input_manifest_hash       TEXT NOT NULL,
          independent_review_sha256 TEXT NOT NULL,
          owner_acceptance_sha256   TEXT NOT NULL,
          status                    TEXT NOT NULL,
          accepted_at               {ts_type} NOT NULL,
          created_at                {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_macro_state_acceptance_owner_state "
        "ON macro_cycle_state_acceptance(owner_profile_id, state_content_hash)"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_macro_state_acceptance_scope "
        "ON macro_cycle_state_acceptance(owner_profile_id, region, status, accepted_at)"
    ))


def downgrade(conn) -> None:
    return None
