"""Tests for PFIC email capture.

The property that matters most here is the one that is easiest to lose in a
later refactor: the anonymous funnel table and the identified lead table must
stay unjoinable. Everything else is ordinary opt-in hygiene.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines import pfic_leads
from app.engines.pfic_leads import capture_lead, is_plausible_email, lead_count
from app.migrations.runner import run_migrations


CONSENT = "Email me when the PFIC rules or these rates change."


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(pfic_leads, "get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.email_sender.is_email_opted_out", lambda addr: False)
    return eng


# ----------------------------------------------------------- the boundary


def test_lead_and_calculation_tables_cannot_be_joined(db_engine) -> None:
    """The privacy design is structural, not procedural.

    pfic_calculation is anonymous by construction. If pfic_lead ever gains a
    calculation reference (or vice versa), someone's holdings become filable
    under their name and this test is the thing that should stop it.
    """
    with db_engine.connect() as conn:
        lead_cols = {r[1].lower() for r in conn.execute(text("PRAGMA table_info(pfic_lead)"))}
        calc_cols = {r[1].lower() for r in conn.execute(text("PRAGMA table_info(pfic_calculation)"))}

    assert not {"calculation_id", "inputs_hash", "pfic_calculation_id"} & lead_cols
    assert not {"email", "lead_id", "pfic_lead_id"} & calc_cols
    # The only overlap permitted is scheme_code, which identifies a fund, not a person.
    assert (lead_cols & calc_cols) <= {"id", "created_at", "corridor", "scheme_code"}


# ----------------------------------------------------------- validation


@pytest.mark.parametrize(
    "address,valid",
    [
        ("contact@example.com", True),
        ("contact@example.com", True),
        ("no-at-sign", False),
        ("two@@at.com", False),
        ("trailing@dot.", False),
        ("@nolocal.com", False),
        ("spaces contact@example.com", False),
        ("", False),
        ("x" * 250 + "@toolong.com", False),
    ],
)
def test_email_plausibility(address: str, valid: bool) -> None:
    assert is_plausible_email(address) is valid


def test_invalid_email_is_refused(db_engine) -> None:
    assert capture_lead("nope", CONSENT)["error"] == "invalid_email"


def test_consent_text_is_required(db_engine) -> None:
    """Consent is stored with its wording so later copy cannot reinterpret it."""
    assert capture_lead("contact@example.com", "  ")["error"] == "consent_text_required"


# ----------------------------------------------------------- capture


def test_capture_records_the_consent_wording(db_engine) -> None:
    assert capture_lead("contact@example.com", CONSENT, source_path="/tools/pfic")["ok"] is True
    with db_engine.connect() as conn:
        row = conn.execute(
            text("SELECT email, consent_text, source_path, consent_given FROM pfic_lead")
        ).fetchone()
    assert row[0] == "contact@example.com"
    assert row[1] == CONSENT
    assert row[2] == "/tools/pfic"
    assert row[3] in (1, True)


def test_capture_is_idempotent_by_address(db_engine) -> None:
    capture_lead("contact@example.com", CONSENT)
    capture_lead("contact@example.com", CONSENT, source_path="/tools/pfic/some-fund-1")
    assert lead_count() == 1


def test_resubscribing_clears_a_previous_unsubscribe(db_engine) -> None:
    """The only way a person can undo their own unsubscribe."""
    capture_lead("contact@example.com", CONSENT)
    with db_engine.connect() as conn:
        conn.execute(text("UPDATE pfic_lead SET unsubscribed = 1"))
        conn.commit()
    assert lead_count() == 0
    capture_lead("contact@example.com", CONSENT)
    assert lead_count() == 1


# ----------------------------------------------------------- suppression


def test_an_opted_out_address_is_silently_suppressed(db_engine, monkeypatch) -> None:
    """Reported as success: a public form must not disclose opt-out status."""
    monkeypatch.setattr("app.engines.email_sender.is_email_opted_out", lambda addr: True)
    result = capture_lead("contact@example.com", CONSENT)
    assert result == {"ok": True, "suppressed": True}
    assert lead_count() == 0


def test_a_failing_optout_check_refuses_rather_than_captures(db_engine, monkeypatch) -> None:
    """Fail closed: if we cannot tell whether someone opted out, do not add them."""
    def boom(addr):
        raise RuntimeError("ledger unavailable")

    monkeypatch.setattr("app.engines.email_sender.is_email_opted_out", boom)
    result = capture_lead("contact@example.com", CONSENT)
    assert result["ok"] is False and result["error"] == "optout_check_failed"
    assert lead_count() == 0


# ----------------------------------------------------------- failure modes


def test_feature_flag_disables_capture(db_engine, monkeypatch) -> None:
    monkeypatch.setattr(pfic_leads, "PFIC_LEAD_CAPTURE_ENABLED", False)
    assert capture_lead("contact@example.com", CONSENT)["skipped"] is True
    assert lead_count() == 0


def test_never_raises_on_db_failure(monkeypatch) -> None:
    monkeypatch.setattr("app.engines.email_sender.is_email_opted_out", lambda addr: False)

    def boom():
        raise RuntimeError("db gone")

    monkeypatch.setattr(pfic_leads, "get_engine", boom)
    assert capture_lead("contact@example.com", CONSENT)["ok"] is False
    assert lead_count() == 0
