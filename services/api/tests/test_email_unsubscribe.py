"""Pre-beta legal review B2 — email opt-out + token signing."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.email_sender.get_engine", lambda: eng)
    monkeypatch.setattr(
        "app.engines.email_sender._send",
        lambda to, subject, html: True,
    )
    return eng


def _seed_user(eng, email: str):
    now = datetime.now(timezone.utc).isoformat()
    with eng.begin() as conn:
        conn.execute(text(
            "INSERT INTO app_users (id, email, created_at, updated_at, last_seen_at) "
            "VALUES (:id, :em, :ts, :ts, :ts)"
        ), {"id": email, "em": email, "ts": now})


def test_unsubscribe_token_round_trip():
    from app.engines.email_sender import (
        make_unsubscribe_token, verify_unsubscribe_token,
    )
    tok = make_unsubscribe_token("contact@example.com")
    assert tok and len(tok) > 20
    assert verify_unsubscribe_token(tok) == "contact@example.com"


def test_unsubscribe_token_rejects_tampering():
    from app.engines.email_sender import (
        make_unsubscribe_token, verify_unsubscribe_token,
    )
    tok = make_unsubscribe_token("contact@example.com")
    # Flip a character — sig should fail.
    tampered = tok[:-2] + ("AA" if tok[-2:] != "AA" else "BB")
    assert verify_unsubscribe_token(tampered) is None
    assert verify_unsubscribe_token("totally-bogus") is None
    assert verify_unsubscribe_token("") is None


def test_mark_email_opted_out_flips_flag(db_engine):
    from app.engines.email_sender import (
        is_email_opted_out, mark_email_opted_out,
    )
    _seed_user(db_engine, "contact@example.com")
    assert is_email_opted_out("contact@example.com") is False
    assert mark_email_opted_out("contact@example.com") is True
    assert is_email_opted_out("contact@example.com") is True
    # Unknown email never raises and reports False.
    assert is_email_opted_out("contact@example.com") is False


def test_opt_out_gate_blocks_future_send(db_engine):
    """is_email_opted_out is the gate _send checks before calling Resend."""
    from app.engines import email_sender
    _seed_user(db_engine, "contact@example.com")
    assert email_sender.is_email_opted_out("contact@example.com") is False
    email_sender.mark_email_opted_out("contact@example.com")
    assert email_sender.is_email_opted_out("contact@example.com") is True


def test_redact_email_safe_for_logs():
    from app.engines.email_sender import _redact_email
    assert _redact_email("contact@example.com") == "al***@example.com"
    assert _redact_email("contact@example.com") == "a***@example.com"
    assert _redact_email("") == "<redacted>"
    assert _redact_email("not-an-email") == "<redacted>"
