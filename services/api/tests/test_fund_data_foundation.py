"""Stage 2 fund data audit stays read-only and fails closed."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event, text

from scripts.audit_fund_data_foundation import audit_fund_data_foundation

pytestmark = pytest.mark.unit


def _engine(*, complete_prices: bool = True):
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE app_users (id TEXT PRIMARY KEY, email TEXT)"))
        conn.execute(text("INSERT INTO app_users VALUES ('owner', 'contact@example.com')"))
        conn.execute(text("CREATE TABLE portfolio_positions (user_id TEXT, symbol TEXT)"))
        conn.execute(text("CREATE TABLE portfolio_lots (user_id TEXT, trade_date TEXT)"))
        conn.execute(text("CREATE TABLE realized_gains (user_id TEXT, sell_date TEXT)"))
        conn.execute(text("CREATE TABLE portfolio_transactions (user_id TEXT)"))
        conn.execute(text("INSERT INTO portfolio_lots VALUES ('owner', '2016-01-01')"))
        conn.execute(text("INSERT INTO portfolio_transactions VALUES ('owner')"))
        conn.execute(text("CREATE TABLE tax_config (user_id TEXT, updated_at TEXT)"))
        conn.execute(text("INSERT INTO tax_config VALUES ('owner', '2026-08-01')"))
        conn.execute(text("CREATE TABLE fund_cost_assumptions (asof_date TEXT)"))
        conn.execute(text("INSERT INTO fund_cost_assumptions VALUES ('2026-08-01')"))
        conn.execute(text("CREATE TABLE fund_benchmark_history (date TEXT)"))
        conn.execute(text("CREATE TABLE portfolio_nav_history (date TEXT)"))
        conn.execute(text("CREATE TABLE account_nav_history (date TEXT)"))
        conn.execute(text("CREATE TABLE portfolio_cash_flows (date TEXT)"))
        conn.execute(text("CREATE TABLE fund_performance_ledger (date TEXT)"))
        conn.execute(text("CREATE TABLE market_price_daily (symbol TEXT, region TEXT, ts TEXT, close REAL, close_tr REAL, source TEXT)"))
        conn.execute(text("CREATE TABLE macro_fred_series (region TEXT, series_id TEXT, date TEXT, value REAL, source_ref TEXT, payload_json TEXT, created_at TEXT, updated_at TEXT, realtime_start TEXT)"))
        start = datetime(2015, 1, 1, tzinfo=timezone.utc)
        exact = ["ACWI", "BIL", "IEF", "TIP", "GLD", "DBC", "DBMF"]
        price_rows = []
        monthly_rows = []
        for month in range(132):
            date = start + timedelta(days=month * 30)
            date_text = date.date().isoformat()
            for symbol in exact:
                if complete_prices or symbol != "DBMF":
                    price_rows.append({"s": symbol, "d": date_text, "v": 100 + month})
            monthly_rows.append({"d": date_text, "v": 240 + month / 10})
        conn.execute(text("INSERT INTO market_price_daily VALUES (:s, 'us', :d, :v, :v, 'fixture')"), price_rows)
        conn.execute(text("INSERT INTO macro_fred_series VALUES ('us','CPIAUCSL',:d,:v,'fred','{}',:d,:d,:d)"), monthly_rows)
        for table in ("fund_benchmark_history", "portfolio_nav_history", "account_nav_history", "portfolio_cash_flows", "fund_performance_ledger"):
            conn.execute(text(f"INSERT INTO {table} VALUES (:d)"), monthly_rows)
    return engine


def test_complete_foundation_can_pass_and_uses_only_read_queries():
    engine = _engine()
    statements: list[str] = []

    def record(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement.lstrip().upper())

    event.listen(engine, "before_cursor_execute", record)
    report = audit_fund_data_foundation(engine, "contact@example.com", now=datetime(2026, 8, 3, tzinfo=timezone.utc))

    assert report["stage"]["status"] == "pass"
    assert report["summary"]["downstream_gates_allowed"] is True
    assert all(statement.startswith(("SELECT", "PRAGMA")) for statement in statements)


def test_missing_one_sleeve_fails_cross_asset_requirement_and_stage():
    report = audit_fund_data_foundation(_engine(complete_prices=False), "contact@example.com")

    coverage = next(item for item in report["requirements"] if item["id"] == "cross_asset_total_return_coverage")
    assert coverage["status"] == "fail"
    assert coverage["evidence"]["sleeves"]["managed_futures"]["status"] == "fail"
    assert report["stage"]["status"] == "fail_closed"
    assert report["summary"]["downstream_gates_allowed"] is False


def test_split_adjusted_close_never_substitutes_for_total_return():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(text("UPDATE market_price_daily SET close_tr=NULL WHERE symbol='TIP'"))
    report = audit_fund_data_foundation(engine, "contact@example.com")
    coverage = next(item for item in report["requirements"] if item["id"] == "cross_asset_total_return_coverage")
    integrity = next(item for item in report["requirements"] if item["id"] == "close_tr_integrity")

    assert coverage["evidence"]["sleeves"]["tips"]["status"] == "fail"
    assert integrity["evidence"]["close_only_rows_not_used_as_total_return"] > 0


def test_inflation_levels_without_vintages_fail_point_in_time_requirement():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE macro_fred_series RENAME TO macro_fred_old"))
        conn.execute(text("CREATE TABLE macro_fred_series AS SELECT region, series_id, date, value, source_ref, payload_json, created_at, updated_at FROM macro_fred_old"))
    report = audit_fund_data_foundation(engine, "contact@example.com")
    inflation = next(item for item in report["requirements"] if item["id"] == "point_in_time_inflation")

    assert inflation["status"] == "fail"
    assert "cpi_observation_vintages_or_release_availability_missing" in inflation["blockers"]


def test_missing_user_identity_fails_account_comparability_without_leaking_ids():
    report = audit_fund_data_foundation(_engine(), "contact@example.com")
    account = next(item for item in report["requirements"] if item["id"] == "starting_account_comparability")

    assert account["status"] == "fail"
    assert account["evidence"] == {"email_matches": 0}
    assert "owner" not in str(report)
