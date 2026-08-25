"""The bound on the endpoints pricing v2 opens to the public."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import anon_rate_limit as rl


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(rl, "MAX_REQUESTS", 3)
    rl._hits.clear()
    app = FastAPI()
    app.add_middleware(rl.AnonRateLimitMiddleware)

    @app.get("/transition/lab/assets")
    def lab():
        return {"ok": True}

    @app.get("/engines/something-else")
    def other():
        return {"ok": True}

    return TestClient(app)


def test_anonymous_callers_are_bounded(client):
    for _ in range(3):
        assert client.get("/transition/lab/assets").status_code == 200
    blocked = client.get("/transition/lab/assets")
    assert blocked.status_code == 429
    assert blocked.json()["error"] == "rate_limited"
    assert blocked.headers["Retry-After"]


def test_signed_in_callers_are_not_touched(client):
    """A logged-in user is already accountable through their plan and quotas."""
    headers = {"Authorization": "Bearer whatever"}
    for _ in range(10):
        assert client.get("/transition/lab/assets", headers=headers).status_code == 200


def test_only_the_opened_surface_is_limited(client):
    for _ in range(10):
        assert client.get("/engines/something-else").status_code == 200


def test_one_address_does_not_block_another(client):
    a = {"X-Forwarded-For": "1.1.1.1"}
    b = {"X-Forwarded-For": "2.2.2.2"}
    for _ in range(3):
        client.get("/transition/lab/assets", headers=a)
    assert client.get("/transition/lab/assets", headers=a).status_code == 429
    assert client.get("/transition/lab/assets", headers=b).status_code == 200


def test_the_window_rolls(client, monkeypatch):
    hdr = {"X-Forwarded-For": "3.3.3.3"}
    for _ in range(3):
        client.get("/transition/lab/assets", headers=hdr)
    assert client.get("/transition/lab/assets", headers=hdr).status_code == 429
    # Everything ages out past the window.
    monkeypatch.setattr(rl, "WINDOW_SECONDS", -1)
    assert client.get("/transition/lab/assets", headers=hdr).status_code == 200


def test_a_broken_limiter_never_blocks_a_request(client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("limiter exploded")
    monkeypatch.setattr(rl, "_client_key", boom)
    assert client.get("/transition/lab/assets").status_code == 200
