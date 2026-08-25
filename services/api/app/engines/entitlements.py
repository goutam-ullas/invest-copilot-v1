"""What a user is entitled to, under the pricing model the proposal describes.

The old model charges by **frequency**: three chats and one research call a day
on the free tier, everything deep behind `require_plan("pro")`. That has two
problems. It rate-limits the exact act the north star counts — a conviction
someone authored — and it puts the paywall around stock research, which is the
part a general-purpose model most nearly approximates, while leaving the
transition path (tax-aware routes, Section 104, wash sales, FX) ungated.

The new model charges by **breadth of the kept record**:

    thinking is free, remembering is paid

* Anyone, with no account, can compute anything — the lab already serves
  eighteen endpoints anonymously.
* A free account keeps what it makes and carries a small number of positions
  under authored conviction, at full research depth, with no daily cap.
* Paying widens the record (every position, full history, continuous sync) and
  unlocks the work with no free substitute: the transition path, the policy
  statement, and exports.

Everything here is gated on `PRICING_V2_ENABLED`, which defaults **off**. With
the flag off every function returns the answer the old model would have given,
so importing this module changes nothing until the flag is set.

Two rules this module will not break, because breaking either one destroys the
thing being sold:

1. **Authoring a conviction is never charged for.** Capacity limits how many
   positions you may carry, never whether you may write one down. A user at
   capacity can still update, resolve, or revisit every record they already
   have — being over the line must not lock someone out of their own file.
2. **A billing failure never blocks a user.** Every function fails open, the
   same way `require_plan` does.
"""
from __future__ import annotations

import logging
import os

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)


