from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.routes import engines as engines_routes
from app.core.config import settings


def test_analyst_latest_bundle_contract(monkeypatch):
    # Treat test user as Pro so contract test checks full response shape
    monkeypatch.setattr(
        "app.engines.billing.is_plan_at_least", lambda user_id, tier: True,
    )
    monkeypatch.setattr(
        engines_routes,
        "get_analyst_latest_meta",
        lambda region=None, user_id=None: {
            "run_ts": "2026-02-13T10:00:00+00:00",
            "rows_written": 1,
            "top_symbol": "TEST",
        },
    )
    monkeypatch.setattr(
        engines_routes,
        "get_latest_rankings",
        lambda limit=20, region=None, user_id=None: [
            {
                "symbol": "TEST",
                "rank": 1,
                "view": "POSITIVE",
                "score": 88.5,
                "conviction": 72,
                "explanation_short": "Strong evidence",
                "checklist_json": {
                    "signals_merged": {"revenue_trend": {"label": "improving", "confidence": 0.7}},
                    "facts": {"revenue": {"points": [{"value": 100}]}},
                    "facts_availability": {"has_revenue": True},
                    "catalysts": ["earnings"],
                    "red_flags": [],
                    "quotes": [],
                },
                "price_snapshot": {"price": 100.0, "source": "finnhub"},
                "target_range": {"available": True, "target_low": 105.0, "target_base": 120.0, "target_high": 132.0, "confidence": 0.64},
                "upside_pct": 0.2,
                "why_now": "valuation gap",
            }
        ],
    )
    monkeypatch.setattr(
        engines_routes,
        "get_ideas_today",
        lambda limit=10, region=None, user_id=None: {"count": 1, "results": [{"symbol": "TEST"}]},
    )
    monkeypatch.setattr(engines_routes, "_fetch_previous_rankings_by_symbol", lambda run_ts, region=None, user_id=None: {})

    client = TestClient(app)
    headers = {}
    if settings.ENABLE_AUTH:
        headers["X-API-Key"] = settings.SERVICE_API_KEY
    res = client.get("/engines/analyst/latest-bundle?limit=1&ideas_limit=1", headers=headers)
    assert res.status_code == 200

    body = res.json()
    assert set(body.keys()) == {"meta", "rankings", "ideas", "region", "disclosure"}
    assert body["region"] == "us"
    assert isinstance(body["disclosure"], str) and body["disclosure"]

    assert body["meta"]["top_symbol"] == "TEST"
    assert body["rankings"]["count"] == 1
    row = body["rankings"]["results"][0]

    # Contract keys expected by frontend
    for key in [
        "symbol",
        "view",
        "score",
        "conviction",
        "facts",
        "narrative",
        "signals",
        "price_snapshot",
        "target_range",
        "upside_pct",
        "why_now",
        "what_changed",
        "confidence",
        "scenario",
        "data_quality_v1",
    ]:
        assert key in row

    assert row["data_quality_v1"]["label"] in {"low", "medium", "high"}

    assert row["facts"]["availability"]["has_revenue"] is True
    assert row["narrative"]["summary"] == "Strong evidence"
    assert row["signals"]["revenue_trend"]["label"] == "improving"


