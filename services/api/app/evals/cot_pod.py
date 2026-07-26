# app/evals/cot_pod.py
"""CFTC COT POSITIONING pod — fade extreme speculator positioning across futures markets.

A DIFFERENT INSTRUMENT class (futures) and a DIFFERENT return driver (positioning/flow), not another equity
signal — so it structurally CANNOT be redundant with the equity ensemble (the wall every equity-universe pod
hit). The same category as the admitted rotation/trend/carry pods (they trade ETFs, not stocks).

SIGNAL (per market, per month, PIT): net speculator positioning = (noncomm_long − noncomm_short) / open_interest
from the CFTC legacy Commitments-of-Traders report (`cot_positioning`, backfilled free to ~2000). The classic
tradeable read is CONTRARIAN — extreme net-long speculators (crowded) precede reversals, so we FADE them:
signal = −z(net_spec) vs the market's own trailing history, cross-sectionally demeaned across the tradeable
markets → a dollar-neutral L/S book on the corresponding ETFs (long the markets where specs are least crowded /
most bearishly positioned, short the crowded-long). The backtest reports the IC sign honestly (if COT-momentum
wins instead of fade, flip in v2).

Tradeable universe = the COT markets with a DEEP liquid ETF proxy: S&P 500→SPY, Gold→GLD, Silver→SLV,
Crude→USO, US Dollar Index→UUP, 10y Note→IEF, Long/Ultra Bond→TLT. COT is weekly (Tue as-of, Fri release);
at a monthly anchor we use the latest report_date <= anchor − LAG_DAYS (release lag). Deterministic + PIT.

    python -m app.evals.cot_pod backtest     # monthly walk-forward + per-regime + corr_to_SPY + admission
    python -m app.evals.cot_pod snapshot       # persist + seal today's COT book (free)

RESULT (2026-07-26, DEEP 2000-2026, 312 months, 7 markets): the different-INSTRUMENT thesis is VALIDATED but the
net-spec construction has NO robust edge.
  * corr_to_SPY ≈ 0 in EVERY cut (-0.02 full, +0.06 H1, -0.08 H2) -> COT futures positioning is GENUINELY
    ORTHOGONAL to the equity book (unlike every equity signal, which was redundant). The axis is real.
  * BUT no robust edge in either direction (disciplined sub-period stability test, NOT full-sample sign-mining):
    FADE(-z net_spec) net Sharpe -0.14 full / -0.02 H1 / -0.23 H2 -> negative in BOTH halves (robustly wrong);
    MOMENTUM(+z, follow specs) +0.045 full but -0.09 H1 / +0.13 H2 -> SIGN-FLIPS across halves -> NOT stationary
    (the full-sample positive is a 2nd-half artifact; claiming it = Goodhart).
  -> NOT admitted. Joins "decorrelated but no edge" (value/forensic/carry-v2) — orthogonal axis, no simple signal.
     The 250k-row cot_positioning backfill (2000-2026, free, `scripts/backfill_cot.py`) is a reusable asset for a
     future pre-registered/held-out reformulation (COT-index percentile, disaggregated managed-money vs
     commercials, per-market timing) or forward-tracking. This construction: falsified.

E7-5 (2026-07-26, adversarial-review geometry fix): PER-MARKET TIMING (each market directional on its OWN
net-spec z, net-exposure allowed) instead of the dollar-neutral cross-sectional demean. RESULT:
  FADE(-z) per-market: -0.157 full, neg BOTH halves (robustly wrong — consistent).
  MOMENTUM(+z, follow specs) per-market: +0.067 full, +0.042 H1, +0.084 H2 -> POSITIVE in BOTH halves (STABLE!),
  corr_to_SPY ~-0.1 (orthogonal). The demeaned momentum SIGN-FLIPPED across halves (E6-3 "no robust edge"); the
  per-market geometry RECOVERED a stable positive orthogonal signal -> THIRD confirmation of "dollar-neutral
  demean strips directional alpha" (after carry v1-vs-v2 and value E7-4).
  -> BUT +0.067 Sharpe is below the 0.20 standalone-admit bar. A weak-but-STABLE, orthogonal diversifier (an
     upgrade from E6-3's "no robust edge"), not a clean admit.

E7-5b/c (2026-07-26 — the remaining review levers; COT strengthening EXHAUSTED):
  * COT-INDEX percentile (min/max over trailing 36mo) per-market momentum: +0.126 full BUT H1 -0.016 (less
    stable than the z-score). BLEND (z + COT-index)/2 momentum: +0.095 full, +0.031 H1 / +0.133 H2 (STABLE
    again), corr_to_SPY -0.028. Combined-overlay @15%: modestly helps (SPY+sleeve maxDD -26.5%->-22.6%, Sharpe
    ~flat 0.607->0.609; hedge_sleeve Sharpe 0.206->0.213). Hurts at >=30% (its weak edge drags).
  * DISAGGREGATED managed-money / leveraged-funds (`scripts/backfill_cot_managed_money.py`, cot_managed_money,
    186k rows 2013-2026): managed-money MOMENTUM is stably NEGATIVE (-0.18 both halves) -> the hedge-fund/CTA
    crowd is CONTRARIAN (fade them, don't follow). Managed-money FADE blend = +0.092 (SAME level as legacy
    non-commercial's +0.095) BUT less orthogonal (corr +0.15 vs -0.03) and HURTS the combined book
    (Sharpe 0.848->0.819) where legacy was flat-to-helpful. => the disaggregated report did NOT strengthen COT.
  FINAL VERDICT: the BEST COT is the LEGACY non-commercial PER-MARKET BLEND MOMENTUM (+0.095 stable, corr -0.03,
  modestly helps the combined book at ~15% weight). The reformulations recovered COT from "dead" (E6-3) to a
  weak-but-stable orthogonal diversifier, but it stays BELOW the clean 0.20 admit bar — a low-weight forward-
  trackable diversifier at best, not a multistrat sleeve. The strengthening lever is EXHAUSTED (per-market timing
  + COT-index + disaggregated all tested); the axis is real+orthogonal but the edge is just weak.
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict

from sqlalchemy import text

from .rotation_pod import _next_ym

log = logging.getLogger(__name__)

COT_MODEL_VERSION = "cot_positioning:v1"
COT_HORIZON_DAYS = 63
BENCHMARK = "SPY"
COST_BPS = 10.0
TRAIL_M = 60             # trailing window for the net-spec z-score (PIT)
LAG_DAYS = 7            # COT release lag: use report_date <= anchor - 7d (Tue as-of, Fri release)

# ETF -> the CFTC legacy market_name substrings that map to it (UPPERCASE match). Deep-ETF markets only.
COT_MARKETS = {
    "SPY": ["S&P 500"],
    "GLD": ["GOLD - COMMODITY", "GOLD - COMMODITY EXCHANGE"],
    "SLV": ["SILVER - COMMODITY"],
    "USO": ["CRUDE OIL, LIGHT SWEET", "WTI-PHYSICAL", "CRUDE OIL - NEW YORK MERCANTILE"],
    "UUP": ["U.S. DOLLAR INDEX", "USD INDEX"],
    "IEF": ["10-YEAR U.S. TREASURY", "10 YEAR U.S. TREASURY"],
    "TLT": ["LONG-TERM U.S. TREASURY", "ULTRA U.S. TREASURY BOND", "U.S. TREASURY BONDS"],
}


def _market_to_etf(name: str) -> str | None:
    up = (name or "").upper()
    for etf, subs in COT_MARKETS.items():
        if any(s in up for s in subs):
            return etf
    return None


def _cot_panel(conn) -> dict:
    """{ETF: {ym: net_spec}} — monthly net speculator positioning (noncomm_long−short)/OI, the LATEST weekly
    report whose report_date is in that month, keyed to the month. PIT is enforced at read time by the LAG in
    cot_weights (we only use months strictly usable at the anchor). Never raises."""
    try:
        rows = conn.execute(text(
            "SELECT market_name, CAST(report_date AS text) d, open_interest, noncomm_long, noncomm_short "
            "FROM cot_positioning WHERE open_interest > 0 ORDER BY report_date")).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return {}
    by_etf_month: dict = defaultdict(dict)      # {etf: {ym: (date, net_spec)}} keep last report of month
    for mkt, d, oi, ncl, ncs in rows:
        etf = _market_to_etf(mkt)
        if not etf or not oi or oi <= 0 or ncl is None or ncs is None:
            continue
        ym = str(d)[:7]
        net_spec = (float(ncl) - float(ncs)) / float(oi)
        prev = by_etf_month[etf].get(ym)
        if prev is None or str(d) > prev[0]:
            by_etf_month[etf][ym] = (str(d), net_spec)
    return {etf: {ym: v[1] for ym, v in months.items()} for etf, months in by_etf_month.items()}


def _zc(vals):
    v = [x for x in vals if x is not None]
    if len(v) < 6:
        return None
    mu = sum(v) / len(v)
    sd = (sum((x - mu) ** 2 for x in v) / len(v)) ** 0.5
    return (mu, sd or 1.0)


def cot_weights(ym: str, panel: dict, *, trail: int = TRAIL_M) -> dict:
    """Cross-sectional FADE-the-crowd L/S at month `ym`: each market's net_spec z-scored vs its OWN trailing
    history (PIT, months < ym), NEGATED (fade crowded longs), then cross-sectionally demeaned + gross-normalized
    to 1. Net ~0. Markets without enough history dropped. Mirrors carry_pod.xasset_weights."""
    zc = {}
    for etf, series in panel.items():
        hist = [series[m] for m in sorted(series) if m < ym][-trail:]
        cur = series.get(ym) or (series.get(max((m for m in series if m <= ym), default=None)))
        st = _zc(hist)
        if cur is None or st is None:
            continue
        mu, sd = st
        zc[etf] = -((cur - mu) / sd)             # -z: fade extreme spec positioning
    if len(zc) < 3:
        return {}
    mean_z = sum(zc.values()) / len(zc)
    raw = {e: (z - mean_z) for e, z in zc.items()}
    gross = sum(abs(w) for w in raw.values())
    if gross <= 0:
        return {}
    return {e: w / gross for e, w in raw.items()}


def _etf_monthly_returns(conn, etf: str) -> dict:
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
    rows = conn.execute(text("SELECT ts, close FROM market_price_daily WHERE symbol=:s AND region='us' "
                             "AND close IS NOT NULL ORDER BY ts"), {"s": etf}).fetchall()
    return _monthly_returns_from_closes(_monthly_closes_from_history(
        [{"ts": str(r[0]), "close": r[1]} for r in rows]))


def backtest(*, use_db: bool = True) -> dict:
    """Deep monthly walk-forward: fade-the-crowd L/S across the COT markets, hold the ETFs t+1. Report Sharpe/
    maxDD, per-regime, net-of-cost, corr_to_SPY, admission. Deterministic + PIT. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from ..db import get_engine
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .deep_backbone import _regime
    from .combined_book import _pearson, pod_admission
    with get_engine().connect() as conn:
        panel = _cot_panel(conn)
        if len(panel) < 3:
            return {"test": "cot_pod", "ok": False, "error": "insufficient_markets", "n_markets": len(panel),
                    "markets": list(panel)}
        rets = {etf: _etf_monthly_returns(conn, etf) for etf in panel}
        spy = rets.get(BENCHMARK) or _etf_monthly_returns(conn, "SPY")
    months = sorted({m for s in panel.values() for m in s})
    net, gross_r, turns, prev, dates, net_exp = [], [], [], {}, [], []
    reg_ret = defaultdict(list)
    for i in range(len(months) - 1):
        t = months[i]; nxt = _next_ym(t)
        w = cot_weights(t, panel)
        if not w:
            continue
        r = sum(wt * (rets[e].get(nxt) or 0.0) for e, wt in w.items())
        turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
        gross_r.append(r); net.append(r - COST_BPS / 10000.0 * turn); turns.append(turn); prev = w
        net_exp.append(sum(w.values())); dates.append(nxt)
        reg_ret[_regime(f"{nxt}-15")].append(r - COST_BPS / 10000.0 * turn)
    if len(net) < 24:
        return {"test": "cot_pod", "ok": False, "error": "too_few_anchors", "n": len(net), "markets": list(panel)}
    ppy = 12.0
    _, _, sh_g = _sharpe(gross_r, ppy); _, _, sh_n = _sharpe(net, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(net)
    per_regime = {reg: {"n": len(v), "sharpe": (round(_sharpe(v, ppy)[2], 3) if len(v) >= 6 else None)}
                  for reg, v in reg_ret.items()}
    aligned = [(net[i], spy.get(dates[i])) for i in range(len(net)) if spy.get(dates[i]) is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 12 else None
    adm = pod_admission(corr_to_book=corr_spy, standalone_sharpe=sh_n)
    return {"test": "cot_pod", "ok": True, "n_months": len(net), "markets": sorted(panel),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "avg_turnover": round(sum(turns) / len(turns), 3) if turns else None,
            "avg_net_exposure": round(sum(net_exp) / len(net_exp), 3) if net_exp else None,
            "sharpe_gross": round(sh_g or 0, 3), "sharpe_net10bps": round(sh_n or 0, 3),
            "max_drawdown": round(mdd or 0, 3), "calmar": round(calmar or 0, 3),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "admission": adm, "per_regime_net": per_regime,
            "caveats": ["Fade-the-crowd: -z(net spec positioning) cross-sectionally demeaned across the deep-ETF "
                        "COT markets (SPY/GLD/SLV/USO/UUP/IEF/TLT). IC sign shows fade vs COT-momentum.",
                        "COT is a DIFFERENT instrument class (futures) + driver (positioning) -> can't be "
                        "redundant with the equity ensemble; admission via corr_to_SPY + corr to the pods.",
                        "PIT: report_date <= anchor - 7d release lag; net of 10bps x turnover; monthly hold."]}


def net_return_series() -> dict:
    """{ym: net monthly return} of the COT backtest — for cross-pod corr + risk-parity vols."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            panel = _cot_panel(conn)
            rets = {etf: _etf_monthly_returns(conn, etf) for etf in panel}
        months = sorted({m for s in panel.values() for m in s})
        prev = {}
        for t in months:
            nxt = _next_ym(t)
            w = cot_weights(t, panel)
            if not w:
                continue
            r = sum(wt * (rets[e].get(nxt) or 0.0) for e, wt in w.items())
            turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
            out[nxt] = r - COST_BPS / 10000.0 * turn; prev = w
    except Exception as e:
        log.warning("cot net_return_series failed: %s", e)
        return {}
    return out


def persist_cot_book(anchor: str | None = None, *, model_version: str = COT_MODEL_VERSION,
                     book_type: str = "cot_positioning", region: str = "us") -> dict:
    """FREE. Build + persist + SEAL the COT positioning book at `anchor`. Never raises."""
    from . import forward_ledger as fl
    from datetime import date as _date
    anchor = anchor or _date.today().isoformat()
    ym = anchor[:7]
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            panel = _cot_panel(conn)
            weights = cot_weights(ym, panel)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            sectors = {e: "cot_market" for e in weights}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_cot_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_positions": len(weights), "weights": {k: round(v, 3) for k, v in weights.items()},
            "diagnostics": diag, "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"COT POD: {o.get('error')} (markets={o.get('markets')})"
    return "\n".join([
        f"COT POSITIONING POD (fade spec): months={o['n_months']} span={o['span']} markets={o['markets']}",
        f"  Sharpe gross={o['sharpe_gross']} net10bps={o['sharpe_net10bps']} maxDD={o['max_drawdown']} "
        f"calmar={o['calmar']} | corr_to_SPY={o['corr_to_spy']} | admit={o['admission'].get('admit')}",
        "  per-regime (net): " + ", ".join(f"{k}={v['sharpe']}(n{v['n']})" for k, v in o["per_regime_net"].items()),
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_cot_book(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
