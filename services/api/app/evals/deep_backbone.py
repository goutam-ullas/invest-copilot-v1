# app/evals/deep_backbone.py
"""Deep cross-regime backbone validation on the SURVIVORSHIP-FREE Sharadar panel (zero-LLM).

The test Sharadar was bought for. Founder Q2: are value + momentum (the deterministic backbone the LLM judgment
sits on) ROBUST across regimes, or artifacts of the 2022-2025 window? Previously INFEASIBLE — only 9 names had
prices before 2010, and company_facts has ZERO delisted names. Sharadar fixes both: prices 1986+, PIT
fundamentals 1994+ (datekey), 71% delisted -> a real survivorship-free deep panel.

Signals (within-sector, z per (anchor,sector)):
  * VALUE = cheapness composite from SF1 (ART/trailing, datekey<=anchor -> PIT): z-avg of ebitda/ev,
    fcf/marketcap, 1/ps, 1/pe(if pe>0). Higher = cheaper = lower implied expectations.
  * MOMENTUM = 12-1 total return from SEP closeadj (dividend+split adjusted).
Realized = forward closeadj return. Universe per anchor = names with a price bar AT the anchor (=> listed &
trading then, delisted names included for the dates they traded -> survivorship-free BY CONSTRUCTION) + a
common-stock category + an SF1 filing knowable at the anchor.

Reports SN-IC (+ anchor-block CI) per REGIME: dot-com bust, recovery, GFC, ZIRP, late-cycle, COVID, inflation.
The question: does the value premium hold in dot-com/GFC (survivorship-free), or only recently?

(Layer A macro-tilt deep validation is a follow-up — needs the macro-beta machinery pointed at sharadar_sep.)

    python -m app.evals.deep_backbone
"""
from __future__ import annotations

import json
import logging
import math
import os
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from . import forecast_significance as fs

log = logging.getLogger(__name__)

HORIZONS = (90, 180, 365)
MOM_LOOKBACK, MOM_SKIP = 365, 21
COMMON_CATEGORIES = ("Domestic Common Stock", "ADR Common Stock", "Canadian Common Stock",
                     "Domestic Common Stock Primary Class", "Domestic Common Stock Secondary Class")

# regime windows (anchor date -> regime label)
REGIMES = [
    ("2000-01-01", "2002-12-31", "dotcom_bust"),
    ("2003-01-01", "2007-06-30", "recovery"),
    ("2007-07-01", "2009-06-30", "GFC"),
    ("2009-07-01", "2015-12-31", "ZIRP"),
    ("2016-01-01", "2019-12-31", "late_cycle"),
    ("2020-01-01", "2021-12-31", "COVID"),
    ("2022-01-01", "2024-12-31", "inflation"),
]


def _finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def _regime(anchor: str) -> str | None:
    for lo, hi, lab in REGIMES:
        if lo <= anchor <= hi:
            return lab
    return None


def quarterly_anchors(start="2000-01-03", end="2024-10-01") -> list[str]:
    out, y, m = [], int(start[:4]), int(start[5:7])
    while f"{y}-{m:02d}-02" <= end:
        out.append(f"{y}-{m:02d}-02")
        m += 3
        if m > 12:
            m, y = m - 12, y + 1
    return out


def _sectors(conn) -> dict[str, str]:
    rows = conn.execute(text(
        "SELECT ticker, sector FROM sharadar_tickers WHERE sector IS NOT NULL AND category = ANY(:c)"),
        {"c": list(COMMON_CATEGORIES)}).fetchall()
    return {str(r[0]): r[1] for r in rows}


