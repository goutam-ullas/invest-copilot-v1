"""The starting-portfolio audit is explicit about concentration and evidence gaps."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, event, text

from scripts.audit_starting_portfolio import (
    audit_starting_portfolio,
    build_evidence_gaps,
    build_valuation_summary,
    concentration_metrics,
)

pytestmark = pytest.mark.unit


def test_concentration_metrics_use_absolute_marked_exposure():
    result = concentration_metrics([
        {"symbol": "AAA", "marked_value": 60.0},
        {"symbol": "BBB", "marked_value": 30.0},
        {"symbol": "CCC", "marked_value": -10.0},
    ])

    assert result["gross_marked_value"] == 100.0
    assert result["top_5_weight"] == 1.0
    assert result["top_10_weight"] == 1.0
    assert result["effective_names"] == pytest.approx(2.17, abs=0.01)


def test_evidence_gaps_do_not_infer_cash_or_fixed_income_are_zero():
    gaps = build_evidence_gaps(
        positions=[
            {"symbol": "AAA", "avg_cost": 10.0, "purchase_date": None, "stored_mark": False},
        ],
        price_marks={},
        tables={
            "broker_connections": True,
            "portfolio_lots": True,
            "realized_gains": True,
        },
        lots_count=1,
        realized_gains_count=1,
        transaction_tables=["portfolio_transactions"],
        sector_coverage={"available": True, "missing_value": 0},
        now=datetime(2026, 8, 3, tzinfo=timezone.utc),
    )

    assert "cash_bonds_liabilities_and_tax_reserves_not_observable_from_position_snapshot" in gaps
    assert "market_price_missing_for_one_or_more_positions" in gaps


def _audit_engine():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        for ddl in (
            "CREATE TABLE app_users (id TEXT PRIMARY KEY, email TEXT, created_at TEXT)",
            """CREATE TABLE portfolio_positions (
                account_id TEXT, symbol TEXT, user_id TEXT, qty REAL, avg_cost REAL,
                mkt_price REAL, mkt_value REAL, currency TEXT, updated_at TEXT,
                source TEXT, purchase_date TEXT
            )""",
            "CREATE TABLE market_price_daily (symbol TEXT, region TEXT, ts TEXT, close REAL, source TEXT)",
            """CREATE TABLE broker_connections (
                connection_id TEXT, user_id TEXT, broker TEXT, display_name TEXT,
                account_id TEXT, status TEXT, last_sync_at TEXT, last_error TEXT,
                created_at TEXT, access_token_enc TEXT
            )""",
            """CREATE TABLE portfolio_lots (
                lot_id TEXT, user_id TEXT, account_id TEXT, symbol TEXT,
                trade_date TEXT
            )""",
            """CREATE TABLE realized_gains (
                id INTEGER, user_id TEXT, account_id TEXT, symbol TEXT, gain_loss REAL
            )""",
            "CREATE TABLE portfolio_transactions (user_id TEXT, account_id TEXT, symbol TEXT)",
        ):
            conn.execute(text(ddl))
    return engine


def test_duplicate_email_matches_fail_closed():
    engine = _audit_engine()
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO app_users VALUES (:id, :email, :created_at)"),
            [
                {"id": "owner-1", "email": "contact@example.com", "created_at": "2026-01-01"},
                {"id": "owner-2", "email": "contact@example.com", "created_at": "2026-01-02"},
            ],
        )

    with pytest.raises(RuntimeError, match="Multiple app users"):
        audit_starting_portfolio(engine, "contact@example.com")


def test_email_audit_excludes_unowned_rows_and_scopes_every_ledger():
    engine = _audit_engine()
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO app_users VALUES (:id, :email, :created_at)"),
            [
                {"id": "owner-id", "email": "contact@example.com", "created_at": "2026-01-01"},
                {"id": "other-id", "email": "contact@example.com", "created_at": "2026-01-01"},
            ],
        )
        conn.execute(text("""
            INSERT INTO portfolio_positions
            (account_id, symbol, user_id, qty, avg_cost, mkt_price, mkt_value, currency, updated_at, source)
            VALUES
            ('acct-a', 'AAA', 'owner-id', 2, 80, 100, 200, 'USD', '2026-08-01T00:00:00+00:00', 'broker'),
            ('acct-a', 'NULLROW', NULL, 50, 1, 1, 50, 'USD', '2026-08-01T00:00:00+00:00', 'broker'),
            ('acct-a', 'OTHER', 'other-id', 30, 1, 1, 30, 'USD', '2026-08-01T00:00:00+00:00', 'broker')
        """))
        conn.execute(text("""
            INSERT INTO market_price_daily VALUES
            ('AAA', 'us', '2026-07-31T00:00:00+00:00', 110, 'daily'),
            ('NULLROW', 'us', '2026-07-31T00:00:00+00:00', 99, 'daily')
        """))
        conn.execute(text("""
            INSERT INTO broker_connections VALUES
            ('secret-connection', 'owner-id', 'ibkr', 'Primary', 'acct-a', 'active',
             '2026-08-01', NULL, '2026-01-01', 'secret-token')
        """))
        for table, values in (
            ("portfolio_lots", "('l1','owner-id','acct-a','AAA','2026-01-01'), ('l2','owner-id','acct-b','BBB','2026-01-01'), ('l3','other-id','acct-a','AAA','2026-01-01')"),
            ("realized_gains", "(1,'owner-id','acct-a','AAA',10), (2,'owner-id','acct-b','BBB',20), (3,'other-id','acct-a','AAA',30)"),
            ("portfolio_transactions", "('owner-id','acct-a','AAA'), ('owner-id','acct-b','BBB'), ('other-id','acct-a','AAA')"),
        ):
            conn.execute(text(f"INSERT INTO {table} VALUES {values}"))

    statements: list[str] = []

    def record_statement(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement.lstrip().upper())

    event.listen(engine, "before_cursor_execute", record_statement)
    report = audit_starting_portfolio(
        engine,
        "contact@example.com",
        now=datetime(2026, 8, 3, tzinfo=timezone.utc),
    )
    rendered = json.dumps(report)

    assert report["portfolio"]["positions_count"] == 1
    assert report["portfolio"]["top_positions"][0]["symbol"] == "AAA"
    assert report["evidence"]["lots"]["count"] == 2
    assert report["evidence"]["realized_gains"]["count"] == 2
    assert report["evidence"]["realized_gains"]["gain_loss"] == 30.0
    assert report["evidence"]["transaction_counts"] == {"portfolio_transactions": 2}
    assert report["portfolio"]["valuations"]["broker_snapshot"]["net_value"] == 200.0
    assert report["portfolio"]["valuations"]["latest_daily_market"]["net_value_of_covered_positions"] == 220.0
    assert report["portfolio"]["valuations"]["canonical"] == {
        "source": "market_price_daily",
        "status": "current",
        "gross_value": 220.0,
        "net_value": 220.0,
        "reason": "complete_and_fresh_daily_market_coverage",
    }
    mark = report["evidence"]["market_price_marks"]["by_symbol"][0]
    assert mark == {"symbol": "AAA", "covered": True, "as_of": "2026-07-31T00:00:00+00:00", "age_days": 3.0, "stale": False}
    assert "owner-id" not in rendered
    assert "other-id" not in rendered
    assert "secret-connection" not in rendered
    assert "secret-token" not in rendered
    assert all(statement.startswith(("SELECT", "PRAGMA")) for statement in statements)


def test_canonical_valuation_is_incomplete_or_stale_without_fresh_full_coverage():
    positions = [
        {"account_id": "a", "symbol": "AAA", "qty": 2, "mkt_price": 100, "mkt_value": 200, "updated_at": "2026-08-01"},
        {"account_id": "a", "symbol": "BBB", "qty": 3, "mkt_price": 50, "mkt_value": 150, "updated_at": "2026-08-01"},
    ]
    now = datetime(2026, 8, 3, tzinfo=timezone.utc)
    _, incomplete = build_valuation_summary(
        positions,
        {"AAA": {"close": 110, "ts": "2026-08-02T00:00:00+00:00", "source": "daily"}},
        now=now,
    )
    _, stale = build_valuation_summary(
        positions,
        {
            "AAA": {"close": 110, "ts": "2026-07-20T00:00:00+00:00", "source": "daily"},
            "BBB": {"close": 55, "ts": "2026-07-20T00:00:00+00:00", "source": "daily"},
        },
        now=now,
    )

    assert incomplete["canonical"]["status"] == "incomplete"
    assert incomplete["canonical"]["net_value"] is None
    assert incomplete["latest_daily_market"]["symbols_missing"] == ["BBB"]
    assert stale["canonical"]["status"] == "stale"
    assert stale["canonical"]["net_value"] == 385.0
    assert stale["latest_daily_market"]["symbols_stale"] == ["AAA", "BBB"]
