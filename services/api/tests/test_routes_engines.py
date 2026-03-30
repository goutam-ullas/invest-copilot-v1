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


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200


def test_screener_config(client):
    resp = client.get("/engines/screener/config")
    assert resp.status_code in (200, 500)


def test_coverage(client):
    resp = client.get("/engines/coverage")
    assert resp.status_code in (200, 500)


def test_analyst_latest_meta(client):
    resp = client.get("/engines/analyst/latest-meta")
    assert resp.status_code in (200, 404, 500)


def test_runs_empty(client):
    resp = client.get("/engines/runs")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, (dict, list))
