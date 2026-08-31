"""What was on screen when the conviction was recorded.

The payback block answers "here is what you said, and here is what has happened
since". The second half needs a THEN to compare the now against, and we stored
none: `examined_conviction` kept the reason and the date and nothing about the
state of the world that produced them.

Without it the block can only restate the user's own sentence back at them,
which is the journaling trap with better typography. With it, the surface can
say the required growth was 31% when you wrote this and is 22% now, and name
which of your stated reasons is the one under pressure.

Also stores the reason chip IDS. The reason column is prose, and matching prose
back to a driver to work out which reason is in trouble is guesswork; the ids
are exact.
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
    js = "TEXT" if is_sqlite else "JSONB"
    _safe(conn, f"ALTER TABLE examined_conviction ADD COLUMN context_json {js}")
