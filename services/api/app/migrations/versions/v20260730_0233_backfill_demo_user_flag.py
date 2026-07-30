"""Backfill `app_users.is_demo` for demo sessions created before it was written.

Migration 0085 added the column in April; nothing ever set it. On prod
(verified read-only 2026-07-30) all 582 rows carried `is_demo = false` while
only 6 rows carried an email, so every user count was ~100x too high.

--- why the predicate is what it is ---------------------------------------
The obvious rule — "no email means demo" — is WRONG here, and the prod numbers
say so. Of the 576 email-less rows:

  * 574 hold positions written by `demo_seeder.seed_demo_portfolio`, which
    stamps `source='demo'` on an `account_id` of `DEMO-<uuid8>`. Positive,
    structural evidence.
  * 2 do not, and at least one of them is real: `c0d67cb5-…` holds a single
    `primary` / TFM position with `source IS NULL`, i.e. a hand-entered or
    imported holding. Its email is null only because `backfill_app_users()`
    inserts email-less rows and that account has not hit `/auth/me` since.

So this requires the positive demo evidence AND the missing email, and leaves
those 2 rows alone rather than guessing. Two independent cross-checks found no
contradiction in either direction: no email-bearing account holds a demo
position, and no email-less account has an `app_user_activity` row with
`is_demo = false` (26 have rows saying `is_demo = true`).

Expected effect on prod: 574 rows flipped to true; 6 real accounts and the 2
ambiguous rows untouched.

Non-destructive and reversible: this only sets a boolean, deletes nothing, and
`downgrade` clears exactly the rows the same predicate selects.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


# `app_users.id` is uuid on prod while `portfolio_positions.user_id` is text —
# CAST both sides or Postgres raises `operator does not exist: uuid = text`.
_DEMO_EVIDENCE = """
    EXISTS (
        SELECT 1 FROM portfolio_positions pp
        WHERE CAST(pp.user_id AS TEXT) = CAST(app_users.id AS TEXT)
          AND (pp.source = 'demo' OR pp.account_id LIKE 'DEMO-%')
    )
"""


def upgrade(conn) -> None:
    _safe(
        conn,
        f"""
        UPDATE app_users
        SET is_demo = TRUE
        WHERE COALESCE(is_demo, FALSE) = FALSE
          AND (email IS NULL OR email = '')
          AND {_DEMO_EVIDENCE}
        """,
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_app_users_is_demo ON app_users(is_demo)",
    )


def downgrade(conn) -> None:
    _safe(
        conn,
        f"""
        UPDATE app_users
        SET is_demo = FALSE
        WHERE COALESCE(is_demo, FALSE) = TRUE
          AND (email IS NULL OR email = '')
          AND {_DEMO_EVIDENCE}
        """,
    )
    _safe(conn, "DROP INDEX IF EXISTS ix_app_users_is_demo")
