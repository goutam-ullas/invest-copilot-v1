"""risk_validity_overlay — news-confirmed supersession for filing risks.

D6 V2 (2026-05-21). V1 ships a per-item `freshness_score` derived from
the filing date — useful but a proxy. V2 layers a news-based validation
verdict on top: for every open filing risk (and opportunity), is there
news that materially supersedes, partially resolves, or leaves it
unchanged?

Effective weight in the LA briefing becomes:
    effective_weight = freshness_score × overlay_weight

where overlay_weight is:
    1.0  → still_operative or unknown (V1 freshness still governs)
    0.3  → partially_resolved
    0.1  → superseded

One row per (symbol, risk_category, risk_title, filing_as_of) — the
refresh job upserts on the unique key, so we don't accumulate duplicates
across re-runs.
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
    pk_inline = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "BIGINT PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS risk_validity_overlay (
            id                   {pk_inline},
            symbol               TEXT NOT NULL,
            item_kind            TEXT NOT NULL DEFAULT 'risk',
            -- 'risk' | 'opportunity' — overlay covers both bear and bull items
            risk_category        TEXT NOT NULL,
            risk_title           TEXT NOT NULL,
            filing_as_of         {ts_type} NOT NULL,
            accession_no         TEXT,
            -- Verdict
            status               TEXT NOT NULL,
            -- 'still_operative' | 'superseded' | 'partially_resolved' | 'unknown'
            confidence           REAL,
            overlay_weight       REAL NOT NULL DEFAULT 1.0,
            supersession_reason  TEXT,
            news_article_ids     {json_type},
            -- Refresh metadata
            last_validated_at    {ts_type} NOT NULL DEFAULT {now_expr},
            next_due             {ts_type},
            refresh_tier         TEXT,
            -- 'active_coverage' | 'watching' | 'cold'
            haiku_cost_usd       REAL,
            haiku_model          TEXT,
            UNIQUE (symbol, item_kind, risk_category, risk_title, filing_as_of)
        )
    """))

    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_risk_validity_symbol "
        "ON risk_validity_overlay(symbol, last_validated_at DESC)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_risk_validity_next_due "
        "ON risk_validity_overlay(next_due)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_risk_validity_status "
        "ON risk_validity_overlay(status, last_validated_at DESC)"
    )
