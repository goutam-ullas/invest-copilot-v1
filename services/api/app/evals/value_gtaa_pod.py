# app/evals/value_gtaa_pod.py
"""CROSS-ASSET VALUE / GTAA pod — long the cheap asset class, short the rich, by long-horizon reversal.

A DIFFERENT CONSTRUCTION, not a different equity signal: relative VALUE across asset classes (equities, bonds,
gold, commodities, REITs, credit). Value here is the canonical cross-asset measure from Asness-Moskowitz-Pedersen
"Value and Momentum Everywhere": the 5-year-ago price vs today (skipping the most recent month to avoid momentum
contamination) — an asset that has FALLEN over the long horizon is "cheap" -> LONG; one that has run up is "rich"
-> SHORT. This is CONTRARIAN, so it is structurally decorrelated from the two momentum-family pods (trend =
time-series momentum, carry = curve-timed duration) — value and momentum are the classic negatively-correlated
pair. Whether it actually diversifies OUR book is decided empirically (corr_to_SPY + corr to the existing pods +
pod_admission), like every pod.

SIGNAL (per anchor month, PIT): for each asset, value_raw = log(close[ym-skip-lookback] / close[ym-skip]) (>0 if
the price fell over the 5y window ending 1m ago = cheap). Each asset's value_raw is z-scored vs its OWN trailing
history (so "cheap FOR equity" is comparable to "cheap FOR gold"), then cross-sectionally DEMEANED -> a
dollar-neutral L/S book, gross-normalized to 1. Monthly rebalance, 1-month hold. Deterministic + PIT (prices <=
anchor) -> a clean deep backtest (~2013+, gated by the 5y-lookback + z-history depth on the 2006-start ETFs).

Plugs into the pod harness: {ETF: weight} -> paper_book_positions (book_type='xasset_value', own model_version
'xasset_value:v1', 90d horizon) -> write-once sealed -> combined_book. NEVER trades or moves money.

RESULT (2026-07-26, 2010-11..2026-06, 188 months): the pod is BEAUTIFULLY DECORRELATED but has NO EDGE in-sample.
  * corr to the hedge sleeve (rotation+trend+carry) = -0.30; corr to trend -0.29, rotation -0.22, carry -0.12,
    SPY +0.21 -> genuinely diversifying against EVERY existing pod (as value/momentum theory predicts).
  * BUT net Sharpe = -0.33 (maxDD -0.53) -> it LOSES money standalone. `pod_admission` REJECTS: a decorrelated
    money-loser dilutes the book ("low correlation but ~zero standalone alpha and not a crisis hedge").
  -> NOT admitted, NOT sealed, NOT in default_multistrat_specs. The negative Sharpe is a REGIME story: 2010-2026
     was a momentum-dominated decade and cross-asset value/reversal had a historic drawdown (long the cheap-
     fallen assets that kept falling, short the risen that kept rising). It MIGHT work in a mean-reverting regime,
     but that cannot be banked in-sample; the forward ledger is the only arbiter if ever revisited. Same failure
     mode as forensic / carry-v2 / insider: decorrelation is plentiful on this data, decorrelated-WITH-EDGE is not.

E7-4 (2026-07-26, adversarial-review fixes tested on TOTAL-RETURN data via yfinance Adj Close): the fixes
IMPROVED but did NOT rescue value.
  * total-return + raw cross-sectional RANK (drop z-vs-own-history): net Sharpe -0.45 (coupon-blindness was NOT
    the main issue).
  * PER-MARKET TIMING geometry (z-vs-own-history -> directional, net-exposure allowed = the carry-v1 geometry):
    net Sharpe -0.05 (up from the demeaned -0.33). -> the per-market geometry RECOVERED most of the demean-lost
    alpha (~0.28 of Sharpe), CONFIRMING the systematic "dollar-neutral demean strips directional alpha" finding.
  -> but value stays EDGE-LESS (-0.05, still negative) on the 2005-2026 sample (value-hostile decade). NOT a
     rescue (unlike E7-2 universe_breadth / E7-3 tail-hedge which flipped to wins). The review was right about the
     MECHANISM (geometry matters) but value itself has no edge here; pre-2008 index-proxy history is the only
     remaining lever. IMPLICATION: the per-market-timing recovery makes E7-5 (COT per-market timing) higher-prior.

    python -m app.evals.value_gtaa_pod backtest     # deep monthly walk-forward + per-regime + corr_to_SPY
    python -m app.evals.value_gtaa_pod snapshot        # persist + seal today's value book (free)
"""
from __future__ import annotations

