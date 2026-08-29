"""Cache the expectations narration, keyed by the card it explains.

The narration costs an LLM call, so it cannot be generated on page load. It is
keyed by `card_id` rather than by symbol+date: the card digests the price, the
kernel and the cohort snapshot, so the narration is invalidated exactly when the
thing it explains changes and not on any other schedule. A stale narration
against a moved price is the failure this key prevents.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    js = "TEXT" if is_sqlite else "JSONB"
    now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS expectations_narration (
          id            INTEGER PRIMARY KEY {pk},
          symbol        TEXT NOT NULL,
          region        TEXT NOT NULL DEFAULT 'us',
          card_id       TEXT NOT NULL,
          kernel_id     TEXT,
          why           TEXT NOT NULL,
          cited_claim_ids {js},
          model         TEXT,
          created_at    {ts} DEFAULT {now}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_expectations_narration_card "
        "ON expectations_narration(symbol, region, card_id)"))