# --- F3: exit-side survivorship -------------------------------------------------------------
# The panel is survivorship-free in MEMBERSHIP (delisted names are present for the dates they
# traded) but was survivorship-biased in REALIZATION: the forward price was resolved as the last
# bar within 15 days of the horizon end, so a name that stopped trading mid-hold produced
# realized=None and was dropped by every downstream `if rr is not None`. A name was therefore
# scored, assigned to a leg, and then deleted from the cross-section BECAUSE of what happened to
# it — selection on outcome. Bankruptcies concentrate in the short leg and cash acquisitions in
# the long leg, so the two biases push opposite ways and the net was never measured.
#
# The fix marks a genuine delisting to its final traded price. That is the standard conservative
# treatment and is what makes the merger-arb pod's P&L real (see merger_pod's note on the
# delisting mark being load-bearing). Its known residual bias: the last print often PRECEDES the
# final collapse, so bankruptcy losses are understated. BANKRUPTCY_HAIRCUT exists to bound that —
# publish the sweep, do not pick a value that flatters the book.
BANKRUPTCY_HAIRCUT = float(os.getenv("EVAL_BANKRUPTCY_HAIRCUT", "0.0"))   # 0 = last price, 1 = -100%


def _forward_mark(*, entry_px, fwd_px, last_px, is_delisted, delist_kind=None,
                  last_date=None, anchor=None, horizon_end=None,
                  bankruptcy_haircut: float | None = None):
    """The return a position ACTUALLY earned over the holding window. None only when unknowable.

    Pure and DB-free so the delisting path is testable — `build` is Postgres-only (DISTINCT ON),
    which is why this behaviour had no test before.

      * forward bar present            -> the ordinary return
      * no forward bar, delisted
        INSIDE the holding window      -> terminal mark at the final traded price, with the
                                          bankruptcy haircut applied for non-M&A exits
      * no forward bar, still listed
        at the horizon end             -> None. A gap in the price panel is a DATA problem and
                                          must never be silently marked as a return; that would
                                          swap one fabrication for another.

    THE WINDOW CHECK IS LOAD-BEARING. Without it, "is this ticker delisted?" is answered over all
    time, so a name that delisted in 2023 supplied its 2023 price as the terminal mark for a 2009
    horizon — a 15-year return recorded as a 1-year one. Measured on real data before the guard
    existed: a recovered-set mean of +145% against a panel mean of +3.2% at the 2015 anchor, with
    a maximum of +49,900%. That is a LOOK-AHEAD, and it biases the book UPWARD, which is the
    direction that would have made the remediation look like an improvement. `last_date` must fall
    in (anchor, horizon_end]; when the dates are unavailable the mark is refused rather than
    guessed.
    """
    if not entry_px or entry_px <= 0:
        return None
    if fwd_px and fwd_px > 0:
        return fwd_px / entry_px - 1.0
    if not is_delisted or not last_px or last_px <= 0:
        return None
    if last_date is not None and (anchor is not None or horizon_end is not None):
        ld = str(last_date)[:10]
        if anchor is not None and ld <= str(anchor)[:10]:
            return None          # not trading at entry — should not be in the panel at all
        if horizon_end is not None and ld > str(horizon_end)[:10]:
            return None          # still trading at the horizon end -> the missing bar is a DATA gap
    elif last_date is None and (anchor is not None or horizon_end is not None):
        return None              # caller knows the window but not the exit date -> refuse, don't guess
    mark = last_px / entry_px - 1.0
    if str(delist_kind or "").lower() not in ("acquisition", "merger", "cash_merger"):
        h = BANKRUPTCY_HAIRCUT if bankruptcy_haircut is None else bankruptcy_haircut
        if h:
            mark = mark * (1.0 - h) + (-1.0) * h      # h=1 -> a total loss
    return mark


