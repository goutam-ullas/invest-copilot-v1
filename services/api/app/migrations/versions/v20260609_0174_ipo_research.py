"""IPO research — verdicts from the IPO Lead Analyst agent."""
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

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS ipo_research (
            id              INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
            symbol          TEXT NOT NULL,
            region          TEXT NOT NULL DEFAULT 'us',
            user_id         TEXT NOT NULL DEFAULT '__global__',
            run_ts          {ts_type} NOT NULL,
            model_version   TEXT NOT NULL DEFAULT 'ipo_analyst:v1',
            ipo_date        TEXT,

            pricing_view    TEXT,
            first_trade_view TEXT,
            post_lockup_view TEXT,

            view            TEXT NOT NULL,
            conviction      INTEGER,
            thesis          TEXT,

            first_trade_range {json_type},
            target_6m       REAL,
            target_range    {json_type},
            upside_pct      REAL,

            lockup_analysis   {json_type},
            peer_ipo_comps    {json_type},
            s1_vs_roadshow    {json_type},
            valuation_vs_peers {json_type},

            bull_cases      {json_type},
            bear_cases      {json_type},
            risks           TEXT,
            catalysts       {json_type},
            checklist_json  {json_type},
            price_snapshot  {json_type},
            why_now         TEXT,

            sources_used    TEXT,
            created_at      {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS ix_ipo_research_sym_ts
            ON ipo_research(symbol, region, run_ts)
        """)
    else:
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS ix_ipo_research_sym_ts
            ON ipo_research(symbol, region, run_ts DESC)
        """)
    _safe(conn, """
        CREATE INDEX IF NOT EXISTS ix_ipo_research_view
        ON ipo_research(model_version, view, run_ts)
    """)
