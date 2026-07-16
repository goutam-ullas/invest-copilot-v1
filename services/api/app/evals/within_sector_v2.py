# app/evals/within_sector_v2.py
"""The DECISIVE within-sector overlay test — does a PROPERLY-built fundamental
composite (or residual momentum) beat / add-to raw momentum for within-sector
stock selection? (deterministic, PIT, wide universe, multi-horizon)

Prior work ("momentum unbeatable within-sector") was underpowered (SOTA-30),
wrong-baseline (raw vs raw), and crippled-featured (annual-only, single-proxy,
EBIT/equity-cap earnings-yield bug, ~8-month-stale fundamentals). This module
fixes ALL of it on the ~1,200-name wide universe:

FEATURES (all strictly PIT — filed<=anchor, price<=anchor):
  MOMENTUM     raw_mom (12-1), resid_mom (idiosyncratic: raw_mom residualized on
               size+beta+sector/industry), high_52w.
  QUARTERLY    q_rev_yoy, q_growth_accel — FRESH discrete-quarter revenue. Quarterly
               company_facts mix discrete + YTD-cumulative under one concept; we
               disambiguate via `frame` (^CY\\d{4}Q[1-4]$ = discrete quarter, keyed by
               its CALENDAR quarter so fiscal offsets + concept-switches are handled),
               unioned across revenue concepts; where a name has no fresh framed
               quarters we reconstruct discrete = YTD_n - YTD_{n-1} from null-frame rows.
  VALUE        z-avg of ebitda_yield, fcf_yield, sales_yield, earnings_yield(NI/EV),
               book_yield(1/PB) — all as YIELDS so higher = cheaper = bullish. EV =
               mktcap + debt - cash. (Fixes the old EBIT/equity-cap earnings-yield bug.)
  QUALITY      z-avg of gp_assets (Novy-Marx), roe, accruals(-(NI-OCF)/A),
               margin_stability(-stdev of ~6 quarterly op margins).
  RATING TREND z-avg of Δ(buy_share) and Δ(target/spot) over ~135d from sell_side_ratings.
  COMPOSITE    sign-aligned z-avg of the 5 fundamental blocks, ORTHOGONALIZED to raw_mom
               (so it only carries info momentum lacks).

THE OVERLAY TEST: for horizons {90,180,365}d x neutralization {sector, industry},
score MOM / RESID_MOM / HIGH52 / COMPOSITE / MOM_PLUS on within-sector NET Sharpe
(portfolio_metrics L/S), top/bottom-DECILE spread, and sn_ic; then the KEY paired
diffs (forecast_significance.paired_diff, with MDE): MOM_PLUS-vs-MOM, RESID_MOM-vs-MOM,
COMPOSITE-vs-MOM, on sn_ic AND decile spread. The verdict is read against the MDE.

Convention (documented so the comparison is honest): every signal is judged
within-sector (evaluate sector_neutral=True + sn_ic group-by-sector). RESID_MOM /
COMPOSITE / MOM_PLUS are additionally residualized on {group dummies + log(mktcap) +
market beta} — the "neutralization" — where group = sector (primary) or industry
(continuous regression on industry dummies, NOT group-demean, since many industries
have <4 names). MOM and HIGH52 are the RAW within-sector baselines (no size/beta
residualization) so RESID_MOM-vs-MOM isolates the value of size/beta-neutralizing.

Run on the Fly worker (prod DB + keys):
    from app.evals.within_sector_v2 import run; print(run())
"""
from __future__ import annotations

import math
import re
import statistics
from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import bindparam, text

from ..db import get_engine
from ..engines.expectations import common
from . import forecast_significance as fs
from . import portfolio_metrics as pm
from . import quant_signals as qs
from . import s2_category_features as s2
from .macro_factor_backtest import extended_anchors
from .v4_fundamental_anchor_validation import (
    REVENUE_CONCEPTS,
    DA_CONCEPTS,
    SHARES_CONCEPTS,
)

# ---------------------------------------------------------------------------- #
# Config                                                                        #
# ---------------------------------------------------------------------------- #
REGION = "us"
HORIZONS = (90, 180, 365)
MIN_ANCHOR = "2021-01-01"          # wide-universe prices start ~2021
BENCH = "SPY"                      # market-beta reference
BETA_LOOKBACK_WEEKS = 156          # up to 3y of weekly obs
BETA_MIN_OBS = 40
GRID_START = "2018-01-01"          # weekly grid start (bounds beta memory)
FRESH_Q_MONTHS = 15                # framed quarters older than this -> use YTD fallback

FRAME_RE = re.compile(r"^CY(\d{4})Q([1-4])$")

# FY fundamental concepts (EV / value / quality)
OPINC = ("OperatingIncomeLoss",)
OCF = ("NetCashProvidedByUsedInOperatingActivities",)
CAPEX = ("PaymentsToAcquirePropertyPlantAndEquipment",)
ASSETS = ("Assets",)
EQUITY = ("StockholdersEquity",
          "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest")