def _delist_state(conn) -> dict[str, tuple[bool, str | None, float | None]]:
    """{ticker: (is_delisted, lastpricedate, last_closeadj)} for DELISTED names only.

    One bounded query rather than a per-name lookup: `sharadar_tickers.isdelisted` is a BOOLEAN
    (not 'Y'/'N') and `lastpricedate` is a DATE. The final price comes from SEP so it is the same
    adjusted series every other return in the panel uses."""
    if _DELIST_CACHE:
        return _DELIST_CACHE
    try:
        # Equi-join on (ticker, lastpricedate) rather than a LATERAL with ORDER BY per ticker:
        # the correlated form ran ~5 min over 12k delisted names against a multi-million-row SEP,
        # and build() is called once per chunk, so rebuild_series paid it ~22 times.
        rows = conn.execute(text("""
            SELECT t.ticker, CAST(t.lastpricedate AS text), p.closeadj
              FROM sharadar_tickers t
              JOIN sharadar_sep p
                ON p.ticker = t.ticker AND p.date = t.lastpricedate
             WHERE t.isdelisted IS TRUE
               AND t.lastpricedate IS NOT NULL
               AND p.closeadj IS NOT NULL AND p.closeadj > 0
        """)).fetchall()
    except Exception as e:
        log.warning("_delist_state failed (%s) — falling back to no terminal marks", e)
        return {}
    _DELIST_CACHE.update({str(r[0]): (True, r[1], float(r[2])) for r in rows if r[2] is not None})
    return _DELIST_CACHE


# --- TRADEABLE-UNIVERSE ENTRY FILTER (the implementable replacement for outcome clipping) --------
# `_winsor_realized` justified clipping realized returns as "MANDATORY spine discipline —
# survivorship-free / mid-cap fat tails otherwise flip L/S signs". The problem it named is REAL; the
# fix was not implementable. Diagnosis of the fat tails, once F3 stopped discarding delisted names:
#
#   LRCI  $0.0001 -> $0.05   = +49,900%      sub-penny shell, not a tradeable return
#   CLWA  $0.0020 -> $0.02   =    +900%      sub-penny shell
#   GEVA  $94.14  -> $238.60 =    +153%      REAL — a genuine mid-2015 takeout
#   ICEL  $6.40   -> $16.55  =    +159%      REAL
#
# So the tail is a MIXTURE: real acquisitions (which the book should absolutely earn) and sub-penny
# arithmetic (which no one could trade). Winsorizing the outcome throws both away and is a
# look-ahead besides. Excluding untradeable names AT ENTRY keeps the real ones, is knowable at trade
# time, and states the capacity assumption explicitly instead of burying it in a percentile.
#
# Thresholds match the house standard already in pit_survivorship_test (MIN_DOLLAR_VOL = $1M).
MIN_PRICE = float(os.getenv("EVAL_MIN_PRICE", "1.0"))                 # no sub-$1 names
MIN_DOLLAR_VOL = float(os.getenv("EVAL_MIN_DOLLAR_VOL", "1000000"))   # >= $1M/day ADV
ADV_LOOKBACK_DAYS = 90


def _adv_asof(conn, anchor: str, lookback: int = ADV_LOOKBACK_DAYS) -> dict[str, float]:
    """{ticker: mean daily DOLLAR volume} over the `lookback` days ending at `anchor`.

    STRICTLY PIT (date <= anchor) — this gates entry, so any leak here would be a live look-ahead.
    Samples Wednesdays only (the pattern qv_capacity._adv already uses) to keep the scan bounded;
    a weekly sample is ample for a liquidity floor. Never raises."""
    try:
        d0 = (datetime.strptime(anchor, "%Y-%m-%d").date() - timedelta(days=lookback)).isoformat()
        rows = conn.execute(text("""
            SELECT ticker, close, volume FROM sharadar_sep
             WHERE date <= :a AND date >= :d0
               AND volume IS NOT NULL AND close IS NOT NULL
               AND EXTRACT(DOW FROM date) = 3"""), {"a": anchor, "d0": d0}).fetchall()
    except Exception as e:
        log.warning("_adv_asof(%s) failed: %s — liquidity filter will not bind", anchor, e)
        return {}
    agg: dict[str, list] = defaultdict(list)
    for t, c, v in rows:
        if c and v:
            agg[str(t)].append(float(c) * float(v))
    return {t: sum(xs) / len(xs) for t, xs in agg.items() if xs}


