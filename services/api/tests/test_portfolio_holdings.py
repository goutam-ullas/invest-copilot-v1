from __future__ import annotations

from sqlalchemy import create_engine, text

from app.engines.portfolio_holdings import current_holdings_by_symbol, current_position_for_symbol
from app.migrations.runner import run_migrations


def test_current_holdings_prefer_latest_market_price_over_stale_seed_value(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost, mkt_value, mkt_price)
            VALUES ('demo', 'NVDA', 'u1', 10, 95, 950, 95),
                   ('demo', 'TSM', 'u1', 20, 100, 2000, 100)
        """))
        conn.execute(text("""
            INSERT INTO market_price_daily (symbol, region, ts, close)
            VALUES ('NVDA', 'us', '2026-09-15T00:00:00+00:00', 220),
                   ('TSM', 'us', '2026-09-15T00:00:00+00:00', 300)
        """))
        conn.commit()

        holdings = current_holdings_by_symbol(conn, "u1", region="us")
        position = current_position_for_symbol(conn, "u1", "NVDA", region="us")

    by_symbol = {h["symbol"]: h for h in holdings}
    assert by_symbol["NVDA"]["mkt_value"] == 2200
    assert by_symbol["TSM"]["mkt_value"] == 6000
    assert position["weight_pct"] == 2200 / 8200 * 100
