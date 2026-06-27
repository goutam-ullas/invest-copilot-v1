# app/migrations/versions/v20260627_0195_macro_froth.py
"""Migration 0195 — macro_froth (Macro Research Desk — composite froth/bubble score).

A regime-aware COMPOSITE overvaluation/mania score (0–100) that lets the desk read
bubble-like conditions beyond a single CAPE print. Each available sub-signal is
mapped to a 0–100 reading (its own historical percentile, so the dimensions are
comparable), then weighted into one `froth_score` with a `band`
(<40 calm / 40–70 elevated / >70 extreme) and the firing `drivers`.

Sub-signals (coverage reported honestly, never stubbed):
  • valuation   — CAPE percentile + ERP percentile (inverted: low ERP = frothy)
  • complacency — VIX percentile (inverted: low VIX = frothy) + HY-OAS percentile
                  (inverted: compressed spread = frothy)
  • breadth     — leadership narrowness (narrow breadth = frothy)
  • leverage    — best-effort market/corporate leverage percentile
  • issuance    — best-effort IPO/equity-issuance frenzy percentile

`drivers` (json) = the firing sub-signals with percentile + contribution, sorted
desc; `components` (json) = every sub-score incl. which were deferred. One row per
(region, asof_date), upserted idempotently by `macro_froth.run_macro_froth`.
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
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS macro_froth (
          id          INTEGER PRIMARY KEY {pk},
          region      TEXT NOT NULL DEFAULT 'us',
          asof_date   TEXT NOT NULL,
          froth_score REAL,
          band        TEXT,
          drivers     {json_type},
          components  {json_type},
          created_at  {ts_type} DEFAULT {now_expr}
        )
    """))

    # Idempotency: one row per (region, asof_date).
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_macro_froth_region_date "
        "ON macro_froth(region, asof_date)"
    )
    # Latest-by-date read path.
    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_macro_froth_region_date "
            "ON macro_froth(region, asof_date)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_macro_froth_region_date "
            "ON macro_froth(region, asof_date DESC)"
        )
