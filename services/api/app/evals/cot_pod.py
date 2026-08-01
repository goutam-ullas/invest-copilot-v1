# app/evals/cot_pod.py
"""COT POSITIONING pod — cross-futures contrarian book on CFTC Commitments-of-Traders extremes (v2).

Breadth-gap plan Tier-1 #1 (the highest-leverage $0 build). The `cot_positioning` table (2000+, 1,173 markets,
250k rows, weekly) was grossly under-exploited. SIGNAL: per market, the **COT-index** = trailing-156-week
percentile of non-commercial (speculator) net position as %-of-open-interest. FADE the specs (contrarian) — but
ONLY at the crowded tails (|COT-index − 0.5| ≥ EXTREME_THR): the edge lives in the extremes, not the linear middle.

WHY THIS IS A REAL DIVERSIFIER (not a re-bet of the trend pod): positioning is a DIFFERENT driver from price
momentum. Built per-market/directional (net-exposure, inverse-vol sized — the demean lesson), on the same 14
futures the trend pod prices but with corr −0.14 to it and corr **−0.166 to the combined book**.

PIT DISCIPLINE (the lookahead lesson, applied): CFTC reports Tuesday positions but PUBLISHES ~Friday. So a report
with `report_date=d` is only ACTIONABLE at d + LAG_DAYS; the signal at a month-anchor uses only reports with
`report_date ≤ anchor − LAG_DAYS`. Forward return measured strictly after.

RESULT (2026-07-28, 2006-2026, 14 futures, PIT lag 7d, net-10bps, thr 0.25): standalone Sharpe **0.29**, H1 0.28 /
H2 0.35 (robust split-half OOS), corr_to_SPY ~0.16, corr_to_combined_book −0.166 → pod_admission ADMIT. Sign is
decisive and NOT mined: follow-specs LOSES (−0.26); managed-money FAILS OOS (H2 negative both ways) → the legacy
non-commercial series is correct. Threshold sensitivity: thr 0.25-0.35 all clear both halves (full 0.29-0.41);
thr 0.20 dips to 0.10 (the edge is specifically in the tails — 0.25 chosen as the robust lower edge, not the max).

SUPERSEDES v1 (2026-07-26, uncommitted, never admitted): the prior construction traded 7 ETF PROXIES
(SPY/GLD/SLV/USO/UUP/IEF/TLT) with a cross-sectionally-DEMEANED net-spec z-score → the demean stripped the
directional alpha and it stalled at +0.095 (below the 0.20 bar). v2's three changes — 14 futures traded directly,
per-market/directional (no demean), and extreme-only — are what clear the bar.

Plugs into the pod harness: {@SYM: weight} -> paper_book_positions (book_type='cot_positioning', model_version
'cot_positioning:v2') -> write-once sealed -> settle ~30d -> combined_book. NEVER trades or moves money.

    python -m app.evals.cot_pod backtest      # walk-forward + split-half + corr_to_SPY/trend
    python -m app.evals.cot_pod snapshot        # persist + seal today's COT book
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta

from sqlalchemy import text

from . import cost_model as _cm

log = logging.getLogger(__name__)

COT_MODEL_VERSION = "cot_positioning:v2"
COT_HORIZON_DAYS = 30
BENCHMARK = "SPY"
# F9: per-instrument rate from cost_model, not a flat 10bps. One constant spanned G10 FX
# (~1.5bps) to mid-cap equity (~15bps) — a ~10x real range collapsed to a single number.
COST_BPS = _cm.cost_bps_for("cot_positioning")   # futures_liquid
LAG_DAYS = 7            # PIT: Tue positions publish ~Fri; act only on reports date <= anchor - LAG_DAYS
LOOKBACK_W = 156       # trailing weeks for the COT-index percentile (~3y)
EXTREME_THR = 0.25     # fade only the crowded tails (|COT-index - 0.5| >= thr); edge lives in the extremes
MOM_VOL_M = 12         # trailing months for inverse-vol sizing
# our 14 priced @-futures -> the canonical CFTC market_name (resolved by max-row ILIKE match)
MARKET_PATTERNS = {
    "@CL": "CRUDE OIL, LIGHT SWEET%NEW YORK MERCANTILE%", "@GC": "GOLD - COMMODITY EXCHANGE INC.%",
    "@SI": "SILVER - COMMODITY EXCHANGE INC.%", "@NG": "NATURAL GAS - NEW YORK MERCANTILE%",
    "@HG": "COPPER-%COMMODITY EXCHANGE INC.%", "@ZC": "CORN - CHICAGO BOARD OF TRADE%",
    "@ZN": "10-YEAR U.S. TREASURY NOTES%", "@ZB": "U.S. TREASURY BONDS%", "@ZT": "2-YEAR U.S. TREASURY NOTES%",
    "@6E": "EURO FX - CHICAGO MERCANTILE%", "@6J": "JAPANESE YEN - CHICAGO MERCANTILE%",
    "@6B": "BRITISH POUND - CHICAGO MERCANTILE%", "@ES": "E-MINI S&P 500 - CHICAGO MERCANTILE%",
    "@NQ": "%NASDAQ-100%MINI%",
    # COT DEEPENING REJECTED (2026-07-28): naively widening to 39 markets DEGRADED the pod (net 0.295 -> -0.056);
    # even a curated financial/energy/metal-only 27-market subset fell to 0.069 (H1 -0.05). The fade-crowded-spec
    # edge does NOT generalize beyond these 14 — the marginal markets add noise not signal (and it flags that the
    # 14-market 0.295 may be partly selection-favourable). Kept at 14; the +25 =F price legs remain backfilled in
    # prod (harmless; @ZF now unblocks the rates-curvature pod). See breadth-gap-closure-plan memory.
}


def _std(xs):
    if len(xs) < 2:
        return 0.0
    mu = sum(xs) / len(xs)
    return (sum((x - mu) ** 2 for x in xs) / len(xs)) ** 0.5


def _load(conn):
    """({@SYM: cot_market_name}, {@SYM: {report_date: netspec_pct}}, {@SYM: {ym: monthly_return}}). Never raises."""
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
    mkt, nc, fret = {}, {}, {}
    for sym, pat in MARKET_PATTERNS.items():
        try:
            r = conn.execute(text("SELECT market_name, COUNT(*) c FROM cot_positioning WHERE market_name ILIKE :p "
                                  "GROUP BY 1 ORDER BY c DESC LIMIT 1"), {"p": pat}).fetchone()
        except Exception:
            conn.rollback(); r = None
        if not r:
            continue
        mkt[sym] = r[0]
        rows = conn.execute(text("SELECT report_date, noncomm_long, noncomm_short, open_interest FROM cot_positioning "
                                 "WHERE market_name=:n AND open_interest>0 ORDER BY report_date"), {"n": r[0]}).fetchall()
        nc[sym] = {str(d)[:10]: (float(a) - float(b)) / float(oi) for d, a, b, oi in rows}
        prows = conn.execute(text("SELECT ts, close FROM market_price_daily WHERE symbol=:s AND region='us' "
                                  "AND close IS NOT NULL ORDER BY ts"), {"s": sym}).fetchall()
        fret[sym] = _monthly_returns_from_closes(_monthly_closes_from_history(
            [{"ts": str(x[0]), "close": x[1]} for x in prows]))
    return mkt, nc, fret


def _cot_index(nc_sym: dict, known_date: str):
    """Trailing-156w percentile (0..1) of net-spec %OI using ONLY reports with date <= known_date (PIT)."""
    ds = sorted(d for d in nc_sym if d <= known_date)
    if len(ds) < 52:
        return None
    win = ds[-LOOKBACK_W:]
    cur = nc_sym[ds[-1]]
    return sum(1 for d in win if nc_sym[d] <= cur) / len(win)


def cot_weights(t_ym: str, mkt: dict, nc: dict, fret: dict) -> dict:
    """Per-market extreme-only FADE weights at month `t_ym`: fade the crowded tails, inverse-vol sized,
    gross-normalized to 1 (net-exposure allowed — directional). PIT (lagged report + trailing vol). Never raises."""
    known = (datetime.strptime(t_ym + "-28", "%Y-%m-%d") - timedelta(days=LAG_DAYS)).date().isoformat()
    w = {}
    for sym in mkt:
        ci = _cot_index(nc.get(sym, {}), known)
        if ci is None or abs(ci - 0.5) < EXTREME_THR:
            continue
        hist = [fret[sym][m] for m in sorted(fret[sym]) if m <= t_ym][-MOM_VOL_M:]
        if len(hist) < 6:
            continue
        vol = _std(hist)
        if vol > 0:
            w[sym] = -1.0 * (ci - 0.5) / vol          # FADE specs (contrarian)
    g = sum(abs(x) for x in w.values()) or 1.0
    return {s: x / g for s, x in w.items()}


def net_return_series() -> dict:
    """{ym: net monthly return} of the COT positioning book — monthly walk-forward, net of 10bps x turnover."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            mkt, nc, fret = _load(conn)
        months = sorted(set().union(*[set(fret[s]) for s in mkt])) if mkt else []
        prev = {}
        for i in range(MOM_VOL_M, len(months) - 1):
            t, nxt = months[i], months[i + 1]
            w = cot_weights(t, mkt, nc, fret)
            if not w:
                continue
            r = sum(wt * (fret[s].get(nxt) or 0.0) for s, wt in w.items())
            turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
            out[nxt] = float(r - COST_BPS / 10000.0 * turn)
            prev = w
    except Exception as e:
        log.warning("cot net_return_series failed: %s", e)
        return {}
    return out


