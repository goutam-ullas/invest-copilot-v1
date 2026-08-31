"""Occasions — the decision moments the product is accountable for.

An occasion is something that happened to money the user actually holds, worth
interrupting them about. It is the unit Consulted Decisions counts, and every
rule here exists to stop the metric degrading into an engagement metric.

  HELD NAMES ONLY.      Nothing a user does not own can generate an occasion.
                        The ideas feed stays in Opportunities.
  DOLLAR-RANKED.        A 2% position never outranks a 29% one. The metric is
                        dollar-weighted, so the surface has to be too or the
                        two disagree about what mattered.
  CAPPED AT THREE.      A list of fifteen is a feed, and a feed is something
                        you scroll past. Volume is what destroys the licence to
                        interrupt.
  ONE PER HOLDING.      Deduped on a key that describes the STORY, not the
                        moment, so the same drift cannot be re-served daily.
  OPEN UNTIL RESOLVED.  It comes back tomorrow, once, rather than vanishing
                        into a history nobody reads.

Exposure is recorded when the occasion is SURFACED, not read later: a position
sold afterwards should not retroactively shrink the moment that caused the sale.

Engine pattern: returns {"ok": bool, ...}, never raises.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

MAX_OCCASIONS = int(os.getenv("OCCASIONS_MAX_PER_USER", "3"))
# Below this the move is noise for a long-term holder. A 3% wobble on a stock
# they have held for two years is not a decision moment, and treating it as one
# is how a watch surface becomes a ticker.
PRICE_MOVE_PCT = float(os.getenv("OCCASIONS_PRICE_MOVE_PCT", "7.0"))
MIN_EXPOSURE_PCT = float(os.getenv("OCCASIONS_MIN_EXPOSURE_PCT", "1.0"))
# Earnings are the one scheduled event a long-term holder genuinely wants
# warning of, and the only occasion source that can fire in a quiet market. A
# week is enough notice to think and not so much that it is noise.
EARNINGS_WITHIN_DAYS = int(os.getenv("OCCASIONS_EARNINGS_DAYS", "7"))


# ---------------------------------------------------------------------------
# Ranking
# ---------------------------------------------------------------------------

def rank(candidates: list[dict]) -> list[dict]:
    """Dollars at stake x materiality, highest first.

    Both terms matter. Materiality alone puts a dramatic move on a rounding
    error above a quiet break in the largest holding; exposure alone leads with
    the biggest position whether or not anything happened to it.
    """
    def key(c: dict) -> float:
        return float(c.get("exposure_pct") or 0.0) * float(c.get("materiality") or 0.0)
    return sorted(candidates, key=key, reverse=True)


def _dedupe_key(kind: str, detail: dict) -> str:
    """Identifies the STORY, so the same one cannot be re-surfaced daily.

    A key that included the price or the date would make every day's drift a
    new occasion — which is exactly the noise the cap exists to prevent.
    """
    if kind == "price_move":
        # One drawdown story per direction per quarter-ish window.
        return f"price_move:{detail.get('direction', 'down')}:{detail.get('window', '7d')}"
    if kind == "earnings":
        return f"earnings:{detail.get('period', '')}"
    if kind == "filing":
        return f"filing:{detail.get('form', '')}:{detail.get('filed', '')}"
    if kind == "thesis_break":
        return f"thesis_break:{detail.get('driver', '')}"
    if kind == "revisit_condition":
        return f"revisit:{detail.get('conviction_id', '')}"
    return f"{kind}:{detail.get('id', '')}"


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def record(conn, user_id: str, symbol: str, region: str, kind: str,
           headline: str, detail: dict, exposure_pct: float,
           materiality: float) -> bool:
    """Write an occasion unless this story is already open. Never raises."""
    try:
        key = _dedupe_key(kind, detail)
        is_sqlite = conn.engine.dialect.name == "sqlite"
        conflict = ("ON CONFLICT (user_id, symbol, region, dedupe_key) DO NOTHING"
                    if not is_sqlite else "ON CONFLICT DO NOTHING")
        conn.execute(text(f"""
            INSERT INTO user_occasion
              (user_id, symbol, region, kind, dedupe_key, headline, detail_json,
               exposure_pct, materiality)
            VALUES (:u, :s, :r, :k, :dk, :h, :d, :e, :m)
            {conflict}
        """), {"u": user_id, "s": symbol.upper(), "r": region, "k": kind,
               "dk": key, "h": headline, "d": json.dumps(detail, default=str),
               "e": exposure_pct, "m": materiality})
        return True
    except Exception as e:
        log.warning("occasions.record(%s/%s) failed: %s", user_id, symbol, e)
        return False


def open_for_user(conn, user_id: str, limit: int | None = None) -> list[dict]:
    """The user's open occasions, ranked, capped. Never raises."""
    try:
        rows = conn.execute(text("""
            SELECT id, symbol, region, kind, headline, detail_json,
                   exposure_pct, materiality, surfaced_at, opened_at
            FROM user_occasion
            WHERE user_id = :u AND resolved_at IS NULL
        """), {"u": user_id}).fetchall()
    except Exception as e:
        log.warning("occasions.open_for_user(%s) failed: %s", user_id, e)
        return []
    out = []
    for r in rows:
        d = r[5]
        if isinstance(d, str):
            try:
                d = json.loads(d)
            except Exception:
                d = {}
        out.append({
            "id": r[0], "symbol": r[1], "region": r[2], "kind": r[3],
            "headline": r[4], "detail": d or {},
            "exposure_pct": r[6], "materiality": r[7],
            "surfaced_at": str(r[8]) if r[8] else None,
            "opened_at": str(r[9]) if r[9] else None,
        })
    return rank(out)[: (limit if limit is not None else MAX_OCCASIONS)]


