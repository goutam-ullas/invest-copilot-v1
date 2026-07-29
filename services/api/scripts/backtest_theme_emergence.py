"""backtest_theme_emergence — does a RISING corpus-normalized theme mention-fraction PIT-predict
forward returns of theme-exposed names?  RESEARCH-not-advice. NEVER trades.

DETERMINISTIC + CUTOFF-SAFE by construction: the emergence SIGNAL and the RETURNS have NO LLM anywhere
(the signal is text frequency, the returns are survivorship-free adjusted prices), so the knowledge-cutoff
lookahead trap (cutoff_leakage_diagnostic.py) does not apply to them. See the `--universe=picks` note below
for the one place an LLM enters (basket COMPOSITION only) and why it is an acceptable, documented tradeoff.

DESIGN (strictly point-in-time; the signal is shifted BEFORE the forward window)
  For each ANCHOR date A and each theme T:
    signal(T,A)   = emergence_score( mention_fraction_series(terms, until=A) )   # uses only filings <= A
    universe(T,A) = symbols exposed to T at A (see UNIVERSE MODES below)          # PIT
    fwd_ret(T,A,H)= equal-weight basket return of universe(T,A) from A to A+H via sharadar_sep.closeadj
                    (survivorship-free adjusted close; entry = last close <= A, exit = last close <= A+H)
  Then compare forward returns of RISING-signal themes vs NOT-rising themes vs the BROAD universe.

UNIVERSE MODES (`--universe`)
  term-match (default, fully cutoff-safe): universe = symbols whose ITEM_1_BUSINESS filing filed in
    [A-LOOKBACK, A] contains a theme term. This is the ORIGINAL 2026-07-29 run — reproducible, no LLM.
    Its weakness: several themes are near-empty in filing text (GLP-1 0-1 names, Reshoring 3-8), so the
    basket is too thin/biased to be a fair test.
  picks (the FAIRER re-run): universe = the theme-comprehension engine's VERIFIED, SURFACED picks
    (pure-play + second-order names that passed the symbol-resolution + mechanism gate in theme_engine).
    This fixes the empty-basket problem. TRADEOFF (documented, accepted): these are the engine's CURRENT
    value-chain picks, so basket COMPOSITION carries a mild present-tense lookahead. The RETURNS remain
    strictly PIT + survivorship-free, and the emergence SIGNAL remains cutoff-safe; only "which names are
    in the theme" leaks. That is acceptable for a fairer historical *shot* — the honest arbiter of the
    SELECTION/TIMING claim stays the forward-only theme_forward_ledger, not this backtest. Requires
    THEME_ENGINE_ENABLED=1 (cheap cached Haiku, one call per theme).

CORPUS-DEPTH GATE (`--min-corpus`, default 500)
  The in-house ITEM_1_BUSINESS corpus is backfill-thin before ~2022 (1-40 filers/yr), so the emergence
  slope is measured over a short, mostly-2022+ window and the 2022-23 anchors are a single bull regime.
  The gate REFUSES to run until pre-2022 (published_at < 2022-01-01) distinct-filer coverage reaches
  `--min-corpus` symbols, so nobody mistakes a thin-corpus number for a verdict. Override with `--force`
  or `--min-corpus=0` (e.g. to reproduce the original thin-corpus run). The bulk EDGAR ingest
  (`backfill_deep_filings --pool=docs --since=2010 --forms=10-K`) is what deepens this over time; when it
  clears the gate, re-run with EARLIER anchors (2016/2018/2020) to finally cross regimes.

USAGE (run via flyctl ssh on the worker, where NEON + sharadar live):
  # thin corpus today -> the gate refuses (this is intentional; do NOT run for a verdict yet):
  PYTHONPATH=. python scripts/backtest_theme_emergence.py --universe=picks

  # the FAIR re-run to fire once the ingest has deepened pre-2022 coverage >= ~500 symbols:
  PYTHONPATH=. THEME_ENGINE_ENABLED=1 python scripts/backtest_theme_emergence.py \
      --universe=picks --min-corpus=500 \
      --anchors=2016-12-31,2018-12-31,2020-12-31,2022-12-31 --horizons=548,1095 \
      --out=/tmp/theme_emergence_bt_fair.json

  # reproduce the original 2026-07-29 term-match run (bypass the gate):
  PYTHONPATH=. python scripts/backtest_theme_emergence.py --universe=term-match --min-corpus=0 \
      --anchors=2022-12-31,2023-06-30,2023-12-31 --horizons=548,1095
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
PRE2022_CUTOFF = "2022-01-01"  # corpus-depth gate measures distinct filers with published_at < this


def _add_days(iso: str, days: int) -> str:
    d = datetime.strptime(iso, "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(days=days)
    return d.date().isoformat()


def _pre2022_filer_count(conn) -> int:
    """Distinct symbols with an ITEM_1_BUSINESS filing dated before PRE2022_CUTOFF. Never raises."""
    from sqlalchemy import text
    try:
        row = conn.execute(text(
            "SELECT COUNT(DISTINCT symbol) FROM company_docs "
            "WHERE section='ITEM_1_BUSINESS' AND content IS NOT NULL AND published_at < :cut"
        ), {"cut": PRE2022_CUTOFF}).fetchone()
        return int(row[0] or 0) if row else 0
    except Exception as e:
        log.warning("_pre2022_filer_count failed: %s", e)
        return 0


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


def _picks_universe(theme: str) -> tuple[list[str], dict]:
    """Per-theme universe = theme_engine's VERIFIED, SURFACED picks (pure-play + second-order that passed
    the symbol-resolution + mechanism gate). Replaces the crude term-match universe. Never raises.

    Present-tense composition lookahead is documented + accepted (see module docstring UNIVERSE MODES):
    returns stay strictly PIT + survivorship-free; only the *membership* of the basket is current.
    """
    try:
        from app.engines.theme_engine import run_theme_analysis
        res = run_theme_analysis(theme)
        if res.get("skipped"):
            return [], {"error": "theme_engine_disabled (set THEME_ENGINE_ENABLED=1)"}
        if not res.get("ok"):
            return [], {"error": res.get("error") or "theme_engine_failed"}
        picks = []
        for item in (res.get("pure_play") or []) + (res.get("second_order") or []):
            if item.get("surfaced") and item.get("resolved_ticker"):
                picks.append(str(item["resolved_ticker"]).upper())
        picks = sorted(set(picks))
        return picks, {"mode": "picks", "n_surfaced": len(picks)}
    except Exception as e:
        log.warning("_picks_universe(%s) failed: %s", theme, e)
        return [], {"error": str(e)}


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


def run(anchors: list[str], horizons: list[int], min_filers: int,
        universe_mode: str = "term-match") -> dict:
    from app.db import get_engine
    from app.engines.theme_emergence_detector import (
        THEME_TERMS, mention_fraction_series, emergence_score,
    )

    # picks universe is anchor-independent (current value-chain map) -> resolve once, reuse per anchor.
    picks_cache: dict[str, tuple[list[str], dict]] = {}
    if universe_mode == "picks":
        for theme in THEME_TERMS:
            picks_cache[theme] = _picks_universe(theme)

    eng = get_engine()
    results = []
    with eng.connect() as conn:
        pre2022 = _pre2022_filer_count(conn)
        for anchor in anchors:
            broad = _broad_universe(conn, anchor)
            broad_rets = {h: _basket_forward_return(conn, broad, anchor, h) for h in horizons}
            per_theme = []
            for theme, terms in THEME_TERMS.items():
                series = mention_fraction_series(terms, until=anchor).get("series", [])
                score = emergence_score(series, min_filers=min_filers)
                if universe_mode == "picks":
                    uni, uni_meta = picks_cache.get(theme, ([], {}))
                    if not uni:  # engine gave nothing -> fall back to term-match, counted (no silent gap)
                        uni = _exposed_universe(conn, terms, anchor)
                        uni_meta = {**uni_meta, "fell_back_to_term_match": True}
                else:
                    uni = _exposed_universe(conn, terms, anchor)
                    uni_meta = {"mode": "term-match"}
                fwd = {h: _basket_forward_return(conn, uni, anchor, h) for h in horizons}
                per_theme.append({
                    "theme": theme, "signal": score, "n_exposed": len(uni),
                    "universe_meta": uni_meta,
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
        "generated_note": "deterministic signal + PIT returns => cutoff-safe; picks-universe adds only "
                          "a documented present-tense composition lookahead (see module docstring)",
        "params": {"anchors": anchors, "horizons_days": horizons, "min_filers": min_filers,
                   "lookback_days": LOOKBACK_DAYS, "universe_mode": universe_mode},
        "pre2022_filer_count": pre2022,
        "aggregate_excess_over_broad": agg,
        "adequacy": adequacy,
        "per_anchor": results,
    }


def _corpus_gate(min_corpus: int, force: bool) -> tuple[bool, int]:
    """Return (ok_to_run, achieved_count). Refuses when pre-2022 coverage is below `min_corpus`."""
    from app.db import get_engine
    try:
        with get_engine().connect() as conn:
            achieved = _pre2022_filer_count(conn)
    except Exception as e:
        log.warning("corpus gate check failed (%s) — treating as 0 coverage", e)
        achieved = 0
    if force or min_corpus <= 0:
        return True, achieved
    return achieved >= min_corpus, achieved


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchors", default="2022-12-31,2023-06-30,2023-12-31")
    ap.add_argument("--horizons", default="548,1095", help="forward windows in days (548=18mo, 1095=3y)")
    ap.add_argument("--min-filers", type=int, default=30, help="breadth floor for the slope calc")
    ap.add_argument("--universe", default="term-match", choices=["term-match", "picks"],
                    help="term-match = original cutoff-safe run; picks = theme_engine verified picks (fairer)")
    ap.add_argument("--min-corpus", type=int, default=500,
                    help="corpus-depth gate: refuse unless pre-2022 ITEM_1_BUSINESS coverage >= this "
                         "many distinct filers (0 disables the gate)")
    ap.add_argument("--force", action="store_true", help="run even if the corpus-depth gate is not met")
    ap.add_argument("--out", default="/tmp/theme_emergence_bt.json")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    anchors = [a.strip() for a in args.anchors.split(",") if a.strip()]
    horizons = [int(h) for h in args.horizons.split(",") if h.strip()]

    ok_to_run, achieved = _corpus_gate(args.min_corpus, args.force)
    if not ok_to_run:
        log.warning(
            "CORPUS-DEPTH GATE NOT MET: pre-2022 ITEM_1_BUSINESS coverage = %d distinct filers "
            "(< --min-corpus=%d). REFUSING to run — a thin-corpus result is not a verdict (single "
            "regime, empty baskets). Deepen the corpus via the bulk EDGAR ingest, then re-run with "
            "earlier anchors, or pass --force / --min-corpus=0 to override.", achieved, args.min_corpus)
        print(json.dumps({
            "ok": False, "gated": True, "pre2022_filer_count": achieved,
            "min_corpus": args.min_corpus,
            "reason": "corpus_too_thin_for_a_verdict — forward-only until ingest deepens history",
        }, indent=2))
        return 0

    if args.universe == "picks":
        import os
        if os.getenv("THEME_ENGINE_ENABLED", "0").lower() not in ("1", "true", "yes"):
            log.warning("--universe=picks needs THEME_ENGINE_ENABLED=1 (per-theme picks come from "
                        "theme_engine); themes will fall back to term-match otherwise.")

    log.info("corpus gate OK (pre-2022 coverage=%d, min=%d); universe=%s",
             achieved, args.min_corpus, args.universe)
    res = run(anchors, horizons, args.min_filers, universe_mode=args.universe)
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
