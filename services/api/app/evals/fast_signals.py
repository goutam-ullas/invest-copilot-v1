# app/evals/fast_signals.py
"""WITHIN-SECTOR FAST-SIGNAL overlay test — the last untested deterministic
within-sector hypothesis (PIT, monthly cadence, SHORT horizons, zero LLM).

Prior within-sector work (within_sector_v2) ran ONLY quarterly anchors at
90/180/365d — the wrong cadence for fast signals. A properly-built, size/beta/
sector-neutralized FUNDAMENTAL composite did NOT beat momentum within-sector at
that cadence (confirmed powered). This module tests the faster corner it never
touched: do FAST signals — post-earnings-announcement drift (PEAD), analyst
rating/target revision momentum, and short-term reversal — at MONTHLY rebalance
and SHORT horizons (21/42/63d) ADD to price momentum for within-sector selection?

FEATURES (all strictly PIT), per (symbol, anchor):
  mom_12_1     _ret2(series, a, recent=30, old=365)                   (momentum baseline)
  st_reversal  -1 * trailing ~21d return                             (recent losers bounce)
  pead_sue     surprise_pct of the most recent report <45d before a  (earnings drift)
  pead_revsurp (rev_actual - rev_est)/|rev_est| of that same report  (demand-surprise drift)
  d_buy_share  Δ buy-share over trailing ~135d (sell_side_ratings)   (rating revision momentum)
  d_target     Δ (target/spot) over trailing ~135d                   (target revision momentum)
  fast_composite  z-avg (within sector) of the present PEAD+revision features,
                  ORTHOGONALIZED to mom_12_1 within the anchor (so it only carries
                  info momentum lacks).

PEAD is EVENT-WINDOWED: if the latest report is >45d before the anchor (drift
decayed) or absent, the PEAD features are simply MISSING for that name at that
anchor (NOT zeroed) — they drop out of the cross-section, which is fine.

NEUTRALIZATION: for IC + the L/S book, residualize EACH signal within each anchor
on {sector dummies, log(market_cap), market beta} via _residualize (market_cap =
spot x PIT shares; beta = name-vs-SPY weekly regression). An INDUSTRY-neutral
variant swaps sector dummies for screen_results.industry dummies.

SIGNALS: MOM (mom_12_1), ST_REV (st_reversal), FAST (fast_composite),
MOM_PLUS (z(mom)+z(fast)), MOM_REV (z(mom)+z(st_reversal)). For each horizon in
{21,42,63} x neutralization {sector,industry}: build the neutralized sector-neutral
L/S book -> net Sharpe + top/bottom-DECILE spread (top_frac=0.1) + sn_ic (all point
estimates). Then bootstrap ONLY the headline paired diffs on sn_ic: MOM_PLUS-vs-MOM,
FAST-vs-MOM, MOM_REV-vs-MOM (diff, p, significant_5pct, MDE@80%pw). The conclusion
is read against the MDE.

At monthly cadence 21d is ~non-overlapping; 42/63d OVERLAP (flagged). Run on the
Fly worker (prod DB + keys):
    from app.evals.fast_signals import run; print(run())
"""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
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
from .demand_signals import load_earnings, _rev_surprise
from .v4_fundamental_anchor_validation import SHARES_CONCEPTS
from .within_sector_v2 import (
    _residualize,
    _sell_side,
    _rating_trend,
    _z_within,
    _market_beta,
    _weekly_returns,
    _pit_shares,
    _bulk_facts,
    _fy_latest,
    _industry_map,
)

# ---------------------------------------------------------------------------- #
# Config                                                                        #
# ---------------------------------------------------------------------------- #
REGION = "us"
HORIZONS = (21, 42, 63)            # FAST horizons (calendar days)
MIN_YEAR, MIN_MONTH = 2021, 1      # wide-universe prices start ~2021
MAX_YEAR, MAX_MONTH = 2026, 4
BENCH = "SPY"
GRID_START = "2018-01-01"          # weekly grid start (bounds beta memory)
PEAD_WINDOW_DAYS = 45              # drift decays after ~45d -> feature goes missing
UNIVERSE_TOP_N = 550               # most-liquid wide names

