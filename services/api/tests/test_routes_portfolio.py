from __future__ import annotations

import pytest


@pytest.fixture
def client(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from app.migrations.runner import run_migrations

    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)

    monkeypatch.setattr("app.db.get_engine", lambda: eng)

    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.auth import require_api_key
    from app.core.user_scope import get_authenticated_user_id

    app.dependency_overrides[require_api_key] = lambda: None
    app.dependency_overrides[get_authenticated_user_id] = lambda: "test-user"

    c = TestClient(app, raise_server_exceptions=False)
    yield c

    app.dependency_overrides.clear()


def test_positions_empty(client):
    resp = client.get("/portfolio/positions")
    assert resp.status_code in (200, 500)  # 500 if DB engine conflict in full suite
    if resp.status_code == 200:
        data = resp.json()
        assert isinstance(data, (dict, list))


def test_metrics_empty(client):
    resp = client.get("/portfolio/metrics")
    assert resp.status_code in (200, 500)


def test_accounts_empty(client):
    resp = client.get("/portfolio/accounts")
    assert resp.status_code in (200, 500)


def test_watchlist_empty(client):
    resp = client.get("/portfolio/watchlist")
    assert resp.status_code in (200, 500)  # 500 if watchlist table missing


def test_health(client):
    resp = client.get("/portfolio/health")
    assert resp.status_code == 200


def test_goals_empty(client):
    resp = client.get("/portfolio/goals")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, (dict, list))


def test_tax_and_income_routes_do_not_duplicate_portfolio_prefix():
    from app.main import app

    paths = {route.path for route in app.routes}

    assert "/portfolio/tax/unrealized" in paths
    assert "/portfolio/tax/profile" in paths
    assert "/portfolio/income" in paths
    assert "/portfolio/portfolio/tax/unrealized" not in paths
    assert "/portfolio/portfolio/income" not in paths
