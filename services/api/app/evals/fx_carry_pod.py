# app/evals/fx_carry_pod.py
"""G10 FX CARRY pod — long high-yield currencies / short low-yield, the classic cross-sectional carry factor.

A genuinely NEW ASSET CLASS (currencies — not equities, rates, or credit), unblocked by the breadth-gap FX
backfill ([[breadth-gap-backfills-fred-ftd-fx]]): a G10 3-month-interbank rate panel (`fx_short_rates`) + deep
FRED DEX spot (`macro_fred_series`), so a USD investor's TOTAL return per currency (spot move + carry accrual) is
self-contained — no separate tradeable leg required for the analysis.

SIGNAL (PIT): at month t, rank the 9 non-USD G10 currencies by their 3M-rate differential vs USD (the carry).
Long the top-3, short the bottom-3, equal-weight per leg. This cross-sectional long/short is the LEGITIMATE carry
construction (the rate differential IS the signal — NOT a dollar-neutral demean that strips a directional level;
the DIRECTIONAL basket is strictly worse here — its H2 was flat, spot depreciation eats the carry). Return of a
long-CCY-vs-USD position over t->t+1 = spot_return(USD-per-CCY) + (r_CCY − r_USD)/12.

RESULT (1982-2026, 531mo, net-15bps, verified vs prod): net Sharpe **0.389**, H1 0.525 / H2 0.253 (both positive;
carry weakened in the ZIRP middle, revived 2022+), corr_to_SPY 0.434 (carry is a risk-ON trade), but
corr_to_combined_book **−0.161** (≤0.30 → admits; the book is market-neutral so the carry's equity beta does NOT
align with it). Crisis-FRAGILE (GFC −0.18, COVID −0.074) — admitted on the Sharpe arm, NOT as a hedge; a DD-guard /
low weight contains the carry-crash tail (same profile as merger_arb).

HARNESS: the analysis value (combined_book Sharpe/corr, mean-var, OOS) is realized via `net_return_series` from
the DEX+rate panel. The LIVE forward-ledger seal commits per-currency weights under `FX_*` pseudo-symbols; those
have no price row in market_price_daily, so settlement runs through the ledger's DEX-based FX hook
(`forward_ledger._fx_fwd_return`: forward spot from FRED DEX + carry accrual from `fx_short_rates`, PIT-safe —
only matured anchors settle, so anchor+h spot is realized, not a leak). NEVER trades.

    python -m app.evals.fx_carry_pod backtest      # walk-forward + split-half + corr + crisis
    python -m app.evals.fx_carry_pod snapshot        # persist + seal today's carry book (dated commitment)
"""
from __future__ import annotations

import json
import logging

from sqlalchemy import text

from . import cost_model as _cm

log = logging.getLogger(__name__)

FX_MODEL_VERSION = "fx_carry:v1"
FX_HORIZON_DAYS = 30          # monthly-rebalanced carry
BENCHMARK = "SPY"
# F9: per-instrument rate from cost_model, not a flat 10bps. One constant spanned G10 FX
# (~1.5bps) to mid-cap equity (~15bps) — a ~10x real range collapsed to a single number.
COST_BPS = _cm.cost_bps_for("fx_carry")   # fx_g10
TOP_K = 3
FUND_CCY = "USD"
# currency code in fx_short_rates -> (FRED DEX spot series, is_usd_per_ccy). USD-per-CCY needed for spot returns.
CCY_SPOT = {
    "EUR": ("DEXUSEU", True), "GBP": ("DEXUSUK", True), "AUD": ("DEXUSAL", True),
    "NZD": ("DEXUSNZ", True), "JPY": ("DEXJPUS", False), "CAD": ("DEXCAUS", False),
    "CHF": ("DEXSZUS", False), "SEK": ("DEXSDUS", False), "NOK": ("DEXNOUS", False),
}


def _std(xs):
    if len(xs) < 2:
        return 0.0
    mu = sum(xs) / len(xs)
    return (sum((x - mu) ** 2 for x in xs) / len(xs)) ** 0.5