def is_tradeable(price, adv, *, min_price: float | None = None, min_adv: float | None = None) -> bool:
    """Is this name investable at the anchor? Pure, so the universe rule is testable on its own.

    Both inputs are knowable at trade time. A name with UNKNOWN liquidity is excluded rather than
    admitted — the conservative direction, and it keeps a gap in the volume panel from quietly
    widening the universe."""
    mp = MIN_PRICE if min_price is None else min_price
    ma = MIN_DOLLAR_VOL if min_adv is None else min_adv
    if price is None or price < mp:
        return False
    if ma > 0 and (adv is None or adv < ma):
        return False
    return True


# Delisting state and the M&A classification are STATIC reference data — cache them per process so
# a multi-chunk rebuild pays for them once rather than once per build() call.
_DELIST_CACHE: dict[str, tuple] = {}
_MNA_CACHE: dict[str, str] = {}


def _mna_targets(conn) -> dict[str, str]:
    """{ticker: 'acquisition'} for names that delisted via a DEAL, from the merger-arb deal database.

    Classifies the exit so the bankruptcy haircut is applied only to non-deal delistings. Reuses
    `merger_arb_deals` (EDGAR-built, 2001+) rather than inventing a second source. Returns {} if the
    table is absent — every delisting then falls back to the (haircut-eligible) non-deal branch,
    which is the conservative direction."""
    if _MNA_CACHE:
        return _MNA_CACHE
    try:
        rows = conn.execute(text(
            "SELECT DISTINCT target_symbol FROM merger_arb_deals WHERE target_symbol IS NOT NULL")).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return {}
    _MNA_CACHE.update({str(r[0]): "acquisition" for r in rows})
    return _MNA_CACHE


# How stale an ENTRY price may be. The 12-day default below is right for the momentum LOOKBACKS
# (finding a bar ~365d ago in a thinner name needs slack) but wrong for the price you notionally
# transact at: a 12-day-old entry captures up to 12 days of return you could not have earned. 5 days
# bridges a holiday weekend (Fri close -> Tue, or an anchor landing on a Sunday after a Friday
# holiday) without admitting a materially stale price.
ENTRY_WINDOW_DAYS = int(os.getenv("EVAL_ENTRY_WINDOW_DAYS", "5"))


def _closeadj_asof(conn, d: str, window: int = 12) -> dict[str, float]:
    """{ticker: closeadj} as of date d (latest bar in [d-window, d]) — from sharadar_sep.

    The 12-day default serves the momentum lookbacks; ENTRY prices pass window=ENTRY_WINDOW_DAYS."""
    d0 = (datetime.strptime(d, "%Y-%m-%d").date() - timedelta(days=window)).isoformat()
    rows = conn.execute(text("""
        SELECT DISTINCT ON (ticker) ticker, closeadj FROM sharadar_sep
         WHERE date <= :d AND date >= :d0 AND closeadj IS NOT NULL AND closeadj > 0
         ORDER BY ticker, date DESC"""), {"d": d, "d0": d0}).fetchall()
    return {str(r[0]): float(r[1]) for r in rows}


def _sf1_value_asof(conn, anchor: str) -> dict[str, float]:
    """{ticker: cheapness composite} using latest ART (trailing) SF1 row with datekey <= anchor (PIT).
    cheapness = z-avg (computed later within sector) of the raw yields; here we return the RAW composite
    inputs merged into a single pre-z value = mean of available standardized-later yields."""
    rows = conn.execute(text("""
        SELECT DISTINCT ON (ticker) ticker, ebitda, ev, fcf, marketcap, ps, pe
          FROM sharadar_sf1
         WHERE dimension='ART' AND datekey <= :a
         ORDER BY ticker, datekey DESC"""), {"a": anchor}).fetchall()
    out = {}
    for r in rows:
        tkr, ebitda, ev, fcf, mktcap, ps, pe = (str(r[0]),) + tuple(
            float(x) if x is not None else None for x in r[1:])
        ys = []
        if ebitda is not None and ev and ev > 0:
            ys.append(("ebitda_ev", ebitda / ev))
        if fcf is not None and mktcap and mktcap > 0:
            ys.append(("fcf_mc", fcf / mktcap))
        if ps and ps > 0:
            ys.append(("sales_yield", 1.0 / ps))
        if pe and pe > 0:
            ys.append(("earn_yield", 1.0 / pe))
        if ys:
            out[tkr] = dict(ys)   # keep components; z each within sector then average
    return out


