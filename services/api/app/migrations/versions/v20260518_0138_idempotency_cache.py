"""idempotency_cache table — backend deduplication for retried POST requests.

When the frontend sends a user-initiated mutation (e.g. record an action
completion, save a goal, persist a portfolio review), it can include an
`Idempotency-Key` header. The IdempotencyMiddleware reads the header,
hashes it together with (user_id, method, path) and stores the first
response body + status. If the same key arrives again within TTL, the
cached response is returned instead of re-executing the mutation —
making the frontend safe to retry transient failures.

Schema is intentionally small: the value column holds the cached JSON
response body so it can replay verbatim. TTL is enforced at read time
(we accept rows up to 10 minutes old; the cleanup is a periodic delete).
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS idempotency_cache (
          cache_key       TEXT PRIMARY KEY,
          user_id         TEXT,
          method          TEXT NOT NULL,
          path            TEXT NOT NULL,
          status_code     INTEGER NOT NULL,
          response_body   TEXT,
          created_at      {ts_type} DEFAULT {now_expr}
        )
    """))

    # Index for the cleanup sweep (delete rows older than TTL).
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_idempotency_cache_created "
        "ON idempotency_cache(created_at)"
    ))
