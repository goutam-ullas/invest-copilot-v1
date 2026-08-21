"""Contact form route — guards the from/to addresses the form actually emails.

Regression guard: FEEDBACK_FROM_EMAIL used to default to "contact@example.com",
which Resend rejects, so every submission was silently downgraded to log-only.
"""
import sys, types
import pytest
from fastapi.testclient import TestClient


def _client(monkeypatch, sent):
    from app.core.config import settings
    from app.routes import feedback as fb

    # settings is a frozen dataclass — swap the module-level reference instead,
    # carrying the real resolved addresses so this asserts the actual config.
    monkeypatch.setattr(fb, "settings", types.SimpleNamespace(
        RESEND_API_KEY="test-key",
        FEEDBACK_TO_EMAIL=settings.FEEDBACK_TO_EMAIL,
        FEEDBACK_FROM_EMAIL=settings.FEEDBACK_FROM_EMAIL,
    ))

    fake = types.ModuleType("resend")
    fake.api_key = None
    fake.Emails = types.SimpleNamespace(send=lambda payload: sent.append(payload) or {"id": "x"})
    monkeypatch.setitem(sys.modules, "resend", fake)

    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(fb.router)
    return TestClient(app)


def test_contact_emails_contact_at_dawo(monkeypatch):
    sent = []
    c = _client(monkeypatch, sent)
    r = c.post("/feedback/contact", json={"name": "Ada", "email": "contact@example.com", "message": "hi"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["method"] == "email", body
    assert len(sent) == 1
    p = sent[0]
    assert p["to"] == ["contact@example.com"], p["to"]
    assert "resend.dev" not in p["from"], p["from"]
    assert "dawo.ai" in p["from"], p["from"]
    assert p["reply_to"] == "contact@example.com"
    print("PAYLOAD:", {k: p[k] for k in ("from", "to", "reply_to", "subject")})


def test_contact_rejects_bad_input(monkeypatch):
    sent = []
    c = _client(monkeypatch, sent)
    assert c.post("/feedback/contact", json={"email": "contact@example.com", "message": "  "}).json()["ok"] is False
    assert c.post("/feedback/contact", json={"email": "nope", "message": "hi"}).json()["ok"] is False
    assert sent == []