GROSS = ("GrossProfit",)
COGS = ("CostOfGoodsAndServicesSold", "CostOfRevenue")
NETINC = ("NetIncomeLoss", "ProfitLoss")
LTDEBT = ("LongTermDebt", "LongTermDebtNoncurrent",
          "LongTermDebtAndCapitalLeaseObligations")
CURDEBT = ("DebtCurrent",)
CASH = ("CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "Cash")
_FY_CONCEPTS = tuple(sorted(set(
    REVENUE_CONCEPTS + OPINC + DA_CONCEPTS + OCF + CAPEX + ASSETS + EQUITY +
    GROSS + COGS + NETINC + LTDEBT + CURDEBT + CASH + SHARES_CONCEPTS)))
_Q_CONCEPTS = tuple(sorted(set(REVENUE_CONCEPTS + OPINC)))

# register a decile-spread metric so forecast_significance.paired_diff can use it
fs.METRICS.setdefault("decile_spread", lambda rows: fs.top_bottom_spread(rows, top_frac=0.1))

SIGNALS = ("MOM", "RESID_MOM", "HIGH52", "COMPOSITE", "MOM_PLUS",
           "VALUE", "QUALITY", "RATING", "QGROWTH")   # blocks for decomposition


# ---------------------------------------------------------------------------- #
# Small numeric helpers                                                          #
# ---------------------------------------------------------------------------- #
def _finite(x) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x)


def _zmap(raw: dict[str, float]) -> dict[str, float]:
    vals = [v for v in raw.values() if _finite(v)]
    if len(vals) < 3:
        return {}
    m = sum(vals) / len(vals)
    sd = math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals)) or 1.0
    return {s: (v - m) / sd for s, v in raw.items() if _finite(v)}


def _asof(series: list[tuple[Any, float]], target) -> float | None:
    """Last value on or before target (series ascending). bisect hot path."""
    if not series:
        return None
    dates = [d for d, _ in series]
    i = bisect_right(dates, target) - 1
    return series[i][1] if i >= 0 else None


def _pit_shares(shares_val: float | None) -> float | None:
    if shares_val is None or shares_val <= 0:
        return None
    s = float(shares_val)
    if 0 < s < 1_000_000:      # reported in millions despite unit="shares"
        s *= 1_000_000.0
    if s > 50e9:
        s /= 1000.0
    return s


# ---------------------------------------------------------------------------- #
# FY fundamental series (latest-filed per period, DESC)                          #
# ---------------------------------------------------------------------------- #
def _fy_series(rows: list[tuple], concepts, anchor: str, limit: int = 8) -> list[tuple[str, float]]:
    """rows = [(concept, pe, filed, val, frame)] for one symbol (fp='FY')."""
    for concept in concepts:
        sel = [(pe, filed, v) for (c, pe, filed, v, _fr) in rows if c == concept and filed <= anchor]
        if not sel:
            continue
        sel.sort(key=lambda x: (x[0], x[1]), reverse=True)   # pe desc, filed desc
        seen, out = set(), []
        for pe, _filed, v in sel:
            if pe in seen:
                continue
            seen.add(pe)
            out.append((pe, v))
            if len(out) >= limit:
                break
        return out
    return []


def _fy_latest(rows, concepts, anchor):
    s = _fy_series(rows, concepts, anchor, limit=1)
    return s[0][1] if s else None


