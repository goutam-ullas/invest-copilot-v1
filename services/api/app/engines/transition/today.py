"""Today — the filter, not the feed.

This customer is anxious and flooded. They are already reading about GLP-1 and
Micron and somebody's IPO, somewhere else, with no structure and no idea
whether any of it touches their money. A surface that hands them more of that
is not a feature, it is the thing they came here to escape.

So the job of this screen is subtraction, and its best possible answer is
**nothing**. "Nothing that touches your money changed" is not an empty state
to be apologised for or filled with suggestions — it is the product working.
It is also, in the industry's own accounting, the most valuable thing an
adviser does: behavioural coaching is worth 100-200 basis points against 14
for rebalancing, and almost all of it is stopping somebody reacting to a
headline. A calm, specific "no" delivered daily is the software form of that.

The one property that makes this honest rather than soothing:

    **An all-clear must name what it checked.**

A screen that says "nothing needs you" because it looked at nothing has told
a lie with a reassuring face, and it is the most dangerous thing this module
could ship. So `checked` is returned alongside `all_clear`, every check
declares itself skipped when it could not run, and `all_clear` is false
whenever nothing was actually examined.
"""

from __future__ import annotations

import logging

from . import fit as fit_engine
from . import plan as plan_engine
from . import position as position_engine

log = logging.getLogger(__name__)

ENGINE_VERSION = "transition_today:v1"

# Drift smaller than this is arithmetic noise, not a change worth a sentence.
NOISE_POINTS = 0.25


def _drift_check(user_id: str) -> dict:
    """Has the mix moved outside the band the user themselves wrote?"""
    policy = fit_engine._policy(user_id)
    if not policy.get("has_policy"):
        return {
            "name": "policy_drift",
            "ran": False,
            "reason": policy.get("reason") or "no_policy",
            "detail": "No target written yet, so there is nothing to drift from.",
        }

    seeded = position_engine.seed_weights(user_id)
    if not seeded.get("ok"):
        return {
            "name": "policy_drift", "ran": False, "reason": seeded.get("error"),
            "detail": "Your current mix could not be read, so drift is unknown.",
        }

    band = policy.get("drift_band_pct")
    target = policy["weights"]
    current = seeded["weights"]

    rows = []
    for asset_class in sorted(set(target) | set(current)):
        want = float(target.get(asset_class, 0.0))
        have = float(current.get(asset_class, 0.0))
        points = round((have - want) * 100, 2)
        if abs(points) < NOISE_POINTS:
            continue
        rows.append({
            "asset_class": asset_class,
            "target_weight": round(want, 6),
            "current_weight": round(have, 6),
            "drift_points": points,
            "outside_band": bool(band is not None and abs(points) > float(band)),
        })

    breaches = [r for r in rows if r["outside_band"]]
    # The single-company limit (register item 34): any name above it is a
    # breach of the policy the person wrote, whatever the classes say.
    limit_pct = policy.get("single_name_limit_pct")
    names_over = names_over_limit(user_id, limit_pct) if limit_pct is not None else []
    clear = not breaches and not names_over
    return {
        "name": "policy_drift",
        "ran": True,
        "band_points": band,
        "band_known": band is not None,
        "drift": sorted(rows, key=lambda r: -abs(r["drift_points"])),
        "breaches": breaches,
        "single_name_limit_pct": limit_pct,
        "names_over_limit": names_over,
        "clear": clear,
        "detail": (
            "Your mix is inside the band you set" + (", and no company is above your limit." if limit_pct is not None else ".")
            if band is not None and clear else
            "Drift measured, but you have not set a band — so whether it is too "
            "far is your call, not a calculation."
            if band is None and not names_over else
            "; ".join(filter(None, [
                f"{len(breaches)} sleeve{'s' if len(breaches) != 1 else ''} outside your band" if breaches else None,
                (", ".join(f"{n['symbol']} at {n['weight'] * 100:.0f}%" for n in names_over)
                 + f" above your {float(limit_pct):.0f}% limit") if names_over else None,
            ])) + "."
        ),
    }


