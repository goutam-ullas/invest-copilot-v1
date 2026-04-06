# app/routes/billing.py
"""
Billing routes — subscription plan, Stripe Checkout, trial activation, and portal.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..core.user_scope import get_authenticated_user_id
from ..core.config import settings
from ..core.rate_limit import rate_limit
from ..engines.billing import (
    get_user_plan,
    create_trial,
    create_checkout_session,
    get_billing_portal_url,
    cancel_subscription,
    handle_stripe_webhook,
)

log = logging.getLogger(__name__)

router = APIRouter(tags=["billing"])

_VALID_TIERS = {"investor", "pro", "advisor"}  # "pro" is the canonical name; "investor" is legacy alias


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------

class CheckoutRequest(BaseModel):
    tier: str
    success_url: str
    cancel_url: str
    billing_period: str = "monthly"  # "monthly" or "annual"


class TrialActivateRequest(BaseModel):
    tier: str = "investor"


class PortalRequest(BaseModel):
    return_url: str


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/billing/plan")
async def get_plan(user_id: str = Depends(get_authenticated_user_id)):
    """Return the current user's subscription plan and trial status."""
    return get_user_plan(user_id)


@router.post("/billing/trial/activate", dependencies=[Depends(rate_limit("10/minute"))])
async def activate_trial(
    body: TrialActivateRequest,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Activate a free trial for the authenticated user. No credit card required."""
    if body.tier not in _VALID_TIERS:
        raise HTTPException(status_code=400, detail=f"Invalid tier '{body.tier}'. Valid: {sorted(_VALID_TIERS)}")

    result = create_trial(user_id, tier=body.tier)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "Trial activation failed"))
    return result


@router.post("/billing/checkout", dependencies=[Depends(rate_limit("10/minute"))])
async def create_checkout(
    body: CheckoutRequest,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Create a Stripe Checkout session. Returns {url} for client-side redirect."""
    if not settings.BILLING_ENABLED:
        raise HTTPException(status_code=503, detail="Billing not enabled")

    if body.tier not in _VALID_TIERS:
        raise HTTPException(status_code=400, detail=f"Invalid tier '{body.tier}'")

    if not settings.STRIPE_SECRET_KEY:
        raise HTTPException(status_code=503, detail="Stripe not configured")

    try:
        url = create_checkout_session(
            user_id=user_id,
            tier=body.tier,
            success_url=body.success_url,
            cancel_url=body.cancel_url,
            billing_period=body.billing_period,
        )
        return {"url": url}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        log.exception("checkout session failed for user %s: %s", user_id, e)
        raise HTTPException(status_code=500, detail="Failed to create checkout session")


@router.post("/billing/portal", dependencies=[Depends(rate_limit("10/minute"))])
async def billing_portal(
    body: PortalRequest,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Return a Stripe Customer Portal URL for subscription self-management."""
    if not settings.STRIPE_SECRET_KEY:
        raise HTTPException(status_code=503, detail="Stripe not configured")

    try:
        url = get_billing_portal_url(user_id, return_url=body.return_url)
        return {"url": url}
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        log.exception("billing portal failed for user %s: %s", user_id, e)
        raise HTTPException(status_code=500, detail="Failed to create billing portal session")


@router.post("/billing/cancel", dependencies=[Depends(rate_limit("5/minute"))])
async def cancel_sub(
    user_id: str = Depends(get_authenticated_user_id),
):
    """Cancel the user's subscription (downgrade to Starter)."""
    if not settings.BILLING_ENABLED:
        raise HTTPException(status_code=503, detail="Billing not enabled")

    result = cancel_subscription(user_id)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Cancellation failed"))
    return result


@router.post("/billing/webhook")
async def stripe_webhook(request: Request):
    """
    Stripe webhook endpoint. No auth — signature verified via stripe-signature header.
    Handles: subscription created/updated/deleted.
    """
    if not settings.STRIPE_SECRET_KEY:
        raise HTTPException(status_code=503, detail="Stripe not configured")

    payload = await request.body()
    sig_header = request.headers.get("stripe-signature", "")

    event_type: str
    event_data: dict

    if settings.STRIPE_WEBHOOK_SECRET:
        try:
            import stripe  # type: ignore
            stripe.api_key = settings.STRIPE_SECRET_KEY
            event = stripe.Webhook.construct_event(
                payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
            )
            event_type = event["type"]
            event_data = event["data"]
        except ImportError:
            raise HTTPException(status_code=500, detail="stripe package not installed")
        except Exception as e:
            log.warning("Stripe webhook signature verification failed: %s", e)
            raise HTTPException(status_code=400, detail="Invalid webhook signature")
    else:
        # Dev mode: no signature verification
        import json
        try:
            body_json = json.loads(payload)
            event_type = body_json.get("type", "")
            event_data = body_json.get("data", {})
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid JSON payload")

    result = handle_stripe_webhook(event_type, event_data)
    return {"received": True, "result": result}