def _z(d: dict[str, float]) -> dict[str, float]:
    vals = [v for v in d.values() if _finite(v)]
    if len(vals) < 5:
        return {}
    mu = sum(vals) / len(vals)
    sd = math.sqrt(sum((v - mu) ** 2 for v in vals) / len(vals)) or 1.0
    return {k: (v - mu) / sd for k, v in d.items() if _finite(v)}


def build(anchors: list[str]) -> dict[str, list[dict]]:
    eng = get_engine()
    cells: dict[str, list[dict]] = {}
    with eng.connect() as conn:
        sec = _sectors(conn)
        delist = _delist_state(conn)      # F3: exit-side terminal marks
        mna = _mna_targets(conn)
        for a in anchors:
            ad = datetime.strptime(a, "%Y-%m-%d").date()
            at = _closeadj_asof(conn, a, window=ENTRY_WINDOW_DAYS)  # entry price must be fresh
            back = _closeadj_asof(conn, (ad - timedelta(days=MOM_LOOKBACK)).isoformat())
            skip = _closeadj_asof(conn, (ad - timedelta(days=MOM_SKIP)).isoformat())
            fwd = {h: _closeadj_asof(conn, (ad + timedelta(days=h)).isoformat(), window=15) for h in HORIZONS}
            adv = _adv_asof(conn, a)                     # PIT liquidity for the entry filter
            val = _sf1_value_asof(conn, a)
            rows = []
            n_untradeable = 0
            for t, c0 in at.items():
                s = sec.get(t)
                if not s:
                    continue
                if not is_tradeable(c0, adv.get(t)):     # PIT entry filter — see MIN_PRICE/MIN_DOLLAR_VOL
                    n_untradeable += 1
                    continue
                b, k = back.get(t), skip.get(t)
                mom = (k / b - 1.0) if (b and k and b > 0) else None
                realized = {}
                for h in HORIZONS:
                    # F3: a name that delists mid-hold gets its TERMINAL mark instead of being
                    # dropped from the cross-section (see _forward_mark).
                    dl = delist.get(t)
                    realized[h] = _forward_mark(
                        entry_px=c0, fwd_px=fwd[h].get(t),
                        last_px=(dl[2] if dl else None), is_delisted=bool(dl),
                        delist_kind=(mna.get(t) if dl else None),
                        last_date=(dl[1] if dl else None), anchor=a,
                        horizon_end=(ad + timedelta(days=h)).isoformat())
                rows.append({"ticker": t, "anchor": a, "sector": s, "mom": mom,
                             "val_components": val.get(t), "realized": realized})
            cells[a] = rows
            log.info("anchor %s: %d names (%d excluded as untradeable: <$%.2f or <$%.0fk ADV)",
                     a, len(rows), n_untradeable, MIN_PRICE, MIN_DOLLAR_VOL / 1000.0)
    return cells


