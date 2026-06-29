"""market_reads — persisted Top-Down Orchestrator verdict (Part B2).

2026-06-29 — Holistic-agentic build. The weekly `macro_view` is a region-level
house thesis; the Top-Down Orchestrator is the agentic layer ON TOP that chains
regime → favored sectors → sector valuation → name shortlist into ONE persisted
"market read". Region-scoped (like macro_view), newest by run_ts wins on read.
Read by `GET /engines/market/read`, rendered on Opportunities' market backdrop.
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
            CREATE TABLE IF NOT EXISTS market_reads (
                id                  {pk},
                region              TEXT NOT NULL DEFAULT 'us',
                run_ts              {ts_type} DEFAULT {now_expr},
                regime              TEXT,
                regime_confidence   TEXT,
                thesis              TEXT,
                variant_vs_consensus TEXT,
                market_bear_case    TEXT,
                favored_sectors_json {json_type},
                avoided_sectors_json {json_type},
                shortlist_json      {json_type},
                checklist_json      {json_type},
                model_version       TEXT NOT NULL DEFAULT 'top_down:v1',
                created_at          {ts_type} DEFAULT {now_expr}
            )
            """
        )
    )

    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_market_reads_region "
        "ON market_reads(region, run_ts DESC)",
    )
