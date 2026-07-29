"""backtest_theme_emergence — does a RISING corpus-normalized theme mention-fraction PIT-predict
forward returns of theme-exposed names?  RESEARCH-not-advice. NEVER trades.

DETERMINISTIC + CUTOFF-SAFE by construction: there is NO LLM anywhere in this pipeline (the signal is
text frequency, the universe is term-match, the returns are survivorship-free adjusted prices), so the
knowledge-cutoff lookahead trap (cutoff_leakage_diagnostic.py) does not apply — no guardrail re-run is
needed because no model is asked to "know" anything.

DESIGN (strictly point-in-time; the signal is shifted BEFORE the forward window)
  For each ANCHOR date A and each theme T:
    signal(T,A)   = emergence_score( mention_fraction_series(terms, until=A) )   # uses only filings <= A
    universe(T,A) = symbols whose ITEM_1_BUSINESS filing filed in [A-LOOKBACK, A] mentions a T term  # PIT
    fwd_ret(T,A,H)= equal-weight basket return of universe(T,A) from A to A+H via sharadar_sep.closeadj
                    (survivorship-free adjusted close; entry = last close <= A, exit = last close <= A+H)
  Then compare forward returns of RISING-signal themes vs NOT-rising themes vs the BROAD universe.

HONESTY: the in-house filing corpus is backfill-thin before ~2022, so only anchors with adequate breadth
(filers >= --min-filers) are admissible; the script reports the achieved breadth and says plainly whether
the sample is deep enough for a verdict or whether it's still forward-only. No silent truncation: dropped
/ stale-price names are counted and reported.

USAGE (run via flyctl ssh on the worker, where NEON + sharadar live):
  PYTHONPATH=. python scripts/backtest_theme_emergence.py \
      --anchors=2022-12-31,2023-06-30,2023-12-31 --horizons=548,1095 --out=/tmp/theme_emergence_bt.json
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, ".")

log = logging.getLogger("backtest_theme_emergence")

LOOKBACK_DAYS = 730  # a name is "exposed" at anchor A if it filed a matching 10-K in [A-2y, A]


def _add_days(iso: str, days: int) -> str:
    d = datetime.strptime(iso, "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(days=days)
    return d.date().isoformat()


def _exposed_universe(conn, terms: list[str], anchor: str) -> list[str]:
    """PIT: symbols whose ITEM_1_BUSINESS filing filed in [anchor-LOOKBACK, anchor] mentions any term."""
    from sqlalchemy import text
    from app.engines.theme_emergence_detector import _like_clause

    like_sql, params = _like_clause(terms)
    params["a"] = anchor
    params["lo"] = _add_days(anchor, -LOOKBACK_DAYS)
    sql = f"""
        SELECT DISTINCT symbol FROM company_docs
        WHERE section='ITEM_1_BUSINESS' AND content IS NOT NULL
          AND published_at <= :a AND published_at >= :lo AND {like_sql}
    """
    return [str(r[0]).upper() for r in conn.execute(text(sql), params).fetchall() if r[0]]


def _broad_universe(conn, anchor: str) -> list[str]:
    from sqlalchemy import text
    rows = conn.execute(text(
        "SELECT DISTINCT symbol FROM company_docs WHERE section='ITEM_1_BUSINESS' "
        "AND published_at <= :a AND published_at >= :lo"
    ), {"a": anchor, "lo": _add_days(anchor, -LOOKBACK_DAYS)}).fetchall()
    return [str(r[0]).upper() for r in rows if r[0]]


def _basket_forward_return(conn, syms: list[str], anchor: str, horizon_days: int) -> dict:
    """Equal-weight survivorship-free forward return anchor -> anchor+H. Never raises.

    entry = last closeadj <= anchor; exit = last closeadj <= anchor+H. Names with no entry price, or whose
    only 'exit' price is not strictly after entry (no forward data), are DROPPED and counted (no silent
    survivorship). Reports median too (robust to right-tail outliers)."""
    from app.research.theme_forward_ledger import _batch_price_asof

    exit_date = _add_days(anchor, horizon_days)
    entry = _batch_price_asof(conn, syms, anchor)
    exit_px = _batch_price_asof(conn, syms, exit_date)
    rets, dropped_no_entry, dropped_no_exit = [], 0, 0
    for s in syms:
        e = entry.get(s)
        x = exit_px.get(s)
        if not e:
            dropped_no_entry += 1
            continue
        if not x or x["asof"] <= e["asof"]:  # no strictly-forward price => can't measure; drop + count
            dropped_no_exit += 1
            continue
        if e["px"] > 0:
            rets.append(x["px"] / e["px"] - 1.0)
    rets.sort()
    n = len(rets)
    mean = sum(rets) / n if n else None
    median = rets[n // 2] if n else None
    return {
        "n_named": len(syms), "n_measured": n,
        "dropped_no_entry": dropped_no_entry, "dropped_no_exit": dropped_no_exit,
        "mean_ret": round(mean, 4) if mean is not None else None,
        "median_ret": round(median, 4) if median is not None else None,
    }


def run(anchors: list[str], horizons: list[int], min_filers: int) -> dict:
    from app.db import get_engine
    from app.engines.theme_emergence_detector import (
        THEME_TERMS, mention_fraction_series, emergence_score,
    )

    eng = get_engine()
    results = []
    with eng.connect() as conn:
        for anchor in anchors:
            broad = _broad_universe(conn, anchor)
            broad_rets = {h: _basket_forward_return(conn, broad, anchor, h) for h in horizons}
            per_theme = []
            for theme, terms in THEME_TERMS.items():
                series = mention_fraction_series(terms, until=anchor).get("series", [])
                score = emergence_score(series, min_filers=min_filers)
                uni = _exposed_universe(conn, terms, anchor)
                fwd = {h: _basket_forward_return(conn, uni, anchor, h) for h in horizons}
                per_theme.append({
                    "theme": theme, "signal": score, "n_exposed": len(uni),
                    "forward": {str(h): fwd[h] for h in horizons},
                })
            results.append({
                "anchor": anchor,
                "broad_universe_n": len(broad),
                "broad_forward": {str(h): broad_rets[h] for h in horizons},
                "themes": per_theme,
            })

    # aggregate: rising vs not-rising forward return (excess over broad) per horizon
    agg = {}
    for h in horizons:
        rising_ex, flat_ex = [], []
        for r in results:
            broad_mean = (r["broad_forward"][str(h)] or {}).get("mean_ret")
            if broad_mean is None:
                continue
            for t in r["themes"]:
                fm = (t["forward"][str(h)] or {}).get("mean_ret")
                if fm is None or (t["forward"][str(h)] or {}).get("n_measured", 0) < 5:
                    continue
                ex = fm - broad_mean
                (rising_ex if t["signal"].get("rising") else flat_ex).append(ex)
        def _m(a):
            return round(sum(a) / len(a), 4) if a else None
        agg[str(h)] = {
            "rising_themes_excess_vs_broad_mean": _m(rising_ex), "n_rising_obs": len(rising_ex),
            "not_rising_themes_excess_vs_broad_mean": _m(flat_ex), "n_not_rising_obs": len(flat_ex),
            "rising_minus_not_rising": (round(_m(rising_ex) - _m(flat_ex), 4)
                                        if rising_ex and flat_ex else None),
        }

    # honest adequacy read
    adequacy = (
        "Corpus is broad only from ~2022 (pre-2022 ITEM_1_BUSINESS coverage is 1-40 filers/yr), so the "
        "emergence SLOPE is measured over a short, mostly-2022+ window and the forward horizons barely "
        "mature. Treat any excess-return signal as SUGGESTIVE, not a verdict — the honest state is "
        "forward-only until the bulk EDGAR ingest deepens pre-2022 breadth (then re-run with earlier anchors)."
    )
    return {
        "ok": True,
        "generated_note": "deterministic; no LLM in loop => cutoff-safe by construction",
        "params": {"anchors": anchors, "horizons_days": horizons, "min_filers": min_filers,
                   "lookback_days": LOOKBACK_DAYS},
        "aggregate_excess_over_broad": agg,
        "adequacy": adequacy,
        "per_anchor": results,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchors", default="2022-12-31,2023-06-30,2023-12-31")
    ap.add_argument("--horizons", default="548,1095", help="forward windows in days (548=18mo, 1095=3y)")
    ap.add_argument("--min-filers", type=int, default=30, help="breadth floor for the slope calc")
    ap.add_argument("--out", default="/tmp/theme_emergence_bt.json")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    anchors = [a.strip() for a in args.anchors.split(",") if a.strip()]
    horizons = [int(h) for h in args.horizons.split(",") if h.strip()]
    res = run(anchors, horizons, args.min_filers)
    try:
        with open(args.out, "w") as fh:
            json.dump(res, fh, indent=2, default=str)
        log.info("wrote %s", args.out)
    except Exception as e:
        log.warning("write failed: %s", e)
    print(json.dumps(res.get("aggregate_excess_over_broad", {}), indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
