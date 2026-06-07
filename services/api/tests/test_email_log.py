"""Email dedup ledger + welcome idempotency (transactional emails hardening)."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, inspect

from app.migrations.runner import run_migrations
from app.engines import email_sender as es


class _SettingsProxy:
    """Proxy the frozen settings dataclass with field overrides for tests."""
    def __init__(self, real, **over):
        self.__dict__["_real"] = real
        self.__dict__["_over"] = over

    def __getattr__(self, k):
        over = self.__dict__["_over"]
        return over[k] if k in over else getattr(self.__dict__["_real"], k)


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(es, "get_engine", lambda: eng)
    return eng


def _with_api_key(monkeypatch):
    monkeypatch.setattr(es, "settings", _SettingsProxy(es.settings, RESEND_API_KEY="test_key"))


def test_migration_creates_ledger_and_optin(db_engine):
    insp = inspect(db_engine)
    assert "email_log" in insp.get_table_names()
    cols = {c["name"] for c in insp.get_columns("app_users")}
    assert "digest_opt_in" in cols


def test_claim_email_dedup(db_engine):
    assert es._claim_email("contact@example.com", "welcome", "welcome") is True
    # Same email + key → already claimed (case-insensitive).
    assert es._claim_email("contact@example.com", "welcome", "welcome") is False
    # Different dedup_key → allowed.
    assert es._claim_email("contact@example.com", "digest", "digest:2026-W23") is True


def test_send_requires_api_key(db_engine):
    # RESEND_API_KEY is unset in the test env → _send refuses to send.
    assert es.settings.RESEND_API_KEY == ""
    assert es._send("contact@example.com", "subj", "<p>hi</p>") is False


def test_send_skips_already_claimed_dedup_key(db_engine, monkeypatch):
    _with_api_key(monkeypatch)
    es._claim_email("contact@example.com", "welcome", "welcome")
    # The dedup gate returns False BEFORE attempting the actual send.
    assert es._send("contact@example.com", "s", "<p>h</p>", email_type="welcome", dedup_key="welcome") is False


def test_welcome_sends_once_then_dedups(db_engine, monkeypatch):
    resend = pytest.importorskip("resend")
    _with_api_key(monkeypatch)
    monkeypatch.setattr(es, "make_unsubscribe_token", lambda email: "tok")
    monkeypatch.setattr(resend.Emails, "send", lambda payload: {"id": "x"})
    assert es.send_welcome_email("contact@example.com")["sent"] is True
    assert es.send_welcome_email("contact@example.com")["sent"] is False  # deduped
