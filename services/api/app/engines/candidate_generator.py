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
  - regulatory           : material FDA / federal-award signals
  - alt_demand           : Wikipedia/GitHub demand inflections
  - insider_cluster      : insider cluster-buys / large net buys

Flag-gated (SMART_FUNNEL_ENABLED, default OFF) so production selection is
unchanged until deliberately enabled + validated against realized returns.
Returns a dict; never raises.
"""

import json
import logging
import os
import random
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from app.engines.expectations import read_pref

log = logging.getLogger(__name__)

SMART_FUNNEL_ENABLED = os.getenv("SMART_FUNNEL_ENABLED", "0").lower() in ("1", "true", "yes")
# Haiku upside re-ranker is a SEPARATE flag — it costs money/latency, so it's
# opt-in independently of the (free) deterministic funnel.
SMART_FUNNEL_HAIKU_ENABLED = os.getenv("SMART_FUNNEL_HAIKU_ENABLED", "0").lower() in ("1", "true", "yes")
_TARGET_N = int(os.getenv("SMART_FUNNEL_TARGET_N", "200"))
_PER_SECTOR_CAP = int(os.getenv("SMART_FUNNEL_PER_SECTOR_CAP", "40"))
_HOLDOUT_N = int(os.getenv("SMART_FUNNEL_HOLDOUT_N", "15"))
_SCREENER_TOP_N = int(os.getenv("SMART_FUNNEL_SCREENER_TOP_N", "120"))
_ALT_TREND_THRESH = float(os.getenv("SMART_FUNNEL_ALT_TREND_THRESH", "0.15"))
_INSIDER_NET_USD = float(os.getenv("SMART_FUNNEL_INSIDER_NET_USD", "1000000"))
# expected_upside: consensus PT gap (and DCF margin of safety) ranking.
_UPSIDE_MIN = float(os.getenv("SMART_FUNNEL_UPSIDE_MIN", "0.15"))   # >=15% upside
_UPSIDE_TOP_N = int(os.getenv("SMART_FUNNEL_UPSIDE_TOP_N", "80"))
# haiku_upside: how many candidates to score + how many to endorse.
_HAIKU_MAX_SCORE = int(os.getenv("SMART_FUNNEL_HAIKU_MAX_N", "400"))
_HAIKU_PROMOTE_N = int(os.getenv("SMART_FUNNEL_HAIKU_PROMOTE_N", "60"))
# Dedup: don't re-feed a symbol Opus analysed within this many days UNLESS a
# material event (price/earnings/filing/revision/rating) gives a reason. 0 = off.
_DEDUP_DAYS = int(os.getenv("SMART_FUNNEL_DEDUP_DAYS", "30"))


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
    price_map: dict[str, float] = {}
    try:
        srt = conn.execute(text(
            "SELECT MAX(run_ts) FROM screen_results "
            "WHERE region = :r AND score_total IS NOT NULL"
        ), {"r": region}).scalar()
        if srt is not None:
            for r in conn.execute(text(
                "SELECT symbol, sector, score_total, price FROM screen_results "
                "WHERE run_ts = :rt AND region = :r AND score_total IS NOT NULL"
            ), {"rt": srt, "r": region}).fetchall():
                sym_u = (r[0] or "").upper()
                score_map[sym_u] = (r[1], r[2])
                if r[3] is not None:
                    try:
                        price_map[sym_u] = float(r[3])
                    except (TypeError, ValueError):
                        pass
            # channel 1: screener top
            top = sorted(
                [(s, v[1]) for s, v in score_map.items() if v[1] is not None],
                key=lambda x: x[1], reverse=True,
            )
            for s, sc in top[:_SCREENER_TOP_N]:
                _add(s, "screener_top", score_map[s][0], sc)
            # NB: the old "screener_contrarian" channel (bottom factor-score
            # tail) was removed — the blended-worst names conflate "mispriced
            # and hated" with "correctly hated", so it was a low-signal Opus
            # idea source. Sentiment/sell-side contrarian belongs in a separate
            # purpose-built channel, not the factor-score tail.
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

    # ── channel 6: expected_upside (FREE) — consensus PT gap + DCF margin
    # of safety. The funnel's core "find high-upside ideas" lens; the Haiku
    # channel below is the paid challenger that must beat it on realized
    # returns. Ranks the scored universe by max(consensus upside, DCF upside).
    try:
        # latest sell-side mean target per symbol — skip degenerate
        # (zero-dispersion, e.g. $735/$735/$735) FMP triads so a corrupt
        # consensus can't drive a bogus upside ranking for an idea candidate.
        from .consensus_engine import _consensus_target_degenerate
        pt: dict[str, float] = {}
        for r in conn.execute(text(
            "SELECT DISTINCT ON (symbol) symbol, target_mean, target_high, target_low, "
            "       strong_buy_count, buy_count, hold_count, sell_count, strong_sell_count "
            "FROM sell_side_ratings "
            "WHERE region = :r ORDER BY symbol, run_ts DESC"
        ), {"r": region}).fetchall():
            n = int(r[4] or 0) + int(r[5] or 0) + int(r[6] or 0) + int(r[7] or 0) + int(r[8] or 0)
            if _consensus_target_degenerate(r[1], r[2], r[3], n or None):
                continue
            if r[1]:
                pt[(r[0] or "").upper()] = float(r[1])
        # latest DCF base intrinsic per symbol (best-effort)
        dcf: dict[str, float] = {}
        try:
            import json as _json
            for r in conn.execute(text(
                "SELECT DISTINCT ON (symbol) symbol, intrinsic_value_json FROM forward_models "
                "WHERE region = :r ORDER BY symbol, run_ts DESC"
            ), {"r": region}).fetchall():
                try:
                    iv = r[1] if isinstance(r[1], dict) else _json.loads(r[1] or "{}")
                    base = iv.get("base") if isinstance(iv, dict) else None
                    if base:
                        dcf[(r[0] or "").upper()] = float(base)
                except Exception:
                    pass
        except Exception:
            pass
        upside: list[tuple[str, float]] = []
        for sym, px in price_map.items():
            if px <= 0:
                continue
            cands = []
            if sym in pt:
                cands.append(pt[sym] / px - 1.0)
            if sym in dcf:
                cands.append(dcf[sym] / px - 1.0)
            if cands:
                u = max(cands)
                if u >= _UPSIDE_MIN:
                    upside.append((sym, u))
        upside.sort(key=lambda x: x[1], reverse=True)
        for sym, _u in upside[:_UPSIDE_TOP_N]:
            _add(sym, "expected_upside", score_map.get(sym, (None, None))[0],
                 score_map.get(sym, (None, None))[1])
    except Exception as e:
        log.warning("candidate_generator: expected_upside channel failed: %s", e)

    # ── channel 7: haiku_upside (PAID, flag-gated) — Haiku scores the widened
    # candidate pool by 12-month upside/asymmetry and endorses the top names.
    # A re-ranker/prioritiser: bounds Opus spend on the highest-upside subset.
    # Tagged separately so verdict_outcomes can measure it vs expected_upside.
    if SMART_FUNNEL_HAIKU_ENABLED and universe:
        try:
            from .haiku_triage import build_snapshot, triage_symbol
            import anthropic
            client = anthropic.Anthropic(
                api_key=os.getenv("ANTHROPIC_API_KEY", "").strip(), timeout=60.0)
            # Score the current candidate union (bounded), highest screener score first.
            pool = sorted(
                universe.keys(),
                key=lambda s: (universe[s]["score"] or 0.0), reverse=True,
            )[:_HAIKU_MAX_SCORE]
            scored: list[tuple[str, int]] = []
            for sym in pool:
                snap = build_snapshot(sym, conn)
                if not snap:
                    continue
                r = triage_symbol(sym, snap, client=client)
                if r.get("ok") and r.get("triage_score") is not None:
                    scored.append((sym, int(r["triage_score"])))
            scored.sort(key=lambda x: x[1], reverse=True)
            for sym, _s in scored[:_HAIKU_PROMOTE_N]:
                _add(sym, "haiku_upside",
                     score_map.get(sym, (None, None))[0], score_map.get(sym, (None, None))[1])
        except Exception as e:
            log.warning("candidate_generator: haiku_upside channel failed: %s", e)

    # ── Dedup: drop candidates Opus analysed in the last _DEDUP_DAYS UNLESS a
    # material event (price move / earnings / new filing / estimate revision /
    # rating change) warrants a fresh look. Held/demo symbols don't flow through
    # here, so their coverage is unaffected. Display is unaffected too — these
    # names still render from their existing verdict rows.
    exclude: set[str] = set()
    if _DEDUP_DAYS > 0 and universe:
        try:
            recent = {
                (r[0] or "").upper()
                for r in conn.execute(text(
                    "SELECT DISTINCT symbol FROM analyst_research "
                    f"WHERE {read_pref.mv_filter()} AND region = :r "
                    "AND run_ts > now() - make_interval(days => :d)"
                ), {"r": region, "d": _DEDUP_DAYS}).fetchall()
            }
            triggered: set[str] = set()
            try:
                from .reanalysis_triggers import detect_reanalysis_candidates
                cand = detect_reanalysis_candidates(region=region) or {}
                for v in cand.values():
                    if isinstance(v, (list, set, tuple)):
                        triggered |= {str(s).upper() for s in v}
            except Exception as _te:
                log.warning("candidate_generator: trigger detection failed (dedup conservative): %s", _te)
            exclude = recent - triggered
            for s in list(universe.keys()):
                if s in exclude:
                    del universe[s]
            log.info("candidate_generator: dedup dropped %d recently-analysed "
                     "(%d recent, %d had a material trigger)",
                     len(exclude), len(recent), len(recent & triggered))
        except Exception as e:
            log.warning("candidate_generator: dedup failed (skipping): %s", e)

    # ── Rank. When the Sonnet pre-screen has run, rank by its conviction first
    # (so Opus runs on the Sonnet-best); else by cross-channel agreement + score.
    sonnet_rank: dict[str, float] = {}
    try:
        from .sonnet_prescreen import SONNET_PRESCREEN_ENABLED, latest_sonnet_conviction
        if SONNET_PRESCREEN_ENABLED:
            sonnet_rank = latest_sonnet_conviction(region)
    except Exception as e:
        log.warning("candidate_generator: sonnet rank fetch failed: %s", e)
    ranked = sorted(
        universe.items(),
        key=lambda kv: (
            sonnet_rank.get(kv[0], -1.0),
            len(kv[1]["channels"]),
            kv[1]["score"] or 0.0,
        ),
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
        pool = [s for s in score_map.keys() if s not in by_symbol and s not in exclude]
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


_CACHED_SNAPSHOT_MAX_AGE_H = int(os.getenv("SMART_FUNNEL_SNAPSHOT_MAX_AGE_H", "48"))


def get_cached_smart_symbols(conn, region: str = "us") -> list[str]:
    """Cheap read of the latest persisted smart-funnel snapshot symbols.

    The full `get_smart_candidates()` is expensive (universe-wide DB scans +,
    when SMART_FUNNEL_HAIKU_ENABLED, a Haiku triage of up to ~400 symbols). It
    must NOT run on the per-request `get_covered_universe()` path — doing so
    re-triaged the universe on every request, a sustained Haiku-spend leak.
    Instead the scheduler's daily `job_candidate_channels_snapshot` ->
    `record_candidate_channels()` computes it once and persists each selected
    symbol to `candidate_channels` with a shared `surfaced_ts`. This reader
    returns the symbols from the most-recent snapshot (if fresh enough),
    using the caller's existing connection. No LLM, single indexed query.
    Returns [] when no fresh snapshot exists (caller falls back to legacy)."""
    try:
        cut = datetime.now(timezone.utc) - timedelta(hours=_CACHED_SNAPSHOT_MAX_AGE_H)
        rows = conn.execute(text(
            "SELECT symbol FROM candidate_channels "
            "WHERE region = :r AND surfaced_ts = ("
            "  SELECT MAX(surfaced_ts) FROM candidate_channels WHERE region = :r"
            ") AND surfaced_ts >= :cut"
        ), {"r": region, "cut": cut}).fetchall()
        return [str(r[0]).upper() for r in rows if r[0]]
    except Exception as e:
        log.debug("get_cached_smart_symbols failed: %s", e)
        return []


def record_candidate_channels(region: str = "us") -> dict:
    """Compute the smart candidates and persist each symbol's channel tags to
    candidate_channels (shadow snapshot). Runs regardless of SMART_FUNNEL_ENABLED
    so per-channel realized returns can be measured before the gate is flipped.
    The (paid) haiku_upside channel only participates if SMART_FUNNEL_HAIKU_ENABLED.
    Returns counts; never raises."""
    try:
        from ..db import get_engine
        eng = get_engine()
        now = datetime.now(timezone.utc)
        with eng.connect() as conn:
            res = get_smart_candidates(conn, region=region)
            by = res.get("by_symbol") or {}
            written = 0
            for sym, e in by.items():
                conn.execute(text(
                    "INSERT INTO candidate_channels (symbol, region, channels, surfaced_ts) "
                    "VALUES (:s, :r, :c, :t)"
                ), {"s": sym, "r": region, "c": json.dumps(e.get("channels") or []), "t": now})
                written += 1
            conn.commit()
        return {"ok": True, "written": written, "channel_counts": res.get("channel_counts")}
    except Exception as e:
        log.exception("record_candidate_channels failed: %s", e)
        return {"ok": False, "error": str(e)}
