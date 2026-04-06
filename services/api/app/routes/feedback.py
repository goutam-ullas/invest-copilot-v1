"""Feedback route — receives user feedback and sends via Resend."""
from __future__ import annotations

import logging
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ..core.auth import require_api_key
from ..core.user_scope import get_authenticated_user_id
from ..core.config import settings

log = logging.getLogger(__name__)

router = APIRouter(prefix="/feedback", tags=["feedback"])


class ContactRequest(BaseModel):
    name: str = ""
    email: str
    message: str


class FeedbackRequest(BaseModel):
    category: str = "general"  # bug, feature, praise, general
    message: str
    page: str = ""  # which page/screen the user was on


@router.post("/contact")
async def submit_contact(body: ContactRequest):
    """Public contact form — no auth required."""
    if not body.message.strip():
        return {"ok": False, "error": "Message is required"}
    if not body.email.strip() or "@" not in body.email:
        return {"ok": False, "error": "Valid email is required"}

    sender_name = body.name.strip() or "Anonymous"
    subject = f"[Dawo Contact] Message from {sender_name}"
    html = (
        f"<h3>Contact form submission</h3>"
        f"<p><strong>Name:</strong> {sender_name}</p>"
        f"<p><strong>Email:</strong> {body.email.strip()}</p>"
        f"<hr/>"
        f"<p>{body.message.strip()}</p>"
    )

    if not settings.RESEND_API_KEY:
        log.warning("RESEND_API_KEY not set — logging contact instead of emailing")
        log.info("Contact from %s <%s>: %s", sender_name, body.email, body.message)
        return {"ok": True, "method": "logged"}

    try:
        import resend
        resend.api_key = settings.RESEND_API_KEY

        resend.Emails.send({
            "from": settings.FEEDBACK_FROM_EMAIL,
            "to": [settings.FEEDBACK_TO_EMAIL],
            "reply_to": body.email.strip(),
            "subject": subject,
            "html": html,
        })
        return {"ok": True, "method": "email"}
    except Exception as e:
        log.exception("Failed to send contact email: %s", e)
        log.info("Contact from %s <%s>: %s", sender_name, body.email, body.message)
        return {"ok": True, "method": "logged", "email_error": True}


@router.post("")
async def submit_feedback(
    body: FeedbackRequest,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Accept user feedback and email it via Resend."""
    if not body.message.strip():
        return {"ok": False, "error": "Message is required"}

    # Build email body
    subject = f"[Dawo Feedback] {body.category.capitalize()} from {user_id[:8]}..."
    html = (
        f"<h3>Feedback: {body.category}</h3>"
        f"<p><strong>User:</strong> {user_id}</p>"
        f"<p><strong>Page:</strong> {body.page or 'unknown'}</p>"
        f"<hr/>"
        f"<p>{body.message}</p>"
    )

    if not settings.RESEND_API_KEY:
        log.warning("RESEND_API_KEY not set — logging feedback instead of emailing")
        log.info("Feedback from %s [%s]: %s", user_id, body.category, body.message)
        return {"ok": True, "method": "logged"}

    try:
        import resend
        resend.api_key = settings.RESEND_API_KEY

        resend.Emails.send({
            "from": settings.FEEDBACK_FROM_EMAIL,
            "to": [settings.FEEDBACK_TO_EMAIL],
            "subject": subject,
            "html": html,
        })
        return {"ok": True, "method": "email"}
    except Exception as e:
        log.exception("Failed to send feedback email: %s", e)
        # Still return ok — don't lose the user's feedback
        log.info("Feedback from %s [%s]: %s", user_id, body.category, body.message)
        return {"ok": True, "method": "logged", "email_error": True}
