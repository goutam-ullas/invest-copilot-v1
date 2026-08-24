"""Historical FX, for taxing a foreign holding rather than merely valuing one.

`app/data/fx_rates.py` answers "what is this worth today". That is a different
question from "what gain did this disposal realise in my tax currency", which
needs two rates — one on the day the shares were bought, one on the day they
are sold — and the gap between them is itself taxable. A position can be flat
in its own currency and still owe tax; it can also be up and owe nothing.

Design notes:

* **Nearest prior trading day, bounded.** Markets close; a Saturday purchase
  has no Saturday rate. Walking back to the last quoted day is right. Walking
  back indefinitely is not, so the walk stops after `MAX_BACKFILL_DAYS` and the
  caller is told the rate is unavailable rather than handed a stale one.
* **No silent 1.0.** A missing rate returns None. The one thing this module
  must never do is let an unconverted number pass as a converted one.
* **Inversion is exact, cross-rates are derived.** GBP→USD inverts USD→GBP
  without loss. GBP→EUR goes through USD, which is how the market quotes it
  anyway.
"""
from __future__ import annotations

import logging
import os
from datetime import date, timedelta

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

FMP_BASE = "https://financialmodelingprep.com/stable/historical-price-eod/full"

# How far back a lookup may walk to find a quoted day. A long weekend plus a
# public holiday is four days; ten covers every closure without letting a
# genuinely missing series answer with a rate from a different month.
MAX_BACKFILL_DAYS = int(os.getenv("FX_HISTORY_MAX_BACKFILL_DAYS", "10"))

PIVOT = "USD"


def _pair(base: str, quote: str) -> str:
    return f"{base.upper()}{quote.upper()}"


def _stored_rate(conn, pair: str, on: date) -> float | None:
    row = conn.execute(
        text(
            "SELECT rate FROM fx_rates_daily WHERE pair = :p "
            "AND as_of <= :d AND as_of >= :floor "
            "ORDER BY as_of DESC LIMIT 1"
        ),
        {"p": pair, "d": on, "floor": on - timedelta(days=MAX_BACKFILL_DAYS)},
    ).fetchone()
    return float(row[0]) if row else None


def _direct(conn, base: str, quote: str, on: date) -> float | None:
    """A rate for base→quote, using the inverse quote if that is what is stored."""
    if base.upper() == quote.upper():
        return 1.0
    hit = _stored_rate(conn, _pair(base, quote), on)
    if hit is not None:
        return hit
    inverse = _stored_rate(conn, _pair(quote, base), on)
    if inverse is not None and inverse != 0:
        return 1.0 / inverse
    return None


def rate_on(base: str, quote: str, on: date) -> float | None:
    """base→quote on `on`, or None. Never guesses, never returns 1.0 as a fallback."""
    if not base or not quote:
        return None
    base, quote = base.upper(), quote.upper()
    if base == quote:
        return 1.0
    try:
        with get_engine().connect() as conn:
            direct = _direct(conn, base, quote, on)
            if direct is not None:
                return direct
            # Cross through the dollar, which is where the liquidity is.
            if PIVOT not in (base, quote):
                left = _direct(conn, base, PIVOT, on)
                right = _direct(conn, PIVOT, quote, on)
                if left is not None and right is not None:
                    return left * right
    except Exception as exc:
        log.warning("fx_history.rate_on(%s,%s,%s) failed: %s", base, quote, on, exc)
    return None


def _fetch_fmp(pair: str, start: date, end: date) -> list[tuple[date, float]]:
    import json
    import urllib.request

    from ..core.config import settings

    key = settings.FMP_API_KEY
    if not key:
        return []
    url = (
        f"{FMP_BASE}?symbol={pair}&from={start.isoformat()}"
        f"&to={end.isoformat()}&apikey={key}"
    )
    with urllib.request.urlopen(url, timeout=45) as resp:
        payload = json.load(resp)
    rows = payload.get("historical") if isinstance(payload, dict) else payload
    out = []
    for entry in rows or []:
        try:
            close = float(entry["close"])
            if close > 0:
                out.append((date.fromisoformat(entry["date"][:10]), close))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def ensure_pair(base: str, quote: str, start: date, end: date | None = None) -> dict:
    """Load base→quote history covering [start, end] if it is not already there.

    Idempotent. Returns {"ok": bool, ...} and never raises.
    """
    base, quote = base.upper(), quote.upper()
    if base == quote:
        return {"ok": True, "skipped": True, "reason": "same_currency"}
    end = end or date.today()
    pair = _pair(base, quote)
    try:
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        with eng.connect() as conn:
            covered = conn.execute(
                text(
                    "SELECT MIN(as_of), MAX(as_of) FROM fx_rates_daily WHERE pair = :p"
                ),
                {"p": pair},
            ).fetchone()
        # A range check, not a completeness check: it asks whether the stored
        # span brackets what is needed, not whether every day inside it is
        # present. That is right for contiguous vendor data — the writer below
        # commits once, so a crash leaves nothing rather than a hole — and it
        # is why a lookup still walks back for weekends instead of trusting
        # that every date has a row.
        have_from, have_to = (covered or (None, None))
        if have_from and have_to:
            have_from = have_from if isinstance(have_from, date) else date.fromisoformat(str(have_from)[:10])
            have_to = have_to if isinstance(have_to, date) else date.fromisoformat(str(have_to)[:10])
            if have_from <= start and have_to >= end - timedelta(days=MAX_BACKFILL_DAYS):
                return {"ok": True, "skipped": True, "reason": "already_covered"}

        rows = _fetch_fmp(pair, start - timedelta(days=MAX_BACKFILL_DAYS), end)
        if not rows:
            return {"ok": False, "error": "no_data_from_source", "pair": pair}

        sql = (
            "INSERT OR REPLACE INTO fx_rates_daily (pair, as_of, rate, source) "
            "VALUES (:p, :d, :r, 'fmp')"
            if is_sqlite else
            "INSERT INTO fx_rates_daily (pair, as_of, rate, source) "
            "VALUES (:p, :d, :r, 'fmp') "
            "ON CONFLICT (pair, as_of) DO UPDATE SET rate = EXCLUDED.rate"
        )
        with eng.connect() as conn:
            for as_of, rate in rows:
                conn.execute(text(sql), {"p": pair, "d": as_of, "r": rate})
            conn.commit()
        return {"ok": True, "pair": pair, "rows": len(rows)}
    except Exception as exc:
        log.warning("fx_history.ensure_pair(%s) failed: %s", pair, exc)
        return {"ok": False, "error": str(exc), "pair": pair}
