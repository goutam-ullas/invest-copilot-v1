from __future__ import annotations

"""
Alt-demand engine (Phase 3 — INDEPENDENT mosaic data).

A real-world demand/attention nowcast independent of company guidance:
Wikipedia pageview trend (broad brand attention) + GitHub activity (software
dev-mindshare). Deterministic (no LLM), cached in `alt_demand_signals` by a
weekly job; the Lead Analyst reads the cached row.

Default OFF (ALT_DEMAND_ENABLED) until coverage/quality is validated.
Returns {"ok": bool} / dict | None; never raises.
"""

import json
import logging
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

ALT_DEMAND_ENABLED = os.getenv("ALT_DEMAND_ENABLED", "0").lower() in ("1", "true", "yes")
_SOFTWARE_SECTORS = ("technology", "information technology", "software", "communication")


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def compute_alt_demand_signal(symbol: str, company_name: str | None, sector: str | None) -> dict | None:
    """Core: resolve entity → Wikipedia pageviews (broad) + GitHub activity
    (software). No DB write. None when nothing resolves."""
    from .entity_resolution import resolve
    ent = resolve(symbol, company_name=company_name)
    if not ent:
        return None
    out: dict[str, Any] = {"symbol": symbol, "sources": []}

    try:
        from ..integrations.web_signals import fetch_wikipedia_pageviews
        wiki = fetch_wikipedia_pageviews(ent.get("wikipedia_title") or "")
        if wiki:
            out["wiki_pageviews_90d"] = wiki.get("wiki_pageviews_90d")
            out["wiki_pageview_trend_90d"] = wiki.get("wiki_pageview_trend_90d")
            out["sources"].append("wikipedia")
    except Exception as e:
        log.debug("alt_demand wiki(%s) failed: %s", symbol, e)

    sec = (sector or "").lower()
    gh_org = ent.get("github_org")
    if gh_org and any(k in sec for k in _SOFTWARE_SECTORS):
        try:
            from ..integrations.web_signals import fetch_github_activity
            gh = fetch_github_activity(gh_org)
            if gh:
                out["github_activity_trend_90d"] = gh.get("github_activity_trend_90d")
                out["sources"].append("github")
        except Exception as e:
            log.debug("alt_demand github(%s) failed: %s", symbol, e)

    if not out["sources"]:
        return None
    out["note"] = _note(out)
    return out


def _note(s: dict) -> str:
    bits: list[str] = []
    t = s.get("wiki_pageview_trend_90d")
    if t is not None:
        direction = "accelerating" if t > 0.05 else "decelerating" if t < -0.05 else "flat"
        bits.append(f"Wikipedia attention {direction} ({t:+.0%} vs prior 90d)")
    gh = s.get("github_activity_trend_90d")
    if gh is not None:
        bits.append(f"GitHub dev activity intensity {gh:.0%}")
    return "; ".join(bits) if bits else "no material alt-demand signal"


def run_alt_demand_engine(profiles: list[dict], region: str = "us") -> dict:
    """Batch refresh. `profiles`: list of {symbol, company_name, sector}."""
    if not ALT_DEMAND_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    written = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for p in profiles or []:
                sym = (p.get("symbol") or "").strip().upper()
                if not sym:
                    continue
                sig = compute_alt_demand_signal(sym, p.get("company_name"), p.get("sector"))
                if not sig:
                    continue
                conn.execute(text("""
                    INSERT INTO alt_demand_signals
                      (symbol, region, wiki_pageviews_90d, wiki_pageview_trend_90d,
                       github_activity_trend_90d, note, sources, run_ts)
                    VALUES (:s, :r, :wv, :wt, :gh, :note, :src, :ts)
                """), {
                    "s": sym, "r": region,
                    "wv": sig.get("wiki_pageviews_90d"),
                    "wt": sig.get("wiki_pageview_trend_90d"),
                    "gh": sig.get("github_activity_trend_90d"),
                    "note": sig.get("note"),
                    "src": json.dumps(sig.get("sources") or []),
                    "ts": _now_iso(),
                })
                written += 1
            conn.commit()
        return {"ok": True, "written": written}
    except Exception as e:
        log.exception("run_alt_demand_engine failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_alt_demand_signal(symbol: str, region: str = "us") -> dict | None:
    """Read the latest cached alt-demand signal for the briefing. None-safe."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT * FROM alt_demand_signals WHERE symbol = :s AND region = :r "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol.upper(), "r": region}).fetchone()
        if not row:
            return None
        m = dict(row._mapping)
        return {
            "wiki_pageview_trend_90d": m.get("wiki_pageview_trend_90d"),
            "github_activity_trend_90d": m.get("github_activity_trend_90d"),
            "note": m.get("note"),
        }
    except Exception as e:
        log.warning("fetch_alt_demand_signal(%s) failed: %s", symbol, e)
        return None
