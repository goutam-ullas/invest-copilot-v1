"""The price-trigger gate, made live.

The gate is the most original idea in this product: a decision reached because
a price moved counts as considered only when what the user recorded is a
reasoned *hold* or *add* — never a panic trim. It is the answer to the fact
that engagement and good investing point in opposite directions, and it is
already written into the ACC accounting and the eval's ceiling brake.

It had never once fired. Both of those conditions test
`trigger_provenance = 'price'`, and nothing in the product has ever written
that value — every conviction ever recorded carries the default `'pull'`. A
guard conditioned on a value that is never set is not a weak guard, it is a
decorative one, and it had been quietly reporting that no price-driven
decisions were being made because none could be detected.

Two halves make it real.

**Detection.** Whether this name has actually moved enough, recently enough,
for a decision about it to count as price-driven. Measured from the daily
closes rather than asserted by the caller, because a client that decides its
own provenance will always decide the flattering one.

**Confrontation.** The friction is not obstruction — no dark patterns, no
hiding the sell button, nothing that would be manipulation rather than
discipline. It is being shown your own previous reasoning before you are asked
for a new decision:

    In March you wrote: "I can live through a 30% fall without selling."
    It is down 18%.

That is what the adviser's phone call actually does, and it is the one form of
friction that is entirely honest: the product is not arguing, it is quoting
the user back to themselves and asking whether the reason still holds.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ...db import get_engine

log = logging.getLogger(__name__)

ENGINE_VERSION = "transition_trigger:v1"

# How far a name has to move, over how many sessions, before a decision about
# it is treated as price-driven. Matches the event monitor's own threshold so
# the two surfaces cannot disagree about what counts as a material move.
MOVE_THRESHOLD = float(os.getenv("PRICE_TRIGGER_MOVE_PCT", "10")) / 100.0
MOVE_WINDOW_DAYS = int(os.getenv("PRICE_TRIGGER_WINDOW_DAYS", "10"))

# How old the newest close may be and still support a claim that something is
# moving *now*. Per-symbol refresh in production is uneven — one holding priced
# to yesterday, another three weeks ago — so a move measured off old closes is
# real history and a bad reason to interrupt somebody today. Past this the move
# is still reported, flagged stale, and never treated as a live trigger.
MAX_STALENESS_DAYS = int(os.getenv("PRICE_TRIGGER_MAX_STALENESS_DAYS", "7"))

PROVENANCE_PRICE = "price"
PROVENANCE_PULL = "pull"


def recent_move(symbol: str, window_days: int = MOVE_WINDOW_DAYS) -> dict | None:
    """The largest close-to-close move over the window, or None.

    Returns None when the data cannot support an answer — too few closes, no
    rows — which is different from "it has not moved" and must not be rendered
    as calm.
    """
    try:
        symbol = (symbol or "").strip().upper()
        if not symbol:
            return None
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        date_col = "DATE(ts)" if is_sqlite else "ts::date"
        # Take the last N sessions the symbol actually has, rather than
        # everything inside a wall-clock window. Filtering by date discarded
        # every holding whose refresh had fallen behind — which in production is
        # most of them — and reported "no price history" for symbols with four
        # thousand rows on file.
        with eng.connect() as conn:
            rows = conn.execute(text(
                f"SELECT {date_col} AS d, close FROM market_price_daily "
                "WHERE symbol = :s AND close IS NOT NULL AND close > 0 "
                f"ORDER BY d DESC LIMIT :lim"
            ), {"s": symbol, "lim": window_days + 1}).all()
        closes = sorted(
            ((str(r._mapping["d"])[:10], float(r._mapping["close"])) for r in rows),
            key=lambda c: c[0],
        )
        if len(closes) < 2:
            return None
        start_date, start = closes[0]
        end_date, end = closes[-1]
        if start <= 0:
            return None
        change = (end - start) / start

        age = (datetime.now(timezone.utc).date()
               - datetime.fromisoformat(end_date).date()).days
        stale = age > MAX_STALENESS_DAYS

        return {
            "symbol": symbol,
            "change": round(change, 6),
            "from_date": start_date,
            "to_date": end_date,
            "sessions": len(closes) - 1,
            "as_of_age_days": age,
            "stale": stale,
            # A move off closes nobody has refreshed in weeks is history, not a
            # reason to interrupt someone today.
            "material": bool(abs(change) >= MOVE_THRESHOLD and not stale),
            "large_but_stale": bool(abs(change) >= MOVE_THRESHOLD and stale),
            "direction": "down" if change < 0 else "up",
            "threshold": MOVE_THRESHOLD,
        }
    except Exception as exc:
        log.warning("recent_move(%s) failed: %s", symbol, exc)
        return None


def provenance_for(symbol: str) -> str:
    """What a decision recorded right now should be tagged as.

    Measured, never taken from the caller. A client that decides its own
    provenance will decide the flattering one, and the gate this feeds is only
    worth having if it cannot be talked out of firing.
    """
    move = recent_move(symbol)
    return PROVENANCE_PRICE if move and move["material"] else PROVENANCE_PULL


def _prior_convictions(user_id: str, symbol: str, limit: int = 3) -> list[dict]:
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT stance_action, conviction, reason, revisit_condition, created_at
                FROM examined_conviction
                WHERE user_id = :u AND symbol = :s
                ORDER BY created_at DESC, id DESC LIMIT :lim
            """), {"u": user_id, "s": symbol.upper(), "lim": limit}).all()
        return [{
            "action": r._mapping["stance_action"],
            "conviction": r._mapping["conviction"],
            "reason": r._mapping["reason"],
            "revisit_condition": r._mapping["revisit_condition"],
            "written_on": str(r._mapping["created_at"])[:10],
        } for r in rows]
    except Exception as exc:
        log.warning("_prior_convictions failed: %s", exc)
        return []


