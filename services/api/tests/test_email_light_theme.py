"""Render tests for the transactional-email light-theme fix (2026-06-15).

The welcome / trial-expiring / trial-expired / onboarding-reminder bodies used
light-gray text (#e2e8f0) on a div with no background color — invisible in
light-mode clients (Gmail/Apple Mail chrome is white). They now render dark ink
on an explicit white background, mirroring the redesigned weekly digest.
"""
from __future__ import annotations

import pytest

import app.engines.email_sender as es


@pytest.fixture
def capture(monkeypatch):
    """Capture the HTML body each send_* builds (before _send appends the footer)."""
    box: dict = {}
    monkeypatch.setattr(es, "EMAIL_ENABLED", True)
    monkeypatch.setattr(
        es, "_send",
        lambda to, subj, html, **kw: box.update(to=to, subj=subj, html=html) or True,
    )
    return box


def _assert_light(html: str) -> None:
    # The legibility bug: light-gray body text on no/white background.
    assert "#e2e8f0" not in html, "old invisible light-gray body text still present"
    # Dark ink body text + explicit white background = legible in light & dark.
    assert es._C_TEXT in html, "dark ink body text (#0b1220) missing"
    assert "background:#ffffff" in html, "white background missing"
    assert "color-scheme" in html, "light-only color-scheme hint missing"


def test_welcome_email_is_light(capture):
    es.send_welcome_email("contact@example.com", name="Sam")
    _assert_light(capture["html"])
    assert "Welcome to Dawo, Sam!" in capture["html"]


def test_trial_expiring_email_is_light(capture):
    es.send_trial_expiring_email("contact@example.com", days_left=3, tier="Pro")
    _assert_light(capture["html"])


def test_trial_expired_email_is_light(capture):
    es.send_trial_expired_email("contact@example.com", tier="Pro")
    _assert_light(capture["html"])


def test_onboarding_reminder_email_is_light(capture):
    es.send_onboarding_reminder_email("contact@example.com", name="Sam")
    _assert_light(capture["html"])


def test_email_footer_is_light_and_compliant():
    f = es._email_footer("contact@example.com")
    # Light palette, not the old dark divider/text.
    assert "#2a2a2a" not in f, "old dark footer divider still present"
    assert "#8899a6" not in f, "old dark footer text still present"
    assert "background:#ffffff" in f
    # CAN-SPAM / one-click-unsubscribe guardrails preserved.
    assert "/unsubscribe?u=" in f
    assert "Unsubscribe" in f
    assert es.PHYSICAL_ADDRESS in f
