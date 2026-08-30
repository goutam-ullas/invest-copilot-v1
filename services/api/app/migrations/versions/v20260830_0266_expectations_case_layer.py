"""Cache the L4 case layer, keyed by the card it describes.

L4 is the only LLM call on the per-symbol read path, so it cannot run on page
load. Keyed by `card_id` for the same reason the narration is: the card digests
the price, the kernel and the cohort snapshot, so the cache expires exactly when
the thing it describes changes and on no other schedule.

Stored whole rather than column-per-field. The row is one model utterance —
story, three case mechanisms, the street contrast and the named drivers — and
splitting it across columns invites a later reader to serve half of one call
beside half of another.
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
        CREATE TABLE IF NOT EXISTS expectations_case_layer (
          id            INTEGER PRIMARY KEY {pk},
          symbol        TEXT NOT NULL,
          region        TEXT NOT NULL DEFAULT 'us',
          card_id       TEXT NOT NULL,
          kernel_id     TEXT,
          payload       {js} NOT NULL,
          model         TEXT,
          created_at    {ts} DEFAULT {now}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_expectations_case_layer_card "
        "ON expectations_case_layer(symbol, region, card_id)"))
