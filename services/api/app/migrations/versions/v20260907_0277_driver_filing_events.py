# app/migrations/versions/v20260907_0277_driver_filing_events.py
"""Material 8-Ks read into the driver model (the gap NVIDIA's Hugging Face
agreement fell through): one row per filing with the headline and the
claims a model copied out of it, so Seam B can tag them to drivers and the
consultation can name the filing as the occasion."""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_filing_events (
          id           INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol       TEXT NOT NULL,
          region       TEXT NOT NULL DEFAULT 'us',
          accession    TEXT NOT NULL,
          filed        TEXT,
          items        TEXT,
          url          TEXT,
          headline     TEXT,
          claims_json  {json_type},
          model        TEXT,
          extracted_at {ts_type} DEFAULT {now_expr},
          UNIQUE (symbol, region, accession)
        )
    """))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_driver_filing_events_sym ON driver_filing_events(symbol, region, filed)"))
