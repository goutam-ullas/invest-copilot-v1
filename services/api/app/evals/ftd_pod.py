# app/evals/ftd_pod.py
"""FAILS-TO-DELIVER short-interest pod — the one ready, orthogonal, non-price alt-data axis (zero-LLM). NEVER trades.

The equity-price/fundamental factor axis is exhausted for new pods (every price/fundamental signal tested was
null or redundant). The frontier is NEW INFORMATION. SEC Fails-to-Deliver (`sec_fails_to_deliver`, 23.16M rows,
2009-07+, accreting) is a documented settlement-failure / short-pressure anomaly orthogonal to price and
fundamentals, and has NEVER been quant-tested here (it only feeds the qualitative Lead-Analyst briefing).

SIGNAL: cross-sectional FTD INTENSITY = trailing mean daily FTD `quantity` / average daily share volume (ADV).
Hypothesis: HIGH FTD intensity -> NEGATIVE forward returns (settlement-failure / short-squeeze-unwind pressure;
edge expected in the SHORT leg). Long low-intensity / short high-intensity, dollar-neutral tercile L/S.

PIT DISCIPLINE (this is where fake edges die — see the de-admitted options pod): SEC disseminates FTD on a
~T+20-35 DAY LAG. So at rebalance month T we use ONLY FTD settlement months that were provably published BEFORE
T — i.e. months ending >= ~2 months before T (LAG_MONTHS skip). The forward-return window starts strictly AFTER T.
Signal window and return window never touch. Verify by widening the skip: if the edge dies, it was lookahead.

TRADABILITY GUARD (mandatory — this is how LOWVOL was correctly rejected): the FTD short leg is exactly the
hard-to-borrow / meme tail (GME-class) you often CAN'T actually short. `backtest` attributes long-leg vs short-leg
and runs an EXCLUDE-EXTREME variant (drop the untradable high-intensity tail). The pod counts ONLY if the edge
survives in borrowable, liquid names — if the whole edge is the untradable short leg, it is a MIRAGE.

ADMISSION (pod_admission): corr-to-ENSEMBLE <= 0.30 AND (net Sharpe > 0.20 OR crisis-hedge), both OOS halves,
and the tradability guard passes. Plugs into the pod harness like every other book. NEVER trades or moves money.

    python -m app.evals.ftd_pod backtest      # walk-forward + split-half + IC + tradability guard + corr
    python -m app.evals.ftd_pod snapshot        # seal today's FTD book
"""
from __future__ import annotations

import json
import logging
from datetime import date

from sqlalchemy import text

log = logging.getLogger(__name__)

FTD_MODEL_VERSION = "ftd_short_interest:v1"
FTD_BOOK_TYPE = "ftd_short_interest"
FTD_HORIZON_DAYS = 30
LAG_MONTHS = 2                 # skip the most-recent FTD months (SEC ~T+20-35d publish lag) — PIT-critical
LOOKBACK_MONTHS = 3            # trailing window for the FTD-intensity average
MIN_ADV_USD = 1_000_000.0     # liquidity floor (tradability)
TERCILE = 1.0 / 3.0
COST_BPS = 10.0
# FTD/share-ADV above this = untradable / hard-to-borrow tail (the guard variant drops these).
#
# DERIVED, NOT CHOSEN (scripts/derive_ftd_extreme_threshold.py, pre-registered before the gate ran).
# The old 0.20 was calibrated against the buggy shares/DOLLARS scale, where it excluded 0.0000% of
# names — the guard was INERT, so `exclude_extreme=True` was a no-op and the "tradable" book equalled
# the untradable one. Even on the corrected scale 0.20 excluded only 2.24%.
#
# Setting this from what maximises Sharpe would make it the fit rather than the threshold, so it is
# derived from an EXTERNAL regulatory line with no return series involved: SEC Reg SHO defines a
# THRESHOLD SECURITY as one with FTDs >= 0.5% of shares outstanding (and >= 10,000 shares). Mapping
# that flag onto this pod's own FTD/share-ADV scale by Youden's J over 2009-2026:
#
#     cut 0.0227   TPR 0.854   FPR 0.130   J 0.723   excludes 15.0% of names
#
# i.e. it catches 85% of Reg-SHO-flagged months while dropping 15% of the universe. That is a real
# guard: it removes precisely the persistently-failing, hard-to-borrow names where a short-side
# "edge" would be unharvestable.
EXTREME_INTENSITY = 0.0227
BENCHMARK = "SPY"


