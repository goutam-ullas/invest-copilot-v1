"""Dated position snapshots, and the trades you can read out of them.

We sync current positions and keep no history, so a trade is invisible: the user
sells half a holding and nothing in the database ever knew it happened. That
makes the sharpest reliance signal we have — did they check with us before they
acted — unmeasurable, and it is the only signal on the list that costs the user
nothing at all.

Snapshot on each sync, diff consecutive snapshots, and a trade falls out. This
is deliberately inference rather than a broker activity feed: it needs no new
integration, works for CSV portfolios as well as connected ones, and cannot
break when a broker changes its activity schema.

WHAT IT WILL AND WILL NOT SEE. A quantity change between two snapshots is a
trade. A change in market value alone is the market, not the user, and is
ignored — reading price drift as trading would make every holding look traded
every day. A buy and an equal sell between two snapshots nets to nothing and is
invisible; that is an accepted limit, not a bug to paper over.

Engine pattern: returns dicts, never raises.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

# Quantities are floats and brokers round. Anything under this is noise —
# fractional-share dividend reinvestment, not a decision.
QTY_EPSILON = 1e-6
MIN_TRADE_FRACTION = 0.01          # 1% of the position


def snapshot(conn, user_id: str, positions: list[dict],
             on_date: str | None = None, region: str = "us") -> dict:
    """Record today's positions. Idempotent per (user, symbol, date)."""
    try:
        day = on_date or date.today().isoformat()
        total = sum(float(p.get("mkt_value") or 0.0) for p in positions) or 0.0
        is_sqlite = conn.engine.dialect.name == "sqlite"
        conflict = ("ON CONFLICT (user_id, symbol, region, snapshot_date) DO UPDATE "
                    "SET qty = EXCLUDED.qty, mkt_value = EXCLUDED.mkt_value, "
                    "portfolio_value = EXCLUDED.portfolio_value"
                    if not is_sqlite else
                    "ON CONFLICT (user_id, symbol, region, snapshot_date) DO UPDATE "
                    "SET qty = excluded.qty, mkt_value = excluded.mkt_value, "
                    "portfolio_value = excluded.portfolio_value")
        n = 0
        for p in positions:
            sym = str(p.get("symbol") or "").strip().upper()
            if not sym:
                continue
            conn.execute(text(f"""
                INSERT INTO portfolio_position_snapshot
                  (user_id, symbol, region, snapshot_date, qty, mkt_value, portfolio_value)
                VALUES (:u, :s, :r, :d, :q, :v, :t)
                {conflict}
            """), {"u": user_id, "s": sym, "r": region, "d": day,
                   "q": float(p.get("qty") or 0.0),
                   "v": float(p.get("mkt_value") or 0.0), "t": total})
            n += 1
        return {"ok": True, "rows": n, "date": day, "portfolio_value": total}
    except Exception as e:
        log.warning("position_history.snapshot(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


def detect_trades(conn, user_id: str, region: str = "us",
                  lookback_days: int = 30) -> list[dict]:
    """Quantity changes between the two most recent snapshots for each symbol.

    Returns one row per symbol that moved, with direction and size. A position
    that appears is a buy; one that disappears is an exit.
    """
    try:
        rows = conn.execute(text("""
            SELECT symbol, snapshot_date, qty, mkt_value, portfolio_value
            FROM portfolio_position_snapshot
            WHERE user_id = :u AND region = :r
            ORDER BY symbol, snapshot_date DESC
        """), {"u": user_id, "r": region}).fetchall()
    except Exception as e:
        log.warning("position_history.detect_trades(%s) failed: %s", user_id, e)
        return []

    by_symbol: dict[str, list] = {}
    for r in rows:
        by_symbol.setdefault(r[0], []).append(r)

    out = []
    for sym, hist in by_symbol.items():
        if len(hist) < 2:
            continue
        now_row, prev_row = hist[0], hist[1]
        q_now = float(now_row[2] or 0.0)
        q_prev = float(prev_row[2] or 0.0)
        delta = q_now - q_prev
        if abs(delta) <= QTY_EPSILON:
            continue
        # Proportional floor: a 0.3-share drift on 400 shares is a dividend
        # reinvestment, not a decision, and counting it would make every
        # holding look traded every month.
        base = max(abs(q_prev), abs(q_now))
        if base > 0 and abs(delta) / base < MIN_TRADE_FRACTION:
            continue
        if q_prev == 0:
            direction = "buy"
        elif q_now == 0:
            direction = "exit"
        elif delta > 0:
            direction = "add"
        else:
            direction = "trim"
        pv = float(now_row[4] or 0.0)
        out.append({
            "symbol": sym,
            "direction": direction,
            "qty_from": q_prev,
            "qty_to": q_now,
            "fraction": round(abs(delta) / base, 4) if base else None,
            "observed_on": str(now_row[1]),
            "previous_on": str(prev_row[1]),
            "exposure_pct": (round(float(now_row[3] or 0.0) / pv * 100.0, 2)
                             if pv else None),
        })
    return out