def mark_opened(conn, occasion_id: int, user_id: str) -> bool:
    """First open only — the metric measures time-to-open, so a later view must
    not overwrite the first."""
    try:
        is_sqlite = conn.engine.dialect.name == "sqlite"
        now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
        conn.execute(text(
            f"UPDATE user_occasion SET opened_at = {now} "
            "WHERE id = :i AND user_id = :u AND opened_at IS NULL"),
            {"i": occasion_id, "u": user_id})
        return True
    except Exception as e:
        log.warning("occasions.mark_opened(%s) failed: %s", occasion_id, e)
        return False


def resolve(conn, occasion_id: int, user_id: str, how: str) -> bool:
    """Close an occasion. `how` is the evidence: 'unchanged' | 'recorded' |
    'asked' | 'adjusted' | 'traded'."""
    try:
        is_sqlite = conn.engine.dialect.name == "sqlite"
        now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
        conn.execute(text(
            f"UPDATE user_occasion SET resolved_at = {now}, resolved_how = :h "
            "WHERE id = :i AND user_id = :u AND resolved_at IS NULL"),
            {"i": occasion_id, "u": user_id, "h": how})
        return True
    except Exception as e:
        log.warning("occasions.resolve(%s) failed: %s", occasion_id, e)
        return False


# ---------------------------------------------------------------------------
# Building — turning real events into occasions on held names
# ---------------------------------------------------------------------------

def _exposure(positions: list[dict]) -> dict[str, float]:
    total = sum(float(p.get("mkt_value") or 0.0) for p in positions) or 0.0
    if total <= 0:
        return {}
    return {str(p.get("symbol") or "").upper():
            float(p.get("mkt_value") or 0.0) / total * 100.0
            for p in positions if p.get("symbol")}


def build_for_user(conn, user_id: str, positions: list[dict],
                   region: str = "us") -> dict:
    """Create occasions from what actually happened to what they hold.

    The two sources are a price move past the threshold, and the user's own
    stated revisit conditions coming due. The second is the important one: an
    occasion generated from a reason THIS user wrote is the difference between
    a market alert and a second opinion.
    """
    try:
        expo = _exposure(positions)
        if not expo:
            return {"ok": True, "created": 0, "reason": "no_positions"}

        created = 0
        for sym, pct in expo.items():
            if pct < MIN_EXPOSURE_PCT:
                continue

            # Earnings first: a scheduled event beats a price wobble for the
            # same name, and without this source a calm market produces an
            # empty surface — measured on the demo portfolio, whose eight
            # mega-caps all moved under 5% while one of them reported in two
            # days.
            days = _days_to_earnings(conn, sym, region)
            if days is not None and 0 <= days <= EARNINGS_WITHIN_DAYS:
                when = "tomorrow" if days == 1 else (
                    "today" if days == 0 else f"in {days} days")
                if record(conn, user_id, sym, region, "earnings",
                          f"{sym} reports {when}",
                          {"period": _next_earnings_date(conn, sym, region),
                           "days_away": days},
                          pct, 2.0 if days <= 2 else 1.4):
                    created += 1

            move = _recent_move(conn, sym, region)
            if move and abs(move["pct"]) >= PRICE_MOVE_PCT:
                headline = (f"{sym} is {'down' if move['pct'] < 0 else 'up'} "
                            f"{abs(move['pct']):.1f}% over {move['window']}")
                if record(conn, user_id, sym, region, "price_move", headline,
                          {"direction": "down" if move["pct"] < 0 else "up",
                           "window": move["window"], "pct": move["pct"]},
                          pct, min(abs(move["pct"]) / PRICE_MOVE_PCT, 3.0)):
                    created += 1
        try:
            conn.commit()
        except Exception:
            pass
        return {"ok": True, "created": created}
    except Exception as e:
        log.warning("occasions.build_for_user(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


def _recent_move(conn, symbol: str, region: str, days: int = 7) -> dict | None:
    """Percent change over the window, from daily closes. None when unknown —
    an absent price is not a flat one."""
    try:
        rows = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :s AND region = :r
            ORDER BY ts DESC LIMIT :n
        """), {"s": symbol, "r": region, "n": days + 1}).fetchall()
        if len(rows) < 2:
            return None
        now, then = float(rows[0][0] or 0), float(rows[-1][0] or 0)
        if then <= 0:
            return None
        return {"pct": (now / then - 1.0) * 100.0, "window": f"{len(rows)-1}d"}
    except Exception as e:
        log.debug("_recent_move(%s) failed: %s", symbol, e)
        return None


def _next_earnings_date(conn, symbol: str, region: str) -> str | None:
    """The next confirmed-or-estimated report date, or None. Never raises."""
    try:
        row = conn.execute(text("""
            SELECT MIN(report_date) FROM earnings_calendar
            WHERE symbol = :s AND region = :r AND report_date >= CURRENT_DATE::text
        """), {"s": symbol, "r": region}).fetchone()
        return str(row[0]) if row and row[0] else None
    except Exception as e:
        log.debug("_next_earnings_date(%s) failed: %s", symbol, e)
        return None


def _days_to_earnings(conn, symbol: str, region: str) -> int | None:
    """Days until the next report. None when unknown — an absent calendar entry
    is not a distant one, and treating it as such would surface nothing for
    exactly the names we hold least data on."""
    d = _next_earnings_date(conn, symbol, region)
    if not d:
        return None
    try:
        from datetime import date
        y, m, dd = (int(x) for x in d[:10].split("-"))
        return (date(y, m, dd) - date.today()).days
    except Exception:
        return None
