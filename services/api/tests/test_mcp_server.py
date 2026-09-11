"""The hosted MCP server: discovery is open, tools are annotated, a call
needs a Supabase token and runs as that user, refusals are sentences."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.mcp import server as S

client = TestClient(app)


def rpc(method, params=None, id_=1, headers=None):
    return client.post("/mcp", json={"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}, headers=headers or {})


def test_discovery_is_open_and_every_tool_is_annotated():
    r = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
    assert r.status_code == 200 and r.json()["result"]["protocolVersion"] == "2025-06-18"
    assert "not advice" in r.json()["result"]["instructions"]
    assert rpc("notifications/initialized").status_code == 202
    tools = rpc("tools/list").json()["result"]["tools"]
    assert [t["name"] for t in tools] == ["get_read", "reprice", "list_holdings", "true_exposure", "price_a_cut", "get_watches", "get_ledger", "record_view"]
    for t in tools:
        assert t["title"] and t["annotations"]["title"] and "readOnlyHint" in t["annotations"] and "destructiveHint" in t["annotations"]
        assert len(t["name"]) <= 64 and "handler" not in t and "Research, not advice" in t["description"]
    assert [t["name"] for t in tools if not t["annotations"]["readOnlyHint"]] == ["record_view"]
    assert client.get("/mcp").status_code == 405


def test_metadata_points_at_the_supabase_authorization_server(monkeypatch):
    monkeypatch.setattr(S, "authorization_server", lambda: "https://abc.supabase.co/auth/v1")
    r = client.get("/.well-known/oauth-protected-resource", headers={"host": "mcp.dawo.ai", "x-forwarded-proto": "https"})
    d = r.json()
    assert d["resource"] == "https://mcp.dawo.ai/mcp" and d["authorization_servers"] == ["https://abc.supabase.co/auth/v1"]
    assert client.get("/.well-known/oauth-protected-resource/mcp").status_code == 200
    assert client.get("/mcp/health").json()["tools"][0] == "get_read"


def test_a_call_without_a_token_is_401_with_the_metadata_pointer():
    r = rpc("tools/call", {"name": "list_holdings", "arguments": {}}, headers={"host": "mcp.dawo.ai", "x-forwarded-proto": "https"})
    assert r.status_code == 401
    assert 'resource_metadata="https://mcp.dawo.ai/.well-known/oauth-protected-resource"' in r.headers["www-authenticate"]


def test_a_call_runs_as_the_token_user_and_refusals_are_sentences(monkeypatch):
    monkeypatch.setattr(S, "decode_access_token", lambda token: {"sub": "user-1"} if token == "good" else (_ for _ in ()).throw(ValueError("bad")))
    seen = {}
    monkeypatch.setattr("app.engines.drivers.consultation.consult", lambda sym, region="us", user_id=None, **k: seen.update(sym=sym, user=user_id) or {"ok": True, "symbol": sym, "drivers": {}, "price": {"spot": 1}})
    r = rpc("tools/call", {"name": "get_read", "arguments": {"symbol": "nvda"}}, headers={"Authorization": "Bearer good"})
    res = r.json()["result"]
    assert res["isError"] is False and seen == {"sym": "NVDA", "user": "user-1"}
    assert res["structuredContent"]["symbol"] == "NVDA" and "not advice" in res["structuredContent"]["note"]
    bad = rpc("tools/call", {"name": "get_read", "arguments": {"symbol": "nvda"}}, headers={"Authorization": "Bearer nope"})
    assert bad.status_code == 401
    r = rpc("tools/call", {"name": "record_view", "arguments": {"symbol": "NVDA", "stance": "buy", "reason": "because of the read"}}, headers={"Authorization": "Bearer good"})
    res = r.json()["result"]
    assert res["isError"] is True and "hold, add, trim, exit" in res["content"][0]["text"]
    r = rpc("tools/call", {"name": "price_a_cut", "arguments": {"symbol": "NVDA", "to_weight": 12}}, headers={"Authorization": "Bearer good"})
    assert "fraction of the portfolio" in r.json()["result"]["content"][0]["text"]
    assert rpc("nope").json()["error"]["code"] == -32601


def test_reprice_never_sends_a_stance_and_explains_the_gap(monkeypatch):
    monkeypatch.setattr(S, "decode_access_token", lambda token: {"sub": "user-1"})
    monkeypatch.setattr("app.engines.drivers.reprice.reprice", lambda sym, values, region="us", **k: {
        "ok": True, "symbol": sym, "price": 271.65, "spot": 218.36, "stance": "add", "stance_basis": "more than 15% above spot"})
    r = rpc("tools/call", {"name": "reprice", "arguments": {"symbol": "NVDA", "values": {"data_center_revenue_growth": 0.30}}}, headers={"Authorization": "Bearer t"})
    res = r.json()["result"]["structuredContent"]
    assert "stance" not in res and "stance_basis" not in res
    assert res["gap_vs_spot"]["pct"] == pytest.approx(0.244, abs=0.001) and "not a stance" in res["gap_vs_spot"]["basis"]
    assert "first-year rate" in res["how_to_read"] and res["your_values"] == {"data_center_revenue_growth": 0.30}


def test_record_view_carries_a_structured_trigger_and_says_when_words_cannot_fire(monkeypatch):
    monkeypatch.setattr(S, "decode_access_token", lambda token: {"sub": "user-1"})
    seen = {}
    monkeypatch.setattr("app.engines.examined_conviction.record_examined_conviction", lambda uid, sym, **kw: seen.update(kw) or {"ok": True, "id": 9})
    args = {"symbol": "NVDA", "stance": "hold", "reason": "the data-center print stayed above what the price needs",
            "revisit_condition": "revisit if the next print is under 24%", "revisit_driver_id": "data_center_revenue_growth", "revisit_comparator": "<", "revisit_threshold": 0.24}
    res = rpc("tools/call", {"name": "record_view", "arguments": args}, headers={"Authorization": "Bearer t"}).json()["result"]["structuredContent"]
    assert seen["revisit_metric"] == "driver:data_center_revenue_growth" and seen["revisit_comparator"] == "<" and seen["revisit_threshold"] == 0.24
    assert res["recorded"]["revisit_trigger"]["driver_id"] == "data_center_revenue_growth" and "raises it on Today" in res["note"]
    words = rpc("tools/call", {"name": "record_view", "arguments": {"symbol": "NVDA", "stance": "hold", "reason": "because the print held up", "revisit_condition": "if it slows"}}, headers={"Authorization": "Bearer t"}).json()["result"]["structuredContent"]
    assert words["recorded"]["revisit_trigger"] is None and "cannot fire" in words["note"]
    half = rpc("tools/call", {"name": "record_view", "arguments": {"symbol": "NVDA", "stance": "hold", "reason": "because the print held up", "revisit_driver_id": "gaming_revenue_growth"}}, headers={"Authorization": "Bearer t"}).json()["result"]
    assert half["isError"] and "revisit_threshold" in half["content"][0]["text"]