ADMIT_MAX_CORR_TO_BOOK = 0.30
ADMIT_MIN_SHARPE = 0.20


def admission_ok(corr_book, sharpe, h1, h2) -> bool:
    """The REGISTERED admission rule, as a pure function so it can actually be tested.

    It lives here rather than inline in `backtest` because the inline version was wrong and the
    wrongness was untestable: `backtest` needs the full price panel to run, so the only available
    test asserted on SOURCE TEXT — and a sabotage that reverted the rule still left the variable
    names in the source, so that test passed on broken code. A rule you cannot call is a rule you
    cannot check.

    BOTH OOS HALVES are required, as the registration states. On 2026-08-03 the previous inline flag
    (full-period Sharpe only) returned admit=True for a book with H1 0.997 and H2 **-0.063** — it
    would have admitted a pod with a negative second half off one strong first half. `stats()` had
    already computed H1/H2; nothing looked at them.

    Missing halves return False: a series too short to split has not passed the test, it has skipped
    it, and absence must never read as passing.
    """
    if corr_book is None or corr_book > ADMIT_MAX_CORR_TO_BOOK:
        return False
    for v in (sharpe, h1, h2):
        if v is None or v <= ADMIT_MIN_SHARPE:
            return False
    return True


def _std(xs):
    if len(xs) < 2:
        return 0.0
    mu = sum(xs) / len(xs)
    return (sum((x - mu) ** 2 for x in xs) / len(xs)) ** 0.5


def _load(conn):
    """(ftd {sym:{ym:mean_daily_qty}}, adv {sym:{ym:mean_daily_dollar_vol}}, ret {sym:{ym:monthly_return}}) over the
    EVER-liquid universe (survivorship-preserving — delisted names that were liquid while alive are kept, which
    matters for a short-interest signal whose casualties delist). Bounded: pre-filter to ~ever-liquid names, then
    aggregate FTD + prices only for those. Never raises."""
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
    # 1) ever-liquid universe: names whose full-history mean daily $volume clears the floor (bounds the work to a
    #    few thousand names instead of 59k FTD symbols). Survivorship-safe: delisted names are still grouped.
    try:
        liq = [str(r[0]) for r in conn.execute(text(
            "SELECT symbol FROM market_price_daily WHERE region='us' AND close IS NOT NULL AND volume IS NOT NULL "
            "GROUP BY symbol HAVING AVG(close*volume) >= :adv"), {"adv": MIN_ADV_USD}).fetchall()]
    except Exception:
        conn.rollback()
        return {}, {}, {}, {}
    if not liq:
        return {}, {}, {}, {}
    # 2) monthly mean daily FTD quantity — only for the liquid universe (chunked ANY)
    ftd: dict = {}
    for i in range(0, len(liq), 1000):
        chunk = liq[i:i + 1000]
        try:
            rows = conn.execute(text(
                "SELECT symbol, substr(CAST(settlement_date AS text),1,7) ym, AVG(quantity) q "
                "FROM sec_fails_to_deliver WHERE symbol = ANY(:s) AND quantity IS NOT NULL "
                "GROUP BY symbol, substr(CAST(settlement_date AS text),1,7)"), {"s": chunk}).fetchall()
            for sym, ym, q in rows:
                ftd.setdefault(str(sym), {})[str(ym)] = float(q or 0.0)
        except Exception:
            conn.rollback()
    # 3) prices/volume only for liquid names that actually have FTD data
    syms = [s for s in liq if s in ftd]
    adv: dict = {}
    shv: dict = {}
    ret: dict = {}
    CH = 500
    for i in range(0, len(syms), CH):
        chunk = syms[i:i + CH]
        rows = conn.execute(text(
            "SELECT symbol, ts, close, volume FROM market_price_daily WHERE region='us' "
            "AND symbol = ANY(:syms) AND close IS NOT NULL ORDER BY symbol, ts"), {"syms": chunk}).fetchall()
        by: dict = {}
        for sym, ts, close, vol in rows:
            by.setdefault(str(sym), []).append({"ts": str(ts), "close": float(close),
                                                "vol": float(vol or 0.0)})
        for sym, hist in by.items():
            ret[sym] = _monthly_returns_from_closes(_monthly_closes_from_history(hist))
            # mean daily $volume per month, AND mean daily SHARE volume per month.
            # Both are needed and they are not interchangeable: the liquidity floor is a dollar
            # question ("can I trade this?") while the FTD intensity is a share question ("what
            # fraction of turnover failed?"). Conflating them is the bug this fixes -- see
            # `_intensity_at`.
            m: dict = {}
            sv: dict = {}
            cnt: dict = {}
            for r in hist:
                ym = r["ts"][:7]
                m[ym] = m.get(ym, 0.0) + r["close"] * r["vol"]
                sv[ym] = sv.get(ym, 0.0) + r["vol"]
                cnt[ym] = cnt.get(ym, 0) + 1
            adv[sym] = {ym: (m[ym] / cnt[ym]) for ym in m if cnt[ym]}
            shv[sym] = {ym: (sv[ym] / cnt[ym]) for ym in sv if cnt[ym]}
    return ftd, adv, ret, shv


