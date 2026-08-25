"""What moved your portfolio — the whole-book answer to the per-stock one.

A symbol page already explains its own chart: here is a move, here is what
drove it, here is whether it was just the market. A portfolio chart offered a
line and nothing else, so the most common question anyone has looking at it —
*why did it do that?* — had no answer on the screen.

The decomposition is exact rather than narrative. On any day the portfolio's
return is the sum of each holding's weight yesterday times its return today,
so a move can be attributed to the names that caused it without modelling
anything. Two facts fall out of that and they are the two people actually
want:

**Which name did it.** "Down 3.2% on 12 August — NVDA alone was 2.1 points of
that" is a different and far more useful sentence than "down 3.2%".

**Whether it was you or the weather.** The same day against the benchmark
separates "the market fell and you were in it" from "the market was flat and
this was your book". The second is worth attention; the first is the single
most common reason someone does something they regret.

Three honesty properties:

The contributions must reconcile to the move. A decomposition that does not
add up to the thing it decomposes is not an approximation, it is wrong, and
the residual is reported rather than absorbed into the largest name.

A day the price data cannot cover is not a calm day. Coverage travels with
every move, and a move computed off a fraction of the book says so.

The benchmark comparison is null when the benchmark is unavailable, never
zero — "this was not the market" is a claim, and it needs the market.
"""

from __future__ import annotations

import logging
import os

from sqlalchemy import text

from ..db import get_engine
from .portfolio_performance import _fetch_positions, _fetch_price_series, _window_days

log = logging.getLogger(__name__)

ENGINE_VERSION = "portfolio_moves:v1"

# A day has to move at least this much to be worth explaining.
MIN_MOVE = float(os.getenv("PORTFOLIO_MOVE_MIN_PCT", "1.5")) / 100.0
# How many contributors to name per move.
TOP_CONTRIBUTORS = int(os.getenv("PORTFOLIO_MOVE_TOP_N", "4"))
# Below this share of the book priced, a day is reported but not explained.
MIN_COVERAGE = 0.80

BENCHMARK = os.getenv("PORTFOLIO_MOVE_BENCHMARK", "SPY").upper()


def _benchmark_returns(conn, region: str, since: str) -> dict[str, float]:
    """Day-over-day benchmark returns, keyed by date. Empty when unavailable."""
    try:
        series = _fetch_price_series(conn, [BENCHMARK], region, since).get(BENCHMARK) or {}
        dates = sorted(series)
        out: dict[str, float] = {}
        for prev, cur in zip(dates, dates[1:]):
            base = series[prev]
            if base > 0:
                out[cur] = (series[cur] - base) / base
        return out
    except Exception as exc:
        log.warning("benchmark returns unavailable: %s", exc)
        return {}


def portfolio_moves(
    user_id: str,
    account_id: str | None = None,
    region: str = "us",
    window: str = "1y",
    limit: int = 8,
) -> dict:
    """The days that moved this portfolio, and what moved them. Never raises."""
    try:
        days = _window_days(window)
        eng = get_engine()
        with eng.connect() as conn:
            positions = _fetch_positions(conn, account_id or "all", user_id)
            if not positions:
                return {"ok": False, "error": "no_positions"}
            symbols = [p["symbol"] for p in positions]
            since = conn.execute(text(
                "SELECT to_char(CURRENT_DATE - :d, 'YYYY-MM-DD')"
                if eng.dialect.name != "sqlite" else
                "SELECT date('now', :d)"
            ), {"d": days if eng.dialect.name != "sqlite" else f"-{days} days"}).scalar()
            prices = _fetch_price_series(conn, symbols, region, str(since))
            bench = _benchmark_returns(conn, region, str(since))

        qty = {p["symbol"]: p["qty"] for p in positions}
        priced = [s for s in symbols if prices.get(s)]
        if not priced:
            return {"ok": False, "error": "no_price_history"}

        # Every date any holding has a close for.
        all_dates = sorted({d for s in priced for d in prices[s]})
        if len(all_dates) < 2:
            return {"ok": False, "error": "not_enough_history"}

        def value_on(day: str) -> tuple[float, int]:
            total, n = 0.0, 0
            for s in priced:
                px = prices[s].get(day)
                if px is not None:
                    total += px * qty.get(s, 0.0)
                    n += 1
            return total, n

        moves = []
        for prev, cur in zip(all_dates, all_dates[1:]):
            prev_val, prev_n = value_on(prev)
            cur_val, cur_n = value_on(cur)
            if prev_val <= 0:
                continue
            covered = min(prev_n, cur_n) / len(priced)
            change = (cur_val - prev_val) / prev_val
            if abs(change) < MIN_MOVE:
                continue

            contributions = []
            explained = 0.0
            for s in priced:
                p0, p1 = prices[s].get(prev), prices[s].get(cur)
                if p0 is None or p1 is None or p0 <= 0:
                    continue
                weight = (p0 * qty.get(s, 0.0)) / prev_val
                contribution = weight * ((p1 - p0) / p0)
                explained += contribution
                contributions.append({
                    "symbol": s,
                    "weight": round(weight, 6),
                    "return": round((p1 - p0) / p0, 6),
                    "contribution_points": round(contribution * 100, 3),
                })
            contributions.sort(key=lambda c: -abs(c["contribution_points"]))

            same_way = sum(1 for c in contributions
                           if c["return"] and (c["return"] > 0) == (change > 0))
            b = bench.get(cur)
            moves.append({
                "date": cur,
                "change": round(change, 6),
                "change_points": round(change * 100, 2),
                "coverage": round(covered, 4),
                "explained_enough": covered >= MIN_COVERAGE,
                # A decomposition that does not add up to the thing it
                # decomposes is wrong, so the gap is reported rather than
                # quietly folded into the largest contributor.
                "residual_points": round((change - explained) * 100, 3),
                "top_contributors": contributions[:TOP_CONTRIBUTORS],
                "breadth": {
                    "moved_with": same_way,
                    "of": len(contributions),
                    "broad": bool(contributions and same_way / len(contributions) >= 0.7),
                },
                "benchmark": {
                    "symbol": BENCHMARK,
                    "change": round(b, 6) if b is not None else None,
                    "available": b is not None,
                    "excess_points": round((change - b) * 100, 2) if b is not None else None,
                    # "This was not the market" is a claim, and it needs a market.
                    "market_driven": (
                        bool(b is not None and abs(change - b) < 0.005)
                    ) if b is not None else None,
                },
            })

        moves.sort(key=lambda m: -abs(m["change"]))
        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "window": window,
            "symbols_priced": len(priced),
            "symbols_held": len(symbols),
            "moves": moves[:limit],
            "threshold_pct": round(MIN_MOVE * 100, 2),
            "basis": (
                "Each day's move split into weight-yesterday times return-today, "
                "per holding. Exact arithmetic on closing prices — nothing is "
                "modelled and nothing is inferred about why a company moved."
            ),
        }
    except Exception as exc:
        log.exception("portfolio_moves failed: %s", exc)
        return {"ok": False, "error": str(exc)}
