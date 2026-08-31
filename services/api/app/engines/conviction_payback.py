"""What you said, and what has happened since.

The journaling objection was the right one: a record nobody reads back is worth
not collecting. This is the answer to it — the record is returned to the user on
the next visit, on the same page, saying what has changed about the reasons THEY
gave.

Three things it can say, in descending order of usefulness:

  1. A reason you gave is under pressure — you held because a driver would hold,
     and that driver is now on the adverse side of the case.
  2. The bar moved — the price required 31% growth a year when you wrote this
     and requires 22% now, so the same view is a different bet.
  3. Nothing material has changed, which is also worth being told.

It never says whether you were right. That is calibration, it needs an outcome,
and asserting it early is how a record stops being trusted.

Engine pattern: returns a dict, never raises.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


def latest(conn, user_id: str, symbol: str, region: str = "us") -> dict | None:
    """The user's most recent conviction on this symbol, with its context."""
    try:
        row = conn.execute(text("""
            SELECT id, stance_action, reason, revisit_condition, created_at,
                   context_json, resolved_outcome
            FROM examined_conviction
            WHERE user_id = :u AND symbol = :s AND region = :r
            ORDER BY created_at DESC LIMIT 1
        """), {"u": user_id, "s": symbol.upper(), "r": region}).fetchone()
    except Exception as e:
        log.debug("conviction_payback.latest(%s/%s) miss: %s", user_id, symbol, e)
        return None
    if not row:
        return None
    ctx = row[5]
    if isinstance(ctx, str):
        try:
            ctx = json.loads(ctx)
        except Exception:
            ctx = {}
    return {
        "id": row[0], "action": row[1], "reason": row[2],
        "revisit_condition": row[3], "created_at": str(row[4]),
        "context": ctx or {}, "resolved_outcome": row[6],
    }


def build(conn, user_id: str, symbol: str, region: str = "us") -> dict:
    """The payback block for one subject — a symbol, or "portfolio".

    Reads through the decision-record union, so the same block works at both
    altitudes: "in May you held NVDA because…" and "in May you set equity at
    60% because…" are the same shape of sentence and deserve the same surface.
    """
    try:
        if symbol.strip().lower() == "portfolio":
            from .decision_record import latest as _latest_any
            row = _latest_any(conn, user_id, "portfolio")
            if not row:
                return {"ok": False, "reason": "no_prior_conviction"}
            # A policy has no per-symbol price to compare against; what changed
            # is the drift away from the mix that was chosen, which the policy
            # engine already measures. Nothing here re-derives it.
            return {
                "ok": True,
                "symbol": "portfolio",
                "altitude": "portfolio",
                "prior": {
                    "action": row.get("call"),
                    "reason": row.get("because"),
                    "revisit_condition": row.get("revisit"),
                    "recorded_at": row.get("recorded_at"),
                },
                "then_required_cagr": None,
                "now_required_cagr": None,
                "bar_moved_pp": None,
                "reasons_under_pressure": [],
                "verdict_on_the_call": None,
            }

        prior = latest(conn, user_id, symbol, region)
        if not prior:
            return {"ok": False, "reason": "no_prior_conviction"}

        from .valuation_layer import price_symbol
        from .expectations.case_layer import case_for_symbol

        now = price_symbol(symbol, region=region, conn=conn) or {}
        case = case_for_symbol(symbol, region=region, conn=conn) or {}

        ctx = prior.get("context") or {}
        then_cagr = ctx.get("required_5y_cagr")
        now_cagr = None
        try:
            from .expectations.expectations_card import build_card
            card = build_card(symbol.strip().upper(), region=region, conn=conn) or {}
            now_cagr = (card.get("prior_point") or {}).get("implied_5y_cagr")
        except Exception:
            pass

        # Which of THEIR stated reasons is now on the adverse side.
        under_pressure = []
        reason_ids = [r for r in (ctx.get("reason_ids") or []) if isinstance(r, str)]
        if case.get("ok") and reason_ids:
            adverse = {str(d.get("name") or "").lower()
                       for d in (case.get("drivers") or [])
                       if isinstance(d, dict)
                       and str(d.get("direction") or "").lower() == "down"}
            for rid in reason_ids:
                if not rid.startswith("drv:"):
                    continue
                name = rid[4:]
                # "I disagree X will bite" is under pressure when X is now on
                # the adverse side; "X holds" is under pressure for the same
                # reason. Either way the driver turning adverse is the signal.
                if name.lower() in adverse:
                    under_pressure.append(name)

        bar_moved_pp = None
        if then_cagr is not None and now_cagr is not None:
            bar_moved_pp = round((float(now_cagr) - float(then_cagr)) * 100.0, 1)

        return {
            "ok": True,
            "symbol": symbol.upper(),
            "altitude": "holding",
            "prior": {
                "action": prior["action"],
                "reason": prior["reason"],
                "revisit_condition": prior.get("revisit_condition"),
                "recorded_at": prior["created_at"],
            },
            "then_required_cagr": then_cagr,
            "now_required_cagr": now_cagr,
            "bar_moved_pp": bar_moved_pp,
            "reasons_under_pressure": under_pressure,
            "spot": now.get("spot"),
            "then_spot": ctx.get("spot"),
            # Deliberately absent: any claim about whether they were right.
            # That needs an outcome, and asserting it early is how a record
            # stops being trusted.
            "verdict_on_the_call": None,
        }
    except Exception as e:
        log.warning("conviction_payback.build(%s/%s) failed: %s", user_id, symbol, e)
        return {"ok": False, "reason": "error", "error": str(e)}