FAST_KEYS = ("pead_sue", "pead_revsurp", "d_buy_share", "d_target")
SIGNALS = ("MOM", "ST_REV", "FAST", "MOM_PLUS", "MOM_REV")

# register a decile-spread metric (top/bottom 10%) for reference
fs.METRICS.setdefault("decile_spread", lambda rows: fs.top_bottom_spread(rows, top_frac=0.1))


# ---------------------------------------------------------------------------- #
# Small helpers                                                                  #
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


def _r(x, n: int = 4):
    return round(x, n) if _finite(x) else None


def _asof_bi(dates: list, closes: list, target) -> float | None:
    """Last close on or before target (bisect hot path)."""
    if not dates:
        return None
    i = bisect_right(dates, target) - 1
    return closes[i] if i >= 0 else None


def _composite_of(zvals: list[float | None]) -> float | None:
    present = [v for v in zvals if _finite(v)]
    return (sum(present) / len(present)) if present else None


def _orthogonalize(cells: list[dict], src_key: str, on_raw_key: str, out_key: str) -> None:
    """out_key = residual of cells[i][src_key] on cells[i]['raw'][on_raw_key]
    (cross-sectional OLS, this anchor). Falls back to raw src when too thin."""
    pts = [(c["raw"].get(on_raw_key), c.get(src_key), c) for c in cells
           if _finite(c["raw"].get(on_raw_key)) and _finite(c.get(src_key))]
    for c in cells:
        c[out_key] = None
    if len(pts) < 6:
        for _x, y, c in pts:
            c[out_key] = y
        return
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    var = sum((x - mx) ** 2 for x in xs)
    b = (sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / var) if var > 0 else 0.0
    a = my - b * mx
    for x, y, c in pts:
        c[out_key] = y - (a + b * x)


# ---------------------------------------------------------------------------- #
# PEAD (event-windowed)                                                          #
# ---------------------------------------------------------------------------- #
def _pead_asof(earnings: list[dict], a: date) -> tuple[float | None, float | None]:
    """(surprise_pct, rev_surprise) of the most recent report strictly < a AND
    within PEAD_WINDOW_DAYS; else (None, None). `earnings` ascending by date."""
    if not earnings:
        return None, None
    past = [r for r in earnings if r["date"] < a]
    if not past:
        return None, None
    latest = past[-1]
    if (a - latest["date"]).days > PEAD_WINDOW_DAYS:
        return None, None
    return latest.get("eps_surprise_pct"), _rev_surprise(latest)


# ---------------------------------------------------------------------------- #
# Universe (top-N most-liquid wide names)                                         #
# ---------------------------------------------------------------------------- #
def _top_liquid(conn, symbols: list[str], top_n: int) -> list[str]:
    stmt = text("""SELECT symbol, COUNT(*) n FROM market_price_daily
                    WHERE region='us' AND UPPER(symbol) IN :s
                    GROUP BY symbol ORDER BY n DESC"""
                ).bindparams(bindparam("s", expanding=True))
    rows = conn.execute(stmt, {"s": [x.upper() for x in symbols]}).fetchall()
    return [str(r[0]).upper() for r in rows[:top_n]]


def _monthly_anchors(spy_dates: list) -> list[str]:
    """First trading day (>= the 1st) of each month, MIN..MAX inclusive.

    spy_dates are tz-aware datetimes (from common._to_dt); the month-start target
    is built the same way so bisect can compare. Emits date-only "YYYY-MM-DD".
    """
    out: list[str] = []
    y, m = MIN_YEAR, MIN_MONTH
    while (y, m) <= (MAX_YEAR, MAX_MONTH):
        target = common._to_dt(f"{y}-{m:02d}-01")
        i = bisect_left(spy_dates, target)
        if i < len(spy_dates):
            out.append(str(spy_dates[i])[:10])
        m += 1
        if m > 12:
            m, y = 1, y + 1
    # de-dup (guard against a month with no trading day rolling into the next)
    seen, uniq = set(), []
    for a in out:
        if a not in seen:
            seen.add(a)
            uniq.append(a)
    return uniq


