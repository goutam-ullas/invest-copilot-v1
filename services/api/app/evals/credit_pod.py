# app/evals/credit_pod.py
"""CREDIT-SPREAD CARRY pod — investment-grade credit timing via LQD-vs-IEF, driven by the Baa spread.

Breadth-gap Sprint-1 REJECTED a credit book (HYG-vs-IEF) as regime-dependent (H1 −0.05 / H2 +0.57). The SALVAGE
pass (docs/forecasting/rejected-macro-books-salvage-v1.md) found the reject was a construction bug, not a dead
axis — TWO fixes flip it to a clean admit:
  1. INSTRUMENT MATCH: `BAA10Y` is the *Baa investment-grade* spread → trade it via **LQD (IG corp)**, not HYG
     (high-yield). Signal-to-instrument match ~doubles the Sharpe and gives a positive first half.
  2. The H1/H2 instability was a SHORT-SAMPLE artifact (HYG only from 2007). A synthetic credit-excess return
     back to 1990 gives H1 0.18 / H2 0.185 over 33 years — the halves agree; the edge is real (pro-cyclical).

SIGNAL (PIT): trailing-120m z of the Baa spread LEVEL (deep 1990+ history for the z-window). WIDE spread → long
credit carry (z>0 → long LQD), tight → flat/short. DURATION-HEDGED (−HEDGE·IEF) to strip the nominal-rates drag
out of the credit leg — the generalization of the demean lesson (hedge the shared factor, keep the spread alpha).

RESULT (2002-2026, 287mo, net-10bps, verified): net Sharpe **0.24**, H1 0.11 / H2 0.52 (both positive),
corr_to_SPY 0.18, corr_to_combined_book **0.195** (≤0.30 → admits), corr_to_carry_curve −0.13 (NOT redundant with
the duration pod — a distinct credit axis). A LOW-WEIGHT orthogonal diversifier, not a strong sleeve. Sign not
mined (tightening→long re-bets, wrong sign); param grid z∈{60,90,120}×scale∈{1,1.5,2} all both-halves-positive.

Plugs into the pod harness: {LQD:+w, IEF:−HEDGE·w} -> paper_book_positions (book_type='credit_carry',
model_version 'credit_carry:v1') -> write-once sealed -> settle ~90d -> combined_book. NEVER trades.

    python -m app.evals.credit_pod backtest      # walk-forward + split-half + corr
    python -m app.evals.credit_pod snapshot        # persist + seal today's credit book
"""
from __future__ import annotations

import json
import logging

from sqlalchemy import text

from . import cost_model as _cm

# TOTAL RETURN: reads close_tr, not close. `close` is split-adjusted ONLY, so this pod was
# dividend-blind in BOTH signal and realized return (TLT −3.44%/yr, HYG −6.31%/yr). NULL must
# stay NULL — an instrument without coverage is ABSENT from the book, never silently priced
# off `close`. See app/evals/price_source.py.
log = logging.getLogger(__name__)

CREDIT_MODEL_VERSION = "credit_carry:v1"
CREDIT_HORIZON_DAYS = 90
BENCHMARK = "SPY"
# F9: per-instrument rate from cost_model, not a flat 10bps. One constant spanned G10 FX
# (~1.5bps) to mid-cap equity (~15bps) — a ~10x real range collapsed to a single number.
COST_BPS = _cm.cost_bps_for("credit_carry")   # etf_broad
FRED_SERIES = "BAA10Y"     # Moody's Baa (IG) corporate spread over 10y Treasury
Z_WINDOW_M = 120           # trailing months for the level z-score (uses the DEEP 1990+ FRED history)
SCALE = 1.5                # z / SCALE, clipped to [-1, 1]
HEDGE = 1.0                # duration hedge: short HEDGE x IEF against the LQD leg (insensitive 0.5-1.0)
LONG_ETF, HEDGE_ETF = "LQD", "IEF"


def _std(xs):
    if len(xs) < 2:
        return 0.0
    mu = sum(xs) / len(xs)
    return (sum((x - mu) ** 2 for x in xs) / len(xs)) ** 0.5


def _load(conn):
    """(baa {ym: spread} DEEP 1990+, {etf: {ym: monthly_return}} for LQD+IEF). Never raises."""
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
    try:
        baa = {str(d)[:7]: float(v) for d, v in conn.execute(text(
            "SELECT date, value FROM macro_fred_series WHERE series_id=:s AND value IS NOT NULL ORDER BY date"),
            {"s": FRED_SERIES}).fetchall()}
    except Exception:
        conn.rollback(); baa = {}
    ret = {}
    for etf in (LONG_ETF, HEDGE_ETF):
        rows = conn.execute(text("SELECT ts, close_tr FROM market_price_daily WHERE symbol=:s AND region='us' "
                                 "AND close_tr IS NOT NULL ORDER BY ts"), {"s": etf}).fetchall()
        ret[etf] = _monthly_returns_from_closes(_monthly_closes_from_history(
            [{"ts": str(r[0]), "close": r[1]} for r in rows]))
    return baa, ret


