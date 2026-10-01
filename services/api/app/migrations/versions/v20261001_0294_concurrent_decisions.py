"""Let several portfolio decisions stay active and keep a review trail.

Earlier policy versions were superseded at the plan level. That made sense for
one whole-portfolio IPS, but not for the decision workspace: saving a META
decision must not retire a separate High Growth decision. ``decision_key``
scopes version replacement, while the event table preserves the user-visible
record of saves, reviews, reopenings, and resolutions.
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

    _safe(conn, "ALTER TABLE transition_ips ADD COLUMN decision_key TEXT NOT NULL DEFAULT 'portfolio'")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_transition_ips_decision_key ON transition_ips(user_id, plan_id, decision_key, version)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_transition_ips_active_decisions ON transition_ips(user_id, superseded_at, status)")
    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS transition_decision_events (
          id             {pk},
          decision_id    BIGINT NOT NULL,
          user_id        TEXT NOT NULL,
          event_type     TEXT NOT NULL,
          status         TEXT,
          outcome        TEXT,
          note           TEXT,
          metadata_json  TEXT,
          created_at     {ts_type} NOT NULL DEFAULT {now_expr}
        )
    """)
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_transition_decision_events_record ON transition_decision_events(user_id, decision_id, created_at)")
    _safe(conn, "CREATE UNIQUE INDEX IF NOT EXISTS ux_transition_decision_due_notice ON transition_decision_events(decision_id, event_type, note) WHERE event_type = 'due_notified'")