import json
import logging
import math
from collections import defaultdict

from sqlalchemy import text

from .rotation_pod import _next_ym

log = logging.getLogger(__name__)

VALUE_MODEL_VERSION = "xasset_value:v1"
VALUE_HORIZON_DAYS = 90
BENCHMARK = "SPY"
# one liquid, deep ETF per asset CLASS (all >= 2006-07 in market_price_daily; 5y-lookback -> backtest ~2013+):
#   equity SPY, long-duration bonds TLT, gold GLD, broad commodities DBC, REITs VNQ, high-yield credit HYG.
ASSETS = {"SPY": "equity", "TLT": "rates_long", "GLD": "gold", "DBC": "commodity", "VNQ": "reit", "HYG": "credit"}
LOOKBACK_M = 60            # 5-year value horizon (long-run reversal)
SKIP_M = 1                # skip the most recent month (avoid momentum contamination)
TRAIL_M = 60             # trailing window for the z-vs-own-history normalization (PIT)
COST_BPS = 10.0


def _ym_add(ym: str, k: int) -> str:
    """Shift a 'YYYY-MM' month by k months (k may be negative)."""
    y, m = int(ym[:4]), int(ym[5:7])
    idx = y * 12 + (m - 1) + k
    return f"{idx // 12}-{idx % 12 + 1:02d}"


def _monthly_closes(conn, symbol: str) -> dict:
    """{ 'YYYY-MM': month-end close } for an ETF from market_price_daily (reuses the macro monthly helpers)."""
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history
    rows = conn.execute(text("SELECT ts, close FROM market_price_daily WHERE symbol=:s AND region='us' "
                             "AND close IS NOT NULL ORDER BY ts"), {"s": symbol}).fetchall()
    return _monthly_closes_from_history([{"ts": str(r[0]), "close": r[1]} for r in rows])


def _monthly_returns(closes: dict) -> dict:
    from app.engines.macro_regime_outcomes import _monthly_returns_from_closes
    return _monthly_returns_from_closes(closes)


def _value_proxies(conn) -> dict:
    """{asset: {ym: value_raw}} — value_raw = log(close[ym-skip-lookback] / close[ym-skip]) (>0 = cheap, price
    fell over the 5y window ending `skip` months ago). PIT (uses only past closes). Never raises."""
    proxies: dict = {}
    for a in ASSETS:
        try:
            closes = _monthly_closes(conn, a)
        except Exception:
            conn.rollback(); closes = {}
        ser: dict = {}
        for ym in closes:
            recent = _ym_add(ym, -SKIP_M)
            old = _ym_add(ym, -(SKIP_M + LOOKBACK_M))
            pr, po = closes.get(recent), closes.get(old)
            if pr and po and pr > 0 and po > 0:
                ser[ym] = math.log(po / pr)          # price fell -> po>pr -> positive -> cheap -> long
        proxies[a] = ser
    return proxies


def _zc(vals):
    v = [x for x in vals if x is not None]
    if len(v) < 12:
        return None
    mu = sum(v) / len(v)
    sd = (sum((x - mu) ** 2 for x in v) / len(v)) ** 0.5
    return (mu, sd or 1.0)


