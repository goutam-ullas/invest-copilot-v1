"""
Migration 0117: Pay-per-use wallet + ledger (Phase 7.45).

Introduces USD-denominated wallet balance + append-only ledger. Every on-demand
Lead Analyst run debits $5 from the wallet (or consumes a monthly Pro free run
if available). Top-ups are any dollar amount via Stripe Checkout.

Tables:
  user_wallet      — one row per user; spendable balance + monthly free-run counter.
  wallet_ledger    — append-only audit trail for every +/- to balance or free runs.

Idempotent: each CREATE wrapped in IF NOT EXISTS.
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"

    if is_sqlite:
        int_type = "INTEGER"
        ts_type = "TEXT"
        ts_default = "CURRENT_TIMESTAMP"
        json_type = "TEXT"
        pk_autoinc = "INTEGER PRIMARY KEY AUTOINCREMENT"
    else:
        int_type = "INTEGER"
        ts_type = "TIMESTAMPTZ"
        ts_default = "now()"
        json_type = "JSONB"
        pk_autoinc = "BIGSERIAL PRIMARY KEY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS user_wallet (
            user_id                  TEXT PRIMARY KEY,
            balance_cents            {int_type} NOT NULL DEFAULT 0,
            monthly_free_runs        {int_type} NOT NULL DEFAULT 0,
            last_refill_ts           {ts_type},
            lifetime_topped_up_cents {int_type} NOT NULL DEFAULT 0,
            lifetime_spent_cents     {int_type} NOT NULL DEFAULT 0,
            updated_at               {ts_type} NOT NULL DEFAULT {ts_default}
        )
    """))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS wallet_ledger (
            id                      {pk_autoinc},
            user_id                 TEXT NOT NULL,
            ts                      {ts_type} NOT NULL DEFAULT {ts_default},
            delta_cents             {int_type} NOT NULL,
            free_runs_delta         {int_type} NOT NULL DEFAULT 0,
            balance_cents_after     {int_type} NOT NULL,
            free_runs_after         {int_type} NOT NULL,
            reason                  TEXT NOT NULL,
            ref_type                TEXT,
            ref_id                  TEXT,
            metadata                {json_type}
        )
    """))

    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_wallet_ledger_user_ts ON wallet_ledger(user_id, ts DESC)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_wallet_ledger_ref ON wallet_ledger(ref_type, ref_id)")


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS wallet_ledger")
    _safe(conn, "DROP TABLE IF EXISTS user_wallet")
