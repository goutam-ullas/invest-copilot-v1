"""Email capture for the PFIC calculator.

Deliberately thin, and deliberately separate from the calculation. The funnel
table is anonymous by construction; this one holds an address. Nothing here
takes a calculation id and nothing there takes an email, so the two cannot be
joined even by mistake — someone who wants to hear about the tax rules has not
agreed to have their holdings filed under their name.

Reuses the existing opt-out ledger (``email_sender.is_email_opted_out``) so a
person who has already unsubscribed from Dawo cannot be re-added through a
public form that knows nothing about them.
"""

from __future__ import annotations

import logging
import os
import re

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

PFIC_LEAD_CAPTURE_ENABLED = os.getenv("PFIC_LEAD_CAPTURE_ENABLED", "1").lower() in (
    "1",
    "true",
    "yes",
)

# Intentionally permissive: the job is to reject obvious typos and junk, not to
# adjudicate RFC 5322. An over-strict pattern silently loses real addresses.
_EMAIL = re.compile(r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$")

MAX_EMAIL_LENGTH = 254


def is_plausible_email(value: str) -> bool:
    candidate = (value or "").strip()
    return bool(candidate) and len(candidate) <= MAX_EMAIL_LENGTH and bool(_EMAIL.match(candidate))


def capture_lead(
    email: str,
    consent_text: str,
    source_path: str | None = None,
    scheme_code: str | None = None,
    corridor: str = "us",
) -> dict:
    """Record an opt-in. Always returns ``{"ok": bool, ...}``; never raises.

    Idempotent by address: submitting twice updates the existing row rather
    than accumulating duplicates, and re-subscribing clears a previous
    unsubscribe (which is the only way a person can undo one themselves).
    """
    if not PFIC_LEAD_CAPTURE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    address = (email or "").strip()
    if not is_plausible_email(address):
        return {"ok": False, "error": "invalid_email"}
    if not (consent_text or "").strip():
        # Consent must be recorded with the wording it was given under, so a
        # later copy change cannot reinterpret what someone agreed to.
        return {"ok": False, "error": "consent_text_required"}

    try:
        from .email_sender import is_email_opted_out

        if is_email_opted_out(address):
            # Report success to the caller: whether an address previously
            # unsubscribed is not something a public form should disclose.
            log.info("pfic lead ignored: address is opted out")
            return {"ok": True, "suppressed": True}
    except Exception as exc:  # pragma: no cover - defensive
        log.warning("opt-out check failed, refusing capture: %s", exc)
        return {"ok": False, "error": "optout_check_failed"}

    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO pfic_lead
                        (email, corridor, source_path, scheme_code,
                         consent_given, consent_text)
                    VALUES (:email, :corridor, :src, :scheme, :consent, :text)
                    ON CONFLICT (LOWER(email)) DO UPDATE SET
                        source_path  = excluded.source_path,
                        scheme_code  = COALESCE(excluded.scheme_code, pfic_lead.scheme_code),
                        consent_text = excluded.consent_text,
                        unsubscribed = :not_unsubscribed
                    """
                ),
                {
                    "email": address,
                    "corridor": corridor,
                    "src": source_path,
                    "scheme": scheme_code,
                    "consent": True,
                    "text": consent_text.strip(),
                    "not_unsubscribed": False,
                },
            )
            conn.commit()
        return {"ok": True}
    except Exception as exc:
        log.exception("capture_lead failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def lead_count() -> int:
    """Total live subscribers. Returns 0 on failure."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("SELECT COUNT(*) FROM pfic_lead WHERE NOT unsubscribed")
            ).fetchone()
        return int(row[0]) if row else 0
    except Exception as exc:
        log.warning("lead_count failed: %s", exc)
        return 0
