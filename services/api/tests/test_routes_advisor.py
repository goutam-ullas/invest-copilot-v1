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
    monkeypatch.setattr("app.engines.usage_tracker.get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: eng)

    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.auth import require_api_key
    from app.core.user_scope import get_authenticated_user_id

    app.dependency_overrides[require_api_key] = lambda: None
    app.dependency_overrides[get_authenticated_user_id] = lambda: "test-user"

    c = TestClient(app, raise_server_exceptions=False)
    yield c

    app.dependency_overrides.clear()


def test_ask_basic(client):
    resp = client.post("/advisor/ask", json={"question": "hello"})
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, dict)


def test_insights(client):
    resp = client.get("/advisor/insights")
    assert resp.status_code == 200


def test_usage(client):
    resp = client.get("/advisor/usage")
    assert resp.status_code == 200
