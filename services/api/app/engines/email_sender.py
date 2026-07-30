# app/engines/email_sender.py
"""
Transactional email engine using Resend.

Sends lifecycle emails: welcome, trial_expiring, trial_expired.
Follows engine pattern: returns {"ok": bool, ...}, never raises.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
from datetime import datetime, timezone, timedelta
from sqlalchemy import text

from ..core.config import settings
from ..db import get_engine

log = logging.getLogger(__name__)

EMAIL_ENABLED = os.getenv("EMAIL_ENABLED", "1").lower() in ("1", "true", "yes")
FROM_EMAIL = os.getenv("EMAIL_FROM_ADDRESS", "Dawo <contact@example.com>")
REPLY_TO_EMAIL = os.getenv("EMAIL_REPLY_TO", "contact@example.com")
APP_BASE_URL = os.getenv("APP_BASE_URL", "https://web-inky-tau-12.vercel.app")
PHYSICAL_ADDRESS = os.getenv(
    "EMAIL_PHYSICAL_ADDRESS",
    "Dawo Inc., contact@example.com",
)
# Pre-beta legal review B2 — HMAC secret for one-click unsubscribe tokens.
# Falls back to RESEND_API_KEY-derived value so a missing env var doesn't
# break sending; rotation simply invalidates outstanding links.
UNSUBSCRIBE_SECRET = os.getenv(
    "UNSUBSCRIBE_SECRET",
    settings.RESEND_API_KEY or "fallback-do-not-use-in-prod",
)


def with_email_src(url: str) -> str:
    """Append ``?src=email`` to an app/deep link for return-source attribution
    (pull vs push), 2026-06-26. Inserts the query param BEFORE any ``#hash`` so
    the web app reads it from ``location.search``; coexists with an existing
    ``?query``; idempotent (won't double-tag). Unsubscribe/preference links are
    intentionally left untagged. Never raises."""
    try:
        if not url:
            return url
        hash_idx = url.find("#")
        head = url[:hash_idx] if hash_idx >= 0 else url
        frag = url[hash_idx:] if hash_idx >= 0 else ""
        if "src=" in head:
            return url
        head += ("&" if "?" in head else "?") + "src=email"
        return head + frag
    except Exception:
        return url


def _redact_email(addr: str) -> str:
    """Return a logging-safe form of an email (foo***@example.com)."""
    if not addr or "@" not in addr:
        return "<redacted>"
    local, _, domain = addr.partition("@")
    if len(local) <= 2:
        return f"{local[:1]}***@{domain}"
    return f"{local[:2]}***@{domain}"


def make_unsubscribe_token(email: str) -> str:
    """Sign an opaque token over the email so one-click unsub URLs can't
    be guessed/forged. Token is non-expiring by design — unsubscribe
    requests always remain valid (regulatory requirement)."""
    if not email:
        return ""
    payload = email.strip().lower().encode("utf-8")
    sig = hmac.new(UNSUBSCRIBE_SECRET.encode("utf-8"), payload, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(payload + b"." + sig).decode("ascii").rstrip("=")


def verify_unsubscribe_token(token: str) -> str | None:
    """Reverse make_unsubscribe_token. Returns the email iff sig matches."""
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        payload, _, sig = raw.rpartition(b".")
        expected = hmac.new(UNSUBSCRIBE_SECRET.encode("utf-8"), payload, hashlib.sha256).digest()
        if not hmac.compare_digest(sig, expected):
            return None
        return payload.decode("utf-8")
    except Exception:
        return None


def is_email_opted_out(email: str) -> bool:
    """True if the address has opted out via /unsubscribe."""
    if not email:
        return False
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT email_optout FROM app_users WHERE LOWER(email) = LOWER(:em)"
            ), {"em": email.strip()}).fetchone()
        return bool(row and row[0])
    except Exception:
        return False


def mark_email_opted_out(email: str) -> bool:
    """Flip email_optout=true for the given address. Returns True on success."""
    if not email:
        return False
    try:
        now = datetime.now(timezone.utc).isoformat()
        eng = get_engine()
        with eng.begin() as conn:
            conn.execute(text(
                "UPDATE app_users "
                "SET email_optout = TRUE, email_optout_at = :ts "
                "WHERE LOWER(email) = LOWER(:em)"
            ), {"em": email.strip(), "ts": now})
        return True
    except Exception as e:
        log.warning("mark_email_opted_out(%s) failed: %s", _redact_email(email), e)
        return False


# ── Email palette (LIGHT; email clients can't resolve CSS variables). Mirrors
# the weekly digest (digest_email.py) so transactional mail reads as a native
# light email — dark ink on white, legible in both light and dark clients.
# Light-gray-on-white body text (#e2e8f0) was the legibility bug this replaces.
_C_TEXT = "#0b1220"          # ink / primary body text + headings
_C_TEXT2 = "#475467"         # secondary
_C_MUTED = "#667085"         # muted labels / footer
_C_ACCENT = "#1183D1"        # CTA button background (white text on it)
_C_ACCENT_TEXT = "#0A6BAF"   # accent as small text / links (AA on white)
_C_SUBBORDER = "rgba(15,23,42,0.08)"  # hairline divider on white
_FONT_STACK = "-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"


def _light_shell(inner: str) -> str:
    """Wrap transactional-email content in a light, email-native shell: a
    full-bleed white body with a centered max-width:600px column and a
    light-only color-scheme hint so dark-mode clients don't invert the palette
    into illegibility. Mirrors the weekly digest (digest_email.render_digest_html)."""
    return f"""
    <meta name="color-scheme" content="light only">
    <meta name="supported-color-schemes" content="light only">
    <style>:root {{ color-scheme: light only; supported-color-schemes: light only; }}</style>
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background:#ffffff;">
      <tr><td align="center" style="padding:24px 12px;">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="max-width:600px;margin:0 auto;">
          <tr><td style="font-family:{_FONT_STACK};color:{_C_TEXT};font-size:0.95rem;line-height:1.6;">
            {inner}
          </td></tr>
        </table>
      </td></tr>
    </table>
    """


def _email_footer(to: str) -> str:
    """CAN-SPAM-compliant email footer with unsubscribe link + address.

    Rendered in the light email-native palette (dark-on-white, in its own
    white-backed table) so it stays legible in light + dark clients. Shared by
    every transactional email; _send appends it when the body lacks an inline
    /unsubscribe?u= link (the digest embeds its own, so it isn't appended there)."""
    token = make_unsubscribe_token(to)
    unsub_url = f"{APP_BASE_URL}/unsubscribe?u={token}"
    return f"""
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background:#ffffff;">
      <tr><td align="center" style="padding:4px 12px 28px;">
        <div style="max-width:600px; margin:0 auto; font-family:{_FONT_STACK};">
          <hr style="border:none; border-top:1px solid {_C_SUBBORDER}; margin:8px 0 14px;" />
          <p style="color:{_C_MUTED}; font-size:0.74rem; line-height:1.5; margin:0;">
            You received this because you signed up for Dawo.
            <a href="{unsub_url}" style="color:{_C_MUTED};">Unsubscribe</a>
            &middot; <a href="{APP_BASE_URL}/settings" style="color:{_C_MUTED};">Email preferences</a>
          </p>
          <p style="color:{_C_MUTED}; font-size:0.7rem; margin:8px 0 0;">
            {PHYSICAL_ADDRESS}
          </p>
        </div>
      </td></tr>
    </table>
    """


def _claim_email(to: str, email_type: str | None, dedup_key: str) -> bool:
    """Atomically claim a (email, dedup_key) slot in email_log. Returns True if
    this is the first claim (proceed to send), False if already sent (skip).
    On any ledger failure, returns True (never block a send on the audit table)."""
    try:
        eng = get_engine()
        with eng.begin() as conn:
            res = conn.execute(text(
                "INSERT INTO email_log (email_lower, dedup_key, email_type, status) "
                "VALUES (LOWER(:em), :dk, :et, 'sent') "
                "ON CONFLICT (email_lower, dedup_key) DO NOTHING"
            ), {"em": (to or "").strip(), "dk": dedup_key, "et": email_type})
        return (res.rowcount or 0) > 0
    except Exception as e:
        log.warning("_claim_email failed for %s/%s: %s", _redact_email(to), dedup_key, e)
        return True


def _send(to: str, subject: str, html: str, email_type: str | None = None, dedup_key: str | None = None) -> bool:
    """Send a single email via Resend. Returns True on success.

    Replies route to EMAIL_REPLY_TO (default: contact@example.com). Includes
    a CAN-SPAM-compliant footer (unsubscribe link + physical address)
    and a List-Unsubscribe header for one-click handling in Gmail/iCloud.
    Skips the send if the recipient has previously opted out, or — when a
    dedup_key is supplied — if this (email, dedup_key) was already sent.
    """
    if not settings.RESEND_API_KEY:
        log.warning("RESEND_API_KEY not set — skipping email to %s: %s", _redact_email(to), subject)
        return False
    if is_email_opted_out(to):
        log.info("Skipping email to opted-out recipient %s: %s", _redact_email(to), subject)
        return False
    if dedup_key and not _claim_email(to, email_type, dedup_key):
        log.info("Skipping duplicate %s email to %s (dedup_key=%s)", email_type or "", _redact_email(to), dedup_key)
        return False
    try:
        import resend
        resend.api_key = settings.RESEND_API_KEY
        token = make_unsubscribe_token(to)
        unsub_url = f"{APP_BASE_URL}/unsubscribe?u={token}"
        # Append unsubscribe footer if not already present.
        body = html if "/unsubscribe?u=" in html else html + _email_footer(to)
        payload: dict = {
            "from": FROM_EMAIL,
            "to": [to],
            "subject": subject,
            "html": body,
            "headers": {
                "List-Unsubscribe": f"<mailto:{REPLY_TO_EMAIL}?subject=unsubscribe>, <{unsub_url}>",
                "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
            },
        }
        if REPLY_TO_EMAIL:
            payload["reply_to"] = REPLY_TO_EMAIL
        resend.Emails.send(payload)
        log.info("Email sent to %s: %s", _redact_email(to), subject)
        return True
    except Exception as e:
        log.exception("Failed to send email to %s: %s", _redact_email(to), e)
        return False


def send_welcome_email(email: str, name: str | None = None) -> dict:
    """Send welcome email to a new user. Beta-mode messaging assumes the
    user is auto-enrolled in the 30-day Pro trial after onboarding."""
    if not EMAIL_ENABLED:
        return {"ok": True, "skipped": True, "reason": "email_disabled"}
    display = name or email.split("@")[0]
    trial_days = settings.TRIAL_DAYS_PRO if hasattr(settings, "TRIAL_DAYS_PRO") else 30
    subject = f"Welcome to Dawo — your {trial_days}-day Pro trial is active"
    html = _light_shell(f"""
      <h1 style="margin:0 0 12px; font-size:1.4rem; font-weight:700; color:{_C_TEXT}; line-height:1.3;">Welcome to Dawo, {display}!</h1>
      <p style="margin:0 0 14px; color:{_C_TEXT};">Your <strong>{trial_days}-day Pro trial</strong> is active — no credit card needed. Here's how to get started in under 2 minutes:</p>
      <ol style="margin:0 0 14px; padding-left:20px; color:{_C_TEXT};">
        <li style="margin-bottom:6px;"><strong>Import your portfolio</strong> — drop a screenshot of your brokerage app, paste a CSV, or connect a broker. (Or load our sample mega-cap portfolio to look around first.)</li>
        <li style="margin-bottom:6px;"><strong>See your first diagnosis</strong> — Dawo's Lead Analyst evaluates every holding across valuation, quality, momentum, and risk.</li>
        <li style="margin-bottom:6px;"><strong>Ask the Analyst anything</strong> — "What's my biggest concentration risk?", "Compare AAPL vs MSFT", "Should I rebalance?"</li>
      </ol>
      <p style="margin:0 0 14px; color:{_C_TEXT};">During beta, research refreshes daily. You can re-trigger analysis on any holding from the research card.</p>
      <p style="margin:24px 0 0;">
        <a href="{with_email_src('https://dawo.ai')}" style="display:inline-block; background:{_C_ACCENT}; color:#ffffff; padding:11px 24px; border-radius:8px; text-decoration:none; font-weight:600;">Open Dawo</a>
      </p>
      <p style="color:{_C_MUTED}; font-size:0.85rem; margin:32px 0 0;">
        Questions? Reply to this email — we read every message.
      </p>
    """)
    # dedup_key="welcome" → at most one welcome ever per address (guards the
    # is_new race on a retried/concurrent /auth/me).
    sent = _send(email, subject, html, email_type="welcome", dedup_key="welcome")
    return {"ok": True, "sent": sent}


def send_trial_expiring_email(email: str, days_left: int, tier: str = "Pro") -> dict:
    """Send reminder that trial expires in N days."""
    if not EMAIL_ENABLED:
        return {"ok": True, "skipped": True, "reason": "email_disabled"}
    subject = f"Your Dawo {tier} trial expires in {days_left} day{'s' if days_left != 1 else ''}"
    html = _light_shell(f"""
      <h1 style="margin:0 0 12px; font-size:1.4rem; font-weight:700; color:{_C_TEXT}; line-height:1.3;">Your {tier} trial is ending soon</h1>
      <p style="margin:0 0 14px; color:{_C_TEXT};">You have <strong>{days_left} day{'s' if days_left != 1 else ''}</strong> left on your {tier} trial. After that, you'll switch to the Starter plan.</p>
      <p style="margin:0 0 8px; color:{_C_TEXT};">With {tier}, you keep:</p>
      <ul style="margin:0 0 14px; padding-left:20px; color:{_C_TEXT};">
        <li style="margin-bottom:6px;">Unlimited stock research with full signal depth</li>
        <li style="margin-bottom:6px;">Unlimited AI chat with the Analyst</li>
        <li style="margin-bottom:6px;">Risk analytics, VaR, correlation matrix</li>
        <li style="margin-bottom:6px;">Deep coverage on all holdings</li>
      </ul>
      <p style="margin:24px 0 0;">
        <a href="{with_email_src('https://dawo.ai/#strategy')}" style="display:inline-block; background:{_C_ACCENT}; color:#ffffff; padding:11px 24px; border-radius:8px; text-decoration:none; font-weight:600;">Upgrade to {tier}</a>
      </p>
    """)
    sent = _send(email, subject, html)
    return {"ok": True, "sent": sent}


def send_trial_expired_email(email: str, tier: str = "Pro") -> dict:
    """Send notification that trial has expired."""
    if not EMAIL_ENABLED:
        return {"ok": True, "skipped": True, "reason": "email_disabled"}
    subject = f"Your Dawo {tier} trial has ended"
    html = _light_shell(f"""
      <h1 style="margin:0 0 12px; font-size:1.4rem; font-weight:700; color:{_C_TEXT}; line-height:1.3;">Your {tier} trial has ended</h1>
      <p style="margin:0 0 14px; color:{_C_TEXT};">You've been moved to the Starter plan. Your portfolio and data are safe — nothing was deleted.</p>
      <p style="margin:0 0 14px; color:{_C_TEXT};">You can upgrade anytime to get {tier} features back.</p>
      <p style="margin:24px 0 0;">
        <a href="{with_email_src('https://dawo.ai/#strategy')}" style="display:inline-block; background:{_C_ACCENT}; color:#ffffff; padding:11px 24px; border-radius:8px; text-decoration:none; font-weight:600;">Upgrade to {tier}</a>
      </p>
    """)
    sent = _send(email, subject, html)
    return {"ok": True, "sent": sent}


# Stage progression — once we send '3d' we never send '7d' again, etc.
_STAGE_RANK = {None: 0, "": 0, "7d": 1, "3d": 2, "1d": 3, "expired": 4}


def _bucket_for(days_left: float | None) -> str | None:
    """Map days_left → notification stage. None when no email is due yet."""
    if days_left is None:
        return None
    if days_left <= 0:
        return "expired"
    if days_left <= 1:
        return "1d"
    if days_left <= 3:
        return "3d"
    if days_left <= 7:
        return "7d"
    return None


def check_trial_expiry_emails() -> dict:
    """Scheduler job: find users with trials expiring within 7 days and send
    the appropriate stage email (7d / 3d / 1d / expired). Idempotent via
    trial_email_last_stage so each stage fires at most once per user."""
    if not EMAIL_ENABLED:
        return {"ok": True, "skipped": True, "reason": "email_disabled"}
    try:
        eng = get_engine()
        now = datetime.now(timezone.utc)
        cutoff = now + timedelta(days=8)  # any trial ending within 8d is in scope
        sent_count = 0

        with eng.connect() as conn:
            # Demo sessions used to acquire a default-Pro subscription row on
            # first /auth/me, so they land in this table too (~28 orphan rows on
            # prod). They have no address, but exclude them explicitly.
            from ..core.demo_users import not_demo_clause
            rows = conn.execute(text(f"""
                SELECT us.user_id, us.plan_tier, us.trial_ends_at,
                       us.trial_email_last_stage, au.email
                FROM user_subscriptions us
                JOIN app_users au ON au.id = us.user_id
                WHERE us.trial_ends_at IS NOT NULL
                  AND us.trial_ends_at <= :cutoff
                  AND {not_demo_clause("au")}
                  AND COALESCE(us.trial_email_last_stage, '') <> 'expired'
            """), {"cutoff": cutoff.isoformat()}).fetchall()

            for row in rows:
                d = dict(row._mapping)
                email = d.get("email")
                if not email:
                    continue
                trial_end_raw = d.get("trial_ends_at")
                if trial_end_raw is None:
                    continue
                # trial_end is either ISO string (sqlite) or datetime (postgres)
                trial_end = (
                    trial_end_raw
                    if isinstance(trial_end_raw, datetime)
                    else datetime.fromisoformat(str(trial_end_raw).replace("Z", "+00:00"))
                )
                if trial_end.tzinfo is None:
                    trial_end = trial_end.replace(tzinfo=timezone.utc)
                days_left = (trial_end - now).total_seconds() / 86400.0

                target_stage = _bucket_for(days_left)
                last_stage = d.get("trial_email_last_stage") or None
                if target_stage is None:
                    continue
                if _STAGE_RANK[target_stage] <= _STAGE_RANK[last_stage]:
                    continue

                tier = (d.get("plan_tier") or "pro").capitalize()
                if target_stage == "expired":
                    send_trial_expired_email(email, tier)
                else:
                    send_trial_expiring_email(email, max(1, int(round(days_left))), tier)

                conn.execute(text("""
                    UPDATE user_subscriptions
                    SET trial_email_last_stage = :stage, trial_email_sent_at = :now
                    WHERE user_id = :uid
                """), {"stage": target_stage, "now": now.isoformat(), "uid": d["user_id"]})
                sent_count += 1

            conn.commit()

        return {"ok": True, "emails_sent": sent_count}
    except Exception as e:
        log.exception("check_trial_expiry_emails failed: %s", e)
        return {"ok": False, "error": str(e)}


def send_onboarding_reminder_email(email: str, name: str | None = None) -> dict:
    """Nudge users who created an account but didn't finish onboarding."""
    if not EMAIL_ENABLED:
        return {"ok": True, "skipped": True, "reason": "email_disabled"}
    display = name or email.split("@")[0]
    subject = "Finish setting up Dawo (60 seconds)"
    html = _light_shell(f"""
      <h1 style="margin:0 0 12px; font-size:1.4rem; font-weight:700; color:{_C_TEXT}; line-height:1.3;">Hey {display}, your Pro trial is waiting</h1>
      <p style="margin:0 0 14px; color:{_C_TEXT};">You signed up but didn't finish — it takes about 60 seconds and unlocks the full product:</p>
      <ul style="margin:0 0 14px; padding-left:20px; color:{_C_TEXT};">
        <li style="margin-bottom:6px;">Drop a screenshot of your brokerage app and we'll read your positions</li>
        <li style="margin-bottom:6px;">See concentration risks, quality flags, and rebalancing suggestions</li>
        <li style="margin-bottom:6px;">Ask the Analyst any question about your portfolio or any stock</li>
      </ul>
      <p style="margin:24px 0 0;">
        <a href="{with_email_src('https://dawo.ai/onboarding')}" style="display:inline-block; background:{_C_ACCENT}; color:#ffffff; padding:11px 24px; border-radius:8px; text-decoration:none; font-weight:600;">Finish setup</a>
      </p>
      <p style="color:{_C_MUTED}; font-size:0.85rem; margin:32px 0 0;">
        Don't want these emails? You can unsubscribe from Settings.
      </p>
    """)
    sent = _send(email, subject, html)
    return {"ok": True, "sent": sent}


def check_onboarding_reminder_emails() -> dict:
    """Scheduler job: nudge users who created an account >24h ago and haven't
    completed onboarding. Sends at most one reminder per user (idempotent via
    onboarding_reminder_sent_at)."""
    if not EMAIL_ENABLED:
        return {"ok": True, "skipped": True, "reason": "email_disabled"}
    try:
        eng = get_engine()
        now = datetime.now(timezone.utc)
        twenty_four_hours_ago = now - timedelta(hours=24)
        seven_days_ago = now - timedelta(days=7)
        sent_count = 0

        with eng.connect() as conn:
            from ..core.demo_users import not_demo_clause
            rows = conn.execute(text(f"""
                SELECT id, email
                FROM app_users
                WHERE COALESCE(onboarding_done, FALSE) = FALSE
                  AND email IS NOT NULL
                  AND {not_demo_clause("app_users")}
                  AND created_at <= :gate
                  AND created_at >= :floor
                  AND onboarding_reminder_sent_at IS NULL
            """), {
                "gate": twenty_four_hours_ago.isoformat(),
                "floor": seven_days_ago.isoformat(),
            }).fetchall()

            for row in rows:
                d = dict(row._mapping)
                email = d.get("email")
                if not email:
                    continue
                send_onboarding_reminder_email(email)
                conn.execute(text("""
                    UPDATE app_users SET onboarding_reminder_sent_at = :now
                    WHERE id = :uid
                """), {"now": now.isoformat(), "uid": d["id"]})
                sent_count += 1

            conn.commit()

        return {"ok": True, "emails_sent": sent_count}
    except Exception as e:
        log.exception("check_onboarding_reminder_emails failed: %s", e)
        return {"ok": False, "error": str(e)}
