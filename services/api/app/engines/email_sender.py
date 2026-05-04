# app/engines/email_sender.py
"""
Transactional email engine using Resend.

Sends lifecycle emails: welcome, trial_expiring, trial_expired.
Follows engine pattern: returns {"ok": bool, ...}, never raises.
"""
from __future__ import annotations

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


def _send(to: str, subject: str, html: str) -> bool:
    """Send a single email via Resend. Returns True on success.

    Replies route to EMAIL_REPLY_TO (default: contact@example.com) so users
    reach a monitored inbox regardless of the from-domain we send under.
    """
    if not settings.RESEND_API_KEY:
        log.warning("RESEND_API_KEY not set — skipping email to %s: %s", to, subject)
        return False
    try:
        import resend
        resend.api_key = settings.RESEND_API_KEY
        payload: dict = {
            "from": FROM_EMAIL,
            "to": [to],
            "subject": subject,
            "html": html,
        }
        if REPLY_TO_EMAIL:
            payload["reply_to"] = REPLY_TO_EMAIL
        resend.Emails.send(payload)
        log.info("Email sent to %s: %s", to, subject)
        return True
    except Exception as e:
        log.exception("Failed to send email to %s: %s", to, e)
        return False


def send_welcome_email(email: str, name: str | None = None) -> dict:
    """Send welcome email to a new user. Beta-mode messaging assumes the
    user is auto-enrolled in the 30-day Pro trial after onboarding."""
    if not EMAIL_ENABLED:
        return {"ok": True, "skipped": True, "reason": "email_disabled"}
    display = name or email.split("@")[0]
    trial_days = settings.TRIAL_DAYS_PRO if hasattr(settings, "TRIAL_DAYS_PRO") else 30
    subject = f"Welcome to Dawo — your {trial_days}-day Pro trial is active"
    html = f"""
    <div style="font-family: system-ui, sans-serif; max-width: 560px; margin: 0 auto; color: #e2e8f0;">
      <h2 style="color: #3388CC;">Welcome to Dawo, {display}!</h2>
      <p>Your <strong>{trial_days}-day Pro trial</strong> is active — no credit card needed. Here's how to get started in under 2 minutes:</p>
      <ol>
        <li><strong>Import your portfolio</strong> — drop a screenshot of your brokerage app, paste a CSV, or connect a broker. (Or load our sample mega-cap portfolio to look around first.)</li>
        <li><strong>See your first diagnosis</strong> — Dawo's Lead Analyst evaluates every holding across valuation, quality, momentum, and risk.</li>
        <li><strong>Ask Dawo anything</strong> — "What's my biggest concentration risk?", "Compare AAPL vs MSFT", "Should I rebalance?"</li>
      </ol>
      <p>During beta, research refreshes daily. You can re-trigger analysis on any holding from the research card.</p>
      <p style="margin-top: 24px;">
        <a href="https://dawo.ai" style="background: #3388CC; color: #fff; padding: 10px 24px; border-radius: 6px; text-decoration: none; font-weight: 500;">Open Dawo</a>
      </p>
      <p style="color: #8899a6; font-size: 0.85rem; margin-top: 32px;">
        Questions? Reply to this email — we read every message.
      </p>
    </div>
    """
    sent = _send(email, subject, html)
    return {"ok": True, "sent": sent}


def send_trial_expiring_email(email: str, days_left: int, tier: str = "Pro") -> dict:
    """Send reminder that trial expires in N days."""
    if not EMAIL_ENABLED:
        return {"ok": True, "skipped": True, "reason": "email_disabled"}
    subject = f"Your Dawo {tier} trial expires in {days_left} day{'s' if days_left != 1 else ''}"
    html = f"""
    <div style="font-family: system-ui, sans-serif; max-width: 560px; margin: 0 auto; color: #e2e8f0;">
      <h2 style="color: #3388CC;">Your {tier} trial is ending soon</h2>
      <p>You have <strong>{days_left} day{'s' if days_left != 1 else ''}</strong> left on your {tier} trial. After that, you'll switch to the Starter plan.</p>
      <p>With {tier}, you keep:</p>
      <ul>
        <li>Unlimited stock research with full signal depth</li>
        <li>Unlimited AI chat with Dawo</li>
        <li>Risk analytics, VaR, correlation matrix</li>
        <li>Deep coverage on all holdings</li>
      </ul>
      <p style="margin-top: 24px;">
        <a href="https://dawo.ai/#strategy" style="background: #3388CC; color: #fff; padding: 10px 24px; border-radius: 6px; text-decoration: none; font-weight: 500;">Upgrade to {tier}</a>
      </p>
    </div>
    """
    sent = _send(email, subject, html)
    return {"ok": True, "sent": sent}


def send_trial_expired_email(email: str, tier: str = "Pro") -> dict:
    """Send notification that trial has expired."""
    if not EMAIL_ENABLED:
        return {"ok": True, "skipped": True, "reason": "email_disabled"}
    subject = f"Your Dawo {tier} trial has ended"
    html = f"""
    <div style="font-family: system-ui, sans-serif; max-width: 560px; margin: 0 auto; color: #e2e8f0;">
      <h2 style="color: #3388CC;">Your {tier} trial has ended</h2>
      <p>You've been moved to the Starter plan. Your portfolio and data are safe — nothing was deleted.</p>
      <p>You can upgrade anytime to get {tier} features back.</p>
      <p style="margin-top: 24px;">
        <a href="https://dawo.ai/#strategy" style="background: #3388CC; color: #fff; padding: 10px 24px; border-radius: 6px; text-decoration: none; font-weight: 500;">Upgrade to {tier}</a>
      </p>
    </div>
    """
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
            rows = conn.execute(text("""
                SELECT us.user_id, us.plan_tier, us.trial_ends_at,
                       us.trial_email_last_stage, au.email
                FROM user_subscriptions us
                JOIN app_users au ON au.id = us.user_id
                WHERE us.trial_ends_at IS NOT NULL
                  AND us.trial_ends_at <= :cutoff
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
    html = f"""
    <div style="font-family: system-ui, sans-serif; max-width: 560px; margin: 0 auto; color: #e2e8f0;">
      <h2 style="color: #3388CC;">Hey {display}, your Pro trial is waiting</h2>
      <p>You signed up but didn't finish — it takes about 60 seconds and unlocks the full product:</p>
      <ul>
        <li>Drop a screenshot of your brokerage app and we'll read your positions</li>
        <li>See concentration risks, quality flags, and rebalancing suggestions</li>
        <li>Ask Dawo any question about your portfolio or any stock</li>
      </ul>
      <p style="margin-top: 24px;">
        <a href="https://dawo.ai/onboarding" style="background: #3388CC; color: #fff; padding: 10px 24px; border-radius: 6px; text-decoration: none; font-weight: 500;">Finish setup</a>
      </p>
      <p style="color: #8899a6; font-size: 0.85rem; margin-top: 32px;">
        Don't want these emails? You can unsubscribe from Settings.
      </p>
    </div>
    """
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
            rows = conn.execute(text("""
                SELECT id, email
                FROM app_users
                WHERE COALESCE(onboarding_done, FALSE) = FALSE
                  AND email IS NOT NULL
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