def value_weights(ym: str, proxies: dict, *, trail: int = TRAIL_M) -> dict:
    """Cross-sectional VALUE L/S at month `ym`: each asset's value_raw z-scored vs its OWN trailing history (PIT,
    'cheap for itself'), then cross-sectionally DEMEANED (long relatively-cheap / short relatively-rich) and
    gross-normalized to 1. Net ~0. Assets without enough history are dropped. Mirrors carry_pod.xasset_weights."""
    zc = {}
    for asset, series in proxies.items():
        hist = [series[m] for m in sorted(series) if m < ym][-trail:]
        cur = series.get(ym) or (series.get(max((m for m in series if m <= ym), default=None)))
        st = _zc(hist)
        if cur is None or st is None:
            continue
        mu, sd = st
        zc[asset] = (cur - mu) / sd
    if len(zc) < 3:
        return {}
    mean_z = sum(zc.values()) / len(zc)
    raw = {a: (z - mean_z) for a, z in zc.items()}          # cross-sectional demean -> L/S
    gross = sum(abs(w) for w in raw.values())
    if gross <= 0:
        return {}
    return {a: w / gross for a, w in raw.items()}


def backtest(*, use_db: bool = True) -> dict:
    """Deep monthly walk-forward for the cross-asset value L/S: value-rank the assets at month t (prices <= t),
    hold t+1. Report Sharpe/maxDD, per-regime, net-of-cost, corr_to_SPY. Deterministic + PIT. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from ..db import get_engine
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .deep_backbone import _regime
    from .combined_book import _pearson
    with get_engine().connect() as conn:
        proxies = _value_proxies(conn)
        rets, spy = {}, None
        for a in ASSETS:
            rets[a] = _monthly_returns(_monthly_closes(conn, a))
        spy = rets[BENCHMARK]
    months = sorted(m for m in proxies[BENCHMARK] if all(_next_ym(m) in rets[a] for a in ASSETS))
    if len(months) < 24:
        return {"test": "value_gtaa", "ok": False, "error": "insufficient_history", "n_months": len(months)}
    net, gross_r, turns, prev, dates, net_exp = [], [], [], {}, [], []
    reg_ret = defaultdict(list)
    for i in range(len(months) - 1):
        t = months[i]; nxt = _next_ym(t)
        w = value_weights(t, proxies)
        if not w:
            continue
        r = sum(wt * (rets[a].get(nxt) or 0.0) for a, wt in w.items())
        turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
        gross_r.append(r); net.append(r - COST_BPS / 10000.0 * turn); turns.append(turn); prev = w
        net_exp.append(sum(w.values())); dates.append(nxt)
        reg_ret[_regime(f"{nxt}-15")].append(r - COST_BPS / 10000.0 * turn)
    if len(net) < 12:
        return {"test": "value_gtaa", "ok": False, "error": "too_few_anchors", "n": len(net)}
    ppy = 12.0
    _, _, sh_g = _sharpe(gross_r, ppy); _, _, sh_n = _sharpe(net, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(net)
    per_regime = {reg: {"n": len(v), "sharpe": (round(_sharpe(v, ppy)[2], 3) if len(v) >= 6 else None),
                        "mean_monthly": round(sum(v) / len(v), 4) if v else None} for reg, v in reg_ret.items()}
    aligned = [(net[i], spy.get(dates[i])) for i in range(len(net)) if spy.get(dates[i]) is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 12 else None
    return {"test": "value_gtaa", "ok": True, "n_months": len(net),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "avg_turnover": round(sum(turns) / len(turns), 3) if turns else None,
            "avg_net_exposure": round(sum(net_exp) / len(net_exp), 3) if net_exp else None,
            "sharpe_gross": round(sh_g or 0, 3), "sharpe_net10bps": round(sh_n or 0, 3),
            "max_drawdown": round(mdd or 0, 3), "calmar": round(calmar or 0, 3),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "per_regime_net": per_regime,
            "caveats": ["Cross-asset VALUE L/S {SPY, TLT, GLD, DBC, VNQ, HYG} = long-horizon (5y) reversal, "
                        "z-vs-own-history then cross-sectionally demeaned (dollar-neutral).",
                        "CONTRARIAN by construction -> the corr gate (corr_to_SPY + corr to trend/carry) decides "
                        "if it diversifies; value/momentum are classically negatively correlated.",
                        "~2013+ (5y lookback + z-history on the 2006-start ETFs) -> spans 2015/2018/2020/2022, "
                        "misses 2008. Monthly rebalance, 1-month hold; net of 10bps x turnover."]}


def value_return_series(anchors, *, horizon_months: int = 3) -> dict:
    """{anchor: realized return} — value-rank at each anchor's MONTH, hold `horizon_months` of the L/S book. For
    placing the value pod on the equity book's grid (cross-pod corr). Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out = {}
    try:
        with get_engine().connect() as conn:
            proxies = _value_proxies(conn)
            rets = {a: _monthly_returns(_monthly_closes(conn, a)) for a in ASSETS}
    except Exception as e:
        log.warning("value_return_series failed: %s", e)
        return {}
    for anchor in anchors:
        ym = str(anchor)[:7]
        w = value_weights(ym, proxies)
        if not w:
            continue
        acc = 0.0
        for a, wt in w.items():
            comp = 1.0
            for i in range(1, horizon_months + 1):
                mr = rets[a].get(_next_ym(ym, i))
                if mr is not None:
                    comp *= (1.0 + mr)
            acc += wt * (comp - 1.0)
        out[anchor] = acc
    return out


