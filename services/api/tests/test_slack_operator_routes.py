from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes import slack


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(slack.router)
    return TestClient(app)


def _headers(body: str, secret: str = "secret", ts: int | None = None) -> dict[str, str]:
    ts = ts or int(time.time())
    base = f"v0:{ts}:{body}".encode("utf-8")
    sig = "v0=" + hmac.new(secret.encode("utf-8"), base, hashlib.sha256).hexdigest()
    return {
        "content-type": "application/x-www-form-urlencoded",
        "x-slack-request-timestamp": str(ts),
        "x-slack-signature": sig,
    }


def test_slash_command_verifies_signature_and_posts_async_result(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "secret")
    calls: list[dict] = []
    posts: list[dict] = []

    monkeypatch.setattr(slack.OC, "run_command", lambda text, source, actor: calls.append({"text": text, "actor": actor}) or {
        "ok": True,
        "action": "retry",
        "status": "repaired",
        "symbol": "UBER",
        "gate": "pass",
        "polish": "passed",
    })
    monkeypatch.setattr(slack.OC, "format_result", lambda result: f"done {result['symbol']}")

    class _Resp:
        def raise_for_status(self):
            return None

    monkeypatch.setattr(slack.requests, "post", lambda url, json=None, timeout=None: posts.append({"url": url, "json": json}) or _Resp())
    body = urlencode({
        "command": "/dawo",
        "text": "retry UBER",
        "response_url": "https://hooks.slack.invalid/response",
        "user_id": "U1",
        "user_name": "alice",
        "channel_id": "C1",
        "channel_name": "ops",
    })

    res = _client().post("/slack/dawo/command", content=body, headers=_headers(body))

    assert res.status_code == 200
    assert "Queued" in res.json()["text"]
    assert calls == [{"text": "retry UBER", "actor": {
        "user_id": "U1",
        "user_name": "alice",
        "channel_id": "C1",
        "channel_name": "ops",
        "team_id": "",
    }}]
    assert posts[0]["url"] == "https://hooks.slack.invalid/response"
    assert posts[0]["json"]["text"] == "done UBER"


def test_slash_command_rejects_bad_signature(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "secret")
    body = urlencode({"command": "/dawo", "text": "retry UBER"})
    headers = _headers(body)
    headers["x-slack-signature"] = "v0=bad"

    res = _client().post("/slack/dawo/command", content=body, headers=headers)

    assert res.status_code == 401


def test_interactive_button_maps_to_retry_command(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "secret")
    calls: list[str] = []
    monkeypatch.setattr(slack.OC, "run_command", lambda text, source, actor: calls.append(text) or {"ok": True, "action": "help", "text": "ok"})
    monkeypatch.setattr(slack.OC, "format_result", lambda result: "ok")

    class _Resp:
        def raise_for_status(self):
            return None

    monkeypatch.setattr(slack.requests, "post", lambda *a, **k: _Resp())
    payload = {
        "type": "block_actions",
        "response_url": "https://hooks.slack.invalid/response",
        "user": {"id": "U1", "username": "alice"},
        "channel": {"id": "C1", "name": "ops"},
        "team": {"id": "T1"},
        "actions": [{
            "action_id": "dawo_operator_action_retry_after_human_fix_anthropic_extraction_restored",
            "value": json.dumps({
                "schema": "dawo.operator_action.v1",
                "action": "retry_after_human_fix",
                "fix_type": "anthropic_extraction_restored",
                "provider": "Anthropic",
                "target": "driver-integrity:abc123",
                "symbol": "UBER",
            }),
        }],
    }
    body = urlencode({"payload": json.dumps(payload)})

    res = _client().post("/slack/dawo/actions", content=body, headers=_headers(body))

    assert res.status_code == 200
    assert calls == ["retry driver-integrity:abc123"]


def test_slack_allowlist_blocks_unapproved_channel(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "secret")
    monkeypatch.setenv("INTEGRITY_SLACK_ALLOWED_CHANNELS", "C_ALLOWED")
    body = urlencode({
        "command": "/dawo",
        "text": "retry UBER",
        "response_url": "https://hooks.slack.invalid/response",
        "user_id": "U1",
        "channel_id": "C_DENIED",
    })

    res = _client().post("/slack/dawo/command", content=body, headers=_headers(body))

    assert res.status_code == 200
    assert "not authorized" in res.json()["text"].lower()
