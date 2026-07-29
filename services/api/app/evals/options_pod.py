# app/evals/options_pod.py
"""OPTIONS-POSITIONING pod — cross-sectional put/call flow, the frontier orthogonal axis.

A genuinely DIFFERENT information source: options POSITIONING (who is buying puts vs calls), not price, not
fundamentals, not analyst attention. High prior orthogonality to the equity ensemble because it is a flow/
sentiment signal — but that is measured, not assumed (the corr-to-ensemble gate decides, like every pod).

Reads `options_day_signals` (per-underlying daily put/call VOLUME from the Polygon OPRA flat-file ingest,
`options_flatfile.py`; entitlement window ~2024-08+, so the backtest is SHORT + accumulating). Signal per
(underlying, month): put/call ratio = Σput_vol / Σcall_vol over the month. Cross-sectional read: the book LONGS
CALL-HEAVY names (low put/call = bullish institutional flow) and SHORTS put-heavy — the backtest reports the IC
sign honestly (if the contrarian direction wins instead, flip in v2). An options/stock volume ratio (activity
intensity) is a documented add-on once equity volume is joined.

Plugs into the pod harness: {symbol: score} -> book_construction.book_weights -> paper_book_positions
(book_type='options_flow', model_version 'options_flow:v1') -> sealed -> combined_book. NEVER trades.

RESULT (2026-07-26, panel 2024-08..2026-07, 496 days / 7,724 underlyings / 2.15M rows): the FRONTIER axis
DELIVERED ON ORTHOGONALITY but is not a clean admit yet.
  * corr-to-ENSEMBLE = 0.105 (via pod_orthogonality on the easy_games grid) -> GENUINELY ORTHOGONAL to the equity
    engine — the FIRST equity-universe signal that is (rating_drift was +0.635, forensic -0.60). Positioning is
    real different information.
  * Broad-universe (top-750 liquid) tercile Sharpe 1.57, mean-IC 0.017 (long call-heavy = flow-following wins in
    sample) — BUT corr_to_SPY +0.47 (the raw book carries market beta) and the mid-cap-ensemble-subset alpha is
    weak (0.098). Data is THIN (2yr / 22 anchors) -> underpowered, ACCUMULATES forward.
  -> SEALED as a market-neutral forward track (750 names, net 0, @2026-07-22 digest 8ab9523f) so the accruing
     panel + ledger arbitrate. NOT yet in default_multistrat_specs — admission needs the beta-neutral edge to
     hold on the broad universe + more data. The most promising equity-universe candidate to date.

    python -m app.evals.options_pod backtest    # monthly walk-forward (2024-08+) + IC + corr_to_SPY
    python -m app.evals.options_pod snapshot      # persist + seal today's options-flow book
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import date

from sqlalchemy import text

log = logging.getLogger(__name__)

# v2 = the LOOKAHEAD-FIXED (point-in-time) signal. v1 is FROZEN + CONTAMINATED: its impressive numbers (net Sharpe
# 2.23, IC t=3.9) were a lookahead artifact (the month-aggregated put/call overlapped the forward-return window;
# see options_scores). PIT the signal has NO demonstrable edge (IC 0.013, t=0.61) -> DE-ADMITTED from the book.
OPTIONS_MODEL_VERSION = "options_flow:v2"
OPTIONS_BN_MODEL_VERSION = "options_flow_bn:v2"   # the beta-neutral construction variant
# RE-HORIZONED 2026-07-27 (was 63): the multi-horizon cross-sectional IC test (14k name-months) showed the
# put/call signal PEAKS at ~10-21d (IC 0.093 t-stat 3.9 @10d, 0.070 @21d) and DECAYS to insignificance by 63d
# (IC 0.033 t-stat 1.34). 63d was the WEAKEST hold. Net-of-cost @21d monthly (turnover ~47%): net Sharpe 2.23 @10bps
# vs 63d's 1.08 — re-horizoning more than doubled the net Sharpe. 21d = the natural monthly-signal cadence.
OPTIONS_HORIZON_DAYS = 21
OPTIONS_COST_BPS_OW = 10.0         # one-way equity trading cost on the L/S book (net_return_series)
MIN_MONTH_VOLUME = 500             # ignore illiquid-options underlyings
MAX_UNIVERSE = 750                 # keep the top-N by options volume each month (the liquid, tradeable names)
MIN_NAMES = 20


def _next_ym(ym: str, n: int = 1) -> str:
    y, m = (int(x) for x in ym.split("-"))
    for _ in range(n):
        m += 1
        if m == 13:
            m = 1; y += 1
    return f"{y}-{m:02d}"


_PANEL_CACHE: dict = {}


def _load_pc_panel(conn, *, use_cache: bool = True) -> dict:
    """{ym: {underlying: put_call_ratio}} — monthly put/call from options_day_signals (Σ over the month's days).
    Names with < MIN_MONTH_VOLUME total contracts that month are dropped (illiquid options). CACHED at module
    level (the panel is static within a run; a full re-query of the ~2M-row GROUP BY per anchor was the
    bottleneck). Never raises."""
    if use_cache and _PANEL_CACHE.get("panel") is not None:
        return _PANEL_CACHE["panel"]
    try:
        rows = conn.execute(text(
            "SELECT substr(CAST(ts AS text),1,7) ym, underlying, SUM(call_volume) c, SUM(put_volume) p "
            "FROM options_day_signals GROUP BY 1, 2")).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return {}
    by_month: dict = defaultdict(list)
    for ym, und, c, p in rows:
        c = float(c or 0); p = float(p or 0)
        if c + p < MIN_MONTH_VOLUME or c <= 0:
            continue
        by_month[ym].append((und, p / c, c + p))     # (underlying, put/call, total_volume)
    panel: dict = {}
    for ym, items in by_month.items():
        items.sort(key=lambda x: x[2], reverse=True)  # keep the most-liquid MAX_UNIVERSE names (tradeable)
        panel[ym] = {und: pc for und, pc, _v in items[:MAX_UNIVERSE]}
    _PANEL_CACHE["panel"] = panel
    return panel


# ---- PIT market betas (the beta-neutral construction needs a per-name β vs SPY, as of the anchor) ---------
_BETA_CACHE: dict = {}


def _load_beta_data(conn, syms):
    """({sym: {week_date: weekly_return}}, sorted_week_grid) for SPY + `syms` from sharadar_sep daily closeadj,
    resampled to weekly returns. Cached at module level (static within a run). Postgres path (ANY); returns
    ({}, []) on any failure so the backtest still runs (just without beta-neutralization)."""
    if _BETA_CACHE.get("wr") is not None:
        return _BETA_CACHE["wr"], _BETA_CACHE["grid"]
    from sqlalchemy import text as _text
    universe = sorted(set(syms) | {"SPY"})
    try:
        rows = conn.execute(_text(
            "SELECT ticker, date, closeadj FROM sharadar_sep "
            "WHERE ticker = ANY(:t) AND closeadj > 0 ORDER BY ticker, date"),
            {"t": universe}).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        _BETA_CACHE["wr"] = {}; _BETA_CACHE["grid"] = []
        return {}, []
    from datetime import date as _date, datetime as _dt, timedelta as _td
    from .within_sector_v2 import _weekly_returns

    def _asdate(x):
        # datetime is a subclass of date, so isinstance(dt, date) is True — must convert explicitly, else a
        # market_price_daily TIMESTAMP mixes with sharadar_sep DATE and bisect raises on the comparison.
        if isinstance(x, _dt):
            return x.date()
        if isinstance(x, _date):
            return x
        return _date.fromisoformat(str(x)[:10])

    daily: dict = defaultdict(list)
    dmin = dmax = None
    for tkr, d, c in rows:
        dd = _asdate(d)
        daily[tkr].append((dd, float(c)))
        dmin = dd if dmin is None or dd < dmin else dmin
        dmax = dd if dmax is None or dd > dmax else dmax
    # the SPY benchmark is an ETF -> NOT in sharadar_sep (single-stock); read it from market_price_daily
    # (the same source _fwd_return_any uses for SPY). Without a benchmark every beta is None.
    try:
        spy_rows = conn.execute(_text(
            "SELECT ts, close FROM market_price_daily WHERE symbol = 'SPY' AND close > 0 ORDER BY ts")).fetchall()
        spy_by_date: dict = {}
        for ts, cl in spy_rows:
            spy_by_date[_asdate(ts)] = float(cl)           # dedup multi-region rows -> one close per date
        for dd, cl in sorted(spy_by_date.items()):
            daily["SPY"].append((dd, cl))
            dmin = dd if dmin is None or dd < dmin else dmin
            dmax = dd if dmax is None or dd > dmax else dmax
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    if dmin is None:
        _BETA_CACHE["wr"] = {}; _BETA_CACHE["grid"] = []
        return {}, []
    # SHARED weekly grid (every Friday) so all names' week-returns key off the SAME dates as SPY's — otherwise
    # each name's own last-trading-day per week diverges from SPY's and the beta intersection is empty.
    d = dmin + _td(days=(4 - dmin.weekday()) % 7)
    grid = []
    while d <= dmax:
        grid.append(d); d += _td(days=7)
    wr = {tkr: _weekly_returns(sorted(series), grid) for tkr, series in daily.items()}
    _BETA_CACHE["wr"] = wr; _BETA_CACHE["grid"] = grid
    return wr, grid


def _betas_at(conn, anchor: str, syms) -> dict:
    """{sym: trailing market beta vs SPY as of `anchor`} (PIT — only weeks <= anchor). Reuses within_sector_v2's
    textbook Cov/Var beta (156-week lookback, 40-obs min). Empty if no SPY history. Never raises."""
    from datetime import date as _date
    from .within_sector_v2 import _market_beta
    wr, grid = _load_beta_data(conn, syms)
    spy = wr.get("SPY")
    if not spy:
        return {}
    adt = anchor if isinstance(anchor, _date) else _date.fromisoformat(str(anchor)[:10])
    out = {}
    for s in syms:
        b = _market_beta(wr.get(s, {}), spy, grid, adt)
        if b is not None:
            out[s] = b
    return out


def options_scores(conn, anchor: str, syms=None) -> dict:
    """{symbol: score} at `anchor` — score = -z(put/call ratio) so CALL-heavy (bullish flow) ranks HIGH. Optional
    `syms` filter. Uses the last COMPLETE month STRICTLY BEFORE the anchor month (PIT). Never raises.

    LOOKAHEAD FIX (2026-07-27): the prior code used the anchor's OWN month (panel.get(ym)). With a mid-month anchor
    and forward returns measured from that date, the month-aggregated put/call included flow from days that OVERLAP
    the forward-return window -> lookahead. It inflated the IC to a mirage (0.085 t=3.55 @10d) and the pod's net
    Sharpe to 2.23; the CLEAN point-in-time IC is 0.013 (t=0.61 -> ~zero, negative at 21/63d). The pod has NO
    demonstrable edge PIT and was DE-ADMITTED from the multistrat book on this finding. Kept as a tracked null."""
    ym = str(anchor)[:7]
    panel = _load_pc_panel(conn)
    prev = max((m for m in panel if m < ym), default=None)     # last COMPLETE month before the anchor (no overlap)
    row = panel.get(prev) or {}
    if syms is not None:
        row = {s: v for s, v in row.items() if s in set(syms)}
    if len(row) < 3:
        return {}
    vals = list(row.values())
    mu = sum(vals) / len(vals)
    sd = (sum((x - mu) ** 2 for x in vals) / len(vals)) ** 0.5 or 1.0
    return {s: -((v - mu) / sd) for s, v in row.items()}      # -z: low put/call -> high score (long)


def backtest(*, use_db: bool = True) -> dict:
    """Monthly walk-forward on the options-flow panel: score at month t, realize ~63d forward return (tercile
    L/S), string returns. Report IC (signed), L/S Sharpe, corr_to_SPY. SHORT window (2024-08+) -> underpowered;
    the orthogonality (corr-to-ensemble) is the point, not a deep Sharpe. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from . import alpha_phase_a as pa
    from . import forward_ledger as fl
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .combined_book import _pearson
    from ..db import get_engine
    h = OPTIONS_HORIZON_DAYS
    with get_engine().connect() as conn:
        panel = _load_pc_panel(conn)
        if not panel:
            return {"test": "options_pod", "ok": False, "error": "no_options_data",
                    "hint": "run options_flatfile ingestion first"}
        months = sorted(panel)
        ls, spy_s, ics, dates = [], [], [], []
        for t in months[:-1]:
            scores = options_scores(conn, f"{t}-15")
            if len(scores) < MIN_NAMES:
                continue
            anchor = f"{t}-15"
            rets = pa._batch_fwd_returns(conn, list(scores), anchor, h)
            common = [s for s in scores if s in rets]
            if len(common) < MIN_NAMES:
                continue
            xs = [scores[s] for s in common]; ys = [rets[s] for s in common]
            ic = pa._spearman(pa._z(xs), ys)
            if ic is not None:
                ics.append(ic)
            order = sorted(range(len(common)), key=lambda j: xs[j]); k = max(1, len(common) // 3)
            ls.append(sum(ys[j] for j in order[-k:]) / k - sum(ys[j] for j in order[:k]) / k)
            spy_s.append(fl._fwd_return_any(conn, "SPY", anchor, h)); dates.append(t)
    if len(ls) < 4:
        return {"test": "options_pod", "ok": False, "error": "too_few_anchors", "n": len(ls)}
    ppy = 365.0 / h
    _, _, sh = _sharpe(ls, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(ls)
    aligned = [(ls[i], spy_s[i]) for i in range(len(ls)) if spy_s[i] is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 4 else None
    return {"test": "options_pod", "ok": True, "n_anchors": len(ls),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "mean_ic": (round(sum(ics) / len(ics), 4) if ics else None),
            "ls_sharpe": round(sh or 0, 3), "max_drawdown": round(mdd or 0, 3),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "caveats": ["SHORT window (2024-08+, ~2yr entitlement) -> underpowered; accumulates forward.",
                        "Signal = -z(put/call) (long call-heavy). IC sign tells if flow-following or contrarian "
                        "is right; flip in v2 if contrarian.",
                        "Equity-universe signal -> the corr-to-ensemble gate (pod_orthogonality) decides if the "
                        "POSITIONING information is actually orthogonal to the price/fundamental ensemble."]}


def net_return_series(*, use_db: bool = True) -> dict:
    """{ym: NET monthly L/S return} of the options-flow sleeve — tercile L/S of the flow signal, held ~21d (the
    IC-optimal horizon), monthly rebalance, NET of turnover x OPTIONS_COST_BPS_OW. Feeds the corr-to-combined-book
    admission gate (1B), `combined_book._pod_net_series`, and the mean-variance weighting. Cost survives easily
    (turnover ~47%/mo, ~2% haircut): net Sharpe 2.23 @10bps vs the old 63d hold's 1.08. Thin panel (2024-08+),
    ONE regime — the orthogonality + short-horizon IC (t-stat 3.9 @10d) are the point; regime-robustness is not yet
    proven. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from . import alpha_phase_a as pa
    from ..db import get_engine
    FWD = OPTIONS_HORIZON_DAYS   # 21d — the cross-sectional-IC-optimal hold
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            panel = _load_pc_panel(conn)
            if not panel:
                return {}
            months = sorted(panel)
            prev_l, prev_s = set(), set()
            for i in range(len(months) - 1):
                t, nxt = months[i], months[i + 1]
                scores = options_scores(conn, f"{t}-15")
                if len(scores) < MIN_NAMES:
                    continue
                rets = pa._batch_fwd_returns(conn, list(scores), f"{t}-15", FWD)
                common = [s for s in scores if s in rets]
                if len(common) < MIN_NAMES:
                    continue
                order = sorted(common, key=lambda s: scores[s])
                k = max(1, len(common) // 3)
                longs, shorts = order[-k:], order[:k]
                gross = sum(rets[s] for s in longs) / k - sum(rets[s] for s in shorts) / k
                l_set, s_set = set(longs), set(shorts)
                turn = 0.5 * ((len(l_set - prev_l) / len(l_set) if l_set else 0.0)
                              + (len(s_set - prev_s) / len(s_set) if s_set else 0.0))
                out[nxt] = gross - turn * 2.0 * OPTIONS_COST_BPS_OW / 10000.0   # both legs, one-way each
                prev_l, prev_s = l_set, s_set
    except Exception as e:
        log.warning("options net_return_series failed: %s", e)
        return {}
    return out


def backtest_beta_neutral(*, use_db: bool = True) -> dict:
    """Does the options-flow edge SURVIVE stripping market beta? Builds the SAME sector-neutral L/S book two ways
    each month — RAW (sector-neutral only) and BETA-NEUTRAL (additionally residualized on [1, β]) — via the
    identical `book_construction.book_weights` path, differing ONLY by the beta-neutralization step, and reports
    book Sharpe + corr_to_SPY + realized net_beta for each.

    The read: the pod's known weakness is corr_to_SPY ~+0.47 (the raw book carries market beta — long call-heavy
    names are higher-beta). If the BETA-NEUTRAL book keeps a comparable Sharpe while corr_to_SPY collapses toward
    0, the positioning edge is REAL (independent of just being long high-beta). If the Sharpe collapses too, the
    'edge' was mostly beta -> kill. IC is a property of the SCORE (unchanged by construction), so it is not the
    axis here — the book-level Sharpe/beta is. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from . import alpha_phase_a as pa
    from . import forward_ledger as fl
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .combined_book import _pearson
    from .book_construction import book_weights, book_diagnostics
    from ..db import get_engine
    h = OPTIONS_HORIZON_DAYS
    with get_engine().connect() as conn:
        panel = _load_pc_panel(conn)
        if not panel:
            return {"test": "options_pod_bn", "ok": False, "error": "no_options_data"}
        months = sorted(panel)
        raw_ls, bn_ls, spy_s, dates = [], [], [], []
        raw_betas, bn_betas = [], []
        for t in months[:-1]:
            anchor = f"{t}-15"
            scores = options_scores(conn, anchor)
            if len(scores) < MIN_NAMES:
                continue
            syms = list(scores)
            rets = pa._batch_fwd_returns(conn, syms, anchor, h)
            common = {s: scores[s] for s in scores if s in rets}
            if len(common) < MIN_NAMES:
                continue
            sectors = fl._fetch_sectors(conn, list(common))
            betas = _betas_at(conn, anchor, list(common))
            w_raw = book_weights(common, sectors, book_type="ls")
            w_bn = book_weights(common, sectors, book_type="ls", betas=betas, beta_neutral=True)
            if not (w_raw and w_bn):
                continue
            raw_ls.append(sum(w * rets.get(s, 0.0) for s, w in w_raw.items()))
            bn_ls.append(sum(w * rets.get(s, 0.0) for s, w in w_bn.items()))
            if betas:
                raw_betas.append(book_diagnostics(w_raw, sectors, betas).get("net_beta"))
                bn_betas.append(book_diagnostics(w_bn, sectors, betas).get("net_beta"))
            spy_s.append(fl._fwd_return_any(conn, "SPY", anchor, h)); dates.append(t)
    if len(raw_ls) < 4:
        return {"test": "options_pod_bn", "ok": False, "error": "too_few_anchors", "n": len(raw_ls)}
    ppy = 365.0 / h

    def _line(series):
        _, _, sh = _sharpe(series, ppy)
        mdd, _, _ = _dd_calmar_sortino(series)
        aligned = [(series[i], spy_s[i]) for i in range(len(series)) if spy_s[i] is not None]
        corr = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 4 else None
        return {"sharpe": round(sh or 0, 3), "max_drawdown": round(mdd or 0, 3),
                "corr_to_spy": (round(corr, 3) if corr is not None else None)}

    def _avg(xs):
        xs = [x for x in xs if x is not None]
        return round(sum(xs) / len(xs), 4) if xs else None

    return {"test": "options_pod_bn", "ok": True, "n_anchors": len(raw_ls),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "raw": {**_line(raw_ls), "mean_net_beta": _avg(raw_betas)},
            "beta_neutral": {**_line(bn_ls), "mean_net_beta": _avg(bn_betas)},
            "verdict_hint": "edge SURVIVES beta removal if beta_neutral.sharpe stays comparable while "
                            "corr_to_spy collapses toward 0; if bn sharpe drops sharply, the edge was mostly beta.",
            "caveats": ["SHORT window (2024-08+, ~2yr) -> underpowered; the forward ledger is the arbiter.",
                        "Same book_weights path for both arms; the ONLY difference is the [1,β] residualization.",
                        "PIT betas from sharadar_sep weekly returns (156w lookback, 40-obs min) as of each anchor."]}


def persist_options_book(anchor: str | None = None, *, model_version: str | None = None,
                         book_type: str = "options_flow", region: str = "us", beta_neutral: bool = False,
                         **book_kwargs) -> dict:
    """FREE. Build + persist + SEAL the options-flow book at `anchor`. Cross-sectional L/S over the liquid-options
    universe. `beta_neutral=True` residualizes the book against [1, β] (PIT betas) — the market-neutral variant,
    sealed under `options_flow_bn:v1` / `book_type='options_flow_bn'`. Never raises."""
    from . import forward_ledger as fl
    from . import book_construction as bc
    from . import qv_capacity as qc
    if beta_neutral:
        model_version = model_version or OPTIONS_BN_MODEL_VERSION
        if book_type == "options_flow":
            book_type = "options_flow_bn"
    model_version = model_version or OPTIONS_MODEL_VERSION
    anchor = anchor or date.today().isoformat()
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            scores = options_scores(conn, anchor)
            if len(scores) < 8:
                return {"ok": False, "error": "too_few_names", "n": len(scores), "anchor": anchor,
                        "hint": "run options_flatfile ingestion first"}
            sectors = fl._fetch_sectors(conn, list(scores))
            try:
                adv = qc._adv(conn, anchor)
            except Exception:
                conn.rollback(); adv = {}
            betas = _betas_at(conn, anchor, list(scores)) if beta_neutral else None
            prev = fl._prev_book(conn, anchor, model_version, book_type)
            weights = bc.book_weights(scores, sectors, adv=adv, prev=prev,
                                      book_type=book_kwargs.pop("shape", "ls"),
                                      betas=betas, beta_neutral=beta_neutral, **book_kwargs)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
            if betas:
                diag = {**(diag or {}), "net_beta": bc.book_diagnostics(weights, sectors, betas).get("net_beta")}
    except Exception as e:
        log.warning("persist_options_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "beta_neutral": beta_neutral, "n_active": len(scores), "n_positions": len(weights),
            "diagnostics": diag, "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"OPTIONS POD: {o.get('error')} ({o.get('hint','')})"
    return "\n".join([
        f"OPTIONS-FLOW POD (put/call): anchors={o['n_anchors']} span={o['span']}",
        f"  mean_IC={o['mean_ic']} L/S Sharpe={o['ls_sharpe']} maxDD={o['max_drawdown']} | corr_to_SPY={o['corr_to_spy']}",
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_options_book(), indent=2, default=str))
    elif mode == "snapshot_bn":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_options_book(beta_neutral=True), indent=2, default=str))
    elif mode in ("backtest_bn", "beta_neutral", "bn"):
        res = backtest_beta_neutral(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
