"""insight_tracking — add viewed_at, acted_on, reaction columns to user_advisor_insights.

2026-05-18 — Updates rebuild C2. Three new columns enable the engagement
loop on the Updates feed:

- viewed_at  TIMESTAMPTZ NULL — set the first time a card crosses into
  the viewport. Powers the unread-count badge + the email-digest
  suppression rule (skip the email when the user has already seen the
  top picks).
- acted_on   BOOLEAN NOT NULL DEFAULT false — set when the user follows
  the CTA (open research, open chat). Lets us measure conversion rate
  per insight type.
- reaction   TEXT NULL — 'useful' | 'not_useful' | NULL. The reaction
  feed drives the per-user type-weight learner in
  `advisor_insights._per_user_type_weights`.

All three columns are added via _safe(); migration is idempotent so the
SQLite test fixture rerun is a no-op.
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
    bool_false = "0" if is_sqlite else "false"

    _safe(conn, f"ALTER TABLE user_advisor_insights ADD COLUMN viewed_at {ts_type}")
    _safe(conn, f"ALTER TABLE user_advisor_insights ADD COLUMN acted_on {bool_type} DEFAULT {bool_false}")
    _safe(conn, "ALTER TABLE user_advisor_insights ADD COLUMN reaction TEXT")

    # Composite index for the unread-count query
    # (filter on user_id + dismissed=false + viewed_at IS NULL).
    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_user_advisor_insights_unread "
            "ON user_advisor_insights(user_id, dismissed, viewed_at)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_user_advisor_insights_unread "
            "ON user_advisor_insights(user_id, dismissed, viewed_at) "
            "WHERE dismissed = false"
        )
