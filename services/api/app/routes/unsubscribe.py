"""Public email unsubscribe endpoints.

Pre-beta legal review B2 — CAN-SPAM (US) and CASL (Canada) require a
working one-click unsubscribe in every commercial email. The token is
HMAC-signed over the recipient address so we can't be flooded with
forged opt-outs against arbitrary emails.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from ..engines.email_sender import (
    is_email_opted_out,
    mark_email_opted_out,
    verify_unsubscribe_token,
)

log = logging.getLogger(__name__)

router = APIRouter(tags=["email"])


class _UnsubBody(BaseModel):
    token: str


def _result_html(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Dawo — {title}</title>
  <meta name="robots" content="noindex" />
  <style>
    body {{
      background: #0e1116; color: #e6edf3;
      font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      display: flex; align-items: center; justify-content: center;
      min-height: 100vh; margin: 0;
    }}
    .card {{
      max-width: 460px; padding: 32px;
      background: #161b22; border: 1px solid #30363d; border-radius: 10px;
      text-align: center;
    }}
    h1 {{ margin: 0 0 12px; font-size: 1.2rem; }}
    p  {{ margin: 0 0 8px; color: #b1bac4; }}
    a  {{ color: #1A8FD4; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>{title}</h1>
    {body}
  </div>
</body>
</html>"""


@router.get("/unsubscribe", response_class=HTMLResponse)
def unsubscribe_get(u: str | None = None) -> HTMLResponse:
    """One-click unsubscribe from email links. GET so it works from any
    mail client. CAN-SPAM permits a single page-load to honor the request."""
    if not u:
        return HTMLResponse(
            _result_html(
                "Unsubscribe link missing",
                "<p>This unsubscribe link is missing its token. "
                "Reply to any Dawo email with the word <strong>unsubscribe</strong> "
                "and we&#39;ll handle it manually.</p>",
            ),
            status_code=400,
        )
    email = verify_unsubscribe_token(u)
    if not email:
        return HTMLResponse(
            _result_html(
                "Invalid unsubscribe link",
                "<p>This link can&#39;t be verified. It may have been corrupted "
                "in transit. Reply to any Dawo email with <strong>unsubscribe</strong> "
                "and we&#39;ll handle it manually.</p>",
            ),
            status_code=400,
        )
    if is_email_opted_out(email):
        return HTMLResponse(
            _result_html(
                "Already unsubscribed",
                f"<p>{email} is already opted out of marketing emails. "
                "You&#39;ll still receive critical security or billing notifications.</p>",
            )
        )
    ok = mark_email_opted_out(email)
    if not ok:
        return HTMLResponse(
            _result_html(
                "Something went wrong",
                "<p>We couldn&#39;t process your unsubscribe right now. "
                "Reply to any Dawo email with <strong>unsubscribe</strong> "
                "and we&#39;ll handle it manually.</p>",
            ),
            status_code=500,
        )
    return HTMLResponse(
        _result_html(
            "You&#39;re unsubscribed",
            f"<p>{email} will no longer receive marketing or onboarding "
            "emails from Dawo. You&#39;ll still receive critical security and "
            "billing notifications.</p>"
            "<p>Changed your mind? Sign in and toggle email back on from "
            "<a href=\"/settings\">Settings</a>.</p>",
        )
    )


@router.post("/unsubscribe")
def unsubscribe_post(body: _UnsubBody) -> dict:
    """RFC 8058 List-Unsubscribe-Post one-click handler for mail clients
    (Gmail, iCloud) that want a non-redirecting POST."""
    email = verify_unsubscribe_token(body.token)
    if not email:
        raise HTTPException(status_code=400, detail="invalid_token")
    if not is_email_opted_out(email):
        mark_email_opted_out(email)
    return {"ok": True}
