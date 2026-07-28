# app/evals/outlier_screen.py
"""EMERGING-OUTLIER screen — a CONVEXITY / multibagger candidate ranker. RESEARCH-not-advice. NEVER trades.

This is a DELIBERATELY SEPARATE track from the market-neutral multi-strat fund. That fund optimizes the MEAN with
low variance (Sharpe). This screen targets the RIGHT TAIL: rare 5x-10x+ multibaggers, a power-law / VC problem
where you accept a low hit-rate and a losing median pick because a few huge winners carry a diversified basket.
It must NEVER be mixed into the market-neutral book — it would wreck the Sharpe.

⚠️ NEGATIVE RESULT — NO DEMONSTRATED EDGE ON TRADEABLE NAMES (survivorship-free, PIT, 6 cohorts 2005-2020).
A FIRST pass (no mkt-cap/revenue floors, unwinsorized) showed a big apparent convexity lift (top-5% mean +106%,
~3x the 10x-rate) — but that was a MIRAGE: it was dominated by sub-$100M SHELLS and near-zero-base ratio
ARTIFACTS ("19,000x revenue growth", impossible margins) — untradeable lottery tickets whose rare explosions
dragged the mean up. With clean hygiene ($100M-$10B mkt-cap, revenue >= $20M, winsorized inputs), the edge
COLLAPSES:
  base (clean):     5x 1.7% / 10x 0.23% / mean 5y +36% / median +15%
  top-5% (clean):   5x 2.4% / 10x 0.0%  / mean 5y +31% / median +7%   <- mean BELOW base, ZERO 10x hits
So a deterministic quality-growth composite does NOT predict multibaggers with useful lift on real companies. The
clean top bucket is ~all clinical-stage biotech (binary trial lottery), not an edge. LESSON: this REINFORCES that
multibagger returns are dominated by the unpredictable exogenous wave + narrative re-rating, which point-in-time
fundamentals don't capture; the first-pass "signal" was just owning tiny illiquid junk.
This module is kept as a DOCUMENTED EXPLORATORY tool + a data-hygiene cautionary tale — NOT a validated predictor,
NEVER sealed as a track, NEVER used as advice. Any real shot needs a NON-deterministic signal (LLM narrative/
TAM/moat, unproven) or momentum ("catch it after the market notices", which sacrifices earliness).

SIGNAL (within-universe z, PIT): small size + revenue GROWTH + growth ACCELERATION + gross MARGIN + ROIC quality,
minus dilution (share-count growth). Small/mid-cap only (a mega-cap can't 10x). A production version should add an
LLM narrative/TAM/moat overlay — the one thing that could lift the losing median by separating durable compounders
from implosions, which pure fundamentals can't.

    python -m app.evals.outlier_screen candidates   # today's top-N emerging-outlier candidates
    python -m app.evals.outlier_screen backtest       # the convexity distribution (survivorship-free)
"""
from __future__ import annotations

import json
import logging
import math
from datetime import date, timedelta

from sqlalchemy import text

log = logging.getLogger(__name__)

OUTLIER_MODEL_VERSION = "outlier_basket:v1"
OUTLIER_BOOK_TYPE = "outlier_basket"
BASKET_N = 50                 # diversification is the strategy — hold the whole basket, never a few names
HORIZON_Y = 5                 # multibaggers are a multi-year bet (evaluate over ~5y, NOT the 365d pod ledger)
COHORTS = ["2005-01-04", "2008-01-02", "2011-01-03", "2014-01-02", "2017-01-03", "2020-01-02"]
# DATA HYGIENE (v1 first pass was dominated by micro-cap shells + near-zero-base ratio artifacts — e.g. "19000x
# revenue growth", impossible margins). Floors + winsorization are load-bearing, not cosmetic.
MIN_MKTCAP = 1.0e8            # $100M floor — no sub-$100M shells (real, semi-tradeable)
MAX_MKTCAP = 1.0e10          # $10B ceiling — a mega-cap can't 10x
MIN_REVENUE = 2.0e7          # $20M revenue floor — so growth% is meaningful, not from a ~$0 base


def _clip(x, lo, hi):
    return None if x is None else max(lo, min(hi, x))


def _dm(d: str, n: int) -> str:
    return (date.fromisoformat(d) - timedelta(days=n)).isoformat()


