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


def _send(to: str, subject: str, html: str) -> bool:
    """Send a single email via Resend. Returns True on success."""
    if not settings.RESEND_API_KEY:
        log.warning("RESEND_API_KEY not set — skipping email to %s: %s", to, subject)
        return False
    try:
        import resend
        resend.api_key = settings.RESEND_API_KEY
        resend.Emails.send({
            "from": FROM_EMAIL,
            "to": [to],
            "subject": subject,
            "html": html,
        })
        log.info("Email sent to %s: %s", to, subject)
        return True
    except Exception as e:
        log.exception("Failed to send email to %s: %s", to, e)
        return False


def send_welcome_email(email: str, name: str | None = None) -> dict:
    """Send welcome email to a new user."""
    if not EMAIL_ENABLED:
        return {"ok": True, "skipped": True, "reason": "email_disabled"}
    display = name or email.split("@")[0]
    subject = "Welcome to Dawo"
    html = f"""
    <div style="font-family: system-ui, sans-serif; max-width: 560px; margin: 0 auto; color: #e2e8f0;">
      <h2 style="color: #3388CC;">Welcome to Dawo, {display}!</h2>
      <p>Your portfolio intelligence platform is ready. Here's how to get started:</p>
      <ol>
        <li><strong>Import your portfolio</strong> — CSV upload or connect your broker</li>
        <li><strong>Get your first diagnosis</strong> — Dawo will analyze every holding for risks and opportunities</li>
        <li><strong>Ask Dawo anything</strong> — "Should I rebalance?", "What are the risks in my portfolio?"</li>
      </ol>
      <p>You're on the <strong>Starter plan</strong> with access to core portfolio analysis. Upgrade to Pro for unlimited research, risk analytics, and deep coverage.</p>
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


def check_trial_expiry_emails() -> dict:
    """
    Scheduler job: find users with trials expiring in 3 days or expired today,
    and send appropriate emails. Idempotent via trial_email_sent_at column.
    """
    if not EMAIL_ENABLED:
        return {"ok": True, "skipped": True, "reason": "email_disabled"}
    try:
        eng = get_engine()
        now = datetime.now(timezone.utc)
        expiring_soon = now + timedelta(days=3)
        sent_count = 0

        with eng.connect() as conn:
            # Users with trials expiring in ~3 days (between 2.5 and 3.5 days)
            rows = conn.execute(text("""
                SELECT us.user_id, us.plan_tier, us.trial_ends_at, au.email
                FROM user_subscriptions us
                JOIN app_users au ON au.user_id = us.user_id
                WHERE us.status = 'trialing'
                  AND us.trial_ends_at IS NOT NULL
                  AND us.trial_ends_at > :now
                  AND us.trial_ends_at <= :cutoff
                  AND (us.trial_email_sent_at IS NULL
                       OR us.trial_email_sent_at < :now_minus_day)
            """), {
                "now": now.isoformat(),
                "cutoff": expiring_soon.isoformat(),
                "now_minus_day": (now - timedelta(days=1)).isoformat(),
            }).fetchall()

            for row in rows:
                d = dict(row._mapping)
                email = d.get("email")
                if not email:
                    continue
                tier = (d.get("plan_tier") or "pro").capitalize()
                trial_end = d.get("trial_ends_at")
                days_left = max(1, (expiring_soon - now).days) if trial_end else 3
                send_trial_expiring_email(email, days_left, tier)
                conn.execute(text("""
                    UPDATE user_subscriptions SET trial_email_sent_at = :now
                    WHERE user_id = :uid
                """), {"now": now.isoformat(), "uid": d["user_id"]})
                sent_count += 1

            # Users whose trial expired in the last 24 hours
            expired_rows = conn.execute(text("""
                SELECT us.user_id, us.plan_tier, au.email
                FROM user_subscriptions us
                JOIN app_users au ON au.user_id = us.user_id
                WHERE us.status = 'trialing'
                  AND us.trial_ends_at IS NOT NULL
                  AND us.trial_ends_at <= :now
                  AND us.trial_ends_at > :yesterday
            """), {
                "now": now.isoformat(),
                "yesterday": (now - timedelta(days=1)).isoformat(),
            }).fetchall()

            for row in expired_rows:
                d = dict(row._mapping)
                email = d.get("email")
                if not email:
                    continue
                tier = (d.get("plan_tier") or "pro").capitalize()
                send_trial_expired_email(email, tier)
                sent_count += 1

            conn.commit()

        return {"ok": True, "emails_sent": sent_count}
    except Exception as e:
        log.exception("check_trial_expiry_emails failed: %s", e)
        return {"ok": False, "error": str(e)}