# ---------------------------------------------------------------------------- #
# Discrete quarterly revenue / operating income (frame-primary + YTD fallback)  #
# ---------------------------------------------------------------------------- #
def _cq_of(pe: str) -> tuple[int, int]:
    y = int(pe[:4]); m = int(pe[5:7])
    return (y, (m - 1) // 3 + 1)


def _days(a: str, b: str) -> int:
    return (date(int(a[:4]), int(a[5:7]), int(a[8:10])) -
            date(int(b[:4]), int(b[5:7]), int(b[8:10]))).days


def discrete_quarters(qrows: list[tuple], concepts, anchor: str) -> dict[tuple[int, int], float]:
    """{(cal_year, cal_q): discrete_quarter_value} filed<=anchor, pe<=anchor.

    qrows = [(concept, pe, filed, val, frame)] (fp in Q1/Q2/Q3) for one symbol.
    Primary: framed rows (frame ^CY####Q#) unioned across `concepts`, keyed by the
    frame's calendar quarter (handles fiscal offsets + concept switches). If the
    framed series is stale (latest > FRESH_Q_MONTHS old) or empty, reconstruct from
    null-frame YTD rows of the freshest concept: discrete = YTD_n - YTD_{n-1} when
    the cumulative rises across a ~one-quarter gap, else the level (FY reset / already
    discrete). The two paths are NOT mixed for a name (avoids offset contamination).
    """
    rows = [(c, pe, filed, v, fr) for (c, pe, filed, v, fr) in qrows
            if filed <= anchor and pe <= anchor]
    # ---- framed path ------------------------------------------------------- #
    framed: dict[tuple[int, int], tuple[str, float]] = {}
    for c, pe, filed, v, fr in rows:
        if c not in concepts or fr is None:
            continue
        m = FRAME_RE.match(fr)
        if not m:
            continue
        k = (int(m.group(1)), int(m.group(2)))
        if k not in framed or filed > framed[k][0]:
            framed[k] = (filed, v)
    if framed:
        latest = max(framed)
        anchor_cq = _cq_of(anchor)
        age_q = (anchor_cq[0] - latest[0]) * 4 + (anchor_cq[1] - latest[1])
        if age_q <= (FRESH_Q_MONTHS + 2) / 3.0:
            return {k: val for k, (_f, val) in framed.items()}
    # ---- YTD fallback (freshest null-frame concept) ------------------------ #
    best_c, best_pe = None, None
    for c in concepts:
        pes = [pe for (cc, pe, _f, _v, fr) in rows if cc == c and fr is None]
        if pes:
            mp = max(pes)
            if best_pe is None or mp > best_pe:
                best_pe, best_c = mp, c
    if best_c is None:
        return {k: val for k, (_f, val) in framed.items()}   # stale framed, nothing better
    nulls: dict[str, tuple[str, float]] = {}
    for c, pe, filed, v, fr in rows:
        if c != best_c or fr is not None:
            continue
        if pe not in nulls or filed > nulls[pe][0]:
            nulls[pe] = (filed, v)
    seq = sorted(nulls.items())      # pe asc
    disc: dict[tuple[int, int], float] = {}
    prev = None
    for pe, (_f, v) in seq:
        k = _cq_of(pe)
        if prev is not None and 60 <= _days(pe, prev[0]) <= 100 and v > prev[1]:
            dv = v - prev[1]         # same-FY cumulative rose -> discrete = diff
        else:
            dv = v                   # FY reset / first quarter / already discrete
        disc[k] = dv
        prev = (pe, v)
    return disc


def _q_yoy(disc: dict[tuple[int, int], float]) -> tuple[float | None, float | None]:
    if not disc:
        return None, None
    order = sorted(disc, reverse=True)
    yoy = []
    for (y, q) in order:
        prev = (y - 1, q)
        if prev in disc and disc[prev] > 0 and disc[(y, q)] > 0:
            yoy.append(disc[(y, q)] / disc[prev] - 1.0)
    if not yoy:
        return None, None
    accel = (yoy[0] - yoy[1]) if len(yoy) > 1 else None
    return yoy[0], accel


# ---------------------------------------------------------------------------- #
# Weekly returns + PIT market beta vs SPY                                        #
# ---------------------------------------------------------------------------- #
def _weekly_returns(series: list[tuple[Any, float]], grid: list[Any]) -> dict[Any, float]:
    if not series:
        return {}
    dates = [d for d, _ in series]
    vals = [v for _, v in series]

    def asof(t):
        i = bisect_right(dates, t) - 1
        return vals[i] if i >= 0 else None

    out: dict[Any, float] = {}
    for wk in grid:
        p1 = asof(wk)
        p0 = asof(wk - timedelta(days=7))
        if p1 and p0 and p0 > 0:
            out[wk] = p1 / p0 - 1.0
    return out


def _market_beta(name_wr: dict[Any, float], spy_wr: dict[Any, float],
                 grid: list[Any], anchor_dt) -> float | None:
    weeks = [w for w in grid if w <= anchor_dt and w in name_wr and w in spy_wr]
    weeks = weeks[-BETA_LOOKBACK_WEEKS:]
    if len(weeks) < BETA_MIN_OBS:
        return None
    xs = [spy_wr[w] for w in weeks]
    ys = [name_wr[w] for w in weeks]
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    var = sum((x - mx) ** 2 for x in xs)
    if var <= 0:
        return None
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return cov / var


# ---------------------------------------------------------------------------- #
# Cross-sectional residualization (the neutralization)                          #
# ---------------------------------------------------------------------------- #
def _residualize(y: dict[str, float], groups: dict[str, str],
                 logmc: dict[str, float], beta: dict[str, float]) -> dict[str, float]:
    """Residual of y on [intercept + group one-hot + log(mktcap) + beta], one anchor.

    Continuous regression on dummies (not group-demean) so thin groups are fine.
    Only names with y, mktcap, beta present are used. numpy lstsq (min-norm).
    """
    try:
        import numpy as np
    except Exception:
        return {}
    names = [s for s in y if _finite(y.get(s)) and _finite(logmc.get(s)) and _finite(beta.get(s))]
    if len(names) < 6:
        return {}
    glist = sorted({groups.get(s, "UNKNOWN") for s in names})
    gidx = {g: i for i, g in enumerate(glist)}
    rows = []
    for s in names:
        dvec = [0.0] * len(glist)
        dvec[gidx[groups.get(s, "UNKNOWN")]] = 1.0
        rows.append([1.0] + dvec + [logmc[s], beta[s]])
    X = np.array(rows, dtype=float)
    yv = np.array([y[s] for s in names], dtype=float)
    try:
        coef, *_ = np.linalg.lstsq(X, yv, rcond=None)
    except Exception:
        return {}
    resid = yv - X @ coef
    return {s: float(r) for s, r in zip(names, resid)}


# ---------------------------------------------------------------------------- #
# Preload (ONE connection, then close) + in-memory compute                       #
# ---------------------------------------------------------------------------- #
def _bulk_facts(conn, symbols, concepts, fp_clause: str) -> dict[str, list[tuple]]:
    stmt = text(f"""
        SELECT symbol, concept, period_end, filed, value, frame
          FROM company_facts
         WHERE UPPER(symbol) IN :syms
           AND concept IN :cs
           AND unit IN ('USD','shares','pure')
           AND value IS NOT NULL AND filed IS NOT NULL AND period_end IS NOT NULL
           {fp_clause}
    """).bindparams(bindparam("syms", expanding=True), bindparam("cs", expanding=True))
    rows = conn.execute(stmt, {"syms": [s.upper() for s in symbols],
                               "cs": list(concepts)}).fetchall()
    out: dict[str, list[tuple]] = defaultdict(list)
    for sym, concept, pe, filed, val, frame in rows:
        out[str(sym).upper()].append(
            (concept, str(pe)[:10], str(filed)[:10], float(val), frame))
    return out


def _industry_map(conn, symbols) -> dict[str, str]:
    stmt = text("""SELECT DISTINCT ON (symbol) symbol, industry FROM screen_results
                   WHERE industry IS NOT NULL AND UPPER(symbol) IN :s
                   ORDER BY symbol, run_ts DESC"""
                ).bindparams(bindparam("s", expanding=True))
    rows = conn.execute(stmt, {"s": [x.upper() for x in symbols]}).fetchall()
    return {str(r[0]).upper(): (r[1] or "UNKNOWN") for r in rows}


def _sell_side(conn, symbols) -> dict[str, list[dict]]:
    stmt = text("""SELECT symbol, run_ts, buy_count, hold_count, sell_count,
                          strong_buy_count, strong_sell_count, target_mean
                     FROM sell_side_ratings
                    WHERE UPPER(symbol) IN :s AND run_ts IS NOT NULL"""
                ).bindparams(bindparam("s", expanding=True))
    rows = conn.execute(stmt, {"s": [x.upper() for x in symbols]}).fetchall()
    out: dict[str, list[dict]] = defaultdict(list)
    for sym, rts, b, h, se, sb, ss, tm in rows:
        out[str(sym).upper()].append({
            "run_ts": str(rts)[:10],
            "buy": (b or 0) + (sb or 0), "hold": (h or 0),
            "sell": (se or 0) + (ss or 0),
            "target_mean": float(tm) if tm is not None else None,
        })
    for v in out.values():
        v.sort(key=lambda x: x["run_ts"])
    return out


def _rating_trend(hist: list[dict], anchor: str, spot: float | None) -> tuple[float | None, float | None]:
    """(Δ buy_share, Δ target/spot) between latest run<=anchor and latest run<=anchor-135d."""
    def _asof_run(cut):
        pick = None
        for r in hist:
            if r["run_ts"] <= cut:
                pick = r
            else:
                break
        return pick
    now = _asof_run(anchor)
    then_cut = (date(int(anchor[:4]), int(anchor[5:7]), int(anchor[8:10])) - timedelta(days=135)).isoformat()
    then = _asof_run(then_cut)
    if not now or not then:
        return None, None

    def _bs(r):
        tot = r["buy"] + r["hold"] + r["sell"]
        return (r["buy"] / tot) if tot > 0 else None
    d_buy = None
    if _bs(now) is not None and _bs(then) is not None:
        d_buy = _bs(now) - _bs(then)
    d_tgt = None
    if spot and spot > 0 and now["target_mean"] and then["target_mean"]:
        d_tgt = (now["target_mean"] / spot) - (then["target_mean"] / spot)
    return d_buy, d_tgt


def _coverage_count(hist: list[dict], anchor: str) -> float | None:
    """Analyst count (buy+hold+sell) at the latest sell-side run <= anchor — an
    arbitrage/coverage proxy. None if no ratings snapshot before the anchor."""
    pick = None
    for r in hist:
        if r["run_ts"] <= anchor:
            pick = r
        else:
            break
    if pick is None:
        return None
    return float(pick["buy"] + pick["hold"] + pick["sell"])


def _value_quality(fy: list[tuple], anchor: str, spot: float,
                   qdisc_rev: dict, qdisc_oi: dict) -> dict[str, float]:
    """Raw (pre-z) value + quality component features for one (symbol, anchor)."""
    out: dict[str, float] = {}
    rev = _fy_latest(fy, REVENUE_CONCEPTS, anchor)
    shares = _pit_shares(_fy_latest(fy, SHARES_CONCEPTS, anchor))
    if not shares or shares <= 0:
        return out
    mktcap = spot * shares
    if mktcap <= 0:
        return out
    out["_mktcap"] = mktcap
    cash = _fy_latest(fy, CASH, anchor) or 0.0
    ltd = _fy_latest(fy, LTDEBT, anchor) or 0.0
    curd = _fy_latest(fy, CURDEBT, anchor) or 0.0
    debt = abs(ltd) + abs(curd)
    ev = mktcap + debt - cash
    opinc = _fy_latest(fy, OPINC, anchor)
    da = _fy_latest(fy, DA_CONCEPTS, anchor)
    ocf = _fy_latest(fy, OCF, anchor)
    capex = _fy_latest(fy, CAPEX, anchor)
    ni = _fy_latest(fy, NETINC, anchor)
    equity = _fy_latest(fy, EQUITY, anchor)
    assets = _fy_latest(fy, ASSETS, anchor)
    gross = _fy_latest(fy, GROSS, anchor)
    cogs = _fy_latest(fy, COGS, anchor)
    # ---- value yields (higher = cheaper = bullish) ------------------------- #
    if ev and ev > 0:
        if opinc is not None:
            ebitda = float(opinc) + abs(float(da or 0.0))
            if ebitda > 0:
                out["ebitda_yield"] = ebitda / ev
        if ocf is not None and capex is not None:
            out["fcf_yield"] = (float(ocf) - abs(float(capex))) / ev
        if rev and rev > 0:
            out["sales_yield"] = float(rev) / ev
        if ni is not None:
            out["earnings_yield"] = float(ni) / ev
    if equity is not None and mktcap > 0:
        out["book_yield"] = float(equity) / mktcap
    # ---- quality ----------------------------------------------------------- #
    gp = None
    if gross is not None:
        gp = float(gross)
    elif rev is not None and cogs is not None:
        gp = float(rev) - abs(float(cogs))
    if gp is not None and assets and assets > 0:
        out["gp_assets"] = gp / float(assets)
    if ni is not None and equity and equity > 0:
        out["roe"] = float(ni) / float(equity)
    if ni is not None and ocf is not None and assets and assets > 0:
        out["accruals"] = -((float(ni) - float(ocf)) / float(assets))
    # margin stability from ~6 discrete quarterly op margins
    margins = []
    for k in sorted(qdisc_rev, reverse=True):
        r = qdisc_rev.get(k)
        oi = qdisc_oi.get(k)
        if r and r > 0 and oi is not None:
            margins.append(oi / r)
        if len(margins) >= 6:
            break
    if len(margins) >= 3:
        out["margin_stability"] = -statistics.pstdev(margins)
    return out


VALUE_KEYS = ("ebitda_yield", "fcf_yield", "sales_yield", "earnings_yield", "book_yield")
QUALITY_KEYS = ("gp_assets", "roe", "accruals", "margin_stability")


def _z_within(cells: list[dict], key: str, group_key: str, out_key: str) -> None:
    """z-score cells[i]['raw'][key] within group_key groups (this anchor)."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for c in cells:
        groups[c[group_key]].append(c)
    for grp in groups.values():
        vals = [c["raw"].get(key) for c in grp]
        present = [v for v in vals if _finite(v)]
        if len(present) < 3:
            for c in grp:
                c["z"][out_key] = None
            continue
        m = sum(present) / len(present)
        sd = math.sqrt(sum((v - m) ** 2 for v in present) / len(present)) or 1.0
        for c in grp:
            v = c["raw"].get(key)
            c["z"][out_key] = ((v - m) / sd) if _finite(v) else None


def _composite_of(zvals: list[float | None]) -> float | None:
    present = [v for v in zvals if _finite(v)]
    return (sum(present) / len(present)) if present else None


# ---------------------------------------------------------------------------- #
# Main                                                                           #
# ---------------------------------------------------------------------------- #
def assemble(*, symbols=None, sector_map=None, anchors=None, region: str = REGION, horizons=None):
    """Preload + per-anchor within-sector feature cells (PIT). Reusable by other
    evals (conditional ensembles etc.). Returns
    (anchor_cells, symbols, sector_map, validation, val_anchor). Each cell carries
    raw_mom / high_52w / q_rev_yoy / value_composite / quality_composite /
    rating_trend / fund_raw / fund_orth / mktcap / beta / coverage / realized{h}."""
    eng = get_engine()

    # ---- PRELOAD everything once, then CLOSE the connection ---------------- #
    with eng.connect() as conn:
        if symbols is None or sector_map is None:
            symbols, sector_map = s2.wide_universe(conn)
        symbols = [s.upper() for s in symbols]
        anchors = anchors or [a for a in extended_anchors() if a >= MIN_ANCHOR]
        industry_map = _industry_map(conn, symbols)
        price_cache = {s: qs.load_price_series(conn, s, region) for s in symbols}
        spy_series = qs.load_price_series(conn, BENCH, region)
        fy_cache = _bulk_facts(conn, symbols, _FY_CONCEPTS, "AND fp = 'FY'")
        q_cache = _bulk_facts(conn, symbols, _Q_CONCEPTS,
                              "AND fp IN ('Q1','Q2','Q3')")
        ssr_cache = _sell_side(conn, symbols)
    # connection closed — all compute below is in-memory

    latest_px = max((s[-1][0] for s in price_cache.values() if s), default=None)
    grid_start = common._to_dt(GRID_START)
    grid: list[Any] = []
    if latest_px is not None:
        w = grid_start
        while w <= latest_px:
            grid.append(w)
            w = w + timedelta(days=7)
    spy_wr = _weekly_returns(spy_series, grid)
    name_wr = {s: _weekly_returns(price_cache.get(s) or [], grid) for s in symbols}

    # ---- per-anchor cell assembly ----------------------------------------- #
    anchor_cells: dict[str, list[dict]] = {}
    validation = {"names": {}, "anchor": None}
    val_anchor = "2025-01-02" if "2025-01-02" in anchors else anchors[len(anchors) // 2]
    validation["anchor"] = val_anchor

    for anc in anchors:
        a = common._to_dt(anc)
        if a is None:
            continue
        cells: list[dict] = []
        for s in symbols:
            series = price_cache.get(s)
            if not series:
                continue
            spot = _asof(series, a)
            if not spot or spot <= 0:
                continue
            realized = {}
            for h in (horizons or HORIZONS):
                fut_day = a + timedelta(days=int(h))
                if latest_px is not None and fut_day > latest_px:
                    realized[h] = None
                else:
                    fut = _asof(series, fut_day)
                    realized[h] = (fut / spot - 1.0) if fut else None
            if all(v is None for v in realized.values()):
                continue
            raw_mom = qs._ret2(series, a, recent=30, old=365)
            # 52w high proximity
            lo = a - timedelta(days=365)
            hi_close = max((c for d, c in series if lo <= d <= a and c > 0), default=None)
            high_52w = (spot / hi_close) if hi_close and hi_close > 0 else None
            beta = _market_beta(name_wr.get(s) or {}, spy_wr, grid, a)
            # quarterly discrete
            qdisc_rev = discrete_quarters(q_cache.get(s, []), REVENUE_CONCEPTS, anc)
            qdisc_oi = discrete_quarters(q_cache.get(s, []), OPINC, anc)
            q_yoy, q_accel = _q_yoy(qdisc_rev)
            vq = _value_quality(fy_cache.get(s, []), anc, spot, qdisc_rev, qdisc_oi)
            mktcap = vq.pop("_mktcap", None)
            d_buy, d_tgt = _rating_trend(ssr_cache.get(s, []), anc, spot)
            coverage = _coverage_count(ssr_cache.get(s, []), anc)
            raw = {
                "raw_mom": raw_mom, "high_52w": high_52w,
                "q_rev_yoy": q_yoy, "q_growth_accel": q_accel,
                "d_buy_share": d_buy, "d_target": d_tgt,
            }
            raw.update({k: vq.get(k) for k in VALUE_KEYS})
            raw.update({k: vq.get(k) for k in QUALITY_KEYS})
            cells.append({
                "symbol": s, "anchor": anc,
                "sector": sector_map.get(s, "UNKNOWN"),
                "industry": industry_map.get(s, "UNKNOWN"),
                "spot": spot, "mktcap": mktcap, "beta": beta, "coverage": coverage,
                "realized": realized, "raw": raw, "z": {},
            })
        if not cells:
            continue
        # ---- z-score value/quality/rating sub-features WITHIN SECTOR -------- #
        for k in VALUE_KEYS:
            _z_within(cells, k, "sector", "z_" + k)
        for k in QUALITY_KEYS:
            _z_within(cells, k, "sector", "z_" + k)
        _z_within(cells, "d_buy_share", "sector", "z_d_buy")
        _z_within(cells, "d_target", "sector", "z_d_tgt")
        _z_within(cells, "q_rev_yoy", "sector", "z_qyoy")
        _z_within(cells, "q_growth_accel", "sector", "z_qaccel")
        # ---- blocks -> fundamental composite ------------------------------- #
        for c in cells:
            z = c["z"]
            c["value_composite"] = _composite_of([z.get("z_" + k) for k in VALUE_KEYS])
            c["quality_composite"] = _composite_of([z.get("z_" + k) for k in QUALITY_KEYS])
            c["rating_trend"] = _composite_of([z.get("z_d_buy"), z.get("z_d_tgt")])
        # composite blocks z-scored within sector, then averaged
        for blk in ("value_composite", "quality_composite", "rating_trend"):
            _z_within([{"raw": {blk: c[blk]}, "z": c["z"], "sector": c["sector"]} for c in cells],
                      blk, "sector", "zb_" + blk)
        # (the helper above wrote zb_* into each c["z"] via shared dict refs)
        for c in cells:
            z = c["z"]
            c["fund_raw"] = _composite_of([
                z.get("z_qyoy"), z.get("z_qaccel"),
                z.get("zb_value_composite"), z.get("zb_quality_composite"),
                z.get("zb_rating_trend"),
            ])
        # ---- orthogonalize composite to raw_mom (within anchor) ------------ #
        _orthogonalize(cells)
        anchor_cells[anc] = cells

        # ---- validation capture ------------------------------------------- #
        if anc == val_anchor:
            for c in cells:
                if c["symbol"] in ("NVDA", "COST", "JPM", "XOM"):
                    validation["names"][c["symbol"]] = {
                        "sector": c["sector"],
                        "q_rev_yoy": _r(c["raw"]["q_rev_yoy"]),
                        "q_growth_accel": _r(c["raw"]["q_growth_accel"]),
                        "value_composite_z": _r(c["value_composite"]),
                        "quality_composite_z": _r(c["quality_composite"]),
                        "rating_trend_z": _r(c["rating_trend"]),
                        "fundamental_composite": _r(c.get("fund_raw")),
                        "raw_mom": _r(c["raw"]["raw_mom"]),
                    }

    return anchor_cells, symbols, sector_map, validation, val_anchor


# ---------------------------------------------------------------------------- #
def run(*, symbols=None, sector_map=None, anchors=None,
        n_boot: int = 2000, region: str = REGION) -> dict[str, Any]:
    anchor_cells, symbols, sector_map, validation, val_anchor = assemble(
        symbols=symbols, sector_map=sector_map, anchors=anchors, region=region)
    coverage = _coverage(anchor_cells, val_anchor)

    # ---- build neutralized signals per variant, then metric rows ----------- #
    out: dict[str, Any] = {
        "universe_size": len(symbols), "n_anchors": len(anchor_cells),
        "anchors": sorted(anchor_cells), "validation": validation,
        "coverage_at_val_anchor": coverage, "by_variant": {},
        "notes": ("Quarterly anchors are non-overlapping ONLY at 90d; 180/365d "
                  "horizons OVERLAP -> read those as directional. MOM/HIGH52 are the "
                  "raw within-sector baselines; RESID_MOM/COMPOSITE/MOM_PLUS are "
                  "residualized on group+size+beta. All metrics are within-sector."),
    }

    for variant, group_key in (("sector", "sector"), ("industry", "industry")):
        rows_by_signal = {sig: [] for sig in SIGNALS}
        for anc, cells in anchor_cells.items():
            groups = {c["symbol"]: c[group_key] for c in cells}
            logmc = {c["symbol"]: math.log(c["mktcap"]) for c in cells
                     if c["mktcap"] and c["mktcap"] > 0}
            beta = {c["symbol"]: c["beta"] for c in cells if _finite(c.get("beta"))}
            raw_mom = {c["symbol"]: c["raw"]["raw_mom"] for c in cells if _finite(c["raw"]["raw_mom"])}
            high52 = {c["symbol"]: c["raw"]["high_52w"] for c in cells if _finite(c["raw"]["high_52w"])}
            comp = {c["symbol"]: c.get("fund_orth") for c in cells if _finite(c.get("fund_orth"))}
            # residualized signals
            resid_mom = _residualize(raw_mom, groups, logmc, beta)
            comp_neu = _residualize(comp, groups, logmc, beta)
            mom_z = _zmap(raw_mom)
            comp_z = _zmap(comp)
            momplus_raw = {s: mom_z[s] + comp_z[s] for s in mom_z if s in comp_z}
            momplus_neu = _residualize(momplus_raw, groups, logmc, beta)
            # block decomposition (neutralized) — which part drives the composite
            def _blk(key, raw=False):
                d = {c["symbol"]: (c["raw"].get(key) if raw else c.get(key)) for c in cells}
                d = {s: v for s, v in d.items() if _finite(v)}
                return _residualize(d, groups, logmc, beta)
            sig_vals = {
                "MOM": raw_mom, "HIGH52": high52, "RESID_MOM": resid_mom,
                "COMPOSITE": comp_neu, "MOM_PLUS": momplus_neu,
                "VALUE": _blk("value_composite"), "QUALITY": _blk("quality_composite"),
                "RATING": _blk("rating_trend"), "QGROWTH": _blk("q_rev_yoy", raw=True),
            }
            meta = {c["symbol"]: c for c in cells}
            for sig, vals in sig_vals.items():
                for s, v in vals.items():
                    c = meta[s]
                    for h in HORIZONS:
                        r = c["realized"].get(h)
                        if r is None:
                            continue
                        rows_by_signal[sig].append({
                            "symbol": s, "anchor": anc, "horizon": h,
                            "sector": c["sector"], "implied_return": v,
                            "realized_return": r,
                        })
        out["by_variant"][variant] = _score_variant(rows_by_signal, n_boot=n_boot)

    out["verdict"] = _verdict(out)
    return out


def _orthogonalize(cells: list[dict]) -> None:
    """fund_orth = residual of fund_raw on raw_mom (cross-sectional, this anchor)."""
    pts = [(c["raw"]["raw_mom"], c["fund_raw"], c) for c in cells
           if _finite(c["raw"]["raw_mom"]) and _finite(c.get("fund_raw"))]
    for c in cells:
        c["fund_orth"] = None
    if len(pts) < 6:
        for _m, _f, c in pts:
            c["fund_orth"] = c["fund_raw"]
        return
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    var = sum((x - mx) ** 2 for x in xs)
    b = (sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / var) if var > 0 else 0.0
    a = my - b * mx
    for x, y, c in pts:
        c["fund_orth"] = y - (a + b * x)


def _score_variant(rows_by_signal: dict[str, list[dict]], *, n_boot: int) -> dict[str, Any]:
    per_horizon: dict[int, Any] = {}
    for h in HORIZONS:
        rh = {sig: [r for r in rows_by_signal[sig] if r["horizon"] == h] for sig in SIGNALS}
        table = {}
        for sig in SIGNALS:
            rows = rh[sig]
            pf = pm.evaluate(rows, horizon=h, sector_neutral=True)
            table[sig] = {
                "n": len(rows),
                "net_sharpe": (pf.get("long_short_net", {}).get("sharpe") if pf.get("ok") else None),
                "ls_net_ann": (pf.get("long_short_net", {}).get("ann_return") if pf.get("ok") else None),
                "decile_spread": fs.top_bottom_spread(rows, top_frac=0.1),
                "sn_ic": fs.sn_ic(rows),
                "n_rebalances": pf.get("n_rebalances") if pf.get("ok") else None,
            }
        # Point estimates for ALL signals are in `table` (cheap). Bootstrap ONLY the
        # headline overlays on sn_ic — the 92%-of-runtime cost lives here, and the
        # RESID_MOM / decile point diffs are already recoverable from `table`.
        paired = {}
        for label, a in (("MOM_PLUS_vs_MOM", "MOM_PLUS"),
                         ("COMPOSITE_vs_MOM", "COMPOSITE")):
            paired[label] = {}
            for metric in ("sn_ic",):
                pd = fs.paired_diff(rh[a], rh["MOM"], metric, n_boot=n_boot)
                paired[label][metric] = {
                    "n_paired": pd["n_paired_cells"],
                    "diff": _r(pd["diff_point"], 5),
                    "p": _r(pd["bootstrap_p_two_sided"], 4),
                    "sig_5pct": pd["significant_5pct"],
                    "mde_80pw": _r(pd["min_detectable_effect_80pw"], 5),
                    "above_mde": (pd["diff_point"] is not None and pd["min_detectable_effect_80pw"] is not None
                                  and abs(pd["diff_point"]) > pd["min_detectable_effect_80pw"]),
                }
        per_horizon[h] = {"table": table, "paired": paired,
                          "overlap": (h != 90)}
    return per_horizon


def _coverage(anchor_cells, val_anchor) -> dict[str, Any]:
    cells = anchor_cells.get(val_anchor) or []
    feats = ["raw_mom", "high_52w", "q_rev_yoy", "value_composite",
             "quality_composite", "rating_trend", "fund_orth", "beta"]
    by_sector: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    tot: dict[str, int] = defaultdict(int)
    for c in cells:
        sec = c["sector"]
        tot[sec] += 1
        for f in feats:
            v = c["raw"].get(f) if f in c["raw"] else c.get(f)
            if _finite(v):
                by_sector[sec][f] += 1
    return {"n_cells": len(cells),
            "per_sector": {sec: {"n": tot[sec], **{f: by_sector[sec].get(f, 0) for f in feats}}
                           for sec in sorted(tot)}}


def _verdict(out: dict[str, Any]) -> str:
    lines = []
    for variant in ("sector", "industry"):
        v = out["by_variant"][variant]
        for h in HORIZONS:
            t = v[h]["table"]
            p = v[h]["paired"]
            mp = p["MOM_PLUS_vs_MOM"]["sn_ic"]
            note = "non-overlap" if h == 90 else "overlap"
            beats = (t["MOM_PLUS"]["net_sharpe"] or -9) > (t["MOM"]["net_sharpe"] or -9)
            lines.append(
                f"[{variant} {h}d,{note}] MOM sn_ic={_r(t['MOM']['sn_ic'])} sharpe={_r(t['MOM']['net_sharpe'])} | "
                f"MOM_PLUS sn_ic={_r(t['MOM_PLUS']['sn_ic'])} sharpe={_r(t['MOM_PLUS']['net_sharpe'])} "
                f"({'BEATS' if beats else 'below'} sharpe); "
                f"COMPOSITE sn_ic={_r(t['COMPOSITE']['sn_ic'])} RESID_MOM sn_ic={_r(t['RESID_MOM']['sn_ic'])}; "
                f"MOM_PLUS-MOM sn_ic diff={mp['diff']} p={mp['p']} mde={mp['mde_80pw']} "
                f"{'ABOVE-MDE+SIG' if (mp['sig_5pct'] and mp['above_mde']) else 'within-noise'}")
    # headline read on the clean 90d/sector cell
    c = out["by_variant"]["sector"][90]
    mp = c["paired"]["MOM_PLUS_vs_MOM"]["sn_ic"]
    comp = c["paired"]["COMPOSITE_vs_MOM"]["sn_ic"]
    head = ("OVERLAY ADDS at clean 90d/sector" if (mp["sig_5pct"] and mp["above_mde"] and (mp["diff"] or 0) > 0)
            else "OVERLAY WITHIN NOISE at clean 90d/sector (diff below MDE)")
    return head + " || " + " || ".join(lines)


def _r(x, n: int = 4):
    return round(x, n) if _finite(x) else None


if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=2, default=str))
