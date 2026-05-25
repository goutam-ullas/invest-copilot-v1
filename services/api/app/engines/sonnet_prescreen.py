from __future__ import annotations

"""
Sonnet pre-screen — the mid-tier of the funnel.

Runs the FULL Lead Analyst pipeline on Sonnet (≈$0.44/symbol, ~5x cheaper
than Opus) over the Haiku-narrowed candidate pool, producing real verdicts
(view + conviction + targets), and persists them under a DISTINCT
model_version (`lead_analyst:sonnet:v1`) so they:
  - never leak into production reads (which filter `lead_analyst:v1`),
  - are still tracked by verdict_outcomes for the Sonnet-vs-Opus bake-off,
  - rank the candidates by conviction so Opus runs on the Sonnet-best top-N.

A/B on 5 names (this session) confirmed: 5/5 complete on Sonnet, ~$0.44/sym,
3/5 view agreement with Opus — a usable, cheaper real-verdict ranker, noisier
than Opus, so Opus still confirms the top picks.

Throughput reality: each run is ~5 min, so a worker covers ~20/run within the
120-min guard; SONNET_PRESCREEN_MAX_PER_RUN bounds it and successive runs
accumulate. Flag-gated (default OFF). Returns {"ok": bool, ...}; never raises.
"""

import logging
import os
import time
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

SONNET_PRESCREEN_ENABLED = os.getenv("SONNET_PRESCREEN_ENABLED", "0").lower() in ("1", "true", "yes")
SONNET_MODEL = os.getenv("SONNET_PRESCREEN_MODEL", "claude-sonnet-4-20250514")
SONNET_MODEL_VERSION = "lead_analyst:sonnet:v1"
_MAX_PER_RUN = int(os.getenv("SONNET_PRESCREEN_MAX_PER_RUN", "20"))
_DEDUP_DAYS = int(os.getenv("SONNET_PRESCREEN_DEDUP_DAYS", "30"))


def run_sonnet_prescreen(symbols: list[str], region: str = "us") -> dict:
    """Run Sonnet full-LA over `symbols` (capped at _MAX_PER_RUN), persisting
    each verdict under SONNET_MODEL_VERSION. Skips names already Sonnet-screened
    within _DEDUP_DAYS. Returns {ok, processed, ranked:[{symbol,view,conviction}]}."""
    if not SONNET_PRESCREEN_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    if not symbols:
        return {"ok": True, "processed": 0, "ranked": []}

    from .lead_analyst import run_lead_analyst, persist_verdict
    # Reuse the batch's rich-briefing builder + catalyst/track helpers.
    try:
        from scripts.run_lead_analyst_batch import _build_rich_briefing
    except Exception:
        import importlib.util
        _p = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                          "scripts", "run_lead_analyst_batch.py")
        _spec = importlib.util.spec_from_file_location("_rlab", _p)
        _m = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(_m)
        _build_rich_briefing = _m._build_rich_briefing

    eng = get_engine()
    # Drop names Sonnet already screened recently.
    try:
        with eng.connect() as conn:
            recent = {
                (r[0] or "").upper()
                for r in conn.execute(text(
                    "SELECT DISTINCT symbol FROM analyst_research "
                    "WHERE model_version = :mv AND region = :r "
                    "AND run_ts > now() - make_interval(days => :d)"
                ), {"mv": SONNET_MODEL_VERSION, "r": region, "d": _DEDUP_DAYS}).fetchall()
            }
        todo = [s.upper() for s in symbols if s.upper() not in recent][:_MAX_PER_RUN]
    except Exception:
        todo = [s.upper() for s in symbols][:_MAX_PER_RUN]

    ranked: list[dict] = []
    processed = 0
    deadline = time.time() + int(os.getenv("SONNET_PRESCREEN_TIMEOUT_S", "6600"))  # ~110m guard
    for sym in todo:
        if time.time() > deadline:
            log.warning("sonnet_prescreen: time guard hit, stopping at %d", processed)
            break
        try:
            with eng.connect() as conn:
                sr = conn.execute(text(
                    "SELECT sector, price, market_cap FROM screen_results "
                    "WHERE symbol=:s ORDER BY run_ts DESC LIMIT 1"), {"s": sym}).fetchone()
                sector = sr[0] if sr else None
                price = float(sr[1]) if sr and sr[1] else None
                mcap = float(sr[2]) if sr and sr[2] else None
                briefing = _build_rich_briefing(sym, sector, price, mcap, conn)
                upc = trk = None
                try:
                    from .quant_briefing import (get_upcoming_catalysts as _u,
                                                 get_guidance_track_record as _t)
                    upc = _u(sym, conn, limit=4)
                    trk = _t(sym, conn, lookback_quarters=8)
                except Exception:
                    pass
            v = run_lead_analyst(
                symbol=sym, quant_briefing_text=briefing,
                evidence_context="No filing evidence available.",
                sector=sector, price=price, market_cap=mcap,
                upcoming_catalysts=upc, guidance_track_record=trk,
                model_override=SONNET_MODEL,
            )
            if v.get("error"):
                log.warning("sonnet_prescreen(%s) error: %s", sym, v.get("error"))
                continue
            persist_verdict(sym, v, sector=sector, price=price, region=region,
                            model_version=SONNET_MODEL_VERSION)
            processed += 1
            ranked.append({
                "symbol": sym, "view": v.get("view"),
                "conviction": v.get("conviction_score"),
                "target_base": v.get("target_base"),
            })
        except Exception as e:
            log.exception("sonnet_prescreen(%s) failed: %s", sym, e)

    # Rank by conviction (directional weight: POSITIVE high → top).
    _vw = {"POSITIVE": 2, "NEUTRAL": 1, "NEGATIVE": 0}
    ranked.sort(key=lambda r: (_vw.get(r["view"], 1), r["conviction"] or 0), reverse=True)
    return {"ok": True, "processed": processed, "ranked": ranked}


def latest_sonnet_conviction(region: str = "us") -> dict[str, float]:
    """Map {symbol: conviction} from the latest Sonnet pre-screen verdicts —
    used by the funnel to rank candidates so Opus runs on the Sonnet-best."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT DISTINCT ON (symbol) symbol, view, conviction "
                "FROM analyst_research WHERE model_version = :mv AND region = :r "
                "ORDER BY symbol, run_ts DESC"
            ), {"mv": SONNET_MODEL_VERSION, "r": region}).fetchall()
        _vw = {"POSITIVE": 200, "NEUTRAL": 100, "NEGATIVE": 0}
        # blended rank score: directional bucket + conviction
        return {(r[0] or "").upper(): _vw.get(r[1], 100) + float(r[2] or 0) for r in rows}
    except Exception as e:
        log.warning("latest_sonnet_conviction failed: %s", e)
        return {}
