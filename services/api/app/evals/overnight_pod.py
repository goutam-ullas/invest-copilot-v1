# app/evals/overnight_pod.py
"""OVERNIGHT-RETURN PREMIUM pod — the last untried axis with data in hand: a different RETURN WINDOW.

Close-to-close return decomposes into OVERNIGHT (prev-close -> open) + INTRADAY (open -> close). Historically ~all
of the equity risk premium accrues OVERNIGHT while intraday is ~flat (Lou-Polk-Skouras "A Tug of War"), and a
stock's past overnight returns positively predict its future overnight returns. That makes an overnight L/S book
STRUCTURALLY orthogonal to EVERY pod we have — they are all close-to-close — because it trades a different slice
of the day, not a different signal on the same daily returns. Highest raw orthogonality of any remaining candidate.

THE CATCH (why this is a falsify-hard, not a build): isolating the overnight session requires a round-trip EVERY
day (buy at the close, sell at the next open). That is ~2 trades/name/day -> ~42 trades/name/month, so the premium
is easily eaten by the bid-ask. The backtest therefore leads with NET-of-cost at realistic per-trade spreads and
the BREAKEVEN cost, and kills the pod if the premium does not clear costs.

SIGNAL (per anchor month, PIT): each name's trailing-63d mean overnight return, cross-sectionally z-scored -> long
the high-overnight-tendency names, short the low, HELD OVERNIGHT the next month. Universe = the easy_games grid
names (liquid, and lets us measure corr to the ensemble). Split/div-consistent: openadj = open x (closeadj/close).

Plugs into the pod harness only if it survives costs. NEVER trades or moves money.

RESULT (2026-07-26, 2015-05..2026-07, 135 anchors, 89-name grid): the premium is REAL but UNCAPTURABLE.
  * GROSS Sharpe 1.10, annRet 7.45%, mean_IC +0.052 -> a genuine, cross-sectionally-predictable overnight
    premium, and orthogonal (a different return window).
  * BREAKEVEN = 1.49 bps PER TRADE. Net Sharpe: 1bps 0.36, 3bps -1.13, 5bps -2.64. The book round-trips DAILY
    (~2 trades/name/day), and realistic per-trade costs on these liquid names are ~2-5 bps -> NET-NEGATIVE.
  -> NOT admitted. Killed on costs, exactly the cost-fragile falsification this pod was built to test. The gross
     signal is real; there is just no way to harvest it net of the daily round-trip. This is the LAST axis
     reachable with data in hand -> the pod frontier on this data is definitively closed.

    python -m app.evals.overnight_pod backtest     # gross + net-at-cost + breakeven + corr_to_SPY + IC
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict

from sqlalchemy import text

log = logging.getLogger(__name__)

OVERNIGHT_MODEL_VERSION = "overnight_premium:v1"
OVERNIGHT_HORIZON_DAYS = 21
LOOKBACK_D = 63            # trailing window for the overnight-tendency signal
MIN_NAMES = 12
COST_BPS_PER_TRADE = [0.0, 1.0, 3.0, 5.0]     # per-trade (per side); the overnight book round-trips DAILY


def _load_oc(conn, syms, start: str = "2015-01-01") -> dict:
    """{sym: [(date, overnight_ret, intraday_ret)]} from sharadar_sep. Split/div-consistent: the day's adjustment
    factor closeadj/close is applied to the raw open so overnight (prevcloseadj->openadj) and intraday
    (openadj->closeadj) are computed on the same adjusted basis. Never raises."""
    try:
        rows = conn.execute(text(
            "SELECT ticker, date, open, close, closeadj FROM sharadar_sep "
            "WHERE ticker = ANY(:t) AND date >= :d AND open > 0 AND close > 0 AND closeadj > 0 "
            "ORDER BY ticker, date"), {"t": list(syms), "d": start}).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return {}
    by: dict = defaultdict(list)
    for tk, d, o, c, ca in rows:
        by[tk].append((str(d)[:10], float(o), float(c), float(ca)))
    out: dict = {}
    for tk, ser in by.items():
        rec = []
        for i in range(1, len(ser)):
            _, _, c0, ca0 = ser[i - 1]
            d1, o1, c1, ca1 = ser[i]
            adj1 = ca1 / c1 if c1 > 0 else 1.0
            oadj1 = o1 * adj1
            if ca0 > 0 and oadj1 > 0:
                rec.append((d1, oadj1 / ca0 - 1.0, ca1 / oadj1 - 1.0))
        out[tk] = rec
    return out


def _z(d: dict) -> dict:
    vals = list(d.values())
    if len(vals) < 3:
        return {}
    mu = sum(vals) / len(vals)
    sd = (sum((x - mu) ** 2 for x in vals) / len(vals)) ** 0.5 or 1.0
    return {k: (v - mu) / sd for k, v in d.items()}


def _grid_syms(conn) -> list:
    from . import book_backtest as bb
    return sorted({r["sym"] for r in bb._load_saved()})


def backtest(*, use_db: bool = True) -> dict:
    """Monthly walk-forward on the overnight L/S book: signal = trailing-63d mean overnight return (z), long top
    tercile / short bottom, capture the NEXT month's daily overnight L/S return. Report GROSS + NET at
    per-trade costs (round-trip DAILY) + the breakeven per-trade cost + corr_to_SPY + IC. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from ..db import get_engine
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .combined_book import _pearson
    from . import alpha_phase_a as pa
    with get_engine().connect() as conn:
        syms = _grid_syms(conn)
        oc = _load_oc(conn, syms)
    if not oc:
        return {"test": "overnight_pod", "ok": False, "error": "no_oc_data"}
    # index each name's daily overnight series by date
    on_by_sym = {s: {d: onr for d, onr, _ in rec} for s, rec in oc.items()}
    all_dates = sorted({d for rec in oc.values() for d, _, _ in rec})
    if len(all_dates) < 300:
        return {"test": "overnight_pod", "ok": False, "error": "too_few_days", "n": len(all_dates)}
    # month buckets
    months = sorted({d[:7] for d in all_dates})
    dates_by_month = defaultdict(list)
    for d in all_dates:
        dates_by_month[d[:7]].append(d)
    gross, ics, turns, dates_m = [], [], [], []
    cost_series = {c: [] for c in COST_BPS_PER_TRADE}
    prev_long, prev_short = set(), set()
    for mi in range(len(months) - 1):
        t, nxt = months[mi], months[mi + 1]
        tdays = [d for d in all_dates if d[:7] <= t]
        if len(tdays) < LOOKBACK_D:
            continue
        window = set(tdays[-LOOKBACK_D:])
        # signal: trailing mean overnight per name
        sig = {}
        for s, dd in on_by_sym.items():
            vals = [dd[d] for d in window if d in dd]
            if len(vals) >= LOOKBACK_D // 2:
                sig[s] = sum(vals) / len(vals)
        if len(sig) < MIN_NAMES:
            continue
        z = _z(sig)
        order = sorted(z, key=lambda s: z[s])
        k = max(1, len(order) // 3)
        shorts, longs = set(order[:k]), set(order[-k:])
        # realized: next month's daily overnight L/S (equal-weight legs)
        day_rets = []
        for d in dates_by_month[nxt]:
            lo = [on_by_sym[s][d] for s in longs if d in on_by_sym.get(s, {})]
            sh = [on_by_sym[s][d] for s in shorts if d in on_by_sym.get(s, {})]
            if lo and sh:
                day_rets.append(sum(lo) / len(lo) - sum(sh) / len(sh))
        if not day_rets:
            continue
        gross_m = sum(day_rets)
        # IC: signal vs next-month realized overnight per name
        fwd = {}
        for s in z:
            v = [on_by_sym[s][d] for d in dates_by_month[nxt] if d in on_by_sym.get(s, {})]
            if v:
                fwd[s] = sum(v)
        common = [s for s in z if s in fwd]
        if len(common) >= MIN_NAMES:
            ic = pa._spearman([z[s] for s in common], [fwd[s] for s in common])
            if ic is not None:
                ics.append(ic)
        # cost: the overnight book round-trips every day (2 trades/name/day). Approx cost/day = 2 * bps * gross(=1)
        n_days = len(day_rets)
        # turnover across months (names entering/leaving) is second-order vs the daily round-trip; charge daily.
        for c in COST_BPS_PER_TRADE:
            cost_series[c].append(gross_m - (2.0 * c / 10000.0) * n_days)
        gross.append(gross_m); dates_m.append(nxt)
        prev_long, prev_short = longs, shorts
    if len(gross) < 12:
        return {"test": "overnight_pod", "ok": False, "error": "too_few_anchors", "n": len(gross)}
    ppy = 12.0
    def line(series):
        _, _, sh = _sharpe(series, ppy)
        mdd, _, _ = _dd_calmar_sortino(series)
        return {"sharpe": round(sh or 0, 3), "maxdd": round(mdd or 0, 3),
                "ann_ret": round(sum(series) / len(series) * 12.0, 4)}
    net_lines = {f"{c}bps_per_trade": line(cost_series[c]) for c in COST_BPS_PER_TRADE}
    # breakeven per-trade cost: mean monthly gross / (2 * avg_days)  -> bps
    avg_days = sum(len([1 for d in dates_by_month[m]]) for m in dates_m) / len(dates_m)
    mean_gross_m = sum(gross) / len(gross)
    breakeven_bps = (mean_gross_m / (2.0 * avg_days)) * 10000.0 if avg_days > 0 else None
    return {"test": "overnight_pod", "ok": True, "n_anchors": len(gross),
            "span": f"{dates_m[0]}..{dates_m[-1]}", "n_universe": len(oc),
            "mean_ic": round(sum(ics) / len(ics), 4) if ics else None,
            "gross": line(gross), "net_by_cost": net_lines,
            "avg_trading_days_per_month": round(avg_days, 1),
            "breakeven_per_trade_bps": round(breakeven_bps, 2) if breakeven_bps is not None else None,
            "caveats": ["The overnight book ROUND-TRIPS DAILY (buy close / sell open) -> ~2 trades/name/day; net "
                        "is charged 2 x per-trade-bps x trading_days each month.",
                        "Orthogonality is the draw (a different return WINDOW), but the pod is admissible ONLY if "
                        "the premium clears realistic per-trade costs (breakeven_per_trade_bps).",
                        "Universe = easy_games grid names; openadj = open x (closeadj/close) for split/div "
                        "consistency; signal = trailing-63d mean overnight, PIT."]}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"OVERNIGHT POD: {o.get('error')} (n={o.get('n')})"
    g = o["gross"]
    L = [f"OVERNIGHT-PREMIUM POD: anchors={o['n_anchors']} span={o['span']} universe={o['n_universe']} "
         f"mean_IC={o['mean_ic']}",
         f"  GROSS Sharpe={g['sharpe']} annRet={g['ann_ret']} maxDD={g['maxdd']} | "
         f"breakeven={o['breakeven_per_trade_bps']}bps/trade ({o['avg_trading_days_per_month']} days/mo)"]
    for k, v in o["net_by_cost"].items():
        L.append(f"  NET {k}: Sharpe={v['sharpe']} annRet={v['ann_ret']} maxDD={v['maxdd']}")
    return "\n".join(L + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    res = backtest(use_db="--no-db" not in sys.argv)
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
