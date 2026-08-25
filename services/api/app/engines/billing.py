# app/engines/billing.py
"""
Billing engine — subscription plan management and Stripe integration.

Provides plan-tier lookup, trial activation, and Stripe Checkout / Portal URLs.
All functions are safe to call even when Stripe is not configured (returns degraded
responses rather than raising). The user_subscriptions table (migration 0040) is the
source of truth for plan state.

Plan tier hierarchy (ascending):
  starter < pro < advisor

Legacy 'investor' tier is treated as 'pro' for backward compatibility.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone, timedelta
from typing import Optional

from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings  # noqa: F401  (used for STRIPE keys)

log = logging.getLogger(__name__)

# Plan hierarchy for comparison
# 3-tier model: starter, pro, advisor. Legacy 'investor' maps to 'pro'.
_TIER_ORDER = {"starter": 0, "investor": 1, "pro": 1, "advisor": 2}


def _normalize_tier(tier: str) -> str:
    """Map legacy 'investor' tier to 'pro'."""
    return "pro" if tier == "investor" else tier


# ---------------------------------------------------------------------------
# Plan fetching
# ---------------------------------------------------------------------------

def get_user_plan(user_id: str) -> dict:
    """
    Return the current plan for a user.

    Returns:
        {
          "tier": "starter"|"investor"|"pro",
          "status": "active"|"trialing"|"past_due"|"cancelled",
          "is_trial": bool,
          "trial_ends_at": str | None,   # ISO8601
          "days_remaining": int | None,  # days left in trial/period
          "stripe_customer_id": str | None,
        }
    Never raises — returns Starter plan on any error.
    """
    # 2026-07-30 — demo sessions read as Pro without a subscription row.
    # `require_plan` has bypassed on the `is_demo` JWT claim since 2026-05-17,
    # but every plan check that only has a user_id (copilot deep tools,
    # analysis_eligibility, coverage caps, usage quotas) went through this
    # function instead, and passed only because `_touch_user` granted every
    # new account default Pro — including ephemeral demo UUIDs, which is what
    # left orphan `user_subscriptions` rows for `subscription_cleanup` to
    # delete nightly. The grant is gone; state the intent here instead, so the
    # DB-side answer matches the JWT-side one and demo still sees full Pro.
    try:
        from .entitlements import pricing_v2_enabled
        from ..core.demo_users import is_demo_user
        # Under v2 the demo is a free account, not a free Pro one — see the
        # matching branch in `user_scope.require_plan`. Both sides have to
        # agree or the JWT path and the DB path give different answers, which
        # is the bug this function's comment above already describes once.
        if is_demo_user(user_id) and not pricing_v2_enabled():
            return {
                "tier": "pro",
                "status": "active",
                "is_trial": False,
                "trial_ends_at": None,
                "days_remaining": None,
                "stripe_customer_id": None,
                "is_demo": True,
            }
    except Exception:
        pass

    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("""
                    SELECT plan_tier, status, trial_ends_at, current_period_end,
                           stripe_customer_id
                    FROM user_subscriptions
                    WHERE user_id = :uid
                    LIMIT 1
                """),
                {"uid": user_id},
            ).fetchone()

        if row is None:
            return _starter_plan()

        d = dict(row._mapping)
        tier = _normalize_tier(d.get("plan_tier", "starter"))
        status = d.get("status", "active")
        trial_ends_at = d.get("trial_ends_at")
        period_end = d.get("current_period_end")
        is_trial = status == "trialing"

        days_remaining: Optional[int] = None
        if trial_ends_at:
            try:
                end = _parse_ts(trial_ends_at)
                days_remaining = max(0, (end - datetime.now(timezone.utc)).days)
            except Exception:
                pass
        elif period_end:
            try:
                end = _parse_ts(period_end)
                days_remaining = max(0, (end - datetime.now(timezone.utc)).days)
            except Exception:
                pass

        return {
            "tier": tier,
            "status": status,
            "is_trial": is_trial,
            "trial_ends_at": str(trial_ends_at) if trial_ends_at else None,
            "days_remaining": days_remaining,
            "stripe_customer_id": d.get("stripe_customer_id"),
        }
    except Exception as e:
        log.warning("get_user_plan(%s) failed: %s", user_id, e)
        return _starter_plan()


def is_plan_at_least(user_id: str, required_tier: str) -> bool:
    """
    Return True if the user's active plan meets or exceeds required_tier.
    A cancelled or past_due plan is treated as starter for gating purposes.
    """
    try:
        plan = get_user_plan(user_id)
        status = plan.get("status", "active")
        # Cancelled/past_due → treat as starter
        if status in ("cancelled", "past_due"):
            effective_tier = "starter"
        else:
            effective_tier = plan.get("tier", "starter")
        return _TIER_ORDER.get(effective_tier, 0) >= _TIER_ORDER.get(required_tier, 0)
    except Exception as e:
        log.warning("is_plan_at_least(%s, %s) failed: %s", user_id, required_tier, e)
        return False


# ---------------------------------------------------------------------------
# Trial management
# ---------------------------------------------------------------------------

def create_trial(user_id: str, tier: str = "pro", days: int = None) -> dict:
    """
    Activate a free trial for a user. Upserts user_subscriptions.
    No Stripe call — trial is tracked locally until user adds payment.

    Returns: {"ok": True, "tier": ..., "trial_ends_at": ...}
    """
    tier = _normalize_tier(tier)  # investor → pro
    if days is None:
        days = settings.TRIAL_DAYS_PRO

    # Don't overwrite an active paid subscription with a trial
    try:
        existing = get_user_plan(user_id)
        if existing.get("tier") in ("pro", "advisor") and existing.get("status") == "active":
            return {"ok": True, "tier": existing["tier"], "already_active": True}
    except Exception:
        pass  # If check fails, proceed with trial creation

    try:
        trial_end = datetime.now(timezone.utc) + timedelta(days=days)
        is_sqlite = _is_sqlite()
        trial_end_str = trial_end.isoformat() if is_sqlite else trial_end

        eng = get_engine()
        with eng.connect() as conn:
            if is_sqlite:
                conn.execute(
                    text("""
                        INSERT INTO user_subscriptions
                            (user_id, plan_tier, status, trial_ends_at, updated_at)
                        VALUES (:uid, :tier, 'trialing', :trial_end, CURRENT_TIMESTAMP)
                        ON CONFLICT(user_id) DO UPDATE
                          SET plan_tier = excluded.plan_tier,
                              status = 'trialing',
                              trial_ends_at = excluded.trial_ends_at,
                              updated_at = CURRENT_TIMESTAMP
                    """),
                    {"uid": user_id, "tier": tier, "trial_end": trial_end_str},
                )
            else:
                conn.execute(
                    text("""
                        INSERT INTO user_subscriptions
                            (user_id, plan_tier, status, trial_ends_at, updated_at)
                        VALUES (:uid, :tier, 'trialing', :trial_end, now())
                        ON CONFLICT(user_id) DO UPDATE
                          SET plan_tier = EXCLUDED.plan_tier,
                              status = 'trialing',
                              trial_ends_at = EXCLUDED.trial_ends_at,
                              updated_at = now()
                    """),
                    {"uid": user_id, "tier": tier, "trial_end": trial_end},
                )
            conn.commit()

        return {"ok": True, "tier": tier, "trial_ends_at": trial_end.isoformat(), "days": days}
    except Exception as e:
        log.exception("create_trial(%s, %s) failed: %s", user_id, tier, e)
        return {"ok": False, "error": str(e)}


def grant_default_pro(user_id: str) -> dict:
    """Grant a brand-new user an indefinite Pro plan as a complimentary
    default. Unlike `create_trial`, this writes `status='active'` and
    leaves `trial_ends_at` null — the user stays Pro until they
    explicitly cancel.

    Idempotent: if the user already has any non-cancelled subscription,
    do nothing (don't downgrade paid plans, don't reset).

    Returns: {"ok": True, "tier": "pro", ...}
    """
    try:
        existing = get_user_plan(user_id)
        existing_tier = existing.get("tier", "starter")
        existing_status = existing.get("status", "active")
        # Skip when user already has any non-cancelled plan — including
        # any in-progress trial or paid plan. Don't override.
        if existing_status not in ("cancelled", "past_due") and existing_tier != "starter":
            return {"ok": True, "tier": existing_tier, "already_active": True}
    except Exception:
        pass

    try:
        is_sqlite = _is_sqlite()
        eng = get_engine()
        with eng.connect() as conn:
            if is_sqlite:
                conn.execute(
                    text("""
                        INSERT INTO user_subscriptions
                            (user_id, plan_tier, status, trial_ends_at, updated_at)
                        VALUES (:uid, 'pro', 'active', NULL, CURRENT_TIMESTAMP)
                        ON CONFLICT(user_id) DO UPDATE
                          SET plan_tier = 'pro',
                              status = 'active',
                              trial_ends_at = NULL,
                              updated_at = CURRENT_TIMESTAMP
                    """),
                    {"uid": user_id},
                )
            else:
                conn.execute(
                    text("""
                        INSERT INTO user_subscriptions
                            (user_id, plan_tier, status, trial_ends_at, updated_at)
                        VALUES (:uid, 'pro', 'active', NULL, now())
                        ON CONFLICT(user_id) DO UPDATE
                          SET plan_tier = 'pro',
                              status = 'active',
                              trial_ends_at = NULL,
                              updated_at = now()
                    """),
                    {"uid": user_id},
                )
            conn.commit()
        return {"ok": True, "tier": "pro", "status": "active"}
    except Exception as e:
        log.exception("grant_default_pro(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Stripe checkout + portal
# ---------------------------------------------------------------------------

def create_checkout_session(
    user_id: str,
    tier: str,
    success_url: str,
    cancel_url: str,
    billing_period: str = "monthly",
) -> str:
    """
    Create a Stripe Checkout session for the given tier.
    Returns the Stripe checkout URL.
    Raises ValueError if tier is invalid.
    Raises RuntimeError if Stripe is not configured.
    """
    if not settings.STRIPE_SECRET_KEY:
        raise RuntimeError("Stripe is not configured (STRIPE_SECRET_KEY not set)")

    price_id = _price_id_for_tier(tier, billing_period)
    if not price_id:
        raise ValueError(f"No Stripe price ID configured for tier '{tier}'")

    try:
        import stripe  # type: ignore
        stripe.api_key = settings.STRIPE_SECRET_KEY

        # Look up or create Stripe customer
        customer_id = _get_or_create_stripe_customer(user_id, stripe)

        session = stripe.checkout.Session.create(
            customer=customer_id,
            payment_method_types=["card"],
            line_items=[{"price": price_id, "quantity": 1}],
            mode="subscription",
            success_url=success_url,
            cancel_url=cancel_url,
            metadata={"user_id": user_id, "tier": tier},
            subscription_data={
                "metadata": {"user_id": user_id, "tier": tier},
            },
        )
        return session.url
    except ImportError:
        raise RuntimeError("stripe package not installed — run: pip install stripe")
    except Exception as e:
        log.exception("create_checkout_session(%s, %s) failed: %s", user_id, tier, e)
        raise


def get_billing_portal_url(user_id: str, return_url: str) -> str:
    """
    Return a Stripe customer portal URL so the user can manage their subscription.
    Raises RuntimeError if Stripe is not configured or user has no customer ID.
    """
    if not settings.STRIPE_SECRET_KEY:
        raise RuntimeError("Stripe is not configured")

    plan = get_user_plan(user_id)
    customer_id = plan.get("stripe_customer_id")
    if not customer_id:
        raise RuntimeError("No Stripe customer found for this user")

    try:
        import stripe  # type: ignore
        stripe.api_key = settings.STRIPE_SECRET_KEY
        session = stripe.billing_portal.Session.create(
            customer=customer_id,
            return_url=return_url,
        )
        return session.url
    except ImportError:
        raise RuntimeError("stripe package not installed")
    except Exception as e:
        log.exception("get_billing_portal_url(%s) failed: %s", user_id, e)
        raise


def handle_stripe_webhook(event_type: str, event_data: dict) -> dict:
    """
    Process a Stripe webhook event and update user_subscriptions accordingly.
    Returns {"ok": bool, "action": str}.
    Never raises.
    """
    try:
        obj = event_data.get("object", {})

        if event_type in ("customer.subscription.created", "customer.subscription.updated"):
            return _upsert_subscription_from_stripe(obj)

        if event_type == "customer.subscription.deleted":
            return _cancel_subscription_from_stripe(obj)

        if event_type == "checkout.session.completed":
            # Wallet top-up flow — crediting the user's USD balance.
            metadata = obj.get("metadata") or {}
            if metadata.get("product_type") == "wallet_topup":
                return _handle_wallet_topup_completed(obj)
            # Subscription-mode checkouts are handled via subscription.created above.
            return {"ok": True, "action": "ignored_checkout_session"}

        if event_type == "invoice.paid":
            # Monthly Pro free-run refill (Phase 7.45d) — will be wired here.
            return _handle_invoice_paid(obj)

        return {"ok": True, "action": "ignored", "event_type": event_type}
    except Exception as e:
        log.exception("handle_stripe_webhook(%s) failed: %s", event_type, e)
        return {"ok": False, "error": str(e)}


def _handle_wallet_topup_completed(obj: dict) -> dict:
    """
    Credit the user's wallet after a successful wallet_topup Checkout session.
    Idempotent via payment_intent id.
    """
    try:
        metadata = obj.get("metadata") or {}
        user_id = metadata.get("user_id")
        if not user_id:
            log.warning("wallet_topup webhook missing user_id in metadata")
            return {"ok": False, "action": "missing_user_id"}

        # Prefer Stripe's authoritative amount_total over metadata (user could tamper).
        amount_cents = int(obj.get("amount_total") or metadata.get("amount_cents") or 0)
        if amount_cents <= 0:
            return {"ok": False, "action": "zero_amount"}

        payment_intent = obj.get("payment_intent") or obj.get("id")

        from .wallet import credit_wallet as _credit  # local import to avoid cycle
        result = _credit(
            user_id=user_id,
            cents=amount_cents,
            reason="topup",
            ref_type="stripe_payment_intent",
            ref_id=str(payment_intent) if payment_intent else None,
            metadata={
                "session_id": obj.get("id"),
                "currency": obj.get("currency"),
                "amount_total": obj.get("amount_total"),
            },
        )
        return {"ok": True, "action": "wallet_topup", **result}
    except Exception as e:
        log.exception("_handle_wallet_topup_completed failed: %s", e)
        return {"ok": False, "error": str(e)}


def _handle_invoice_paid(obj: dict) -> dict:
    """
    On `invoice.paid`, refill the user's monthly Pro free-run allotment.
    Non-stacking — see wallet.grant_monthly_free_runs.
    """
    try:
        # Stripe invoice → subscription → metadata.user_id
        sub_id = obj.get("subscription")
        customer_id = obj.get("customer")
        user_id = None

        # Prefer pulling user_id off the subscription metadata if available.
        if sub_id and settings.STRIPE_SECRET_KEY:
            try:
                import stripe  # type: ignore
                stripe.api_key = settings.STRIPE_SECRET_KEY
                sub = stripe.Subscription.retrieve(sub_id)
                user_id = (sub.get("metadata") or {}).get("user_id")
            except Exception as e:
                log.warning("invoice.paid: failed to retrieve subscription %s: %s", sub_id, e)

        # Fallback: look up user by stripe_customer_id locally.
        if not user_id and customer_id:
            try:
                eng = get_engine()
                with eng.connect() as conn:
                    row = conn.execute(
                        text("SELECT user_id FROM user_subscriptions WHERE stripe_customer_id = :c LIMIT 1"),
                        {"c": customer_id},
                    ).fetchone()
                if row is not None:
                    user_id = dict(row._mapping)["user_id"]
            except Exception as e:
                log.warning("invoice.paid: local customer lookup failed: %s", e)

        if not user_id:
            return {"ok": False, "action": "no_user_id_on_invoice"}

        # Determine free-run cap from the user's current plan tier.
        plan = get_user_plan(user_id)
        tier = _normalize_tier(plan.get("tier", "starter"))
        free_runs_cap = int(os.getenv("WALLET_PRO_FREE_RUNS", "20")) if tier in ("pro", "advisor") else 0
        if free_runs_cap <= 0:
            return {"ok": True, "action": "no_free_runs_for_tier", "tier": tier}

        from .wallet import grant_monthly_free_runs as _grant
        result = _grant(
            user_id=user_id,
            count=free_runs_cap,
            ref_id=str(obj.get("id")) if obj.get("id") else None,
            metadata={"invoice": obj.get("id"), "subscription": sub_id, "tier": tier},
        )
        return {"ok": True, "action": "invoice_paid_refill", "tier": tier, **result}
    except Exception as e:
        log.exception("_handle_invoice_paid failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Cancel subscription (downgrade to starter)
# ---------------------------------------------------------------------------

def cancel_subscription(user_id: str) -> dict:
    """
    Cancel the user's subscription. If Stripe subscription exists, set
    cancel_at_period_end=True so user keeps access until period end.
    For local trials (no Stripe sub), cancel immediately.

    Returns: {"ok": True, "cancel_at": <iso_date> | None}
    Never raises.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("""
                    SELECT stripe_subscription_id, status, current_period_end, plan_tier
                    FROM user_subscriptions
                    WHERE user_id = :uid
                    LIMIT 1
                """),
                {"uid": user_id},
            ).fetchone()

        if row is None:
            return {"ok": False, "error": "No subscription found"}

        d = dict(row._mapping)
        stripe_sub_id = d.get("stripe_subscription_id")
        status = d.get("status", "")
        tier = _normalize_tier(d.get("plan_tier", "starter"))

        if tier == "starter":
            return {"ok": False, "error": "Already on Starter plan"}

        if status == "cancelled":
            return {"ok": False, "error": "Subscription already cancelled"}

        cancel_at: str | None = None

        # If there's a Stripe subscription, cancel at period end
        if stripe_sub_id and settings.STRIPE_SECRET_KEY:
            try:
                import stripe  # type: ignore
                stripe.api_key = settings.STRIPE_SECRET_KEY
                updated_sub = stripe.Subscription.modify(
                    stripe_sub_id,
                    cancel_at_period_end=True,
                )
                period_end = updated_sub.get("current_period_end")
                if period_end:
                    cancel_at = datetime.fromtimestamp(
                        int(period_end), tz=timezone.utc
                    ).isoformat()
                log.info("Stripe subscription %s set to cancel at period end for user %s", stripe_sub_id, user_id)
            except Exception as e:
                log.exception("Failed to cancel Stripe subscription %s: %s", stripe_sub_id, e)
                return {"ok": False, "error": f"Stripe cancellation failed: {e}"}
        else:
            # Local trial or no Stripe — cancel immediately
            is_sqlite = _is_sqlite()
            now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
            with eng.connect() as conn:
                conn.execute(
                    text(f"""
                        UPDATE user_subscriptions
                        SET status = 'cancelled',
                            plan_tier = 'starter',
                            updated_at = {now_expr}
                        WHERE user_id = :uid
                    """),
                    {"uid": user_id},
                )
                conn.commit()
            log.info("Local subscription cancelled for user %s", user_id)

        return {"ok": True, "cancel_at": cancel_at}
    except Exception as e:
        log.exception("cancel_subscription(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _starter_plan() -> dict:
    return {
        "tier": "starter",
        "status": "active",
        "is_trial": False,
        "trial_ends_at": None,
        "days_remaining": None,
        "stripe_customer_id": None,
    }


def _price_id_for_tier(tier: str, billing_period: str = "monthly") -> str:
    """Return Stripe price ID for tier + billing period."""
    if billing_period == "annual":
        mapping = {
            "pro": settings.STRIPE_PRO_ANNUAL_PRICE_ID,
            "investor": settings.STRIPE_PRO_ANNUAL_PRICE_ID,
            "advisor": settings.STRIPE_ADVISOR_ANNUAL_PRICE_ID,
        }
        # Fall back to monthly if annual price not configured
        pid = mapping.get(tier, "")
        if pid:
            return pid
    # Monthly (default)
    mapping = {
        "pro": settings.STRIPE_PRO_PRICE_ID,
        "investor": settings.STRIPE_PRO_PRICE_ID,
        "advisor": settings.STRIPE_ADVISOR_PRICE_ID,
    }
    return mapping.get(tier, "")


def _is_sqlite() -> bool:
    try:
        return get_engine().dialect.name == "sqlite"
    except Exception:
        return False


def _parse_ts(value) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
    s = str(value).strip()
    # Python 3.11+ fromisoformat handles all ISO 8601 variants including +00:00
    try:
        dt = datetime.fromisoformat(s)
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    except ValueError:
        pass
    # Fallback: strip timezone suffix and assume UTC
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(s[:19], fmt[:19])
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    raise ValueError(f"Cannot parse timestamp: {value!r}")


def _get_or_create_stripe_customer(user_id: str, stripe) -> Optional[str]:
    """Look up existing Stripe customer ID or create a new one."""
    try:
        plan = get_user_plan(user_id)
        if plan.get("stripe_customer_id"):
            return plan["stripe_customer_id"]

        customer = stripe.Customer.create(metadata={"user_id": user_id})
        customer_id = customer.id

        # Persist the new customer ID
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        with eng.connect() as conn:
            if is_sqlite:
                conn.execute(
                    text("""
                        INSERT INTO user_subscriptions (user_id, stripe_customer_id, updated_at)
                        VALUES (:uid, :cid, CURRENT_TIMESTAMP)
                        ON CONFLICT(user_id) DO UPDATE
                          SET stripe_customer_id = excluded.stripe_customer_id,
                              updated_at = CURRENT_TIMESTAMP
                    """),
                    {"uid": user_id, "cid": customer_id},
                )
            else:
                conn.execute(
                    text("""
                        INSERT INTO user_subscriptions (user_id, stripe_customer_id, updated_at)
                        VALUES (:uid, :cid, now())
                        ON CONFLICT(user_id) DO UPDATE
                          SET stripe_customer_id = EXCLUDED.stripe_customer_id,
                              updated_at = now()
                    """),
                    {"uid": user_id, "cid": customer_id},
                )
            conn.commit()
        return customer_id
    except Exception as e:
        log.warning("_get_or_create_stripe_customer(%s) failed: %s", user_id, e)
        return None


def _upsert_subscription_from_stripe(obj: dict) -> dict:
    """Update user_subscriptions from a Stripe subscription object."""
    try:
        stripe_sub_id = obj.get("id", "")
        stripe_customer_id = obj.get("customer", "")
        status = obj.get("status", "active")
        user_id = obj.get("metadata", {}).get("user_id")
        tier = _normalize_tier(obj.get("metadata", {}).get("tier", "pro"))

        period_end_ts = obj.get("current_period_end")
        period_end = None
        if period_end_ts:
            period_end = datetime.fromtimestamp(int(period_end_ts), tz=timezone.utc)

        if not user_id:
            log.warning("_upsert_subscription_from_stripe: no user_id in metadata")
            return {"ok": False, "action": "missing_user_id"}

        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        period_end_val = period_end.isoformat() if (is_sqlite and period_end) else period_end

        with eng.connect() as conn:
            if is_sqlite:
                conn.execute(
                    text("""
                        INSERT INTO user_subscriptions
                            (user_id, plan_tier, status, stripe_customer_id,
                             stripe_subscription_id, current_period_end, updated_at)
                        VALUES (:uid, :tier, :status, :cid, :sid, :pend, CURRENT_TIMESTAMP)
                        ON CONFLICT(user_id) DO UPDATE
                          SET plan_tier = excluded.plan_tier,
                              status = excluded.status,
                              stripe_customer_id = excluded.stripe_customer_id,
                              stripe_subscription_id = excluded.stripe_subscription_id,
                              current_period_end = excluded.current_period_end,
                              updated_at = CURRENT_TIMESTAMP
                    """),
                    {"uid": user_id, "tier": tier, "status": status,
                     "cid": stripe_customer_id, "sid": stripe_sub_id, "pend": period_end_val},
                )
            else:
                conn.execute(
                    text("""
                        INSERT INTO user_subscriptions
                            (user_id, plan_tier, status, stripe_customer_id,
                             stripe_subscription_id, current_period_end, updated_at)
                        VALUES (:uid, :tier, :status, :cid, :sid, :pend, now())
                        ON CONFLICT(user_id) DO UPDATE
                          SET plan_tier = EXCLUDED.plan_tier,
                              status = EXCLUDED.status,
                              stripe_customer_id = EXCLUDED.stripe_customer_id,
                              stripe_subscription_id = EXCLUDED.stripe_subscription_id,
                              current_period_end = EXCLUDED.current_period_end,
                              updated_at = now()
                    """),
                    {"uid": user_id, "tier": tier, "status": status,
                     "cid": stripe_customer_id, "sid": stripe_sub_id, "pend": period_end},
                )
            conn.commit()

        # Phase 7.45d — on active/trialing subscriptions, top up Pro monthly
        # free runs. Non-stacking: if user already has ≥ cap free runs, noop.
        # We do this here in addition to invoice.paid so new subscribers get
        # their allotment immediately (invoice.paid can lag by seconds).
        try:
            if status in ("active", "trialing") and tier in ("pro", "advisor"):
                cap = int(os.getenv("WALLET_PRO_FREE_RUNS", "20"))
                if cap > 0:
                    from .wallet import grant_monthly_free_runs as _grant
                    _grant(
                        user_id=user_id,
                        count=cap,
                        ref_id=stripe_sub_id,
                        metadata={"event": "subscription_upsert", "tier": tier, "status": status},
                    )
        except Exception as e:
            log.warning("subscription free-run grant failed for user %s: %s", user_id, e)

        return {"ok": True, "action": "upserted", "user_id": user_id, "tier": tier, "status": status}
    except Exception as e:
        log.exception("_upsert_subscription_from_stripe failed: %s", e)
        return {"ok": False, "error": str(e)}


def _cancel_subscription_from_stripe(obj: dict) -> dict:
    """Mark subscription as cancelled when Stripe sends deletion event."""
    try:
        user_id = obj.get("metadata", {}).get("user_id")
        if not user_id:
            return {"ok": False, "action": "missing_user_id"}

        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
        with eng.connect() as conn:
            conn.execute(
                text(f"""
                    UPDATE user_subscriptions
                    SET status = 'cancelled',
                        updated_at = {now_expr}
                    WHERE user_id = :uid
                """),
                {"uid": user_id},
            )
            conn.commit()

        return {"ok": True, "action": "cancelled", "user_id": user_id}
    except Exception as e:
        log.exception("_cancel_subscription_from_stripe failed: %s", e)
        return {"ok": False, "error": str(e)}
