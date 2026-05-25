from __future__ import annotations

"""
Candidate generator — Stage 0 of the smart deep-analysis funnel.

The bottleneck insight: proactive deep analysis only ever saw the factor
screener's top ~50, so the Opus loop could only re-rank one narrow, single-lens
slice. This widens + diversifies the funnel by UNIONing several low-correlation
candidate channels over the broad scored universe, then ranking by cross-channel
agreement + screener score, with per-sector diversity caps and a random holdout
for unbiased measurement.

Channels (all cheap deterministic table reads; the Haiku triage is an optional
recall channel layered on top by the caller):
  - screener_top         : factor model's highest-scored names (the legacy lens)
  - screener_contrarian  : factor model's LOWEST-scored names (mean-reversion /
                           turnaround the top-N lens structurally never surfaces)
  - regulatory           : material FDA / federal-award signals
  - alt_demand           : Wikipedia/GitHub demand inflections
  - insider_cluster      : insider cluster-buys / large net buys

Flag-gated (SMART_FUNNEL_ENABLED, default OFF) so production selection is
unchanged until deliberately enabled + validated against realized returns.
Returns a dict; never raises.
"""

import logging
import os
import random
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

SMART_FUNNEL_ENABLED = os.getenv("SMART_FUNNEL_ENABLED", "0").lower() in ("1", "true", "yes")
_TARGET_N = int(os.getenv("SMART_FUNNEL_TARGET_N", "200"))
_PER_SECTOR_CAP = int(os.getenv("SMART_FUNNEL_PER_SECTOR_CAP", "40"))
_HOLDOUT_N = int(os.getenv("SMART_FUNNEL_HOLDOUT_N", "15"))
_SCREENER_TOP_N = int(os.getenv("SMART_FUNNEL_SCREENER_TOP_N", "120"))
_CONTRARIAN_N = int(os.getenv("SMART_FUNNEL_CONTRARIAN_N", "30"))
_ALT_TREND_THRESH = float(os.getenv("SMART_FUNNEL_ALT_TREND_THRESH", "0.15"))
_INSIDER_NET_USD = float(os.getenv("SMART_FUNNEL_INSIDER_NET_USD", "1000000"))


def _latest_run_ts(conn, table: str, region: str) -> Any:
    try:
        return conn.execute(text(
            f"SELECT MAX(run_ts) FROM {table} WHERE region = :r"
        ), {"r": region}).scalar()
    except Exception:
        return None