def _ym_minus(ym: str, n: int) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    for _ in range(n):
        m -= 1
        if m == 0:
            m, y = 12, y - 1
    return f"{y}-{m:02d}"


def _intensity_at(t_ym: str, ftd: dict, adv: dict, shv: dict | None = None,
                  *, legacy_dollar_denominator: bool = False) -> dict:
    """{sym: FTD intensity} at month t (PIT): trailing-LOOKBACK_MONTHS mean daily FTD qty / mean daily share vol,
    using only FTD months ending >= LAG_MONTHS before t. Liquid names only (ADV >= floor). Never raises.

    THE DIMENSIONAL BUG THIS FIXES. The original divided FTD SHARES by DOLLAR volume and defended it
    in a comment: intensity is a rank signal, so a monotone transform is harmless. The premise is
    true and the conclusion does not follow. Since dollar_volume = share_volume x price,

        intensity_computed = (FTD shares / share_volume) / price = intensity_true / price

    Dividing by price is monotone WITHIN a symbol but not ACROSS symbols, and this signal is ranked
    cross-sectionally. So the computed intensity was systematically low for high-priced names (-> LONG
    leg) and high for low-priced ones (-> SHORT leg): the pod was partly a price factor, and "short
    low-priced stocks" is a separately-compensated exposure. The module docstring said "share volume"
    all along; only the implementation disagreed.

    `legacy_dollar_denominator=True` reproduces the old behaviour so the delta can be MEASURED
    rather than asserted. It is not a fallback and nothing in production sets it.
    """
    hi = _ym_minus(t_ym, LAG_MONTHS)                    # newest usable FTD month (publish-lag safe)
    win = [_ym_minus(hi, k) for k in range(LOOKBACK_MONTHS)]
    shv = shv or {}
    out = {}
    for sym, fm in ftd.items():
        qs = [fm[w] for w in win if w in fm]
        am = adv.get(sym, {})
        advs = [am[w] for w in win if w in am and am[w] > 0]
        if len(qs) < LOOKBACK_MONTHS or not advs:
            continue
        # The floor stays in DOLLARS — "can I trade this?" is a dollar question.
        adv_usd = sum(advs) / len(advs)
        if adv_usd < MIN_ADV_USD:
            continue
        if legacy_dollar_denominator:
            out[sym] = (sum(qs) / len(qs)) / adv_usd
            continue
        # The signal is in SHARES: what fraction of daily turnover failed to deliver. Dimensionless.
        sm = shv.get(sym, {})
        svs = [sm[w] for w in win if w in sm and sm[w] > 0]
        if not svs:
            continue
        out[sym] = (sum(qs) / len(qs)) / (sum(svs) / len(svs))
    return out