# ---------------------------------------------------------------------------- #
# Main                                                                           #
# ---------------------------------------------------------------------------- #
def run(*, symbols=None, sector_map=None, anchors=None,
        n_boot: int = 200, region: str = REGION, top_n: int = UNIVERSE_TOP_N) -> dict[str, Any]:
    eng = get_engine()

    # ---- PRELOAD everything once, then CLOSE the connection ---------------- #
    with eng.connect() as conn:
        if symbols is None or sector_map is None:
            symbols, sector_map = s2.wide_universe(conn)
        symbols = [s.upper() for s in symbols]
        symbols = _top_liquid(conn, symbols, top_n)
        industry_map = _industry_map(conn, symbols)
        price_cache = {s: qs.load_price_series(conn, s, region) for s in symbols}
        spy_series = qs.load_price_series(conn, BENCH, region)
        shares_cache = _bulk_facts(conn, symbols, SHARES_CONCEPTS, "AND fp = 'FY'")
        ssr_cache = _sell_side(conn, symbols)
        earn_cache = {s: load_earnings(conn, s) for s in symbols}
    # connection closed — all compute below is in-memory

    # per-symbol bisect arrays
    px_arr: dict[str, tuple[list, list]] = {}
    for s, series in price_cache.items():
        px_arr[s] = ([d for d, _ in series], [c for _, c in series])

    latest_px = max((s[-1][0] for s in price_cache.values() if s), default=None)
    spy_dates = sorted(d for d, _ in spy_series)
    anchors = anchors or [a for a in _monthly_anchors(spy_dates)
                          if latest_px is None or common._to_dt(a) <= latest_px]

    # weekly grid + beta substrate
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
    val_anchor = "2024-01-02"
    if val_anchor not in anchors:
        val_anchor = anchors[len(anchors) // 2] if anchors else None
    validation: dict[str, Any] = {"anchor": val_anchor, "names": {}}

    for anc in anchors:
        a = common._to_dt(anc)
        if a is None:
            continue
        cells: list[dict] = []
        for s in symbols:
            dates, closes = px_arr.get(s, ([], []))
            if not dates:
                continue
            spot = _asof_bi(dates, closes, a)
            if not spot or spot <= 0:
                continue
            realized = {}
            for h in HORIZONS:
                fut_day = a + timedelta(days=int(h))
                if latest_px is not None and fut_day > latest_px:
                    realized[h] = None
                else:
                    fut = _asof_bi(dates, closes, fut_day)
                    realized[h] = (fut / spot - 1.0) if fut else None
            if all(v is None for v in realized.values()):
                continue
            # ---- fast features ------------------------------------------- #
            p_recent = _asof_bi(dates, closes, a - timedelta(days=30))
            p_old = _asof_bi(dates, closes, a - timedelta(days=365))
            mom = (p_recent / p_old - 1.0) if (p_recent and p_old and p_old > 0) else None
            p_21 = _asof_bi(dates, closes, a - timedelta(days=21))
            st_rev = (-(spot / p_21 - 1.0)) if (p_21 and p_21 > 0) else None
            pead_sue, pead_revsurp = _pead_asof(earn_cache.get(s, []), a)
            d_buy, d_tgt = _rating_trend(ssr_cache.get(s, []), anc, spot)
            # mktcap (spot x PIT shares) + beta for neutralization
            shares = _pit_shares(_fy_latest(shares_cache.get(s, []), SHARES_CONCEPTS, anc))
            mktcap = (spot * shares) if (shares and shares > 0) else None
            beta = _market_beta(name_wr.get(s) or {}, spy_wr, grid, a)
            cells.append({
                "symbol": s, "anchor": anc,
                "sector": sector_map.get(s, "UNKNOWN"),
                "industry": industry_map.get(s, "UNKNOWN"),
                "spot": spot, "mktcap": mktcap, "beta": beta,
                "realized": realized, "z": {},
                "raw": {
                    "mom_12_1": mom, "st_reversal": st_rev,
                    "pead_sue": pead_sue, "pead_revsurp": pead_revsurp,
                    "d_buy_share": d_buy, "d_target": d_tgt,
                },
            })
        if not cells:
            continue
        # ---- z-score the 4 fast sub-features WITHIN SECTOR ---------------- #
        for k in FAST_KEYS:
            _z_within(cells, k, "sector", "z_" + k)
        for c in cells:
            c["fast_raw"] = _composite_of([c["z"].get("z_" + k) for k in FAST_KEYS])
        # ---- orthogonalize fast composite to momentum (within anchor) ----- #
        _orthogonalize(cells, "fast_raw", "mom_12_1", "fast_orth")
        anchor_cells[anc] = cells

        if anc == val_anchor:
            for c in cells:
                if c["symbol"] in ("NVDA", "AAPL", "JPM", "XOM", "COST", "AMD"):
                    validation["names"][c["symbol"]] = {
                        "sector": c["sector"],
                        "pead_sue": _r(c["raw"]["pead_sue"], 3),
                        "pead_revsurp": _r(c["raw"]["pead_revsurp"], 4),
                        "d_buy_share": _r(c["raw"]["d_buy_share"], 4),
                        "d_target": _r(c["raw"]["d_target"], 4),
                        "st_reversal": _r(c["raw"]["st_reversal"], 4),
                        "mom_12_1": _r(c["raw"]["mom_12_1"], 4),
                        "fast_orth": _r(c.get("fast_orth"), 4),
                    }

    # ---- build neutralized signals per variant, then metric rows ----------- #
    out: dict[str, Any] = {
        "universe_size": len(symbols), "n_anchors": len(anchor_cells),
        "anchors": sorted(anchor_cells), "horizons": list(HORIZONS),
        "validation": validation,
        "coverage": _coverage(anchor_cells),
        "by_variant": {},
        "notes": ("Monthly cadence: 21d ~non-overlapping; 42/63d OVERLAP (read "
                  "directionally). ALL signals residualized on {group+log(mktcap)+beta}. "
                  "PEAD event-windowed (<=45d post-report) so it is MISSING (not zero) "
                  "for names with no recent report. sn_ic = within-sector rank IC."),
    }

    for variant, group_key in (("sector", "sector"), ("industry", "industry")):
        rows_by_signal = {sig: [] for sig in SIGNALS}
        for anc, cells in anchor_cells.items():
            groups = {c["symbol"]: c[group_key] for c in cells}
            logmc = {c["symbol"]: math.log(c["mktcap"]) for c in cells
                     if c["mktcap"] and c["mktcap"] > 0}
            beta = {c["symbol"]: c["beta"] for c in cells if _finite(c.get("beta"))}
            mom = {c["symbol"]: c["raw"]["mom_12_1"] for c in cells if _finite(c["raw"]["mom_12_1"])}
            st = {c["symbol"]: c["raw"]["st_reversal"] for c in cells if _finite(c["raw"]["st_reversal"])}
            fast = {c["symbol"]: c.get("fast_orth") for c in cells if _finite(c.get("fast_orth"))}
            momz = _zmap(mom)
            fastz = _zmap(fast)
            stz = _zmap(st)
            momplus_raw = {s: momz[s] + fastz[s] for s in momz if s in fastz}
            momrev_raw = {s: momz[s] + stz[s] for s in momz if s in stz}
            sig_vals = {
                "MOM": _residualize(mom, groups, logmc, beta),
                "ST_REV": _residualize(st, groups, logmc, beta),
                "FAST": _residualize(fast, groups, logmc, beta),
                "MOM_PLUS": _residualize(momplus_raw, groups, logmc, beta),
                "MOM_REV": _residualize(momrev_raw, groups, logmc, beta),
            }
            meta = {c["symbol"]: c for c in cells}
            for sig, vals in sig_vals.items():
                for s, v in vals.items():
                    c = meta[s]
                    for h in HORIZONS:
                        rr = c["realized"].get(h)
                        if rr is None:
                            continue
                        rows_by_signal[sig].append({
                            "symbol": s, "anchor": anc, "horizon": h,
                            "sector": c["sector"], "implied_return": v,
                            "realized_return": rr,
                        })
        out["by_variant"][variant] = _score_variant(rows_by_signal, n_boot=n_boot)

    out["verdict"] = _verdict(out)
    return out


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
                "decile_spread": _r(fs.top_bottom_spread(rows, top_frac=0.1), 5),
                "sn_ic": _r(fs.sn_ic(rows), 5),
                "n_rebalances": pf.get("n_rebalances") if pf.get("ok") else None,
            }
        # Point estimates for ALL signals are in `table` (cheap). Bootstrap ONLY the
        # 3 headline overlays on sn_ic (the 90%-of-runtime cost).
        paired = {}
        for label, a in (("MOM_PLUS_vs_MOM", "MOM_PLUS"),
                         ("FAST_vs_MOM", "FAST"),
                         ("MOM_REV_vs_MOM", "MOM_REV")):
            pd = fs.paired_diff(rh[a], rh["MOM"], "sn_ic", n_boot=n_boot)
            diff = pd["diff_point"]
            mde = pd["min_detectable_effect_80pw"]
            paired[label] = {
                "n_paired": pd["n_paired_cells"],
                "diff": _r(diff, 5),
                "p": _r(pd["bootstrap_p_two_sided"], 4),
                "sig_5pct": pd["significant_5pct"],
                "mde_80pw": _r(mde, 5),
                "above_mde": (diff is not None and mde is not None and abs(diff) > mde),
            }
        per_horizon[h] = {"table": table, "paired": paired, "overlap": (h != 21)}
    return per_horizon


