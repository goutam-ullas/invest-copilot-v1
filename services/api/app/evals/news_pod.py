# app/evals/news_pod.py
"""NEWS-ATTENTION pod — cross-sectional abnormal media coverage, a genuinely DIFFERENT input (text/flow).

A different INPUT class, not a new price/fundamental signal: how much MEDIA ATTENTION a name is getting. The
documented anomaly (Fang-Peress "Media Coverage and the Cross-Section of Stock Returns"; Da-Engelberg-Gao "In
Search of Attention") is the NO-MEDIA / attention premium — high abnormal coverage tends to precede LOWER returns
(over-extrapolation / attention-driven overpricing reverses). We test that cross-sectionally and report the IC
SIGN honestly (if attention-momentum wins instead, flip in v2).

PIT-CLEAN by construction: uses ONLY article `published_at` + the per-symbol `relevance` from
`news_event_symbol_link` — NO LLM-classified severity/event_type (those carry a `classified_at` in 2026 →
hindsight contamination on older articles). Signal per (symbol, month) = abnormal attention = the month's
relevance-weighted news count vs the symbol's OWN trailing baseline, cross-sectionally z-scored; the book LONGS
low-attention / SHORTS high-attention.

DATA REALITY: the symbol-linked layer is dense only ~2024-08+ (12.5k links 2025, 34k 2026; pre-2024 sparse) →
the backtest is SHORT (~2yr / ~20 anchors, like the options pod) + accumulates forward. ~350 linked names.

    python -m app.evals.news_pod backtest     # monthly walk-forward + signed IC + L/S Sharpe + corr_to_SPY

RESULT (2026-07-26, 47 anchors 2020-2026): a whisper of IC, NO tradeable edge, and a structurally-mismatched
universe.
  * mean_IC +0.019 (POSITIVE -> low-attention names outperform = the no-media premium; direction CORRECT) but
    L/S Sharpe -0.03 (the IC does NOT translate to a tradeable book) + corr_to_SPY -0.20.
  * corr-to-ENSEMBLE UNMEASURABLE: the ~350 most-covered news names are LARGE-CAPS that barely overlap the 89
    mid-cap easy_games grid (n_scored=0) -> news coverage concentrates where the alpha ISN'T.
  -> NOT admitted. Same "decorrelated (SPY -0.20) but no standalone edge" wall as value/forensic. The genuinely-
     different INPUT (media attention) did not sidestep the wall — VOLUME without POLARITY is too weak, and clean
     PIT precludes the LLM sentiment/severity (classified_at 2026 = hindsight-contaminated). A directional
     news-SENTIMENT signal would need an uncontaminated polarity source we don't have. Kept as code (forward-
     trackable if ever paired with sentiment); the panel accrues.
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict

from sqlalchemy import text

log = logging.getLogger(__name__)

NEWS_MODEL_VERSION = "news_flow:v1"
NEWS_HORIZON_DAYS = 21           # news/attention effects are fast -> short hold, monthly (non-overlapping)
BASELINE_MONTHS = 6              # trailing window for the per-symbol attention baseline
MIN_NAMES = 15
START = "2020-01-01"

_PANEL_CACHE: dict = {}


def _next_ym(ym: str, n: int = 1) -> str:
    y, m = (int(x) for x in ym.split("-"))
    for _ in range(n):
        m += 1
        if m == 13:
            m = 1; y += 1
    return f"{y}-{m:02d}"


def _load_news_panel(conn, *, use_cache: bool = True) -> dict:
    """{ym: {symbol: relevance-weighted news count}} from news_event_symbol_link ⋈ news_articles_raw (published_at
    based, PIT — no LLM fields). Cached. Never raises."""
    if use_cache and _PANEL_CACHE.get("panel") is not None:
        return _PANEL_CACHE["panel"]
    try:
        # the link's article_id bridges via news_events -> news_articles_raw (the direct id spaces differ);
        # we read ONLY published_at (the PIT date), never the LLM-classified content. `relevance` is TEXT in PG,
        # so we return per-link rows and aggregate with safe float-parsing in Python (dialect-agnostic).
        rows = conn.execute(text(
            "SELECT substr(CAST(a.published_at AS text),1,7) ym, l.symbol, l.relevance "
            "FROM news_event_symbol_link l "
            "JOIN news_events e ON e.article_id = l.article_id "
            "JOIN news_articles_raw a ON a.id = e.article_id "
            "WHERE a.published_at IS NOT NULL AND CAST(a.published_at AS text) >= :s"), {"s": START}).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return {}
    panel: dict = defaultdict(dict)
    for ym, sym, rel in rows:
        if not (ym and sym and len(ym) == 7):
            continue
        try:
            r = float(rel) if rel not in (None, "") else 1.0
        except (ValueError, TypeError):
            r = 1.0
        panel[ym][sym] = panel[ym].get(sym, 0.0) + r
    panel = dict(panel)
    _PANEL_CACHE["panel"] = panel
    return panel


def news_scores(conn, anchor: str, syms=None) -> dict:
    """{symbol: -z(abnormal attention)} at `anchor`: the month's relevance count / the symbol's trailing
    BASELINE_MONTHS average (abnormal ratio), cross-sectionally z, negated (short high-attention). PIT (only
    months <= anchor). Optional `syms` filter. Never raises."""
    ym = str(anchor)[:7]
    panel = _load_news_panel(conn)
    months = sorted(m for m in panel if m <= ym)
    if not months:
        return {}
    cur = panel.get(ym) or panel.get(months[-1]) or {}
    # trailing baseline per symbol over the prior BASELINE_MONTHS
    base_months = [m for m in months if m < ym][-BASELINE_MONTHS:]
    abn = {}
    for s, c in cur.items():
        if syms is not None and s not in set(syms):
            continue
        hist = [panel[m].get(s, 0.0) for m in base_months]
        base = (sum(hist) / len(hist)) if hist else 0.0
        # abnormal attention: current vs trailing baseline (log ratio; unseen baseline -> treat as fresh spike)
        import math
        abn[s] = math.log((c + 1.0) / (base + 1.0))
    if len(abn) < 3:
        return {}
    vals = list(abn.values())
    mu = sum(vals) / len(vals)
    sd = (sum((x - mu) ** 2 for x in vals) / len(vals)) ** 0.5 or 1.0
    return {s: -((v - mu) / sd) for s, v in abn.items()}      # -z: LOW attention -> high score (long)


def backtest(*, use_db: bool = True) -> dict:
    """Monthly walk-forward on the news-attention panel: score at month t, realize ~21d forward L/S (tercile),
    report signed IC, L/S Sharpe, corr_to_SPY. SHORT window (~2024-08+). Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from . import alpha_phase_a as pa
    from . import forward_ledger as fl
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .combined_book import _pearson
    from ..db import get_engine
    h = NEWS_HORIZON_DAYS
    with get_engine().connect() as conn:
        panel = _load_news_panel(conn)
        if not panel:
            return {"test": "news_pod", "ok": False, "error": "no_news_data"}
        months = sorted(panel)
        ls, spy_s, ics, dates = [], [], [], []
        for t in months[:-1]:
            anchor = f"{t}-15"
            scores = news_scores(conn, anchor)
            if len(scores) < MIN_NAMES:
                continue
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
    if len(ls) < 6:
        return {"test": "news_pod", "ok": False, "error": "too_few_anchors", "n": len(ls)}
    ppy = 365.0 / h
    _, _, sh = _sharpe(ls, ppy)
    mdd, _, _ = _dd_calmar_sortino(ls)
    aligned = [(ls[i], spy_s[i]) for i in range(len(ls)) if spy_s[i] is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 4 else None
    return {"test": "news_pod", "ok": True, "n_anchors": len(ls),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "mean_ic": round(sum(ics) / len(ics), 4) if ics else None,
            "ls_sharpe": round(sh or 0, 3), "max_drawdown": round(mdd or 0, 3),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "caveats": ["SHORT window (~2024-08+ dense symbol-linked news) -> underpowered; accumulates forward.",
                        "Signal = -z(abnormal attention) (long LOW-media). IC sign shows if the no-media premium "
                        "(short high-attention) or attention-momentum is right; flip in v2 if momentum.",
                        "PIT-clean: published_at + relevance only (NO LLM severity/type — classified_at is 2026, "
                        "hindsight-contaminated). ~350 linked names.",
                        "Equity signal -> the corr-to-ensemble gate (pod_orthogonality) decides if the ATTENTION "
                        "axis is orthogonal to the price/fundamental ensemble."]}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"NEWS POD: {o.get('error')}"
    return "\n".join([
        f"NEWS-ATTENTION POD: anchors={o['n_anchors']} span={o['span']}",
        f"  mean_IC={o['mean_ic']} L/S Sharpe={o['ls_sharpe']} maxDD={o['max_drawdown']} | corr_to_SPY={o['corr_to_spy']}",
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    res = backtest(use_db="--no-db" not in sys.argv)
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
