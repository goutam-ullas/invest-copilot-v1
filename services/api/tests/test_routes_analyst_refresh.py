"""POST /analyst/refresh/{symbol} routes through ensure_analysis_for_click,
NOT the deep_insights builder. Bug fix: the symbol-hero "Re-analyze now"
button used to call /analyst/deep-dive/run which writes to a separate
deep_insights table and leaves the analyst_research row stale.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest
from sqlalchemy import create_engine

from app.migrations.runner import run_migrations


@pytest.fixture
def client(tmp_path, monkeypatch):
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


def test_analyst_refresh_routes_to_ensure_click(client):
    with patch("app.engines.analysis_eligibility.ensure_analysis_for_click") as mock:
        mock.return_value = {"status": "pending", "enqueued": True, "run_id": "test-run"}
        r = client.post("/engines/analyst/refresh/AAPL")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "pending"
    assert body["enqueued"] is True
    assert body["run_id"] == "test-run"
    mock.assert_called_once()
    kwargs = mock.call_args.kwargs
    assert kwargs.get("symbol") == "AAPL"
    assert kwargs.get("user_id") == "test-user"
    assert kwargs.get("region") == "us"


def test_analyst_refresh_uppercases_symbol(client):
    with patch("app.engines.analysis_eligibility.ensure_analysis_for_click") as mock:
        mock.return_value = {"status": "ready", "cached": True}
        r = client.post("/engines/analyst/refresh/aapl")
    assert r.status_code == 200
    assert r.json()["status"] == "ready"
    assert mock.call_args.kwargs.get("symbol") == "AAPL"


def test_analyst_refresh_passes_region(client):
    with patch("app.engines.analysis_eligibility.ensure_analysis_for_click") as mock:
        mock.return_value = {"status": "pending", "enqueued": True}
        r = client.post("/engines/analyst/refresh/AAPL?region=in")
    assert r.status_code == 200
    assert mock.call_args.kwargs.get("region") == "in"


def test_analyst_refresh_passes_force(client):
    with patch("app.engines.analysis_eligibility.ensure_analysis_for_click") as mock:
        mock.return_value = {"status": "pending", "enqueued": True, "forced": True}
        r = client.post("/engines/analyst/refresh/TSM?force=1")
    assert r.status_code == 200
    assert mock.call_args.kwargs.get("force") is True


def test_analyst_refresh_blocked_starter_quota(client):
    with patch("app.engines.analysis_eligibility.ensure_analysis_for_click") as mock:
        mock.return_value = {
            "status": "blocked",
            "reason": "starter_quota",
            "used": 1,
            "limit": 1,
        }
        r = client.post("/engines/analyst/refresh/AAPL")
    assert r.status_code == 200  # body conveys block, not HTTP error
    body = r.json()
    assert body["status"] == "blocked"
    assert body["reason"] == "starter_quota"
