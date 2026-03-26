# app/migrations/versions/v20260315_0040_user_subscriptions.py
"""
Migration 0040: Create user_subscriptions table.

Stores subscription plan, billing status, trial metadata, and Stripe IDs for each
user. This is the source of truth for plan gating — all tier checks read from here.
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text("SAVEPOINT _sp_0040"))
        conn.execute(text(sql))
        conn.execute(text("RELEASE SAVEPOINT _sp_0040"))
    except Exception:
        try:
            conn.execute(text("ROLLBACK TO SAVEPOINT _sp_0040"))
        except Exception:
            pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS user_subscriptions (
          id                     INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          user_id                TEXT NOT NULL,
          plan_tier              TEXT NOT NULL DEFAULT 'starter',
          status                 TEXT NOT NULL DEFAULT 'active',
          trial_ends_at          {ts_type},
          current_period_end     {ts_type},
          stripe_customer_id     TEXT,
          stripe_subscription_id TEXT,
          created_at             {ts_type} DEFAULT {now_expr},
          updated_at             {ts_type} DEFAULT {now_expr}
        )
    """)

    # Unique constraint on user_id — one subscription record per user
    if is_sqlite:
        _safe(conn, (
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_subscriptions_user_id "
            "ON user_subscriptions(user_id)"
        ))
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_user_subscriptions_stripe_customer "
            "ON user_subscriptions(stripe_customer_id)"
        ))
    else:
        _safe(conn, (
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_subscriptions_user_id "
            "ON user_subscriptions(user_id)"
        ))
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_user_subscriptions_stripe_customer "
            "ON user_subscriptions(stripe_customer_id)"
        ))