def _z(vals: dict) -> dict:
    xs = [x for x in vals.values() if x is not None]
    if len(xs) < 10:
        return {k: 0.0 for k in vals}
    mu = sum(xs) / len(xs)
    sd = (sum((x - mu) ** 2 for x in xs) / len(xs)) ** 0.5 or 1e-9
    return {k: ((x - mu) / sd if x is not None else 0.0) for k, x in vals.items()}


def _features(conn, anchor: str) -> dict:
    """{ticker: {feature: value}} PIT as of `anchor` (current + prior-yr + prior2-yr ART fundamentals + a recent
    price). Small/mid-cap growth features. Never raises."""
    lo = _dm(anchor, 90)
    try:
        px = {str(t): float(x) for t, x in conn.execute(text(
            "SELECT DISTINCT ON (ticker) ticker, closeadj FROM sharadar_sep WHERE date BETWEEN :lo AND :a "
            "AND closeadj>0 ORDER BY ticker, date DESC"), {"lo": lo, "a": anchor}).fetchall()}
        F = {str(r[0]): r for r in conn.execute(text(
            "SELECT DISTINCT ON (ticker) ticker, marketcap, revenue, grossmargin, roic, sharesbas, currentratio, ncfo "
            "FROM sharadar_sf1 WHERE dimension='ART' AND datekey<=:a ORDER BY ticker, datekey DESC"),
            {"a": anchor}).fetchall()}
        P1 = {str(r[0]): r for r in conn.execute(text(
            "SELECT DISTINCT ON (ticker) ticker, revenue, sharesbas FROM sharadar_sf1 WHERE dimension='ART' "
            "AND datekey<=:d ORDER BY ticker, datekey DESC"), {"d": _dm(anchor, 300)}).fetchall()}
        P2 = {str(r[0]): (float(r[1]) if r[1] is not None else None) for r in conn.execute(text(
            "SELECT DISTINCT ON (ticker) ticker, revenue FROM sharadar_sf1 WHERE dimension='ART' "
            "AND datekey<=:d ORDER BY ticker, datekey DESC"), {"d": _dm(anchor, 665)}).fetchall()}
    except Exception as e:
        conn.rollback()
        log.warning("outlier _features(%s) failed: %s", anchor, e)
        return {}
    out = {}
    for t, px0 in px.items():
        if t not in F:
            continue
        _, mc, rev, gm, roic, sh, cr, ncfo = F[t]
        mc = float(mc) if mc else None
        rev = float(rev) if rev else None
        if not mc or mc <= 0 or not rev or rev <= 0:
            continue
        pr = P1.get(t)
        rev1 = float(pr[1]) if pr and pr[1] is not None else None
        sh1 = float(pr[2]) if pr and pr[2] is not None else None
        rev2 = P2.get(t)
        g = (rev / rev1 - 1) if rev1 and rev1 > 0 else None
        g1 = (rev1 / rev2 - 1) if rev1 and rev2 and rev2 > 0 else None
        out[t] = {"px": px0, "mc": mc, "rev": rev,
                  "g": g, "accel": (g - g1) if (g is not None and g1 is not None) else None,
                  "gm": float(gm) if gm is not None else None, "roic": float(roic) if roic is not None else None,
                  "dil": (float(sh) / sh1 - 1) if (sh is not None and sh1 and sh1 > 0) else None,
                  "cr": float(cr) if cr is not None else None, "ncfo": float(ncfo) if ncfo is not None else None}
    return out


def score(conn, anchor: str) -> dict:
    """{ticker: composite z} at `anchor`. Small+growth+accel+margin+ROIC minus dilution, on the CLEAN small/mid-cap
    universe (mkt-cap $100M-$10B, revenue >= $20M, sane gross margin) with WINSORIZED inputs so near-zero-base
    ratio artifacts can't dominate. PIT. Never raises."""
    feat = _features(conn, anchor)
    feat = {t: f for t, f in feat.items()
            if MIN_MKTCAP <= f["mc"] <= MAX_MKTCAP and (f.get("rev") or 0) >= MIN_REVENUE
            and f["g"] is not None and f["gm"] is not None and -0.5 <= f["gm"] <= 1.0}
    if len(feat) < 20:
        return {}
    # winsorize the raw features (clip data-artifact extremes) BEFORE z-scoring
    zs = _z({t: -math.log(f["mc"]) for t, f in feat.items()})
    zg = _z({t: _clip(f["g"], -0.9, 3.0) for t, f in feat.items()})          # -90%..+300% rev growth
    za = _z({t: _clip(f["accel"], -3.0, 3.0) for t, f in feat.items()})
    zgm = _z({t: f["gm"] for t, f in feat.items()})                           # already gated to [-0.5, 1.0]
    zr = _z({t: _clip(f["roic"], -1.0, 1.0) for t, f in feat.items()})
    zd = _z({t: _clip(f["dil"], -0.5, 2.0) for t, f in feat.items()})
    return {t: (zs[t] + zg.get(t, 0) + za.get(t, 0) + zgm.get(t, 0) + zr.get(t, 0) - zd.get(t, 0)) for t in feat}


