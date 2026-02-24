from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str, params: dict | None = None) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql), params or {})
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    date_type = "TEXT" if is_sqlite else "DATE"

    # Ensure portfolio_positions exists (was created outside migration system)
    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS portfolio_positions (
              account_id  TEXT NOT NULL,
              symbol      TEXT NOT NULL,
              user_id     TEXT,
              qty         DOUBLE PRECISION,
              avg_cost    DOUBLE PRECISION,
              mkt_price   DOUBLE PRECISION,
              mkt_value   DOUBLE PRECISION,
              currency    TEXT DEFAULT 'USD',
              updated_at  {ts_type},
              source      TEXT,
              PRIMARY KEY (account_id, symbol)
            )
            """
        )
    )

    # Add user_id column to portfolio_positions if not present
    _safe(conn, "ALTER TABLE portfolio_positions ADD COLUMN IF NOT EXISTS user_id TEXT")
    _safe(
        conn,
        "UPDATE portfolio_positions SET user_id = 'default' WHERE user_id IS NULL OR user_id = ''",
    )

    # Transaction lots table — one row per buy/sell event
    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS portfolio_lots (
              lot_id      TEXT PRIMARY KEY,
              user_id     TEXT NOT NULL,
              account_id  TEXT NOT NULL,
              symbol      TEXT NOT NULL,
              action      TEXT NOT NULL,
              qty         DOUBLE PRECISION NOT NULL,
              price       DOUBLE PRECISION NOT NULL,
              trade_date  {date_type} NOT NULL,
              notes       TEXT NULL,
              source      TEXT NULL,
              created_at  {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )

    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_portfolio_lots_user_acct_date "
        "ON portfolio_lots(user_id, account_id, trade_date DESC)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_portfolio_lots_user_acct_symbol "
        "ON portfolio_lots(user_id, account_id, symbol, trade_date DESC)",
    )