def _score_rows(cells, key_fn, h, regime=None):
    out = []
    for a, rows in cells.items():
        if regime and _regime(a) != regime:
            continue
        # per (anchor, sector): z momentum and each value component, then form the signal
        bysec = defaultdict(list)
        for r in rows:
            bysec[r["sector"]].append(r)
        for s, grp in bysec.items():
            momz = _z({r["ticker"]: r["mom"] for r in grp if _finite(r.get("mom"))})
            comps = defaultdict(dict)
            for r in grp:
                for cname, cval in (r.get("val_components") or {}).items():
                    comps[cname][r["ticker"]] = cval
            compz = {cn: _z(cv) for cn, cv in comps.items()}
            for r in grp:
                r["_momz"] = momz.get(r["ticker"])
                vs = [compz[cn].get(r["ticker"]) for cn in compz if _finite(compz[cn].get(r["ticker"]))]
                r["_valz"] = (sum(vs) / len(vs)) if vs else None
        for r in rows:
            if regime and _regime(r["anchor"]) != regime:
                continue
            v, rr = key_fn(r), r["realized"].get(h)
            if not _finite(v) or rr is None:
                continue
            out.append({"symbol": r["ticker"], "anchor": r["anchor"], "horizon": h,
                        "sector": r["sector"], "implied_return": v, "realized_return": rr})
    return out


def run(*, anchors=None, n_boot=150, progress_path="/tmp/db.sum") -> dict[str, Any]:
    anchors = anchors or quarterly_anchors()
    cells = build(anchors)
    out: dict[str, Any] = {"n_anchors": len(cells),
                           "avg_names": round(sum(len(v) for v in cells.values()) / max(1, len(cells))),
                           "by_regime": {}, "overall": {}}
    val_fn = lambda r: r.get("_valz")
    mom_fn = lambda r: r.get("_momz")

    def _flush():
        if progress_path:
            try:
                with open(progress_path, "w") as f:
                    f.write(_summary(out))
            except Exception:
                pass

    def block(scope, ci_horizons):
        """Point IC for all horizons (cheap); anchor-block CI only for ci_horizons (bootstrap = the slow part)."""
        d = {}
        for h in HORIZONS:
            R_v = _score_rows(cells, val_fn, h, regime=scope)
            R_m = _score_rows(cells, mom_fn, h, regime=scope)
            do_ci = h in ci_horizons
            civ = fs.bootstrap_ci(R_v, "sn_ic", n_boot=n_boot, block="anchor") if (do_ci and len(R_v) > 30) else {}
            cim = fs.bootstrap_ci(R_m, "sn_ic", n_boot=n_boot, block="anchor") if (do_ci and len(R_m) > 30) else {}
            d[h] = {"value_ic": round(fs.sn_ic(R_v) or 0, 4), "value_ci": [round(x, 4) if x is not None else None for x in (civ.get("ci95") or [None, None])],
                    "mom_ic": round(fs.sn_ic(R_m) or 0, 4), "mom_ci": [round(x, 4) if x is not None else None for x in (cim.get("ci95") or [None, None])],
                    "n": len(R_v), "anchors": civ.get("n_anchors")}
        return d

    # Pass 1 — point estimates for every scope/horizon (fast); flush after each so headline lands early.
    out["overall"] = block(None, ci_horizons=())
    _flush()
    for _lo, _hi, lab in REGIMES:
        out["by_regime"][lab] = block(lab, ci_horizons=())
        _flush()
    # Pass 2 — anchor-block CIs where they matter: overall (all H) + each regime at 365d only.
    out["overall"] = block(None, ci_horizons=HORIZONS)
    _flush()
    for _lo, _hi, lab in REGIMES:
        out["by_regime"][lab] = block(lab, ci_horizons=(365,))
        _flush()
    return out


def _summary(o):
    lines = [f"anchors={o['n_anchors']} avg_names/anchor={o['avg_names']}"]
    ov = o["overall"]
    lines.append(f"OVERALL: " + " | ".join(
        f"{h}d val={ov[h]['value_ic']}{ov[h]['value_ci']} mom={ov[h]['mom_ic']}" for h in HORIZONS))
    for lab, d in o["by_regime"].items():
        h = 365
        lines.append(f"  [{lab}] @365d val_ic={d[h]['value_ic']} ci={d[h]['value_ci']} "
                     f"mom_ic={d[h]['mom_ic']} n={d[h]['n']} anchors={d[h]['anchors']}")
    return "\n".join(lines)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[DEEP-BACKBONE]\n" + _summary(res))
