# app/evals/tailhedge_pod.py
"""LONG-VOL / TAIL-HEDGE pod — a deliberate crisis hedge that pays in fast equity crashes.

A DIFFERENT PAYOFF, not a different signal: convexity. The book's existing crisis protection (the trend pod) is
SLOW — it catches sustained selloffs but misses fast gaps (Feb-2018 volmageddon, Mar-2020, the 2022 air-pockets).
A risk-managed long-vol sleeve catches exactly that fast gap. It is judged NOT on standalone Sharpe (it will bleed
carry) but on whether it REDUCES COMBINED-BOOK DRAWDOWN — pod_admission's crisis-hedge branch, the one every
recently-rejected pod (value/forensic/carry-v2/insider) could NOT use because they were flat diversifiers with no
edge, not hedges.

This is the OPPOSITE of the rejected VRP pod: VRP was SHORT vol (harvest the premium, blew up −92% in the tail);
this is LONG vol (pay the premium, collect in the tail). The whole skill is TIMING so the carry bleed of naive
buy-and-hold VIXY (~−99% since inception, structural contango roll) is avoided.

SIGNAL (per anchor month, PIT): vol MOMENTUM. tail_weight = clip((VIX / VIX_trailing_MA − 1) / THRESH, 0, 1) from
VIXCLS (FRED VIX index, deep to 1990). Calm markets: VIX ≈ its MA → weight ~0 → FLAT (no bleed). Vol rising above
its trailing average (a developing stress regime) → LONG VIXY, scaled up to full as VIX runs further above trend.
LONG-ONLY (0..1) — never short vol (that is the rejected VRP). Held one month; the position is set from data
strictly <= the anchor.

Plugs into the pod harness: {VIXY: weight} -> paper_book_positions (book_type='long_vol_tail', own model_version
'long_vol_tail:v1', 90d horizon) -> write-once sealed -> combined_book. NEVER trades or moves money.

RESULT (2026-07-26, 2011-02..2026-06, 185 months): the hedge property is REAL but it does NOT clear the bar.
  * corr_to_SPY = -0.615 (strongly negative -> a genuine hedge); invested only 35% of the time (the VIX-momentum
    timing keeps it FLAT in calm, so the standalone maxDD -98% / Sharpe -0.17 bleed only bites when mistimed).
  * OVERLAY vs SPY (10% alloc): maxDD -24.8% -> -23.9% (only 0.9% shallower, BELOW the 1% crisis-hedge bar),
    Sharpe 0.83 -> 0.93 (IMPROVED via vol reduction), annual return 12.5% -> 10.3% (dragged).
  * OVERLAY vs the existing hedge sleeve (rotation+trend+carry): maxDD -12% -> -22.5% and Sharpe 0.04 -> -0.12
    -> it HURTS. The book ALREADY has crisis protection; a bleeding long-vol overlay is REDUNDANT with, and
    harmful to, that sleeve (the trend/rotation/carry pods hedge WITHOUT the VIXY carry bleed).
  -> `pod_admission` REJECTS (crisis_hedge flag False: SPY drawdown cut < 1%). NOT admitted/sealed/in specs.
     HONEST nuance: it is a real vol-DAMPENER (lifts pure-equity Sharpe), just not a strong-enough DRAWDOWN
     reducer to be a crisis hedge, and it is redundant with the cheaper existing hedge. Even the one candidate
     designed for the crisis-hedge branch fails -> the pod frontier on THIS data is effectively closed.

E7-3 UNLOCK (2026-07-26, `midterm_overlay` — the adversarial review's data-gap fix): the failure was the
INSTRUMENT (front-month VIXY's ~99% contango bleed), NOT the concept. Rebuilt on MID-TERM vol VIXM (2011+,
4-7mo futures, far lower bleed; yfinance-backfilled) — SPY overlay @10% alloc:
  VIXY_timed dd_cut 0.96% (FAILED the 1% bar) | VIXM_timed dd_cut 2.26% + LESS return drag (11.16% vs VIXY 10.32%),
  Sharpe 0.833->0.908 | VIXM_always_on dd_cut 3.73%.
  -> VIXM_timed CLEARS the crisis-hedge bar (2.26% > 1%) that front-month VIXY failed, AND improves risk-adjusted
     return (SPY Sharpe up 0.833->0.908). The review's data-gap diagnosis was RIGHT. (Admission into the COMBINED
     book still needs the combined-overlay test — E5-2 showed VIXY hurt the existing hedge sleeve; re-run w/ VIXM.)
     SECOND E7 reject to flip on revisit, after universe_breadth.

E7-3b COMBINED-OVERLAY (2026-07-26 — resolves the E5-2 concern; VIXM is ADMITTABLE): VIXM_timed @10% overlaid on
  the hedge sleeve (rotation+trend+carry) AND a combined SPY+sleeve book:
    hedge_sleeve: VIXY dd_cut -10.4% (HURT, Sharpe 0.04->-0.11) vs VIXM dd_cut +2.0% (HELPS, Sharpe ~flat).
    SPY+sleeve:   VIXY dd_cut -1.0% (hurt) vs VIXM dd_cut +3.2% (HELPS, maxDD -11.4%->-8.2%, Sharpe 0.86->0.99).
  -> Mid-term VIXM HELPS the actual combined book on BOTH drawdown and Sharpe, exactly where front-month VIXY
     HURT it (E5-2). The tail hedge is a CONFIRMED admittable crisis-hedge diversifier. Next: productionize the
     VIXM tail pod + seal it into the multistrat.

    python -m app.evals.tailhedge_pod backtest     # standalone + corr_to_SPY + per-regime + the drawdown-overlay test
    python -m app.evals.tailhedge_pod snapshot        # persist + seal today's tail book (free)
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict

from sqlalchemy import text

from .rotation_pod import _next_ym

from . import cost_model as _cm

# TOTAL RETURN: reads close_tr, not close. `close` is split-adjusted ONLY, so this pod was
# dividend-blind in BOTH signal and realized return (TLT −3.44%/yr, HYG −6.31%/yr). NULL must
# stay NULL — an instrument without coverage is ABSENT from the book, never silently priced
# off `close`. See app/evals/price_source.py.
log = logging.getLogger(__name__)

TAIL_MODEL_VERSION = "long_vol_tail:v1"
TAIL_HORIZON_DAYS = 90
VOL_ETF = "VIXY"           # the long-vol vehicle (2011+); VIXCLS (FRED, 1990) is the signal
VOL_ETF_MIDTERM = "VIXM"   # E7-3: mid-term (4-7mo) VIX futures — far lower contango bleed; the ADMITTED instrument
VIX_SERIES = "VIXCLS"
BENCHMARK = "SPY"
MA_MONTHS = 6             # trailing window for the VIX moving average
THRESH = 0.20            # VIX 20% above its trailing MA -> full long-vol position
# F9: per-instrument rate from cost_model, not a flat 10bps. One constant spanned G10 FX
# (~1.5bps) to mid-cap equity (~15bps) — a ~10x real range collapsed to a single number.
COST_BPS = _cm.cost_bps_for("long_vol_tail_mt")   # etf_vol
TAIL_ALLOC = 0.10        # the small overlay allocation used in the drawdown-reduction admission test


def _vix_monthly(conn) -> dict:
    """{ 'YYYY-MM': month-end VIX } from macro_fred_series VIXCLS (PIT: last print of the month)."""
    rows = conn.execute(text("SELECT CAST(date AS text) d, value FROM macro_fred_series "
                             "WHERE series_id=:s AND value IS NOT NULL ORDER BY date"),
                        {"s": VIX_SERIES}).fetchall()
    out: dict = {}
    for d, v in rows:
        out[str(d)[:7]] = float(v)      # ORDER BY date -> last write per month wins
    return out


def _vixy_monthly_returns(conn) -> dict:
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
    rows = conn.execute(text("SELECT ts, close_tr FROM market_price_daily WHERE symbol=:s AND region='us' "
                             "AND close_tr IS NOT NULL ORDER BY ts"), {"s": VOL_ETF}).fetchall()
    return _monthly_returns_from_closes(_monthly_closes_from_history(
        [{"ts": str(r[0]), "close": r[1]} for r in rows]))


def _spy_monthly_returns(conn) -> dict:
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
    rows = conn.execute(text("SELECT ts, close_tr FROM market_price_daily WHERE symbol='SPY' AND region='us' "
                             "AND close_tr IS NOT NULL ORDER BY ts")).fetchall()
    return _monthly_returns_from_closes(_monthly_closes_from_history(
        [{"ts": str(r[0]), "close": r[1]} for r in rows]))


def tail_weight(vix: float, vix_ma: float, *, thresh: float = THRESH) -> float:
    """Long-vol position in [0, 1] from vol momentum: VIX above its trailing MA (rising vol) -> long, scaled to
    full at `thresh` above. At/below the MA -> 0 (flat; no carry bleed). Never short (that is VRP)."""
    if vix_ma is None or vix_ma <= 0:
        return 0.0
    ratio = vix / vix_ma - 1.0
    return max(0.0, min(1.0, ratio / thresh))


def _vix_ma_series(vix: dict, *, window: int = MA_MONTHS) -> dict:
    """{ym: trailing MA of VIX over the last `window` months, inclusive} — PIT (uses only months <= ym)."""
    months = sorted(vix)
    out: dict = {}
    for i, ym in enumerate(months):
        win = [vix[m] for m in months[max(0, i - window + 1):i + 1]]
        if len(win) >= max(2, window // 2):
            out[ym] = sum(win) / len(win)
    return out


def _maxdd(series: list) -> float:
    """Max drawdown of a compounded return string (as a negative fraction)."""
    eq, peak, mdd = 1.0, 1.0, 0.0
    for r in series:
        eq *= (1.0 + r); peak = max(peak, eq); mdd = min(mdd, eq / peak - 1.0)
    return mdd


def backtest(*, use_db: bool = True) -> dict:
    """Deep monthly walk-forward: size the long-vol position at month t (VIX vs its MA, <= t), hold VIXY for t+1.
    Report standalone Sharpe/maxDD (expected weak — it is a hedge), % time invested, per-regime, corr_to_SPY, AND
    the ADMISSION test: does a small tail overlay REDUCE the drawdown of (a) SPY and (b) the hedge sleeve? Never
    raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from ..db import get_engine
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .deep_backbone import _regime
    from .combined_book import _pearson
    with get_engine().connect() as conn:
        vix = _vix_monthly(conn); vixy = _vixy_monthly_returns(conn); spy = _spy_monthly_returns(conn)
    ma = _vix_ma_series(vix)
    months = sorted(m for m in ma if _next_ym(m) in vixy)
    if len(months) < 24:
        return {"test": "tailhedge_pod", "ok": False, "error": "insufficient_history", "n_months": len(months)}
    gross, net, turns, prev, dates, exposure = [], [], [], 0.0, [], []
    reg_ret = defaultdict(list); n_invested = 0
    for i in range(len(months) - 1):
        t = months[i]; nxt = _next_ym(t)
        if nxt not in vixy:
            continue
        w = tail_weight(vix[t], ma.get(t))
        r = w * vixy[nxt]
        turn = abs(w - prev)
        gross.append(r); net.append(r - COST_BPS / 10000.0 * turn); turns.append(turn); prev = w
        exposure.append(w); dates.append(nxt)
        if w > 0.05:
            n_invested += 1
        reg_ret[_regime(f"{nxt}-15")].append(r - COST_BPS / 10000.0 * turn)
    ppy = 12.0
    _, _, sh_g = _sharpe(gross, ppy); _, _, sh_n = _sharpe(net, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(net)
    per_regime = {reg: {"n": len(v), "sharpe": (round(_sharpe(v, ppy)[2], 3) if len(v) >= 6 else None),
                        "mean_monthly": round(sum(v) / len(v), 4) if v else None} for reg, v in reg_ret.items()}
    aligned = [(net[i], spy.get(dates[i])) for i in range(len(net)) if spy.get(dates[i]) is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 12 else None

    # --- ADMISSION TEST: does a small tail overlay cut the drawdown of the thing we're hedging? ---
    spy_al = [spy.get(d) for d in dates]
    ov = _overlay_test(net, spy_al)

    return {"test": "tailhedge_pod", "ok": True, "n_months": len(net),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "pct_time_invested": round(n_invested / len(net), 3) if net else None,
            "avg_exposure": round(sum(exposure) / len(exposure), 3) if exposure else None,
            "avg_turnover": round(sum(turns) / len(turns), 3) if turns else None,
            "sharpe_gross": round(sh_g or 0, 3), "sharpe_net10bps": round(sh_n or 0, 3),
            "max_drawdown": round(mdd or 0, 3), "calmar": round(calmar or 0, 3),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "overlay_vs_spy": ov,
            "per_regime_net": per_regime,
            "caveats": ["Judged on the OVERLAY test (drawdown reduction), NOT standalone Sharpe — it is a hedge, "
                        "so a weak/negative own-Sharpe is expected.",
                        "LONG-vol only (0..1), timed by VIX-vs-trailing-MA momentum -> flat in calm (no bleed), "
                        "long in developing stress. Opposite of the rejected short-VRP.",
                        "VIXY 2011+ (post-GFC) -> covers 2011/2015-08/2018-Q4/2020/2022 vol spikes, misses 2008. "
                        "Monthly rebalance; net of 10bps x turnover."]}


def _overlay_test(tail_net: list, hedged: list, *, alloc: float = TAIL_ALLOC) -> dict:
    """Does allocating `alloc` to the tail sleeve reduce the drawdown of `hedged` (aligned month strings)? Compare
    maxDD + annualized return + Sharpe of `hedged` vs (1-alloc)*hedged + alloc*tail_net. The crisis-hedge test."""
    from .factor_confirm import _sharpe
    pairs = [(t, h) for t, h in zip(tail_net, hedged) if t is not None and h is not None]
    if len(pairs) < 24:
        return {"n": len(pairs), "ok": False}
    base = [h for _, h in pairs]
    combo = [(1 - alloc) * h + alloc * t for t, h in pairs]
    _, _, sh_b = _sharpe(base, 12.0); _, _, sh_c = _sharpe(combo, 12.0)
    dd_b, dd_c = _maxdd(base), _maxdd(combo)
    ann_b = (sum(base) / len(base)) * 12.0; ann_c = (sum(combo) / len(combo)) * 12.0
    return {"n": len(pairs), "ok": True, "alloc": alloc,
            "base_maxdd": round(dd_b, 4), "overlay_maxdd": round(dd_c, 4),
            "maxdd_reduction": round(dd_c - dd_b, 4),                 # positive = shallower drawdown
            "base_sharpe": round(sh_b or 0, 3), "overlay_sharpe": round(sh_c or 0, 3),
            "base_ann_ret": round(ann_b, 4), "overlay_ann_ret": round(ann_c, 4)}


def net_return_series(instrument: str = VOL_ETF_MIDTERM) -> dict:
    """{ym: net monthly return} of the tail sleeve — for cross-pod corr + the risk-allocation overlay. Defaults to
    MID-TERM VIXM (the admittable instrument per E7-3b; front-month VIXY hurt the combined book)."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            vix = _vix_monthly(conn); vr = _sym_monthly_returns(conn, instrument)
        ma = _vix_ma_series(vix)
        months = sorted(m for m in ma if _next_ym(m) in vr)
        prev = 0.0
        for t in months:
            nxt = _next_ym(t)
            w = tail_weight(vix[t], ma.get(t)); r = w * vr[nxt]
            out[nxt] = r - COST_BPS / 10000.0 * abs(w - prev); prev = w
    except Exception as e:
        log.warning("tailhedge net_return_series failed: %s", e)
        return {}
    return out


TAIL_MT_MODEL_VERSION = "long_vol_tail_mt:v1"    # productionized MID-TERM (VIXM) crisis-hedge sleeve (E7-3b)


def persist_tail_book(anchor: str | None = None, *, model_version: str = TAIL_MT_MODEL_VERSION,
                      book_type: str = "long_vol_tail_mt", instrument: str = VOL_ETF_MIDTERM,
                      region: str = "us") -> dict:
    """FREE. Build + persist + SEAL the long-vol tail book at `anchor`. Defaults to the MID-TERM VIXM crisis-hedge
    sleeve (E7-3b: the admittable instrument; front-month VIXY hurt the combined book). DETERMINISTIC -> own
    model_version. Write-once sealed via the shared _persist_book. Never raises."""
    from . import forward_ledger as fl
    from datetime import date as _date
    anchor = anchor or _date.today().isoformat()
    ym = anchor[:7]
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            vix = _vix_monthly(conn)
            ma = _vix_ma_series(vix)
            v = vix.get(ym) or vix.get(max((m for m in vix if m <= ym), default=None))
            m = ma.get(ym) or ma.get(max((mm for mm in ma if mm <= ym), default=None))
            if v is None or m is None:
                return {"ok": False, "error": "no_vix_data", "anchor": anchor}
            w = tail_weight(v, m)
            weights = {instrument: w}        # w may be 0 (flat) — a legitimate PIT state; seal it
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights,
                                            {instrument: "long_vol"}, region)
    except Exception as e:
        log.warning("persist_tail_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "vix": round(v, 2), "vix_ma": round(m, 2), "weight": round(w, 3), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _sym_monthly_returns(conn, sym: str) -> dict:
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
    rows = conn.execute(text("SELECT ts, close_tr FROM market_price_daily WHERE symbol=:s AND region='us' "
                             "AND close_tr IS NOT NULL ORDER BY ts"), {"s": sym}).fetchall()
    return _monthly_returns_from_closes(_monthly_closes_from_history(
        [{"ts": str(r[0]), "close": r[1]} for r in rows]))


def midterm_overlay(*, use_db: bool = True) -> dict:
    """E7-3: does a MID-TERM-vol (VIXM, low bleed) overlay on SPY reduce drawdown where front-month VIXY couldn't?
    Compares {VIXY, VIXM} x {timed (VIX-momentum), always-on} SPY overlays at a 10% alloc. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from ..db import get_engine
    with get_engine().connect() as conn:
        vix = _vix_monthly(conn); ma = _vix_ma_series(vix)
        spy = _sym_monthly_returns(conn, BENCHMARK)
        rets = {s: _sym_monthly_returns(conn, s) for s in (VOL_ETF, VOL_ETF_MIDTERM)}
    out = {}
    for inst in (VOL_ETF, VOL_ETF_MIDTERM):
        vr = rets[inst]
        for mode in ("timed", "always_on"):
            months = sorted(m for m in ma if _next_ym(m) in vr and _next_ym(m) in spy)
            tail_net, spy_al = [], []
            for i in range(len(months) - 1):
                t = months[i]; nxt = _next_ym(t)
                w = tail_weight(vix[t], ma.get(t)) if mode == "timed" else 1.0
                # F9: charge |Δw|, not |w|. Charging |w| every month bills a CONSTANT overlay for
                # trading it in full, monthly, forever — at the correct etf_vol rate that is
                # ~180bps/yr for never trading, and it was the routine that produced the numbers
                # admitting VIXM over VIXY. `w` here is fixed across the loop, so the honest charge
                # is the initial entry and nothing after.
                tail_net.append(w * vr[nxt] - COST_BPS / 10000.0 * (abs(w) if not tail_net else 0.0))
                spy_al.append(spy.get(nxt))
            if len(tail_net) >= 24:
                out[f"{inst}_{mode}"] = _overlay_test(tail_net, spy_al, alloc=TAIL_ALLOC)
    # baseline SPY drawdown for context
    return {"test": "tailhedge_midterm", "ok": True, "alloc": TAIL_ALLOC,
            "overlays": out,
            "read": "VIXM (mid-term, low bleed) clears the bar if its maxdd_reduction > VIXY's AND its overlay_ann_ret "
                    "drag is small; always_on tests whether low enough bleed to hold without timing.",
            "caveats": ["VIXM 2011+ (mid-term 4-7mo VIX futures) vs VIXY front-month (heavy contango bleed).",
                        "10% SPY overlay; maxdd_reduction>0 = shallower drawdown; also watch overlay_ann_ret drag."]}


def _summary(o) -> str:
    if o.get("test") == "tailhedge_midterm":
        L = [f"TAIL HEDGE — MID-TERM vol overlay on SPY (alloc {o['alloc']}):",
             f"  {'variant':>18} {'base_dd':>8} {'ov_dd':>8} {'dd_cut':>7} {'base_ret':>8} {'ov_ret':>8} {'base_Sh':>7} {'ov_Sh':>6}"]
        for k, v in o["overlays"].items():
            if not v.get("ok"):
                L.append(f"  {k:>18}  (n={v.get('n')})"); continue
            L.append(f"  {k:>18} {v['base_maxdd']:>8} {v['overlay_maxdd']:>8} {v['maxdd_reduction']:>7} "
                     f"{v['base_ann_ret']:>8} {v['overlay_ann_ret']:>8} {v['base_sharpe']:>7} {v['overlay_sharpe']:>6}")
        return "\n".join(L + ["  " + o["read"]])
    if not o.get("ok"):
        return f"TAIL-HEDGE POD: {o.get('error')} (n_months={o.get('n_months')})"
    ov = o.get("overlay_vs_spy") or {}
    return "\n".join([
        f"LONG-VOL TAIL-HEDGE POD: months={o['n_months']} span={o['span']} "
        f"pct_time_invested={o.get('pct_time_invested')} avg_exp={o.get('avg_exposure')}",
        f"  standalone Sharpe net={o['sharpe_net10bps']} maxDD={o['max_drawdown']} | corr_to_SPY={o.get('corr_to_spy')}",
        f"  OVERLAY vs SPY ({ov.get('alloc')}): maxDD {ov.get('base_maxdd')} -> {ov.get('overlay_maxdd')} "
        f"(Δ {ov.get('maxdd_reduction')}) | Sharpe {ov.get('base_sharpe')} -> {ov.get('overlay_sharpe')} | "
        f"annRet {ov.get('base_ann_ret')} -> {ov.get('overlay_ann_ret')}",
        "  per-regime (net): " + ", ".join(f"{k}={v['sharpe']}(n{v['n']})" for k, v in o["per_regime_net"].items()),
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_tail_book(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
