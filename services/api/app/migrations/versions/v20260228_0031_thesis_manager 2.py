from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk_suffix = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS thesis_versions (
          id                    INTEGER PRIMARY KEY {pk_suffix},
          symbol                TEXT NOT NULL,
          user_id               TEXT NOT NULL,
          region                TEXT NOT NULL DEFAULT 'us',
          version_number        INTEGER NOT NULL DEFAULT 1,
          view                  TEXT,
          conviction            INTEGER,
          entry_price           REAL,
          thesis_json           {json_type},
          status                TEXT DEFAULT 'active',
          created_at            {ts_type} DEFAULT {now_expr},
          superseded_at         {ts_type},
          superseded_by_version INTEGER
        )
    """))

    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_thesis_versions_sym_user_status "
        "ON thesis_versions(symbol, user_id, status)"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_thesis_versions_user_region_status "
        "ON thesis_versions(user_id, region, status)"
    ))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS thesis_updates (
          id                  INTEGER PRIMARY KEY {pk_suffix},
          thesis_id           INTEGER NOT NULL,
          symbol              TEXT NOT NULL,
          user_id             TEXT NOT NULL,
          trigger_event       TEXT,
          update_type         TEXT,
          confirmed_signals   {json_type},
          challenged_signals  {json_type},
          details             TEXT,
          created_at          {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_thesis_updates_thesis_id "
            "ON thesis_updates(thesis_id, created_at)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_thesis_updates_sym_user "
            "ON thesis_updates(symbol, user_id, created_at)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_thesis_updates_thesis_id "
            "ON thesis_updates(thesis_id, created_at DESC)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_thesis_updates_sym_user "
            "ON thesis_updates(symbol, user_id, created_at DESC)"
        ))
