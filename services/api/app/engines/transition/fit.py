"""What a name would do to *you*.

A screener tells you whether a company is good. An adviser tells you whether
it is good for you, and the difference is a join this product has never made:
the analyst's verdict on one side, the user's own holdings and policy on the
other, and nothing connecting them.

The customer arrives with "everyone is talking about GLP-1" or "I read Micron
is undervalued". A two-sided read answers half of that. The half that only
Dawo can answer is:

    You already own 9% of this through your index fund.
    Buying it takes global equity to 61% — four points outside the band you
    set yourself in March.

Three properties keep this honest.

**Already owning something is the most valuable answer here.** For a portfolio
built out of index funds plus a few names, the true response to "should I buy
into AI" is frequently "you have, three ways" — and that answer is worth more
than any verdict.

**A lookthrough that could not be computed is null, not zero.** Telling
somebody their funds hold none of a company, when the constituent data simply
was not available, is a claim that may be false.

**No policy means no band.** If the user has not written a target, this says
so rather than inventing a threshold to measure them against. A band nobody
chose is not discipline, it is a number the software made up.

Nothing here is a recommendation. It is arithmetic on what someone owns, put
next to what they themselves wrote down.
"""

from __future__ import annotations

import logging

from . import ips as ips_engine
from . import path as path_engine
from . import plan as plan_engine
from . import position as position_engine

log = logging.getLogger(__name__)

ENGINE_VERSION = "transition_fit:v1"

# A holding this small is not worth a sentence about concentration.
MATERIAL_EXPOSURE = 0.005


def _active_plan(user_id: str) -> dict | None:
    listed = plan_engine.list_plans(user_id)
    if not listed.get("ok"):
        return None
    for entry in listed.get("plans") or []:
        if not entry.get("archived_at"):
            return entry
    return None


def _policy(user_id: str) -> dict:
    """The user's own target and band, or a stated absence."""
    plan = _active_plan(user_id)
    if plan is None:
        return {"has_policy": False, "reason": "no_plan"}

    loaded = plan_engine.get_plan(user_id, plan["id"])
    if not loaded.get("ok"):
        return {"has_policy": False, "reason": "plan_unreadable"}
    target = (loaded.get("plan") or {}).get("target") or {}
    weights = target.get("weights") or {}
    if not weights:
        return {"has_policy": False, "reason": "no_target", "plan_id": plan["id"]}

    band = None
    limit = None
    statement = ips_engine.get_ips(user_id, plan["id"], include_history=False)
    if statement.get("ok"):
        current = statement.get("current") or {}
        band = current.get("drift_band_pct")
        limit = current.get("single_name_limit_pct")

    return {
        "has_policy": True,
        "plan_id": plan["id"],
        "weights": {k: float(v) for k, v in weights.items()},
        "drift_band_pct": float(band) if band is not None else None,
        # No single company above this share, counting grants and look-through
        # (register item 34). None when the policy set no limit.
        "single_name_limit_pct": float(limit) if limit is not None else None,
    }


def symbol_fit(user_id: str, symbol: str, add_amount: float | None = None) -> dict:
    """What you already own of this, and what buying more would do.

    `add_amount` is in portfolio currency. Omit it to ask only the first
    question. Never raises.
    """
    try:
        symbol = (symbol or "").strip().upper()
        if not symbol:
            return {"ok": False, "error": "no_symbol"}

        snapshot = plan_engine.build_position_snapshot(user_id)
        if not snapshot.get("ok"):
            return {
                "ok": True,
                "engine_version": ENGINE_VERSION,
                "symbol": symbol,
                "has_portfolio": False,
                "note": (
                    "Nothing to compare this against yet — bring a portfolio in "
                    "and this becomes a question about your money rather than a "
                    "general one."
                ),
            }

        holdings = snapshot["holdings"]
        total = float(snapshot["total_value"])
        held = next((h for h in holdings if h["symbol"].upper() == symbol), None)
        direct = float(held["weight"]) if held else 0.0
        via_funds = position_engine._lookthrough_weight(holdings, symbol, total)
        owned = direct + (via_funds or 0.0)

        # One classification call for the symbol and the whole book together.
        # Doing it per holding inside the loop below was N enrichment round
        # trips on a page-load surface — the same mistake the pooled lookup
        # made in Phase 1, and it is just as invisible until someone with
        # sixty holdings opens it.
        classified = (path_engine.classify_holdings(
            [symbol] + [h["symbol"] for h in holdings]
        ).get("classified") or {})
        asset_class = classified.get(symbol)

        policy = _policy(user_id)
        band_breach = None
        after = None

        if add_amount and add_amount > 0:
            new_total = total + add_amount
            after = {
                "added": round(add_amount, 2),
                "direct_weight": round(
                    ((held["market_value"] if held else 0.0) + add_amount) / new_total, 6
                ),
                # Funds keep their holdings; the denominator is what moves.
                "via_funds_weight": (
                    round(via_funds * total / new_total, 6) if via_funds is not None else None
                ),
            }
            after["owned_weight"] = round(
                after["direct_weight"] + (after["via_funds_weight"] or 0.0), 6
            )

            if policy.get("has_policy") and asset_class:
                target_weight = policy["weights"].get(asset_class)
                if target_weight is not None:
                    current_class = sum(
                        h["market_value"] for h in holdings
                        if classified.get(h["symbol"]) == asset_class
                    )
                    new_class_weight = (current_class + add_amount) / new_total
                    drift = new_class_weight - float(target_weight)
                    band = policy.get("drift_band_pct")
                    band_breach = {
                        "asset_class": asset_class,
                        "target_weight": round(float(target_weight), 6),
                        "weight_after": round(new_class_weight, 6),
                        "drift_points": round(drift * 100, 2),
                        "band_points": band,
                        "outside_band": (
                            bool(band is not None and abs(drift * 100) > float(band))
                        ),
                    }

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "symbol": symbol,
            "has_portfolio": True,
            "already_owned": {
                "directly": round(direct, 6),
                "through_funds": round(via_funds, 6) if via_funds is not None else None,
                "lookthrough_available": via_funds is not None,
                "total": round(owned, 6),
                "material": owned >= MATERIAL_EXPOSURE,
            },
            "asset_class": asset_class,
            "policy": policy,
            "if_you_added": after,
            "band_breach": band_breach,
            "basis": (
                "Your own holdings, plus what the funds you hold own of the same "
                "company. Nothing here is a recommendation — it is what this name "
                "already is to you, and what more of it would be."
            ),
        }
    except Exception as exc:
        log.exception("symbol_fit failed: %s", exc)
        return {"ok": False, "error": str(exc)}
