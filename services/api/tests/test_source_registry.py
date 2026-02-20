from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import settings
from app.engines import source_registry
from app.main import app
from app.routes import engines as engines_routes


def _headers() -> dict[str, str]:
    h: dict[str, str] = {}
    if settings.ENABLE_AUTH:
        h["X-API-Key"] = settings.SERVICE_API_KEY
    return h


def test_build_external_data_sources_map_us_primary_and_thin(monkeypatch):
    monkeypatch.setenv("RESEARCH_PROCUREMENT_PHASE", "must_have_now")
    monkeypatch.setenv("POLYGON_API_KEY", "x")
    monkeypatch.setenv("FINNHUB_API_KEY", "x")
    monkeypatch.setattr(
        source_registry.market_data,
        "active_source_config",
        lambda region=None: {"policy": "primary_plus_thin_us", "market_price": ["polygon"], "consensus": []},
    )
    monkeypatch.setattr(source_registry, "_collect_coverage_stats", lambda region: {})

    out = source_registry.build_external_data_sources_map(region="us")
    sources = {str(s["source_id"]): s for s in out["sources"]}

    assert "sec_edgar_submissions" in sources
    assert sources["sec_edgar_submissions"]["source_tier"] == "primary_public"

    assert "polygon" in sources
    assert sources["polygon"]["configured"] is True
    assert sources["polygon"]["enabled"] is True
    assert sources["polygon"]["status"] == "active"

    assert "finnhub" in sources
    assert sources["finnhub"]["configured"] is True
    assert sources["finnhub"]["enabled"] is False
    assert sources["finnhub"]["status"] == "deferred_phase"


def test_ops_data_sources_map_route_contract(monkeypatch):
    monkeypatch.setattr(
        engines_routes,
        "get_external_data_sources_report",
        lambda region=None, sync_registry=False: {
            "region": (region or "us"),
            "map": {"region": (region or "us"), "sources": []},
            "registry_rows": [],
            "registry_sync": None,
        },
    )
    client = TestClient(app)
    res = client.get("/engines/ops/data-sources/map?region=us", headers=_headers())
    assert res.status_code == 200
    body = res.json()
    assert "map" in body and "registry_rows" in body and "region" in body


def test_ops_data_sources_sync_route_contract(monkeypatch):
    monkeypatch.setattr(
        engines_routes,
        "sync_source_quality_registry",
        lambda region=None: {"ok": True, "region": region or "us", "sources_written": 3},
    )
    client = TestClient(app)
    res = client.post("/engines/ops/data-sources/sync", json={"region": "us"}, headers=_headers())
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["sources_written"] == 3


def test_ops_phase1_sources_refresh_route_contract(monkeypatch):
    class _State:
        run_id = "run-phase1"
        status = "queued"

    monkeypatch.setattr(engines_routes, "_latest_running_run_for", lambda job_name: None)
    monkeypatch.setattr(engines_routes.queue, "submit", lambda **kwargs: _State())

    client = TestClient(app)
    res = client.post(
        "/engines/ops/phase1/sources/refresh",
        json={"region": "us", "source_ids": ["sec_ticker_map"], "allow_external": False, "strict": False},
        headers=_headers(),
    )
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["run_id"] == "run-phase1"


def test_ops_validation_latest_route_contract(monkeypatch):
    monkeypatch.setattr(
        engines_routes,
        "get_latest_production_validation",
        lambda region=None: {"validation_run_id": "val-1", "summary_json": {"passed": True}},
    )

    client = TestClient(app)
    res = client.get("/engines/ops/validation/production/latest?region=us", headers=_headers())
    assert res.status_code == 200
    body = res.json()
    assert body["validation"]["validation_run_id"] == "val-1"