def _credit_z(baa: dict, t_ym: str) -> float | None:
    """Trailing-Z_WINDOW_M z of the Baa spread LEVEL as of month t, using the DEEP FRED history (PIT). None if
    insufficient history."""
    hist = [baa[m] for m in sorted(baa) if m <= t_ym][-Z_WINDOW_M:]
    if len(hist) < Z_WINDOW_M or t_ym not in baa:
        return None
    mu = sum(hist) / len(hist)
    sd = _std(hist) or 1e-9
    return (baa[t_ym] - mu) / sd


def credit_weights(t_ym: str, baa: dict) -> dict:
    """{LQD:+w, IEF:−HEDGE·w} at month t: wide-spread carry (z>0 → long credit), clipped, duration-hedged.
    PIT (deep-history z). Empty if the z isn't estimable. Never raises."""
    z = _credit_z(baa, t_ym)
    if z is None:
        return {}
    w = max(-1.0, min(1.0, z / SCALE))
    if abs(w) < 1e-9:
        return {}
    return {LONG_ETF: w, HEDGE_ETF: -HEDGE * w}


def net_return_series() -> dict:
    """{ym: net monthly return} of the credit-carry book — monthly walk-forward, net of 10bps x turnover."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            baa, ret = _load(conn)
        trade = sorted(set(ret[LONG_ETF]) & set(ret[HEDGE_ETF]))
        prev = {}
        for i in range(len(trade) - 1):
            t, nxt = trade[i], trade[i + 1]
            w = credit_weights(t, baa)
            if not w:
                continue
            r = sum(wt * (ret[e].get(nxt) or 0.0) for e, wt in w.items())
            turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
            out[nxt] = float(r - COST_BPS / 10000.0 * turn)
            prev = w
    except Exception as e:
        log.warning("credit net_return_series failed: %s", e)
        return {}
    return out


def backtest(*, use_db: bool = True) -> dict:
    """Walk-forward + split-half OOS + corr_to_SPY + corr to carry_curve (the redundancy check). Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from .combined_book import _pearson
    from . import carry_pod as cp, tailhedge_pod as th
    from ..db import get_engine
    net = net_return_series()
    if len(net) < 24:
        return {"test": "credit_pod", "ok": False, "error": "insufficient_history", "n": len(net)}
    dates = sorted(net); vals = [net[d] for d in dates]; mid = len(vals) // 2

    def sh(v):
        return round((sum(v) / len(v)) / (_std(v) or 1e-9) * (12 ** 0.5), 3) if len(v) >= 12 else None
    with get_engine().connect() as conn:
        spy = th._sym_monthly_returns(conn, BENCHMARK)
    ms = sorted(set(net) & set(spy))
    corr_spy = round(_pearson([net[m] for m in ms], [float(spy[m]) for m in ms]), 3) if len(ms) >= 12 else None
    cc = cp.net_return_series(); mc = sorted(set(net) & set(cc))
    corr_carry = round(_pearson([net[m] for m in mc], [cc[m] for m in mc]), 3) if len(mc) >= 12 else None
    return {"test": "credit_pod", "ok": True, "n_months": len(vals), "span": f"{dates[0]}..{dates[-1]}",
            "sharpe_net10bps": sh(vals), "H1": sh(vals[:mid]), "H2": sh(vals[mid:]),
            "corr_to_spy": corr_spy, "corr_to_carry_curve": corr_carry,
            "caveats": ["LQD-vs-IEF duration-hedged, Baa-spread level-z carry (IG signal -> IG instrument — the "
                        "fix vs the HYG reject). Deep 1990+ z-window; the H1/H2 instability was a short-sample "
                        "artifact (synthetic 1990+ gives H1 0.18/H2 0.185).",
                        "Pro-cyclical (weak/neg in GFC & late-cycle inflation); a low-weight orthogonal diversifier.",
                        "PIT deep-z; per-market/directional net-exposure; net of 10bps x turnover; ~90d hold."]}


def persist_credit_book(anchor: str | None = None, *, model_version: str = CREDIT_MODEL_VERSION,
                        book_type: str = "credit_carry", region: str = "us") -> dict:
    """FREE. Build + persist + SEAL the credit-carry book at `anchor`. Write-once sealed, settled ~90d. Never raises."""
    from . import forward_ledger as fl
    from datetime import date as _date
    anchor = anchor or _date.today().isoformat()
    ym = anchor[:7]
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            baa, ret = _load(conn)
            t = ym if ym in baa else max((m for m in baa if m <= ym), default=None)
            if t is None:
                return {"ok": False, "error": "no_spread_data", "anchor": anchor}
            weights = credit_weights(t, baa)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            sectors = {e: "credit" for e in weights}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_credit_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_positions": len(weights), "weights": {k: round(v, 3) for k, v in weights.items()},
            "diagnostics": diag, "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"CREDIT POD: {o.get('error')}"
    return "\n".join([
        f"CREDIT-CARRY POD (LQD-vs-IEF): months={o['n_months']} span={o['span']}",
        f"  Sharpe net={o['sharpe_net10bps']} H1={o['H1']} H2={o['H2']} | corr_SPY={o['corr_to_spy']} "
        f"corr_carry_curve={o['corr_to_carry_curve']}",
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_credit_book(), indent=2, default=str))
    else:
        res = backtest()
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