def candidates(anchor: str | None = None, n: int = 30) -> dict:
    """Today's top-N emerging-outlier candidates (research-not-advice — a starting list to EXAMINE, not buy).
    Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    anchor = anchor or date.today().isoformat()
    try:
        with get_engine().connect() as conn:
            feat = _features(conn, anchor)
            sc = score(conn, anchor)
        ranked = sorted(sc, key=lambda t: sc[t], reverse=True)[:n]
        rows = [{"ticker": t, "score": round(sc[t], 2), "mktcap_m": round(feat[t]["mc"] / 1e6),
                 "rev_growth": round(feat[t]["g"], 2) if feat[t].get("g") is not None else None,
                 "gross_margin": round(feat[t]["gm"], 2) if feat[t].get("gm") is not None else None,
                 "roic": round(feat[t]["roic"], 2) if feat[t].get("roic") is not None else None}
                for t in ranked]
        return {"ok": True, "anchor": anchor, "n": len(rows), "candidates": rows,
                "disclaimer": "Convexity/VC-style basket — the MEDIAN name loses; hold the whole basket, not a "
                              "few. Research-not-advice: a list to EXAMINE, not buy. Separate from the fund."}
    except Exception as e:
        log.warning("outlier candidates failed: %s", e)
        return {"ok": False, "error": str(e)}


def _forward(conn, univ, anchor):
    term = f"{int(anchor[:4]) + HORIZON_Y}{anchor[4:]}"
    p1 = {}
    ul = list(univ)
    for i in range(0, len(ul), 3000):
        for t, x in conn.execute(text("SELECT DISTINCT ON (ticker) ticker, closeadj FROM sharadar_sep "
                                      "WHERE ticker=ANY(:u) AND date<=:t AND closeadj>0 ORDER BY ticker, date DESC"),
                                 {"u": ul[i:i + 3000], "t": term}).fetchall():
            p1[str(t)] = float(x)
    return p1


def backtest() -> dict:
    """Survivorship-free convexity distribution across cohorts (base vs top-5% composite). Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    import statistics
    rows = []
    try:
        with get_engine().connect() as conn:
            for a in COHORTS:
                try:
                    conn.rollback()
                except Exception:
                    pass
                feat = _features(conn, a)
                sc = score(conn, a)
                if not sc:
                    continue
                p1 = _forward(conn, list(feat), a)
                for t in sc:
                    if t in p1 and t in feat and feat[t]["px"] > 0:
                        rows.append({"ret": p1[t] / feat[t]["px"] - 1, "sc": sc[t]})
    except Exception as e:
        return {"test": "outlier_screen", "ok": False, "error": str(e)}

    def M(rr):
        n = len(rr)
        if n == 0:
            return {}
        r = [x["ret"] for x in rr]
        return {"n": n, "rate5x": round(sum(1 for x in r if x >= 4) / n, 4),
                "rate10x": round(sum(1 for x in r if x >= 9) / n, 4), "mean": round(sum(r) / n, 3),
                "median": round(statistics.median(r), 3), "pct_loss50": round(sum(1 for x in r if x <= -0.5) / n, 3)}
    top = sorted(rows, key=lambda x: x["sc"], reverse=True)[:max(1, len(rows) // 20)]
    return {"test": "outlier_screen", "ok": True, "base": M(rows), "top5pct": M(top),
            "note": "Survivorship-free, PIT, 6 cohorts. Convexity: top bucket mean >> base but MEDIAN LOSES; "
                    "diversified basket only. Research-not-advice; NEVER in the market-neutral fund."}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "candidates"
    print(json.dumps(backtest() if mode == "backtest" else candidates(), indent=2, default=str))
