"""Examined-conviction artifact + ACC daily snapshot (ACC Phase 0).

The first-class, user-authored conviction artifact (`examined_conviction`,
append-only — one row per authoring act) + the per-user daily ACC rollup
(`acc_daily`). Powers Authored-Conviction Coverage: the share of a user's
portfolio dollar-weight sitting under a conviction they authored against
Dawo's evidence and chose to keep holding through the noise. Additive; the
nightly rollup also reads the existing `valuation_edits` (capture before
surface), so ACC is non-zero from day one.
"""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    # The first-class user-authored conviction artifact.
    # One row PER AUTHORING ACT (append-only history — do NOT upsert; the
    # accumulating record is the point, like CC's repo history).
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS examined_conviction (
          id                 INTEGER PRIMARY KEY {pk},
          user_id            TEXT NOT NULL,
          symbol             TEXT NOT NULL,
          region             TEXT NOT NULL DEFAULT 'us',
          stance             TEXT,                         -- 'bullish'|'neutral'|'bearish' (optional)
          stance_action      TEXT NOT NULL,                -- 'hold'|'add'|'trim'|'exit'
          conviction         INTEGER,                      -- 0-100 (optional)
          reason             TEXT NOT NULL,                -- the "because ->" (non-empty; anti-hollow guard)
          revisit_condition  TEXT,                         -- falsifiable: "hold unless FCF margin <22% at next print"
          revisit_by         TEXT,                         -- 'Q3 earnings' / a date (optional)
          trigger_provenance TEXT NOT NULL DEFAULT 'pull', -- 'price'|'filing'|'guidance'|'rating'|'pull'
          source_artifact    TEXT NOT NULL DEFAULT 'stance',-- 'stance'|'valuation_edit'|'compare_roundtrip'
          grounded_signals   INTEGER DEFAULT 0,            -- # Dawo evidence events seen while authoring (brake B)
          resolved_outcome   TEXT,                         -- filled later: 'held_correct'|'condition_fired'|'reversed_early'
          resolved_at        {ts_type},
          created_at         {ts_type} DEFAULT {now_expr}
        )
    """))
    idx = "created_at" if is_sqlite else "created_at DESC"
    conn.execute(text(
        f"CREATE INDEX IF NOT EXISTS ix_ec_user_sym ON examined_conviction(user_id, symbol, region, {idx})"))
    conn.execute(text(
        f"CREATE INDEX IF NOT EXISTS ix_ec_user_created ON examined_conviction(user_id, {idx})"))

    # Per-user daily ACC snapshot (mirrors strategy_eval_snapshots / acc rollup).
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS acc_daily (
          id                   INTEGER PRIMARY KEY {pk},
          user_id              TEXT NOT NULL,
          snapshot_date        TEXT NOT NULL,              -- ISO date 'YYYY-MM-DD'
          region               TEXT NOT NULL DEFAULT 'us',
          total_portfolio_value REAL,
          held_positions       INTEGER,
          examined_positions   INTEGER,
          acc_weight_pct       REAL,                       -- THE north star (per user)
          acc_count_pct        REAL,                       -- leading input #1 (capture rate)
          price_triggered_share REAL,                      -- brake A
          median_grounding_depth REAL,                     -- brake B
          detail_json          {json_type},
          created_at           {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        f"CREATE INDEX IF NOT EXISTS ix_acc_daily_user ON acc_daily(user_id, snapshot_date)"))


def downgrade(conn) -> None:
    return  # additive; not reversed (house style)