def names_over_limit(user_id: str, limit_pct: float) -> list[dict]:
    """Single companies above the policy's limit, by direct weight. Funds are
    never a single name. Never raises; empty when the book cannot be read."""
    try:
        from . import plan as plan_engine
        snapshot = plan_engine.build_position_snapshot(user_id)
        if not snapshot.get("ok"):
            return []
        holdings = snapshot["holdings"]
        pooled = position_engine._pooled_lookup([h["symbol"] for h in holdings[:15]])
        limit = float(limit_pct) / 100.0
        return [
            {"symbol": h["symbol"], "weight": round(float(h["weight"]), 6), "limit": limit}
            for h in holdings[:15]
            if h["symbol"] not in pooled and float(h["weight"]) > limit + 0.005
        ]
    except Exception as exc:
        log.warning("names_over_limit: %s", exc)
        return []


def _decision_check(user_id: str, region: str = "us") -> dict:
    """Held positions with no recorded view, and views that may have expired."""
    try:
        from ..examined_conviction import open_questions
        opened = open_questions(user_id, region=region)
        if not opened.get("ok"):
            return {"name": "open_decisions", "ran": False,
                    "reason": opened.get("error") or "unavailable",
                    "detail": "Your decision record could not be read."}
        # The key is `open`. Guessing at `questions`/`open_questions` would have
        # returned an empty list forever — and an empty list here reads as "every
        # holding has a view you wrote", which is the failure mode this whole
        # module exists to avoid: a confident all-clear that checked nothing.
        items = opened.get("open") or []
        return {
            "name": "open_decisions",
            "ran": True,
            "count": len(items),
            "symbols": [i.get("symbol") for i in items][:12],
            "clear": not items,
            "detail": (
                "Every holding has a view you wrote."
                if not items else
                f"{len(items)} holding{'s' if len(items) != 1 else ''} you have not "
                "recorded a view on."
            ),
        }
    except Exception as exc:
        log.warning("_decision_check failed: %s", exc)
        return {"name": "open_decisions", "ran": False, "reason": str(exc),
                "detail": "Your decision record could not be read."}


def daily_check(user_id: str, region: str = "us") -> dict:
    """What actually touches this person's money today. Never raises."""
    try:
        snapshot = plan_engine.build_position_snapshot(user_id)
        if not snapshot.get("ok"):
            return {
                "ok": True,
                "engine_version": ENGINE_VERSION,
                "has_portfolio": False,
                "all_clear": False,
                "checked": [],
                "headline": "Bring a portfolio in and this becomes about your money.",
            }

        checks = [_drift_check(user_id), _decision_check(user_id, region=region)]
        ran = [c for c in checks if c.get("ran")]
        unclear = [c for c in ran if not c.get("clear")]

        # An all-clear that examined nothing is the most dangerous output this
        # module could produce, so it requires at least one check to have run.
        all_clear = bool(ran) and not unclear

        if not ran:
            headline = "Nothing could be checked yet — set a target to give this something to watch."
        elif all_clear:
            headline = "Nothing that touches your money changed."
        else:
            headline = unclear[0]["detail"]

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "has_portfolio": True,
            "all_clear": all_clear,
            "headline": headline,
            # What was actually looked at. An all-clear is only worth anything
            # next to the list of things it covers.
            "checked": [
                {"name": c["name"], "ran": bool(c.get("ran")), "detail": c.get("detail")}
                for c in checks
            ],
            "checks": {c["name"]: c for c in checks},
            "basis": (
                "Scoped to what you hold and what you wrote down. Market news that "
                "does not touch either is not on this screen."
            ),
        }
    except Exception as exc:
        log.exception("daily_check failed: %s", exc)
        return {"ok": False, "error": str(exc)}
