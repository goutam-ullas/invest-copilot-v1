"""
Tests for SnapTrade integration:
- Client module (register_user, get_holdings, get_activities)
- Sync module (full sync with mocked client)
- Migration (snaptrade_user_secrets table + broker_connections columns)
"""
from __future__ import annotations

import pytest
from datetime import date, timedelta
from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


@pytest.fixture
def setup_snaptrade_user(db_engine):
    """Insert a SnapTrade user registration + broker connection for testing sync."""
    from app.integrations.broker_crypto import encrypt_token

    user_id = "test-user-1"
    snap_user_id = "snap-uid-123"
    user_secret = "snap-secret-abc"
    account_id = "primary"
    connection_id = "snaptrade_acct-456"
    snap_account_id = "acct-456"

    with db_engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO snaptrade_user_secrets
                    (user_id, snaptrade_user_id, user_secret_enc)
                VALUES (:uid, :snap_uid, :secret_enc)
                """
            ),
            {
                "uid": user_id,
                "snap_uid": snap_user_id,
                "secret_enc": encrypt_token(user_secret),
            },
        )
        conn.execute(
            text(
                """
                INSERT INTO broker_connections
                    (connection_id, user_id, broker, account_id, snaptrade_account_id, status)
                VALUES (:cid, :uid, 'snaptrade', :acct_id, :snap_acct_id, 'active')
                """
            ),
            {
                "cid": connection_id,
                "uid": user_id,
                "acct_id": account_id,
                "snap_acct_id": snap_account_id,
            },
        )

    return {
        "user_id": user_id,
        "snap_user_id": snap_user_id,
        "user_secret": user_secret,
        "account_id": account_id,
        "connection_id": connection_id,
        "snap_account_id": snap_account_id,
    }


# ---------------------------------------------------------------------------
# Migration tests
# ---------------------------------------------------------------------------

def test_migration_creates_snaptrade_tables(db_engine):
    """Verify snaptrade_user_secrets table and broker_connections columns exist."""
    with db_engine.connect() as conn:
        # snaptrade_user_secrets should exist
        row = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name='snaptrade_user_secrets'")
        ).first()
        assert row is not None

        # broker_connections should have snaptrade columns
        cols = conn.execute(text("PRAGMA table_info(broker_connections)")).all()
        col_names = {c[1] for c in cols}
        assert "snaptrade_account_id" in col_names
        assert "snaptrade_authorization_id" in col_names


# ---------------------------------------------------------------------------
# Client module tests (with mocked SDK)
# ---------------------------------------------------------------------------

def test_register_user():
    """Mock SDK register call, verify returns (user_id, secret)."""
    mock_response = MagicMock()
    mock_response.body = {"userId": "snap-uid-new", "userSecret": "snap-secret-new"}

    with patch("app.integrations.snaptrade.client._client") as mock_client_fn:
        mock_client = MagicMock()
        mock_client.authentication.register_snap_trade_user.return_value = mock_response
        mock_client_fn.return_value = mock_client

        from app.integrations.snaptrade.client import register_user
        snap_uid, secret = register_user("test-user")

    assert snap_uid == "snap-uid-new"
    assert secret == "snap-secret-new"


def test_get_holdings():
    """Mock positions response, verify normalization."""
    mock_response = MagicMock()
    mock_response.body = [
        {
            "symbol": {"symbol": "AAPL"},
            "units": 100,
            "price": 150.0,
            "average_purchase_price": 120.0,
        },
        {
            "symbol": {"symbol": "GOOGL"},
            "units": 50,
            "price": 2800.0,
            "average_purchase_price": 2500.0,
        },
        {
            "symbol": {},  # no ticker — should be skipped
            "units": 10,
            "price": 50.0,
        },
    ]

    with patch("app.integrations.snaptrade.client._client") as mock_client_fn:
        mock_client = MagicMock()
        mock_client.account_information.get_user_account_positions.return_value = mock_response
        mock_client_fn.return_value = mock_client

        from app.integrations.snaptrade.client import get_holdings
        positions = get_holdings("snap-uid", "snap-secret", "acct-1")

    assert len(positions) == 2
    assert positions[0]["symbol"] == "AAPL"
    assert positions[0]["qty"] == 100
    assert positions[0]["mkt_price"] == 150.0
    assert positions[0]["avg_cost"] == 120.0
    assert positions[1]["symbol"] == "GOOGL"


def test_get_activities():
    """Mock activities response, verify lot_id prefix and action filtering."""
    mock_response = MagicMock()
    mock_response.body = [
        {
            "id": "act-001",
            "type": "BUY",
            "symbol": {"symbol": "AAPL"},
            "units": 10,
            "price": 145.0,
            "trade_date": "2026-03-01",
        },
        {
            "id": "act-002",
            "type": "SELL",
            "symbol": {"symbol": "AAPL"},
            "units": 5,
            "price": 155.0,
            "trade_date": "2026-03-15",
        },
        {
            "id": "act-003",
            "type": "DIVIDEND",
            "symbol": {"symbol": "AAPL"},
            "units": 0,
            "price": 0.82,
            "trade_date": "2026-03-20",
        },
    ]

    with patch("app.integrations.snaptrade.client._client") as mock_client_fn:
        mock_client = MagicMock()
        mock_client.transactions_and_reporting.get_activities.return_value = mock_response
        mock_client_fn.return_value = mock_client

        from app.integrations.snaptrade.client import get_activities
        lots = get_activities("snap-uid", "snap-secret", "acct-1", date(2026, 1, 1), date(2026, 4, 1))

    assert len(lots) == 2  # dividend filtered out
    assert lots[0]["lot_id"] == "snaptrade_act-001"
    assert lots[0]["action"] == "buy"
    assert lots[0]["qty"] == 10
    assert lots[1]["lot_id"] == "snaptrade_act-002"
    assert lots[1]["action"] == "sell"


# ---------------------------------------------------------------------------
# Sync tests (with mocked client + real SQLite DB)
# ---------------------------------------------------------------------------

def test_sync_new_connection(db_engine, setup_snaptrade_user, monkeypatch):
    """Full sync with mocked client, verify positions + lots in SQLite."""
    info = setup_snaptrade_user
    monkeypatch.setattr("app.integrations.snaptrade.sync.get_engine", lambda: db_engine)

    mock_holdings = [
        {"symbol": "AAPL", "qty": 100, "mkt_price": 150.0, "avg_cost": 120.0},
        {"symbol": "MSFT", "qty": 50, "mkt_price": 400.0, "avg_cost": 350.0},
    ]
    mock_lots = [
        {"lot_id": "snaptrade_act-001", "symbol": "AAPL", "action": "buy", "qty": 100, "price": 120.0, "trade_date": "2025-06-01"},
        {"lot_id": "snaptrade_act-002", "symbol": "MSFT", "action": "buy", "qty": 50, "price": 350.0, "trade_date": "2025-09-01"},
    ]

    monkeypatch.setattr(
        "app.integrations.snaptrade.sync.snaptrade_client.get_holdings",
        lambda *a, **kw: mock_holdings,
    )
    monkeypatch.setattr(
        "app.integrations.snaptrade.sync.snaptrade_client.get_activities",
        lambda *a, **kw: mock_lots,
    )

    from app.integrations.snaptrade.sync import sync_snaptrade_connection
    result = sync_snaptrade_connection(info["connection_id"], info["user_id"], engine=db_engine)

    assert result["ok"] is True
    assert result["positions_synced"] == 2
    assert result["lots_inserted"] == 2

    # Verify positions in DB
    with db_engine.connect() as conn:
        positions = conn.execute(
            text("SELECT symbol, qty FROM portfolio_positions WHERE user_id = :uid ORDER BY symbol"),
            {"uid": info["user_id"]},
        ).all()
    assert len(positions) >= 2
    symbols = {p[0] for p in positions}
    assert "AAPL" in symbols
    assert "MSFT" in symbols

    # Verify lots in DB
    with db_engine.connect() as conn:
        lots = conn.execute(
            text("SELECT lot_id, symbol FROM portfolio_lots WHERE user_id = :uid ORDER BY lot_id"),
            {"uid": info["user_id"]},
        ).all()
    assert len(lots) == 2
    assert lots[0][0] == "snaptrade_act-001"

    # Verify connection status updated
    with db_engine.connect() as conn:
        status = conn.execute(
            text("SELECT status, last_sync_at FROM broker_connections WHERE connection_id = :cid"),
            {"cid": info["connection_id"]},
        ).first()
    assert status[0] == "active"
    assert status[1] is not None  # last_sync_at set


def test_sync_refresh_window(db_engine, setup_snaptrade_user, monkeypatch):
    """Verify 90-day window for refresh sync (when last_sync_at is set)."""
    info = setup_snaptrade_user
    monkeypatch.setattr("app.integrations.snaptrade.sync.get_engine", lambda: db_engine)

    # Set last_sync_at to simulate a refresh sync
    from datetime import datetime, timezone
    with db_engine.begin() as conn:
        conn.execute(
            text("UPDATE broker_connections SET last_sync_at = :ts WHERE connection_id = :cid"),
            {"ts": datetime.now(timezone.utc).isoformat(), "cid": info["connection_id"]},
        )

    captured_args = {}

    def mock_get_activities(snap_uid, secret, acct_id, start_date, end_date):
        captured_args["start_date"] = start_date
        captured_args["end_date"] = end_date
        return []

    monkeypatch.setattr(
        "app.integrations.snaptrade.sync.snaptrade_client.get_holdings",
        lambda *a, **kw: [],
    )
    monkeypatch.setattr(
        "app.integrations.snaptrade.sync.snaptrade_client.get_activities",
        mock_get_activities,
    )

    from app.integrations.snaptrade.sync import sync_snaptrade_connection
    sync_snaptrade_connection(info["connection_id"], info["user_id"], engine=db_engine)

    # Refresh should use 90-day window, not 730-day
    expected_start = date.today() - timedelta(days=90)
    assert captured_args["start_date"] == expected_start


def test_sync_missing_connection(db_engine, monkeypatch):
    """Sync raises ValueError for non-existent connection."""
    monkeypatch.setattr("app.integrations.snaptrade.sync.get_engine", lambda: db_engine)

    from app.integrations.snaptrade.sync import sync_snaptrade_connection
    with pytest.raises(ValueError, match="not found"):
        sync_snaptrade_connection("nonexistent-cid", "nonexistent-uid", engine=db_engine)