def net_return_series() -> dict:
    """{ym: net monthly return} of the value backtest — for cross-pod corr + PIT trailing-vol risk-parity."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            proxies = _value_proxies(conn)
            rets = {a: _monthly_returns(_monthly_closes(conn, a)) for a in ASSETS}
        months = sorted(m for m in proxies[BENCHMARK] if all(_next_ym(m) in rets[a] for a in ASSETS))
        prev = {}
        for t in months:
            nxt = _next_ym(t)
            w = value_weights(t, proxies)
            if not w:
                continue
            r = sum(wt * (rets[a].get(nxt) or 0.0) for a, wt in w.items())
            turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
            out[nxt] = r - COST_BPS / 10000.0 * turn; prev = w
    except Exception as e:
        log.warning("value net_return_series failed: %s", e)
        return {}
    return out


def persist_value_book(anchor: str | None = None, *, model_version: str = VALUE_MODEL_VERSION,
                       book_type: str = "xasset_value", region: str = "us") -> dict:
    """FREE. Build + persist + SEAL the cross-asset value book at `anchor`. DETERMINISTIC -> own model_version.
    Write-once sealed via the shared _persist_book. Never raises."""
    from . import forward_ledger as fl
    from datetime import date as _date
    anchor = anchor or _date.today().isoformat()
    ym = anchor[:7]
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            proxies = _value_proxies(conn)
            weights = value_weights(ym, proxies)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights,
                                            dict(ASSETS), region)
    except Exception as e:
        log.warning("persist_value_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_positions": len(weights), "weights": {k: round(v, 3) for k, v in weights.items()},
            "diagnostics": diag, "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"VALUE/GTAA POD: {o.get('error')} (n_months={o.get('n_months', o.get('n'))})"
    return "\n".join([
        f"CROSS-ASSET VALUE POD (5y reversal): months={o['n_months']} span={o['span']} "
        f"avg_net_exp={o.get('avg_net_exposure')}",
        f"  Sharpe gross={o['sharpe_gross']} net10bps={o['sharpe_net10bps']} maxDD={o['max_drawdown']} "
        f"calmar={o['calmar']} turnover={o['avg_turnover']} | corr_to_SPY={o.get('corr_to_spy')}",
        "  per-regime (net): " + ", ".join(f"{k}={v['sharpe']}(n{v['n']})" for k, v in o["per_regime_net"].items()),
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_value_book(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
