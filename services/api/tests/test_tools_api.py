"""Programmatic tool access — POST /engines/tools/execute (MCP/CLI substrate).

Thin Pro-gated wrapper over copilot run_tool. We bypass plan gating (dev mode)
+ override auth like test_valuation_blend, and mock run_tool so the route logic
(name validation, 404, enable flag) is tested without executing real tools.
"""
from __future__ import annotations

import pytest


@pytest.fixture
def client(monkeypatch):
    from app.core.config import settings
    object.__setattr__(settings, "PLAN_GATING_ENABLED", False)

    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.auth import require_api_key
    from app.core.user_scope import get_authenticated_user_id
    from app.security.api_key_auth import require_pro_via_key_or_jwt, require_tools_access

    app.dependency_overrides[require_api_key] = lambda: None
    app.dependency_overrides[get_authenticated_user_id] = lambda: "test-user"
    # /engines/tools/* now use the key-or-JWT composite dep — override it too.
    app.dependency_overrides[require_pro_via_key_or_jwt] = lambda: "test-user"
    # …and the tiered variant the routes actually depend on, which returns the
    # caller record {user_id, is_pro, auth_mode} rather than a bare user_id.
    app.dependency_overrides[require_tools_access] = lambda: {
        "user_id": "test-user", "is_pro": True, "auth_mode": "jwt"}
    c = TestClient(app, raise_server_exceptions=False)
    yield c
    app.dependency_overrides.clear()


def test_list_tools(client):
    r = client.get("/engines/tools/list")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    names = [t["name"] for t in body["tools"]]
    # The flagship + core tools are discoverable.
    assert "run_research_plan" in names
    assert "get_la_verdict" in names


def test_execute_known_tool(client, monkeypatch):
    monkeypatch.setattr(
        "app.engines.copilot_tools.run_tool",
        lambda name, params, user_id=None: {"ok": True, "tool": name, "result": {"echo": params}},
    )
    r = client.post("/engines/tools/execute", json={"tool": "get_la_verdict", "params": {"symbol": "NVDA"}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["tool"] == "get_la_verdict"
    assert body["result"]["echo"] == {"symbol": "NVDA"}


def test_execute_unknown_tool_404(client):
    r = client.post("/engines/tools/execute", json={"tool": "definitely_not_a_tool", "params": {}})
    assert r.status_code == 404


def test_execute_requires_tool_name(client):
    r = client.post("/engines/tools/execute", json={"params": {}})
    assert r.status_code == 422  # pydantic: tool is required


def test_disabled_returns_503(client, monkeypatch):
    import app.routes.engines as eng
    monkeypatch.setattr(eng, "TOOLS_API_ENABLED", False)
    r = client.post("/engines/tools/execute", json={"tool": "get_la_verdict", "params": {}})
    assert r.status_code == 503


# ── metering + telemetry (D1) ───────────────────────────────────────────────

def test_execute_records_the_call(client, monkeypatch):
    """Every executed tool call is rolled up, so external adoption is
    measurable — the whole point of exposing the API as a channel."""
    monkeypatch.setattr(
        "app.engines.copilot_tools.run_tool",
        lambda name, params, user_id=None: {"ok": True, "tool": name},
    )
    seen = []
    monkeypatch.setattr("app.engines.tool_api_usage.record_call",
                        lambda uid, tool, **kw: seen.append((uid, tool, kw)) or {"ok": True})

    r = client.post("/engines/tools/execute", json={"tool": "get_la_verdict", "params": {}})
    assert r.status_code == 200
    assert len(seen) == 1
    uid, tool, kw = seen[0]
    assert uid == "test-user" and tool == "get_la_verdict"
    assert kw["ok"] is True and kw["auth_mode"] == "jwt"
    assert kw["duration_ms"] >= 0


def test_execute_records_failures_too(client, monkeypatch):
    def boom(name, params, user_id=None):
        raise RuntimeError("tool exploded")
    monkeypatch.setattr("app.engines.copilot_tools.run_tool", boom)
    seen = []
    monkeypatch.setattr("app.engines.tool_api_usage.record_call",
                        lambda uid, tool, **kw: seen.append(kw) or {"ok": True})

    client.post("/engines/tools/execute", json={"tool": "get_la_verdict", "params": {}})
    assert seen and seen[0]["ok"] is False


def test_execute_429_when_over_daily_quota(client, monkeypatch):
    monkeypatch.setattr(
        "app.engines.copilot_tools.run_tool",
        lambda name, params, user_id=None: {"ok": True},
    )
    monkeypatch.setattr("app.engines.tool_api_usage.check_quota",
                        lambda uid, is_pro: {"allowed": False, "count": 50, "limit": 50, "tier": "dev"})
    r = client.post("/engines/tools/execute", json={"tool": "get_la_verdict", "params": {}})
    assert r.status_code == 429
    assert r.json()["detail"]["detail"] == "daily_tool_quota_exceeded"


def test_usage_route_returns_summary_and_quota(client, monkeypatch):
    monkeypatch.setattr("app.engines.tool_api_usage.usage_summary",
                        lambda uid, days=30: {"ok": True, "total_calls": 7, "by_tool": [], "by_day": []})
    r = client.get("/engines/tools/usage?days=7")
    assert r.status_code == 200
    body = r.json()
    assert body["total_calls"] == 7
    assert "quota" in body and body["quota"]["tier"] == "pro"
