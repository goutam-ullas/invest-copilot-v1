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
    from app.security.api_key_auth import require_pro_via_key_or_jwt

    app.dependency_overrides[require_api_key] = lambda: None
    app.dependency_overrides[get_authenticated_user_id] = lambda: "test-user"
    # /engines/tools/* now use the key-or-JWT composite dep — override it too.
    app.dependency_overrides[require_pro_via_key_or_jwt] = lambda: "test-user"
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