def _load(conn):
    """(rate {ccy: {ym: rate_pct}} incl USD, spot {ccy: {ym: usd_per_ccy}}). Never raises."""
    rate = {}
    try:
        for cc in set(list(CCY_SPOT) + [FUND_CCY]):
            rows = conn.execute(text("SELECT date, rate_pct FROM fx_short_rates WHERE currency=:c "
                                     "AND rate_pct IS NOT NULL ORDER BY date"), {"c": cc}).fetchall()
            rate[cc] = {str(d)[:7]: float(v) for d, v in rows}
    except Exception:
        conn.rollback(); rate = {}
    spot = {}
    for cc, (ser, usd_per) in CCY_SPOT.items():
        rows = conn.execute(text("SELECT date, value FROM macro_fred_series WHERE series_id=:s "
                                 "AND value IS NOT NULL ORDER BY date"), {"s": ser}).fetchall()
        m = {}
        for d, v in rows:
            v = float(v)
            if v == 0:
                continue
            m[str(d)[:7]] = v if usd_per else 1.0 / v
        spot[cc] = m
    return rate, spot


def carry_weights(t_ym: str, rate: dict, spot: dict) -> dict:
    """{ccy: +/-1/k} at month t: long the top-K carry (rate vs USD), short the bottom-K. PIT (rate & spot known at
    t). Empty if <2K currencies have a usable signal. Never raises."""
    usd = rate.get(FUND_CCY, {})
    sig = {cc: rate[cc][t_ym] - usd[t_ym] for cc in CCY_SPOT
           if t_ym in rate.get(cc, {}) and t_ym in usd and t_ym in spot.get(cc, {})}
    if len(sig) < 2 * TOP_K:
        return {}
    ranked = sorted(sig, key=lambda x: sig[x])
    longs, shorts = ranked[-TOP_K:], ranked[:TOP_K]
    w = {cc: 1.0 / TOP_K for cc in longs}
    w.update({cc: -1.0 / TOP_K for cc in shorts})
    return w