def _coverage(anchor_cells: dict[str, list[dict]]) -> dict[str, Any]:
    feats = ["mom_12_1", "st_reversal", "pead_sue", "pead_revsurp",
             "d_buy_share", "d_target"]
    present = defaultdict(int)
    present_orth = 0
    tot = 0
    for cells in anchor_cells.values():
        for c in cells:
            tot += 1
            for f in feats:
                if _finite(c["raw"].get(f)):
                    present[f] += 1
            if _finite(c.get("fast_orth")):
                present_orth += 1
    return {"n_cells_total": tot,
            "frac_present": {f: (_r(present[f] / tot, 3) if tot else None) for f in feats},
            "frac_fast_composite": (_r(present_orth / tot, 3) if tot else None)}


def _verdict(out: dict[str, Any]) -> str:
    lines = []
    for variant in ("sector", "industry"):
        v = out["by_variant"][variant]
        for h in HORIZONS:
            t = v[h]["table"]
            p = v[h]["paired"]
            note = "non-overlap" if h == 21 else "overlap"
            mp = p["MOM_PLUS_vs_MOM"]
            fp = p["FAST_vs_MOM"]
            rp = p["MOM_REV_vs_MOM"]
            lines.append(
                f"[{variant} {h}d,{note}] MOM sn_ic={t['MOM']['sn_ic']} sharpe={_r(t['MOM']['net_sharpe'])} | "
                f"FAST sn_ic={t['FAST']['sn_ic']} ST_REV sn_ic={t['ST_REV']['sn_ic']} "
                f"MOM_PLUS sn_ic={t['MOM_PLUS']['sn_ic']} MOM_REV sn_ic={t['MOM_REV']['sn_ic']}; "
                f"MOM_PLUS-MOM d={mp['diff']} mde={mp['mde_80pw']} {'ABOVE-MDE' if mp['above_mde'] else 'within-noise'}"
                f"{'+SIG' if mp['sig_5pct'] else ''}; "
                f"FAST-MOM d={fp['diff']} mde={fp['mde_80pw']} {'ABOVE-MDE' if fp['above_mde'] else 'within-noise'}; "
                f"MOM_REV-MOM d={rp['diff']} mde={rp['mde_80pw']} {'ABOVE-MDE' if rp['above_mde'] else 'within-noise'}")
    # headline read on the clean 21d/sector cell
    c = out["by_variant"]["sector"][21]["paired"]
    mp = c["MOM_PLUS_vs_MOM"]
    fp = c["FAST_vs_MOM"]
    rp = c["MOM_REV_vs_MOM"]
    any_add = ((mp["above_mde"] and (mp["diff"] or 0) > 0)
               or (fp["above_mde"] and (fp["diff"] or 0) > 0)
               or (rp["above_mde"] and (rp["diff"] or 0) > 0))
    head = ("FAST/REVERSAL ADD at clean 21d/sector (above MDE)" if any_add
            else "NO FAST/REVERSAL ADD at clean 21d/sector (all diffs below MDE)")
    return head + " || " + " || ".join(lines)


if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=2, default=str))
