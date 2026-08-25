"""What a caller is entitled to. During beta there is exactly one line.

Everything Dawo does is free. The only question is whether you have an account,
and the honest answer to "why do I need one" is not "so we can charge you" —
it is that some things cannot be done for a stranger:

* **Some things need to be kept.** A mix, a target, a policy statement, a
  conviction you wrote down. A browser tab is not a record, and a record is the
  entire point of the product.
* **Some things need to be *yours*.** The transition path computes routes out
  of the lots you actually hold, with the tax attached. Without your holdings
  and their purchase dates there is no path to compute — this is a data
  prerequisite, not a gate.
* **One thing needs to reach you later.** When a thesis you authored comes
  under pressure, Dawo has to be able to tell you. That is what the email
  address is for, and it is the only reason it is asked for.

So the seam is **anonymous vs account**, not free vs paid:

    compute anything → no account
    keep it, own it, or be told when it changes → account

`BETA_ALL_FREE` defaults **on**, which matches what the landing page already
promises ("Free during beta"). The paid-tier scaffolding is deliberately left
in place but inert: when beta ends, turn this off and `ACCOUNT_FEATURES` splits
into what an account gives and what a plan gives, without a rewrite.
"""
from __future__ import annotations

import logging
import os

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)


def _flag(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


def beta_all_free() -> bool:
    """Everything free for anyone signed in. Read at call time, not import."""
    return _flag("BETA_ALL_FREE", "1")


def account_model_enabled() -> bool:
    """Whether the anonymous/account seam is enforced at all."""
    return _flag("ACCOUNT_MODEL_ENABLED", "1")


# What works with no account. Everything not listed needs one.
#
# The rule for being on this list is cost and ownership, not generosity: these
# are deterministic computations over data already loaded, they spend no model
# tokens, and none of them is about a particular person. A fresh analyst run is
# absent because it costs real money per call; the portfolio surfaces are
# absent because they are meaningless without a portfolio.
ANONYMOUS_FEATURES = {
    "lab": "Build a mix and measure it — backtests, the century window, compare, regimes, scenarios.",
    "frontier": "The researched risk points and what sits behind them.",
    "glossary": "Definitions and methodology.",
}

# NOT anonymous, and the decision is worth stating rather than leaving implicit:
# **reading a symbol brief needs an account.** It is the most expensive thing
# here to produce, an open endpoint serving it is a scraping target with no one
# to hold responsible, and the lab is already a strong enough front door
# without it. Moving it is a one-line change to the dict above plus dropping
# `get_authenticated_user_id` from the read routes — but the two must move
# together, or this file claims something the routes refuse.

# What an account is for. Free during beta — every one of these is available to
# anyone signed in. The value is the reason each needs an account at all.
ACCOUNT_FEATURES = {
    "saved_mixes": "Keeping a mix between visits.",
    "plans": "A transition plan and the target you authored.",
    "policy_statement": "A versioned investment policy statement.",
    "transition_path": "Routes out of a position with the tax attached — computed from your own lots.",
    "portfolio": "Your holdings, imported or synced.",
    "portfolio_tax": "Lot-level tax intelligence over your positions.",
    "conviction": "The record of what you decided and why.",
    "research": "Reading Dawo's analysis of a symbol, and triggering a fresh run.",
    "exports": "Memo, model and comparison exports.",
    # The only feature that needs the *email* specifically rather than just an
    # account — everything else would work with an anonymous local identity.
    "revisit_alerts": "Being told when a thesis you wrote down comes under pressure.",
}

EMAIL_REQUIRED_FOR = "revisit_alerts"


def _is_pro(user_id: str) -> bool:
    """Kept for when beta ends. Always irrelevant while BETA_ALL_FREE is on."""
    try:
        from .billing import is_plan_at_least
        return bool(is_plan_at_least(user_id, "pro"))
    except Exception as exc:
        log.warning("entitlements._is_pro(%s) failed open: %s", user_id, exc)
        return True  # fail open — never block on a billing fault


def has_feature(user_id: str | None, feature: str) -> bool:
    """Whether this caller can reach `feature`.

    Anonymous callers get the anonymous set. Signed-in callers get everything
    during beta. Nothing here consults a plan while the beta flag is on.
    """
    if not account_model_enabled():
        return True
    if feature in ANONYMOUS_FEATURES:
        return True
    if not user_id:
        return False
    if beta_all_free():
        return True
    return _is_pro(user_id)  # post-beta: a plan decides


def requires_account(feature: str) -> bool:
    return feature not in ANONYMOUS_FEATURES


def feature_denial(feature: str) -> dict:
    """The body served when a signed-out caller reaches an account feature.

    Says what an account is *for* rather than what is being withheld — during
    beta nothing is, and the difference matters at the moment someone is
    deciding whether to hand over an email address.
    """
    return {
        "detail": "account_required",
        "feature": feature,
        "what_it_is": ACCOUNT_FEATURES.get(feature, ""),
        "why": (
            "Dawo needs somewhere to send this when the facts change."
            if feature == EMAIL_REQUIRED_FOR
            else "This is yours, so it needs somewhere to live between visits."
        ),
        "free": True,
        "signup_url": "/signup",
    }


def conviction_positions_held(user_id: str) -> int | None:
    """Distinct symbols carrying an unresolved conviction. None if unknowable."""
    try:
        with get_engine().connect() as conn:
            row = conn.execute(
                text(
                    "SELECT COUNT(DISTINCT symbol) FROM examined_conviction "
                    "WHERE user_id = :uid AND resolved_outcome IS NULL"
                ),
                {"uid": user_id},
            ).fetchone()
        return int(row[0]) if row and row[0] is not None else 0
    except Exception as exc:
        log.warning("conviction_positions_held(%s) failed: %s", user_id, exc)
        return None


def conviction_capacity(user_id: str) -> dict:
    """Unlimited during beta. Reported anyway so the UI has one shape to render."""
    return {
        "ok": True,
        "capacity": None,          # None = unlimited
        "held": conviction_positions_held(user_id),
        "remaining": None,
        "at_capacity": False,
        "beta": beta_all_free(),
    }


def can_author_conviction(user_id: str, symbol: str) -> dict:
    """Always allowed for a signed-in user. Writing down what you believe is
    never the thing that costs — gate it and the record stops being built."""
    return {"allowed": True, **conviction_capacity(user_id)}


def summary(user_id: str | None) -> dict:
    """Everything the frontend needs to describe the line, in one call."""
    signed_in = bool(user_id)
    return {
        "ok": True,
        "model": "beta_account_seam",
        "everything_free": beta_all_free(),
        "authenticated": signed_in,
        "anonymous_features": sorted(ANONYMOUS_FEATURES),
        "account_features": sorted(ACCOUNT_FEATURES),
        "email_required_for": EMAIL_REQUIRED_FOR,
        "available": {
            f: has_feature(user_id, f)
            for f in sorted({*ANONYMOUS_FEATURES, *ACCOUNT_FEATURES})
        },
        "conviction": conviction_capacity(user_id) if signed_in else None,
    }
