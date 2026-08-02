# app/migrations/versions/v20260802_0235_paper_book_daily_marks.py
"""Daily marks for sealed books — the CONTROL instrument, distinct from the seal.

WHY. Every forward result in this program is gated on a 365-day settle, so the loop cannot close
faster than a year: `qv_active:v1` (sealed 2026-07-31) first reads in 2027-07, and the arm-C track
registered 2026-08-02 cannot be evaluated before 2028-08. That is correct for the CREDIBILITY
instrument — a seal that could be re-read early is not a commitment — but it leaves no way to observe
that a book is behaving as expected, or that it has broken, in between.

So the seal and the mark are separated. The seal stays write-once and settles at 365d; the mark is a
daily, revisable, monitoring-only view of the same sealed weights. **No re-optimisation, no revision
of history, and nothing here ever writes to `paper_book_positions`.**

The mark carries `benchmark_return` and `active_return` as first-class columns because the books
being marked are benchmark-relative: the absolute return of a long-only equity book is market beta,
and a monitoring surface that showed it would be tracking the market, not the strategy.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS paper_book_daily_marks (
          id               {pk},
          model_version    TEXT NOT NULL,
          book_type        TEXT NOT NULL,
          anchor_date      TEXT NOT NULL,
          mark_date        TEXT NOT NULL,
          region           TEXT NOT NULL DEFAULT 'us',
          book_return      REAL,
          benchmark_return REAL,
          active_return    REAL,
          n_positions      INTEGER,
          n_priced         INTEGER,
          priced_weight    REAL,
          created_at       {ts_type} DEFAULT {now_expr}
        )
    """))
    # Re-marking a date must UPDATE. A mark is revisable by design (late price corrections), which is
    # exactly why it must never be appended blindly — duplicates would silently double-count in any
    # aggregate over marks.
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_pbdm_key ON paper_book_daily_marks"
        "(model_version, book_type, anchor_date, mark_date, region)"))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_pbdm_mark ON paper_book_daily_marks(mark_date)"))