def get_smart_candidates(conn, region: str = "us", *, target_n: int | None = None) -> dict:
    """Union the candidate channels, rank, cap, and return the opportunity
    candidate set. `conn` is a live connection. Never raises."""
    target_n = target_n or _TARGET_N
    universe: dict[str, dict] = {}   # symbol -> {sector, score, channels:set}
    channel_counts: dict[str, int] = {}

    def _add(sym: str, channel: str, sector: str | None = None, score: float | None = None):
        sym = (sym or "").upper()
        if not sym:
            return
        e = universe.setdefault(sym, {"sector": None, "score": None, "channels": set()})
        e["channels"].add(channel)
        if sector and not e["sector"]:
            e["sector"] = sector
        if score is not None and e["score"] is None:
            e["score"] = float(score)
        channel_counts[channel] = channel_counts.get(channel, 0) + 1

    # ── Universe + scores from the latest SCORED screen_results run ──
    # NB: the most recent run_ts can be a profile-only refresh with NULL
    # score_total (factor vs profile rows share the table); anchor on the
    # latest run that actually carries factor scores.
    score_map: dict[str, tuple[str | None, float | None]] = {}
    try:
        srt = conn.execute(text(
            "SELECT MAX(run_ts) FROM screen_results "
            "WHERE region = :r AND score_total IS NOT NULL"
        ), {"r": region}).scalar()
        if srt is not None:
            for r in conn.execute(text(
                "SELECT symbol, sector, score_total FROM screen_results "
                "WHERE run_ts = :rt AND region = :r AND score_total IS NOT NULL"
            ), {"rt": srt, "r": region}).fetchall():
                score_map[(r[0] or "").upper()] = (r[1], r[2])
            # channel 1: screener top
            top = sorted(
                [(s, v[1]) for s, v in score_map.items() if v[1] is not None],
                key=lambda x: x[1], reverse=True,
            )
            for s, sc in top[:_SCREENER_TOP_N]:
                _add(s, "screener_top", score_map[s][0], sc)
            # channel 2: screener contrarian tail
            for s, sc in top[-_CONTRARIAN_N:]:
                _add(s, "screener_contrarian", score_map[s][0], sc)
    except Exception as e:
        log.warning("candidate_generator: screener channel failed: %s", e)

    def _sec_score(sym: str):
        v = score_map.get(sym.upper())
        return (v[0] if v else None, v[1] if v else None)

    # ── channel 3: regulatory surprises ──
    try:
        rt = _latest_run_ts(conn, "regulatory_signals", region)
        if rt is not None:
            for r in conn.execute(text(
                "SELECT DISTINCT ON (symbol) symbol FROM regulatory_signals "
                "WHERE region = :r AND note IS NOT NULL "
                "AND note <> 'no material regulatory signal' "
                "AND (COALESCE(fda_recall_count,0) > 0 OR COALESCE(gov_award_usd_12mo,0) > 0) "
                "ORDER BY symbol, run_ts DESC"
            ), {"r": region}).fetchall():
                sec, sc = _sec_score(r[0])
                _add(r[0], "regulatory", sec, sc)
    except Exception as e:
        log.warning("candidate_generator: regulatory channel failed: %s", e)

    # ── channel 4: alt-demand inflections ──
    try:
        for r in conn.execute(text(
            "SELECT DISTINCT ON (symbol) symbol, wiki_pageview_trend_90d "
            "FROM alt_demand_signals WHERE region = :r "
            "ORDER BY symbol, run_ts DESC"
        ), {"r": region}).fetchall():
            t = r[1]
            if t is not None and abs(float(t)) >= _ALT_TREND_THRESH:
                sec, sc = _sec_score(r[0])
                _add(r[0], "alt_demand", sec, sc)
    except Exception as e:
        log.warning("candidate_generator: alt_demand channel failed: %s", e)

    # ── channel 5: insider cluster / large net buys ──
    try:
        for r in conn.execute(text(
            "SELECT DISTINCT ON (symbol) symbol, cluster_buy_flag, net_buy_90d_usd "
            "FROM insider_signals WHERE region = :r "
            "ORDER BY symbol, run_ts DESC"
        ), {"r": region}).fetchall():
            cluster = bool(r[1]) if r[1] is not None else False
            net = float(r[2]) if r[2] is not None else 0.0
            if cluster or net >= _INSIDER_NET_USD:
                sec, sc = _sec_score(r[0])
                _add(r[0], "insider_cluster", sec, sc)
    except Exception as e:
        log.warning("candidate_generator: insider channel failed: %s", e)

    # ── Rank: cross-channel agreement first, then screener score ──
    ranked = sorted(
        universe.items(),
        key=lambda kv: (len(kv[1]["channels"]), kv[1]["score"] or 0.0),
        reverse=True,
    )

    # Per-sector diversity cap.
    selected: list[str] = []
    by_symbol: dict[str, dict] = {}
    sector_count: dict[str, int] = {}
    for sym, e in ranked:
        if len(selected) >= target_n:
            break
        sec = e["sector"] or "Unknown"
        if sector_count.get(sec, 0) >= _PER_SECTOR_CAP:
            continue
        sector_count[sec] = sector_count.get(sec, 0) + 1
        selected.append(sym)
        by_symbol[sym] = {"sector": e["sector"], "score": e["score"],
                          "channels": sorted(e["channels"])}

    # Random holdout: scored names NOT selected — for unbiased measurement.
    holdout: list[str] = []
    try:
        pool = [s for s in score_map.keys() if s not in by_symbol]
        if pool and _HOLDOUT_N > 0:
            random.shuffle(pool)
            holdout = pool[:_HOLDOUT_N]
    except Exception:
        pass

    return {
        "ok": True,
        "symbols": selected,
        "by_symbol": by_symbol,
        "holdout": holdout,
        "channel_counts": channel_counts,
        "n_candidates_pre_cap": len(universe),
        "n_selected": len(selected),
    }