def _ls_weights(intensity: dict, *, exclude_extreme: bool = False) -> dict:
    """Dollar-neutral tercile L/S: SHORT high-intensity, LONG low-intensity, gross 1. Optionally drop the
    untradable extreme-intensity tail (the tradability guard). Never raises."""
    items = {s: v for s, v in intensity.items() if not (exclude_extreme and v > EXTREME_INTENSITY)}
    if len(items) < 6:
        return {}
    ranked = sorted(items, key=lambda s: items[s])
    k = max(1, int(len(ranked) * TERCILE))
    longs, shorts = ranked[:k], ranked[-k:]            # low intensity long, high intensity short
    w = {s: 0.5 / k for s in longs}
    w.update({s: -0.5 / k for s in shorts})
    return w


def _series(ftd, adv, ret, shv=None, *, exclude_extreme=False, leg=None,
            legacy_dollar_denominator=False) -> dict:
    """{ym: net monthly L/S return}. leg='long'/'short' isolates a leg (for attribution). Never raises."""
    months = sorted(set().union(*[set(r) for r in ret.values()])) if ret else []
    out, prev = {}, {}
    for i in range(len(months) - 1):
        t, nxt = months[i], months[i + 1]
        w = _ls_weights(_intensity_at(t, ftd, adv, shv,
                                      legacy_dollar_denominator=legacy_dollar_denominator),
                        exclude_extreme=exclude_extreme)
        if not w:
            continue
        if leg == "long":
            w = {s: v for s, v in w.items() if v > 0}
        elif leg == "short":
            w = {s: v for s, v in w.items() if v < 0}
        r = sum(v * (ret[s].get(nxt) or 0.0) for s, v in w.items() if s in ret)
        turn = 0.5 * sum(abs(w.get(s, 0.0) - prev.get(s, 0.0)) for s in set(w) | set(prev))
        out[nxt] = float(r - COST_BPS / 10000.0 * turn)
        prev = w
    return out