def test_runs_list_contract(monkeypatch):
    class _Dummy:
        run_id = "r1"
        job_name = "analyst.pipeline"
        status = "running"
        attempt_count = 1
        max_attempts = 2
        retryable = True
        last_error = None
        payload_json = {"x": 1}
        result_json = None
        created_at = "2026-01-01"
        started_at = "2026-01-01"
        finished_at = None
        updated_at = "2026-01-01"

    monkeypatch.setattr(engines_routes.queue, "list_recent", lambda limit=25: [_Dummy()])
    client = TestClient(app)
    headers = {}
    if settings.ENABLE_AUTH:
        headers["X-API-Key"] = settings.SERVICE_API_KEY
    res = client.get("/engines/runs?limit=5", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["count"] == 1
    assert body["results"][0]["job_name"] == "analyst.pipeline"


def test_ops_summary_contract(monkeypatch):
    monkeypatch.setattr(engines_routes, "screener_latest_meta", lambda region=None, user_id=None: {"meta": {"run_ts": "a"}})
    monkeypatch.setattr(engines_routes, "get_docloader_latest_meta", lambda: {"run_ts": "b", "status": "complete", "ingestion_enabled": True})
    monkeypatch.setattr(engines_routes, "get_analyst_latest_meta", lambda region=None, user_id=None: {"run_ts": "c"})
    monkeypatch.setattr(engines_routes, "get_analyst_changes", lambda limit=5, region=None, user_id=None: {"changes": []})
    monkeypatch.setattr(engines_routes, "_latest_discovery_meta", lambda region=None: {"run_ts": None})
    monkeypatch.setattr(engines_routes, "get_latest_rankings", lambda limit=1, region=None, user_id=None: [])
    monkeypatch.setattr(
        engines_routes,
        "get_ops_control_config",
        lambda: {"stale_screener_minutes": 90, "stale_docloader_minutes": 180},
    )
    monkeypatch.setattr(engines_routes.queue, "list_recent", lambda limit=10: [])

    client = TestClient(app)
    headers = {}
    if settings.ENABLE_AUTH:
        headers["X-API-Key"] = settings.SERVICE_API_KEY
    res = client.get("/engines/ops/summary?region=us", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert "screener_meta" in body and "docloader_meta" in body and "analyst_meta" in body and "runs" in body


def test_ops_summary_docloader_status_prefers_latest_run_state(monkeypatch):
    class _DocloaderErroredRun:
        run_id = "r-doc"
        job_name = "docloader.run_latest"
        status = "error"
        attempt_count = 1
        max_attempts = 2
        retryable = False
        last_error = "timeout_guard_exceeded_360m"
        payload_json = {"region": "us"}
        result_json = None
        created_at = "2026-02-15T07:18:00+00:00"
        started_at = "2026-02-15T07:18:58+00:00"
        finished_at = "2026-02-15T13:19:30+00:00"
        updated_at = "2026-02-15T13:19:30+00:00"

    monkeypatch.setattr(engines_routes, "screener_latest_meta", lambda region=None, user_id=None: {"meta": None})
    monkeypatch.setattr(engines_routes, "_latest_discovery_meta", lambda region=None: {"run_ts": None})
    # Patch both the fast-path and the fallback so neither reads the real DB.
    _doc_meta = {"run_ts": "2026-02-15T07:18:58+00:00", "status": "running", "ingestion_enabled": True}
    monkeypatch.setattr(engines_routes, "_latest_docloader_meta_fast", lambda: _doc_meta)
    monkeypatch.setattr(engines_routes, "get_docloader_latest_meta", lambda: _doc_meta)
    monkeypatch.setattr(engines_routes, "get_analyst_latest_meta", lambda region=None, user_id=None: None)
    monkeypatch.setattr(engines_routes, "get_analyst_changes", lambda limit=5, region=None, user_id=None: {"changes": []})
    monkeypatch.setattr(engines_routes, "get_latest_rankings", lambda limit=1, region=None, user_id=None: [])
    monkeypatch.setattr(
        engines_routes,
        "get_ops_control_config",
        lambda: {"stale_screener_minutes": 90, "stale_docloader_minutes": 180},
    )
    # Patch _list_recent_runs_fast directly so the DB fallback doesn't interfere.
    errored_row = {
        "run_id": "r-doc",
        "job_name": "docloader.run_latest",
        "status": "error",
        "attempt_count": 1,
        "max_attempts": 2,
        "retryable": False,
        "last_error": "timeout_guard_exceeded_360m",
        "payload": {"region": "us"},
        "result": None,
        "created_at": "2026-02-15T07:18:00+00:00",
        "started_at": "2026-02-15T07:18:58+00:00",
        "finished_at": "2026-02-15T13:19:30+00:00",
        "updated_at": "2026-02-15T13:19:30+00:00",
        "worker_id": None,
        "last_heartbeat_at": None,
        "lease_expires_at": None,
        "idempotency_key": None,
    }
    monkeypatch.setattr(engines_routes, "_list_recent_runs_fast", lambda limit=50: [errored_row])

    client = TestClient(app)
    headers = {}
    if settings.ENABLE_AUTH:
        headers["X-API-Key"] = settings.SERVICE_API_KEY
    res = client.get("/engines/ops/summary?region=us", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["pipeline"]["docloader"] == "failed"
    assert body["pipeline"]["filings_status"] == "failed"


def test_analyst_changes_contract(monkeypatch):
    monkeypatch.setattr(
        engines_routes,
        "get_analyst_changes",
        lambda limit=10, region=None, user_id=None: {
            "run_ts": "2026-02-13T10:00:00+00:00",
            "previous_run_ts": "2026-02-12T10:00:00+00:00",
            "changes": [
                {"symbol": "TEST", "type": "moved", "rank": 2, "prev_rank": 5, "rank_delta": 3},
            ],
        },
    )

    client = TestClient(app)
    headers = {}
    if settings.ENABLE_AUTH:
        headers["X-API-Key"] = settings.SERVICE_API_KEY
    res = client.get("/engines/analyst/changes?limit=5", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert "run_ts" in body and "previous_run_ts" in body and "changes" in body
    assert body["changes"][0]["symbol"] == "TEST"
