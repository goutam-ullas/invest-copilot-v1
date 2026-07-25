# app/evals/vrp_pod.py
"""VRP / SHORT-VOL pod — harvest the volatility risk premium (implied vol systematically exceeds realized), with
a hard crisis guard. THE most genuinely-orthogonal return driver (vol, not price direction) — but the one with
the fattest left tail, so construction is dominated by TAIL MANAGEMENT, not by average Sharpe.

Tradeable: SHORT VIXY (ProShares VIX short-term futures, 1x long-vol, no leverage-change break — unlike SVXY).
Shorting the long-vol ETF captures the contango/roll bleed = the short-vol premium. Signal + guard from ^VIX
(stored as 'VIX', deep 1990+) and SPY trailing realized vol. Backtest 2011+ (VIXY inception) — spans the
Feb-2018 'volmageddon' and the Mar-2020 COVID spike, the two tests that matter.

SIGNAL (per anchor month, PIT): VRP = VIX/100 − trailing-21d SPY realized vol (both annualized). Short vol
(weight VIXY = −1) ONLY when VRP > 0 AND the CRISIS GUARD is clear: VIX below an elevated threshold AND not
spiking (VIX ≤ prior-month VIX × spike_mult). Otherwise FLAT (0). The guard is the whole point — an un-guarded
short-vol book is nickels in front of a steamroller (Feb-2018 wiped out XIV). Report the crash-regime behavior +
worst month EXPLICITLY, never just the average.

Plugs into the pod harness: {VIXY: weight} -> paper_book_positions (book_type='vrp_short_vol', own model_version
'vrp_short_vol:v1', 90d) -> write-once sealed -> combined_book. NEVER trades or moves money.

RESULT (2026-07-26, VIXY 2011-2026, 185 months): FALSIFIED / REJECTED — on BOTH counts.
  (1) corr_to_SPY = +0.587 -> short-vol is essentially LONG EQUITY BETA; it RE-BETS the book, it does not
      diversify it (pod_admission rejects: corr > 0.30).
  (2) maxDD = -92% (worst month -91% @ 2015-08) -> the MONTHLY crisis guard cannot dodge INTRA-month vol spikes
      (VIX 13->40 in days); this is the short-vol steamroller (XIV/volmageddon), and monthly rebalance can't
      escape it. A viable VRP would need DAILY rebalancing + a VIX-futures TERM-STRUCTURE signal + equity-beta
      hedging (data we don't have cleanly) — beyond the monthly pod framework.
  -> NOT admitted, NOT sealed, NOT in default_multistrat_specs. Kept as the documented negative result. Reproduce
     with `python -m app.evals.vrp_pod backtest`.

    python -m app.evals.vrp_pod backtest      # 2011+ walk-forward + per-regime + WORST-MONTH/tail + corr_to_SPY
    python -m app.evals.vrp_pod snapshot        # persist + seal today's VRP book (free)
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict

from sqlalchemy import text

from .rotation_pod import _prev_ym, _next_ym

log = logging.getLogger(__name__)

VRP_MODEL_VERSION = "vrp_short_vol:v1"
VRP_HORIZON_DAYS = 90
VOL_ETF = "VIXY"            # 1x long-vol; SHORT it = short-vol carry
VIX_SYM = "VIX"            # ^VIX spot, stored under 'VIX'
BENCHMARK = "SPY"
VIX_HIGH = 30.0            # above this = elevated -> do not short vol
SPIKE_MULT = 1.5          # VIX up > 50% m/m -> spiking -> flat
RVOL_WINDOW = 21          # trailing trading days for SPY realized vol
COST_BPS = 10.0


def _daily_closes(conn, sym: str):
    rows = conn.execute(text("SELECT CAST(ts AS text) d, close FROM market_price_daily WHERE symbol=:s "
                             "AND region='us' AND close IS NOT NULL ORDER BY ts"), {"s": sym}).fetchall()
    # dedup to one close per calendar day (last wins)
    out = {}
    for d, c in rows:
        out[str(d)[:10]] = float(c)
    return sorted(out.items())


def _monthly_last(series) -> dict:
    """{ym: last value in the month} from a sorted [(date, value)] list."""
    out = {}
    for d, v in series:
        out[d[:7]] = v
    return out


def _monthly_realized_vol(conn, *, window: int = RVOL_WINDOW) -> dict:
    """{ym: annualized trailing-`window`d SPY realized vol as of month-end}. PIT (uses only past daily returns)."""
    closes = _daily_closes(conn, BENCHMARK)
    rets = []
    for i in range(1, len(closes)):
        p0, p1 = closes[i - 1][1], closes[i][1]
        if p0 > 0:
            rets.append((closes[i][0], p1 / p0 - 1.0))
    out, last_ym = {}, None
    import math
    for j in range(window, len(rets)):
        d = rets[j][0]; ym = d[:7]
        win = [rets[k][1] for k in range(j - window, j)]
        mu = sum(win) / window
        sd = (sum((x - mu) ** 2 for x in win) / (window - 1)) ** 0.5
        out[ym] = sd * math.sqrt(252.0)      # last write per month wins (month-end)
    return out


def vrp_weight(vix, rvol, vix_prev, *, vix_high: float = VIX_HIGH, spike_mult: float = SPIKE_MULT) -> float:
    """VIXY weight (−1 = full short vol, 0 = flat). Short vol only when VRP>0 AND the crisis guard is clear."""
    if vix is None or rvol is None:
        return 0.0
    vrp = vix / 100.0 - rvol
    guard_clear = (vix < vix_high) and (vix_prev is None or vix <= vix_prev * spike_mult)
    return -1.0 if (vrp > 0 and guard_clear) else 0.0


def _vixy_monthly_returns(conn) -> dict:
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
    rows = conn.execute(text("SELECT ts, close FROM market_price_daily WHERE symbol=:s AND region='us' "
                             "AND close IS NOT NULL ORDER BY ts"), {"s": VOL_ETF}).fetchall()
    return _monthly_returns_from_closes(_monthly_closes_from_history([{"ts": str(r[0]), "close": r[1]} for r in rows]))


def _signals(conn):
    """(vix_by_month, rvol_by_month) — the PIT signal inputs."""
    vix = _monthly_last(_daily_closes(conn, VIX_SYM))
    rvol = _monthly_realized_vol(conn)
    return vix, rvol


def backtest(*, use_db: bool = True) -> dict:
    """Deep monthly walk-forward: set the short-vol position at month t (VIX/rvol <= t), hold VIXY for t+1. Report
    Sharpe/maxDD, per-regime, WORST MONTH + short-fraction, corr_to_SPY. Deterministic + PIT. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from ..db import get_engine
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .deep_backbone import _regime
    from .combined_book import _pearson
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
    with get_engine().connect() as conn:
        if not _daily_closes(conn, VOL_ETF) or not _daily_closes(conn, VIX_SYM):
            return {"test": "vrp_pod", "ok": False, "error": "no_vol_data",
                    "hint": "run scripts/backfill_vol_instruments.py"}
        vix, rvol = _signals(conn)
        vixy = _vixy_monthly_returns(conn)
        spy_rows = conn.execute(text("SELECT ts, close FROM market_price_daily WHERE symbol='SPY' "
                                     "AND region='us' AND close IS NOT NULL ORDER BY ts")).fetchall()
        spy = _monthly_returns_from_closes(_monthly_closes_from_history(
            [{"ts": str(r[0]), "close": r[1]} for r in spy_rows]))
    months = sorted(m for m in vix if m in rvol and _next_ym(m) in vixy)
    if len(months) < 24:
        return {"test": "vrp_pod", "ok": False, "error": "insufficient_history", "n_months": len(months)}
    net, gross, turns, prev, dates, short_frac = [], [], [], 0.0, [], 0
    reg_ret = defaultdict(list)
    for i in range(len(months) - 1):
        t = months[i]; nxt = _next_ym(t)
        w = vrp_weight(vix.get(t), rvol.get(t), vix.get(_prev_ym(t)))
        if w != 0.0:
            short_frac += 1
        r = w * vixy[nxt]
        turn = abs(w - prev)
        gross.append(r); net.append(r - COST_BPS / 10000.0 * turn); turns.append(turn); prev = w
        dates.append(nxt); reg_ret[_regime(f"{nxt}-15")].append(r - COST_BPS / 10000.0 * turn)
    ppy = 12.0
    _, _, sh_g = _sharpe(gross, ppy); _, _, sh_n = _sharpe(net, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(net)
    worst = min(net) if net else None
    wi = net.index(worst) if net else -1
    per_regime = {reg: {"n": len(v), "sharpe": (round(_sharpe(v, ppy)[2], 3) if len(v) >= 6 else None),
                        "worst": round(min(v), 4) if v else None} for reg, v in reg_ret.items()}
    aligned = [(net[i], spy.get(dates[i])) for i in range(len(net)) if spy.get(dates[i]) is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 12 else None
    return {"test": "vrp_pod", "ok": True, "n_months": len(net), "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "short_fraction": round(short_frac / len(months), 3),
            "sharpe_gross": round(sh_g or 0, 3), "sharpe_net10bps": round(sh_n or 0, 3),
            "max_drawdown": round(mdd or 0, 3), "calmar": round(calmar or 0, 3),
            "worst_month": round(worst, 4) if worst is not None else None,
            "worst_month_date": dates[wi] if wi >= 0 else None,
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "per_regime_net": per_regime,
            "caveats": ["SHORT-VOL: the average Sharpe is NOT the point — read the WORST MONTH + the COVID/2018 "
                        "per-regime worst. An un-guarded version blows up (XIV, Feb-2018).",
                        "Tradeable=short VIXY (1x, clean 2011+); signal/guard from ^VIX + SPY realized vol.",
                        "Crisis guard = flat when VIX elevated (>30) or spiking (>1.5x m/m); short_fraction shows "
                        "how often it is actually in the trade.",
                        "Monthly rebalance, 1-month hold; net of 10bps x turnover."]}


def vrp_return_series(anchors, *, horizon_months: int = 12) -> dict:
    """{anchor: realized return} — set the short-vol position at each anchor's MONTH, hold `horizon_months` of
    VIXY returns. For placing the VRP pod on the equity book's grid (cross-pod corr). Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out = {}
    try:
        with get_engine().connect() as conn:
            vix, rvol = _signals(conn); vixy = _vixy_monthly_returns(conn)
    except Exception as e:
        log.warning("vrp_return_series failed: %s", e)
        return {}
    for anchor in anchors:
        ym = str(anchor)[:7]
        w = vrp_weight(vix.get(ym), rvol.get(ym), vix.get(_prev_ym(ym)))
        acc, k = 1.0, 0
        for i in range(1, horizon_months + 1):
            mr = vixy.get(_next_ym(ym, i))
            if mr is not None:
                acc *= (1.0 + mr); k += 1
        out[anchor] = w * ((acc - 1.0) if k > 0 else 0.0)
    return out


def net_return_series() -> dict:
    """{ym: net monthly return} of the VRP backtest — for PIT trailing-vol in the risk-allocation layer."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            vix, rvol = _signals(conn); vixy = _vixy_monthly_returns(conn)
        months = sorted(m for m in vix if m in rvol and _next_ym(m) in vixy)
        prev = 0.0
        for t in months:
            nxt = _next_ym(t)
            w = vrp_weight(vix.get(t), rvol.get(t), vix.get(_prev_ym(t)))
            out[nxt] = w * vixy[nxt] - COST_BPS / 10000.0 * abs(w - prev); prev = w
    except Exception as e:
        log.warning("vrp net_return_series failed: %s", e)
        return {}
    return out


def persist_vrp_book(anchor: str | None = None, *, model_version: str = VRP_MODEL_VERSION,
                     book_type: str = "vrp_short_vol", region: str = "us") -> dict:
    """FREE. Build + persist + SEAL the VRP (short-vol) book at `anchor`. FLAT when the crisis guard fires (no
    positions persisted that month). Write-once sealed. Never raises."""
    from . import forward_ledger as fl
    from datetime import date as _date
    anchor = anchor or _date.today().isoformat()
    ym = anchor[:7]
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            vix, rvol = _signals(conn)
            v = vix.get(ym) or vix.get(max((m for m in vix if m <= ym), default=None))
            rv = rvol.get(ym) or rvol.get(max((m for m in rvol if m <= ym), default=None))
            w = vrp_weight(v, rv, vix.get(_prev_ym(ym)))
            if abs(w) < 1e-9:
                return {"ok": True, "anchor": anchor, "flat": True, "reason": "crisis_guard_or_no_vrp",
                        "model_version": model_version, "n_positions": 0, "vix": v}
            weights = {VOL_ETF: w}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights,
                                            {VOL_ETF: "volatility"}, region)
    except Exception as e:
        log.warning("persist_vrp_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_positions": len(weights), "vix": round(v, 2), "weight": round(w, 3), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"VRP POD: {o.get('error')} ({o.get('hint','')})"
    pr = ", ".join(f"{k}=sh{v['sharpe']}/worst{v['worst']}(n{v['n']})" for k, v in o["per_regime_net"].items())
    return "\n".join([
        f"VRP POD (short-vol, guarded): months={o['n_months']} span={o['span']} short_frac={o['short_fraction']}",
        f"  Sharpe gross={o['sharpe_gross']} net10bps={o['sharpe_net10bps']} maxDD={o['max_drawdown']} "
        f"calmar={o['calmar']} | corr_to_SPY={o.get('corr_to_spy')}",
        f"  WORST MONTH={o['worst_month']} @ {o['worst_month_date']}  (the tail is the whole story)",
        "  per-regime (net): " + pr,
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_vrp_book(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