def net_return_series() -> dict:
    """{ym: net monthly return} of the tradable FTD L/S book (extreme tail excluded — the honest, tradable pod)."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    try:
        with get_engine().connect() as conn:
            ftd, adv, ret, shv = _load(conn)
        return _series(ftd, adv, ret, shv, exclude_extreme=True)
    except Exception as e:
        log.warning("ftd net_return_series failed: %s", e)
        return {}


def backtest(*, use_db: bool = True) -> dict:
    """Walk-forward + split-half OOS + long/short-leg attribution + tradability guard (exclude-extreme) +
    corr_to_SPY + corr_to_combined_book. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from .combined_book import _pearson, deterministic_multistrat_specs, _pod_net_series
    from . import tailhedge_pod as th
    from ..db import get_engine
    with get_engine().connect() as conn:
        ftd, adv, ret, shv = _load(conn)
        spy = th._sym_monthly_returns(conn, BENCHMARK)
    if not ret:
        return {"test": "ftd_pod", "ok": False, "error": "no_data"}

    def sh(v):
        return round((sum(v) / len(v)) / (_std(v) or 1e-9) * (12 ** 0.5), 3) if len(v) >= 12 else None

    def stats(s):
        d = sorted(s); v = [s[m] for m in d]; mid = len(v) // 2
        return {"n": len(v), "span": f"{d[0]}..{d[-1]}" if d else None,
                "sharpe": sh(v), "H1": sh(v[:mid]), "H2": sh(v[mid:])} if len(v) >= 12 else {"n": len(v)}

    full = _series(ftd, adv, ret, shv, exclude_extreme=False)         # incl. untradable tail
    trad = _series(ftd, adv, ret, shv, exclude_extreme=True)          # the honest tradable pod
    longs = _series(ftd, adv, ret, shv, exclude_extreme=True, leg="long")
    shorts = _series(ftd, adv, ret, shv, exclude_extreme=True, leg="short")
    # corr to ex-FTD combined book
    series = [s for mv, bt in deterministic_multistrat_specs() if bt != "ftd_short_interest"
              for s in [_pod_net_series(bt)] if s and len(s) >= 12]
    book = {}
    if series:
        for m in sorted(set().union(*[set(s) for s in series])):
            vv = [s[m] for s in series if m in s]
            if vv:
                book[m] = sum(vv) / len(vv)
    mc = sorted(set(trad) & set(book))
    corr_book = round(_pearson([trad[m] for m in mc], [book[m] for m in mc]), 3) if len(mc) >= 12 else None
    ms = sorted(set(trad) & set(spy))
    corr_spy = round(_pearson([trad[m] for m in ms], [float(spy[m]) for m in ms]), 3) if len(ms) >= 12 else None
    _ts = stats(trad)
    trad_sh = (_ts.get("sharpe") or 0)
    admit = admission_ok(corr_book, trad_sh, _ts.get("H1"), _ts.get("H2"))
    return {"test": "ftd_pod", "ok": True,
            "tradable": stats(trad), "with_untradable_tail": stats(full),
            "long_leg": stats(longs), "short_leg": stats(shorts),
            "corr_to_spy": corr_spy, "corr_to_book": corr_book, "admit": admit,
            "caveats": ["Signal = trailing FTD qty / ADV, PIT (skip %d mo for the SEC ~T+20-35d publish lag); "
                        "high intensity -> short. Tercile L/S, net 10bps, liquid names (ADV>=$%dM)." % (
                            LAG_MONTHS, int(MIN_ADV_USD / 1e6)),
                        "TRADABILITY GUARD: 'tradable' EXCLUDES the extreme-intensity (>%.0f%% of ADV) untradable "
                        "tail; compare short_leg vs long_leg. If the edge lives ONLY in the untradable short leg, "
                        "it is a mirage (how LOWVOL was rejected) -> DO NOT admit." % (EXTREME_INTENSITY * 100),
                        "net_return_series() returns the TRADABLE (extreme-excluded) book."]}


def persist_ftd_book(anchor: str | None = None, *, model_version: str = FTD_MODEL_VERSION,
                     book_type: str = FTD_BOOK_TYPE, region: str = "us") -> dict:
    """FREE. Build + persist + SEAL the tradable FTD L/S book at `anchor`. Write-once, settled ~30d. Never raises."""
    from . import forward_ledger as fl
    from . import book_construction as bc
    anchor = anchor or date.today().isoformat()
    ym = anchor[:7]
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            ftd, adv, ret, shv = _load(conn)
            intensity = _intensity_at(ym, ftd, adv, shv)
            raw = _ls_weights(intensity, exclude_extreme=True)
            if not raw:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            sectors = {s: "equity" for s in raw}
            # gross-normalize via book_construction projection (keeps dollar-neutral + name caps)
            weights = bc._project_ls(raw, 0.05) if hasattr(bc, "_project_ls") else raw
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_ftd_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_positions": len(weights), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"FTD POD: {o.get('error')}"
    t, s, lg = o["tradable"], o["short_leg"], o["long_leg"]
    return "\n".join([
        f"FTD SHORT-INTEREST POD: tradable Sharpe={t.get('sharpe')} H1={t.get('H1')} H2={t.get('H2')} "
        f"(n={t.get('n')} {t.get('span')})  admit={o['admit']}",
        f"  short_leg={s.get('sharpe')} long_leg={lg.get('sharpe')} | with_untradable_tail="
        f"{o['with_untradable_tail'].get('sharpe')} | corr_SPY={o['corr_to_spy']} corr_book={o['corr_to_book']}",
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_ftd_book(), indent=2, default=str))
    else:
        res = backtest()
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