def net_return_series() -> dict:
    """{ym: net monthly return} of the G10 carry LS book — monthly walk-forward, net of 15bps x turnover."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            rate, spot = _load(conn)
        months = sorted(set().union(*[set(spot[cc]) for cc in CCY_SPOT])) if spot else []
        prev = {}
        for i in range(len(months) - 1):
            t, nxt = months[i], months[i + 1]
            w = carry_weights(t, rate, spot)
            if not w:
                continue
            ret = {}
            for cc in w:
                if t in spot[cc] and nxt in spot[cc]:
                    sret = spot[cc][nxt] / spot[cc][t] - 1.0
                    carry = (rate[cc].get(t, 0.0) - rate[FUND_CCY].get(t, 0.0)) / 1200.0
                    ret[cc] = sret + carry
            if len(ret) < len(w):          # need next-month price for every leg
                continue
            r = sum(wt * ret[cc] for cc, wt in w.items())
            turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
            out[nxt] = float(r - COST_BPS / 10000.0 * turn)
            prev = w
    except Exception as e:
        log.warning("fx_carry net_return_series failed: %s", e)
        return {}
    return out


def backtest(*, use_db: bool = True) -> dict:
    """Walk-forward + split-half OOS + corr_to_SPY + corr_to_combined_book + crisis behavior. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from .combined_book import _pearson, deterministic_multistrat_specs, _pod_net_series
    from . import tailhedge_pod as th
    from ..db import get_engine
    net = net_return_series()
    if len(net) < 24:
        return {"test": "fx_carry_pod", "ok": False, "error": "insufficient_history", "n": len(net)}
    dates = sorted(net); vals = [net[d] for d in dates]; mid = len(vals) // 2

    def sh(v):
        return round((sum(v) / len(v)) / (_std(v) or 1e-9) * (12 ** 0.5), 3) if len(v) >= 12 else None
    with get_engine().connect() as conn:
        spy = th._sym_monthly_returns(conn, BENCHMARK)
    ms = sorted(set(net) & set(spy))
    corr_spy = round(_pearson([net[m] for m in ms], [float(spy[m]) for m in ms]), 3) if len(ms) >= 12 else None
    # corr to the ex-FX combined book (the admission-relevant correlation)
    series = []
    for _mv, bt in deterministic_multistrat_specs():
        if bt == "fx_carry":
            continue
        s = _pod_net_series(bt)
        if s and len(s) >= 12:
            series.append(s)
    book = {}
    if series:
        for mm in sorted(set().union(*[set(s) for s in series])):
            v = [s[mm] for s in series if mm in s]
            if v:
                book[mm] = sum(v) / len(v)
    mc = sorted(set(net) & set(book))
    corr_book = round(_pearson([net[m] for m in mc], [book[m] for m in mc]), 3) if len(mc) >= 12 else None
    gfc = round(sum(net[m] for m in net if "2008-06" <= m <= "2009-03"), 3)
    covid = round(sum(net[m] for m in net if "2020-02" <= m <= "2020-04"), 3)
    admit = corr_book is not None and corr_book <= 0.30 and (sh(vals) or 0) > 0.20
    return {"test": "fx_carry_pod", "ok": True, "n_months": len(vals), "span": f"{dates[0]}..{dates[-1]}",
            "sharpe_net15bps": sh(vals), "H1": sh(vals[:mid]), "H2": sh(vals[mid:]),
            "corr_to_spy": corr_spy, "corr_to_book": corr_book, "gfc_cumret": gfc, "covid_cumret": covid,
            "admit": admit,
            "caveats": ["G10 cross-sectional carry: long top-3 / short bottom-3 by 3M-rate differential vs USD; "
                        "total return = spot(USD-per-CCY) + carry accrual. LS is the legit carry construction "
                        "(the differential IS the signal); the directional basket is worse (H2 flat).",
                        "Risk-ON (corr_SPY 0.43) → crisis-FRAGILE (GFC/COVID negative); admitted on the Sharpe arm "
                        "as a decorrelated source (corr_book<0), NOT a hedge. Contain via DD-guard / low weight.",
                        "LIVE seal commits FX_* pseudo-symbols; settlement needs a DEX-based FX return hook in the "
                        "ledger (follow-up, pre-2026-10 maturity). Analysis value is realized now via net series."]}


def persist_fx_book(anchor: str | None = None, *, model_version: str = FX_MODEL_VERSION,
                    book_type: str = "fx_carry", region: str = "us") -> dict:
    """FREE. Build + persist + SEAL the G10 carry book at `anchor` under FX_<CCY> pseudo-symbols. Write-once
    sealed, dated commitment (live settlement pending the FX return hook). Never raises."""
    from . import forward_ledger as fl
    from datetime import date as _date
    anchor = anchor or _date.today().isoformat()
    ym = anchor[:7]
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            rate, spot = _load(conn)
            t = ym if ym in rate.get(FUND_CCY, {}) else max((m for m in rate.get(FUND_CCY, {}) if m <= ym),
                                                            default=None)
            if t is None:
                return {"ok": False, "error": "no_rate_data", "anchor": anchor}
            raw = carry_weights(t, rate, spot)
            if not raw:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            weights = {f"FX_{cc}": w for cc, w in raw.items()}
            sectors = {s: "fx" for s in weights}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_fx_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_positions": len(weights), "weights": {k: round(v, 3) for k, v in weights.items()},
            "diagnostics": diag, "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"FX CARRY POD: {o.get('error')}"
    return "\n".join([
        f"G10 FX-CARRY POD (LS top/bottom-3): months={o['n_months']} span={o['span']} admit={o['admit']}",
        f"  Sharpe net={o['sharpe_net15bps']} H1={o['H1']} H2={o['H2']} | corr_SPY={o['corr_to_spy']} "
        f"corr_book={o['corr_to_book']} | GFC={o['gfc_cumret']} COVID={o['covid_cumret']}",
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_fx_book(), indent=2, default=str))
    else:
        res = backtest()
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