def backtest(*, use_db: bool = True) -> dict:
    """Deep walk-forward + split-half OOS + corr_to_SPY + corr to the futures-trend pod (redundancy). Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from .combined_book import _pearson
    from . import futures_pod as fp, tailhedge_pod as th
    from ..db import get_engine
    net = net_return_series()
    if len(net) < 24:
        return {"test": "cot_pod", "ok": False, "error": "insufficient_history", "n": len(net)}
    dates = sorted(net); vals = [net[d] for d in dates]; mid = len(vals) // 2

    def sh(v):
        return round((sum(v) / len(v)) / (_std(v) or 1e-9) * (12 ** 0.5), 3) if len(v) >= 12 else None
    with get_engine().connect() as conn:
        spy = th._sym_monthly_returns(conn, BENCHMARK)
    ms = sorted(set(net) & set(spy))
    corr_spy = round(_pearson([net[m] for m in ms], [float(spy[m]) for m in ms]), 3) if len(ms) >= 12 else None
    ft = fp.net_return_series(); mf = sorted(set(net) & set(ft))
    corr_fut = round(_pearson([net[m] for m in mf], [ft[m] for m in mf]), 3) if len(mf) >= 12 else None
    return {"test": "cot_pod", "ok": True, "n_months": len(vals), "span": f"{dates[0]}..{dates[-1]}",
            "sharpe_net10bps": sh(vals), "H1": sh(vals[:mid]), "H2": sh(vals[mid:]),
            "corr_to_spy": corr_spy, "corr_to_futures_trend": corr_fut,
            "caveats": ["Fade-specs EXTREME-only (thr 0.25) — sign not mined (follow loses -0.26; managed-money "
                        "fails OOS). Edge is in the crowded tails; thr 0.20 dips.",
                        "PIT lag 7d (Tue report -> Fri publish). Per-market/directional, inverse-vol, net-10bps.",
                        "14 futures only (the priced set); backfilling more COT-mapped futures = future breadth."]}


def persist_cot_book(anchor: str | None = None, *, model_version: str = COT_MODEL_VERSION,
                     book_type: str = "cot_positioning", region: str = "us") -> dict:
    """FREE. Build + persist + SEAL the COT positioning book at `anchor`. Write-once sealed, settled ~30d.
    DETERMINISTIC -> own model_version. Never raises."""
    from . import forward_ledger as fl
    from datetime import date as _date
    anchor = anchor or _date.today().isoformat()
    ym = anchor[:7]
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            mkt, nc, fret = _load(conn)
            t = ym if any(ym in fret[s] for s in mkt) else max(
                (m for s in mkt for m in fret[s] if m <= ym), default=None)
            if t is None:
                return {"ok": False, "error": "no_futures_data", "anchor": anchor}
            weights = cot_weights(t, mkt, nc, fret)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            sectors = {s: "futures" for s in weights}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_cot_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_positions": len(weights), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"COT POD: {o.get('error')}"
    return "\n".join([
        f"COT POSITIONING POD: months={o['n_months']} span={o['span']}",
        f"  Sharpe net={o['sharpe_net10bps']} H1={o['H1']} H2={o['H2']} | corr_SPY={o['corr_to_spy']} "
        f"corr_futures_trend={o['corr_to_futures_trend']}",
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
        res = backtest()
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