def _flag(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


def pricing_v2_enabled() -> bool:
    """Read at call time, not import time, so tests and ops can flip it."""
    return _flag("PRICING_V2_ENABLED", "0")


# How many distinct positions a free account may carry under an open conviction.
#
# This number is the whole economic model and it cannot be reasoned to: too
# generous and nobody ever needs to pay, too tight and the record never
# compounds far enough to be worth paying for. It is deliberately an env var so
# it can be moved once there is a distribution of real usage to set it from.
FREE_CONVICTION_POSITIONS = int(os.getenv("FREE_CONVICTION_POSITIONS", "5"))

# Features that move behind the paywall under v2. Named rather than inferred,
# so that reading this list tells you what is being sold.
PAID_FEATURES = {
    "transition_path": "Routes out of a position with the tax attached to each.",
    "policy_statement": "A versioned investment policy statement.",
    "portfolio_tax": "Portfolio-level tax intelligence — lots, harvesting, CGT.",
    "exports": "Memo, model and comparison exports.",
    "broker_sync": "Continuous broker sync rather than a CSV you re-upload.",
    "conviction_history": "The full history of the record, not just what is open.",
}

# Deliberately NOT paid: the shelf. Keeping a mix you built is the reward for
# making an account — it is the whole content of the "keep this" moment that
# replaces the signup wall. Charging for it would put a paywall exactly where
# the flow asks someone to commit, which is the pattern this model exists to
# get rid of.


def _is_pro(user_id: str) -> bool:
    try:
        from .billing import is_plan_at_least
        return bool(is_plan_at_least(user_id, "pro"))
    except Exception as exc:
        log.warning("entitlements._is_pro(%s) failed open: %s", user_id, exc)
        return True  # fail open — never block on a billing fault


def conviction_positions_held(user_id: str) -> int | None:
    """Distinct symbols carrying an unresolved conviction. None if unknowable.

    Unresolved is the right denominator: a conviction that has already played
    out is history, and charging someone for the size of their past would make
    the record a liability rather than an asset.
    """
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
    """How much room is left in the free record.

    Always returns a dict; `capacity` of None means unlimited.
    """
    if not pricing_v2_enabled():
        return {"ok": True, "v2": False, "capacity": None, "held": None,
                "remaining": None, "at_capacity": False, "tier": "unknown"}

    if _is_pro(user_id):
        return {"ok": True, "v2": True, "capacity": None, "held": conviction_positions_held(user_id),
                "remaining": None, "at_capacity": False, "tier": "pro"}

    held = conviction_positions_held(user_id)
    if held is None:
        # Cannot count, so cannot refuse. Fail open.
        return {"ok": True, "v2": True, "capacity": FREE_CONVICTION_POSITIONS,
                "held": None, "remaining": None, "at_capacity": False, "tier": "free"}

    return {
        "ok": True, "v2": True, "tier": "free",
        "capacity": FREE_CONVICTION_POSITIONS,
        "held": held,
        "remaining": max(0, FREE_CONVICTION_POSITIONS - held),
        "at_capacity": held >= FREE_CONVICTION_POSITIONS,
    }


def can_author_conviction(user_id: str, symbol: str) -> dict:
    """Whether `symbol` may be brought under conviction.

    A symbol already in the record is always allowed — capacity governs how many
    positions you carry, never whether you may revise your own view of one you
    already hold. That distinction is the difference between a limit and a
    hostage.
    """
    state = conviction_capacity(user_id)
    if not state["at_capacity"]:
        return {"allowed": True, **state}

    try:
        with get_engine().connect() as conn:
            existing = conn.execute(
                text(
                    "SELECT 1 FROM examined_conviction "
                    "WHERE user_id = :uid AND symbol = :sym "
                    "AND resolved_outcome IS NULL LIMIT 1"
                ),
                {"uid": user_id, "sym": (symbol or "").upper()},
            ).fetchone()
        if existing:
            return {"allowed": True, "already_held": True, **state}
    except Exception as exc:
        log.warning("can_author_conviction(%s,%s) failed open: %s", user_id, symbol, exc)
        return {"allowed": True, **state}

    return {
        "allowed": False,
        "reason": "conviction_capacity_reached",
        # Phrased as what is true rather than as a pitch: the record is full,
        # the existing ones keep working, and widening it is what costs.
        "detail": (
            f"You're carrying {state['held']} positions under an open conviction, "
            f"which is what a free account keeps. Every one of them still works — "
            f"you can revisit, update and resolve them. Carrying more than "
            f"{state['capacity']} at once is part of the paid plan."
        ),
        **state,
    }


def has_feature(user_id: str | None, feature: str) -> bool:
    """Whether a user can reach a feature that v2 moves behind the paywall.

    With the flag off this is True for everyone, which is today's behaviour —
    these surfaces are currently ungated.
    """
    if not pricing_v2_enabled():
        return True
    if not user_id:
        return False
    if feature not in PAID_FEATURES:
        return True
    return _is_pro(user_id)


def feature_denial(feature: str) -> dict:
    """The body served when a paid feature is reached without a plan."""
    return {
        "detail": "upgrade_required",
        "feature": feature,
        "what_it_is": PAID_FEATURES.get(feature, ""),
        "upgrade_url": "/pricing",
    }


def summary(user_id: str | None) -> dict:
    """Everything the frontend needs to render limits honestly, in one call."""
    if not pricing_v2_enabled():
        return {"ok": True, "pricing_v2": False}
    if not user_id:
        return {
            "ok": True, "pricing_v2": True, "authenticated": False,
            "anonymous_access": "lab",
            "conviction": {"capacity": FREE_CONVICTION_POSITIONS, "held": 0},
            "paid_features": sorted(PAID_FEATURES),
        }
    state = conviction_capacity(user_id)
    return {
        "ok": True, "pricing_v2": True, "authenticated": True,
        "tier": state["tier"],
        "conviction": {
            "capacity": state["capacity"],
            "held": state["held"],
            "remaining": state["remaining"],
            "at_capacity": state["at_capacity"],
        },
        "paid_features": {f: has_feature(user_id, f) for f in sorted(PAID_FEATURES)},
    }