def price_trigger_context(user_id: str, symbol: str) -> dict:
    """What to put in front of someone before they decide about a move.

    Never raises. Returns {"ok": bool, ...}.
    """
    try:
        symbol = (symbol or "").strip().upper()
        if not symbol:
            return {"ok": False, "error": "no_symbol"}

        move = recent_move(symbol)
        prior = _prior_convictions(user_id, symbol)
        triggered = bool(move and move["material"])

        prompt = None
        if triggered and prior:
            last = prior[0]
            prompt = (
                f"On {last['written_on']} you wrote: “{last['reason']}” "
                f"{symbol} is {'down' if move['change'] < 0 else 'up'} "
                f"{abs(move['change']) * 100:.0f}% since {move['from_date']}. "
                "Does that reason still hold?"
            )
        elif triggered:
            prompt = (
                f"{symbol} is {'down' if move['change'] < 0 else 'up'} "
                f"{abs(move['change']) * 100:.0f}% since {move['from_date']}, and you "
                "have not written down what you think about it. Now — before you act "
                "— is the useful time."
            )

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "symbol": symbol,
            "move": move,
            "move_known": move is not None,
            "price_triggered": triggered,
            "provenance": PROVENANCE_PRICE if triggered else PROVENANCE_PULL,
            "prior_convictions": prior,
            "prompt": prompt,
            "gate": (
                "A decision reached because the price moved counts as considered "
                "only if it is a reasoned hold or add. A trim taken in the middle "
                "of a fall is the thing this exists to slow down, and it is not "
                "counted as one."
            ) if triggered else None,
            "basis": (
                "Measured from daily closes over the last "
                f"{MOVE_WINDOW_DAYS} sessions. Nothing here is advice — it is what "
                "you wrote, next to what happened."
            ),
        }
    except Exception as exc:
        log.exception("price_trigger_context failed: %s", exc)
        return {"ok": False, "error": str(exc)}
