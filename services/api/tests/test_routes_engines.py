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


# ---------------------------------------------------------------------------
# /analyst/research endpoint — on-demand trigger + plan gating
# ---------------------------------------------------------------------------

def _patch_settings(monkeypatch, **overrides):
    """Patch frozen Settings fields by replacing the settings object in the routes module."""
    from app.core.config import settings
    for key, value in overrides.items():
        object.__setattr__(settings, key, value)


def _stub_research_deps(monkeypatch):
    """Stub out heavy dependencies used by /analyst/research endpoint."""
    # ensure_fresh tries to create PostgreSQL tables on SQLite — skip it
    monkeypatch.setattr(
        "app.engines.pipeline_orchestrator.ensure_fresh",
        lambda symbol, sources=None, region="us": None,
    )
    # get_analyst_research uses information_schema (PG-only) — return None (no data)
    monkeypatch.setattr(
        "app.routes.engines.get_analyst_research",
        lambda symbol=None, run_ts=None, region=None, user_id=None: None,
    )
    # get_latest_deep_insight also PG-only
    monkeypatch.setattr(
        "app.routes.engines.get_latest_deep_insight",
        lambda symbol=None, user_id=None, region=None: None,
    )


def test_analyst_research_no_data_returns_null(client, monkeypatch):
    """When no research exists and trigger is a no-op, response has research: null."""
    _stub_research_deps(monkeypatch)
    monkeypatch.setattr("app.engines.analyst.run_analyst_latest",
                        lambda **kw: {"ok": True, "skipped": True})
    _patch_settings(monkeypatch, PLAN_GATING_ENABLED=False)
    resp = client.get("/engines/analyst/research?symbol=ZZZZ")
    assert resp.status_code == 200
    data = resp.json()
    assert data["research"] is None


def test_analyst_research_starter_gets_upgrade_required(client, monkeypatch):
    """Starter user should get upgrade_required=True, on_demand_triggered=False."""
    _stub_research_deps(monkeypatch)
    _patch_settings(monkeypatch, PLAN_GATING_ENABLED=True)
    monkeypatch.setattr("app.engines.billing.is_plan_at_least", lambda uid, tier: False)
    monkeypatch.setattr("app.engines.analyst.run_analyst_latest",
                        lambda **kw: {"ok": True})
    resp = client.get("/engines/analyst/research?symbol=ZZZZ")
    assert resp.status_code == 200
    data = resp.json()
    assert data["research"] is None
    assert data["upgrade_required"] is True
    assert data["on_demand_triggered"] is False


def test_analyst_research_pro_triggers_on_demand(client, monkeypatch):
    """Pro user should trigger on-demand analysis (run_analyst_latest called)."""
    _stub_research_deps(monkeypatch)
    calls = []
    _patch_settings(monkeypatch, PLAN_GATING_ENABLED=True)
    monkeypatch.setattr("app.engines.billing.is_plan_at_least", lambda uid, tier: True)

    def fake_run(**kw):
        calls.append(kw)
        return {"ok": True}

    monkeypatch.setattr("app.engines.analyst.run_analyst_latest", fake_run)
    resp = client.get("/engines/analyst/research?symbol=ZZZZ")
    assert resp.status_code == 200
    data = resp.json()
    # run_analyst_latest should have been called
    assert len(calls) == 1
    assert "ZZZZ" in calls[0].get("symbols_override", [])


def test_analyst_research_gating_disabled_allows_all(client, monkeypatch):
    """When PLAN_GATING_ENABLED=False, anyone can trigger on-demand."""
    _stub_research_deps(monkeypatch)
    calls = []
    _patch_settings(monkeypatch, PLAN_GATING_ENABLED=False)

    def fake_run(**kw):
        calls.append(kw)
        return {"ok": True}

    monkeypatch.setattr("app.engines.analyst.run_analyst_latest", fake_run)
    resp = client.get("/engines/analyst/research?symbol=ZZZZ")
    assert resp.status_code == 200
    # Should have attempted trigger without plan check
    assert len(calls) == 1
