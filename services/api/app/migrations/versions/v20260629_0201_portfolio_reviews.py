"""portfolio_reviews — persisted holistic portfolio verdict (Portfolio Review Agent).

2026-06-29 — Holistic-agentic build, Part B1.

The per-symbol Lead Analyst persists a verdict per (symbol) to `analyst_research`.
The new Portfolio Review Agent is its portfolio-level analogue: an agentic loop
that reasons across ALL holdings (stress ranking → thesis coherence → adversarial
challenge → scorecard → finalize) and writes ONE holistic verdict per user. This
table is its sink — read by `GET /portfolio/review`, rendered atop the Portfolio
screen, and used to seed a portfolio-level conviction capture.

One current row per user (newest by run_ts wins on read); history retained.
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
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS portfolio_reviews (
                id                  {pk},
                user_id             TEXT NOT NULL,
                region              TEXT NOT NULL DEFAULT 'us',
                run_ts              {ts_type} DEFAULT {now_expr},
                verdict             TEXT,
                the_one_thing       TEXT,
                confidence          INTEGER,
                rationale_json      {json_type},
                attention_priority  {json_type},
                checklist_json      {json_type},
                model_version       TEXT NOT NULL DEFAULT 'portfolio_review:v1',
                created_at          {ts_type} DEFAULT {now_expr}
            )
            """
        )
    )

    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_portfolio_reviews_user "
        "ON portfolio_reviews(user_id, run_ts DESC)",
    )
