"""Geopolitics engine — Haiku-driven daily extraction of active themes.

Once a day, this engine:
  1. Reads the latest GPR (Caldara-Iacoviello) index from macro_panel
     when present (carries between monthly updates).
  2. Fetches recent top-line macro/geopolitical headlines from
     Finnhub's free news endpoint (already wired in elsewhere).
  3. Runs a single Haiku call (~$0.10) that emits structured JSON:
       {
         "stress_score": int (0..100),
         "active_themes": [{"theme": str, "severity": "low|med|high",
                            "regions": [str]}],
         "regions_in_focus": [str]
       }
  4. Persists the row to `geopolitics_state` (one per asof_date).

Consumers:
  - lead_analyst.build_macro_context_block (LA prompt block)
  - /engines/analyst/catalysts-plus (UI surface)
  - assumptions_researcher._apply_macro_tilt (bear-prob tilt when
    stress is acute)

Safe by design: returns {ok: False, reason: ...} on any error, never
raises. Skips entirely when GEOPOLITICS_ENABLED is off.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import text

from ..core.config import settings

log = logging.getLogger(__name__)


GEOPOLITICS_MODEL = os.getenv("GEOPOLITICS_MODEL", "claude-haiku-4-5")


_SYSTEM_PROMPT = (
    "You are a senior macroeconomist scoring global geopolitical stress for an "
    "institutional investment office. You return ONLY a JSON object — no prose."
)


_SCHEMA_HINT = {
    "type": "object",
    "required": ["stress_score", "active_themes", "regions_in_focus"],
    "properties": {
        "stress_score": {
            "type": "integer",
            "description": "0..100 score of acute geopolitical risk to global markets. 0=benign, 100=extreme.",
        },
        "active_themes": {
            "type": "array",
            "description": "Specific active geopolitical themes (e.g. 'US-China tariff escalation', 'Middle East maritime risk'). Max 5.",
            "items": {
                "type": "object",
                "required": ["theme", "severity"],
                "properties": {
                    "theme": {"type": "string"},
                    "severity": {"type": "string", "enum": ["low", "med", "high"]},
                    "regions": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "regions_in_focus": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
}


def _fetch_top_headlines(max_headlines: int = 20) -> list[dict[str, Any]]:
    """Pull recent macro/world headlines from Finnhub's free general-news
    endpoint. Returns [] on any failure."""
    api_key = getattr(settings, "FINNHUB_API_KEY", None) or os.getenv("FINNHUB_API_KEY")
    if not api_key:
        log.info("geopolitics: no FINNHUB_API_KEY, skipping headline fetch")
        return []
    try:
        resp = httpx.get(
            "https://finnhub.io/api/v1/news",
            params={"category": "general", "token": api_key},
            timeout=15.0,
        )
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, list):
            return []
        out = []
        for item in data[:max_headlines]:
            if not isinstance(item, dict):
                continue
            out.append({
                "headline": item.get("headline") or item.get("title") or "",
                "summary": item.get("summary") or "",
                "source": item.get("source") or "",
                "datetime": item.get("datetime"),
                "url": item.get("url"),
            })
        return out
    except Exception as e:
        log.info("geopolitics: headline fetch failed: %s", e)
        return []


def _build_prompt(headlines: list[dict[str, Any]], gpr_index: float | None) -> str:
    parts = [
        "Score current global geopolitical stress and extract the active themes",
        "driving it. Use a single integer 0..100 for the headline score, and list",
        "up to 5 specific themes (NOT generic phrases like 'global tension' — be",
        "specific: 'US-China semiconductor export controls', 'Russian energy",
        "infrastructure attacks', etc.). For each theme, set severity (low/med/",
        "high) and list affected regions.",
    ]
    if gpr_index is not None:
        parts.append("")
        parts.append(
            f"Caldara-Iacoviello Geopolitical Risk Index (monthly): {gpr_index:.1f}. "
            "Higher = more risk. Long-run mean ~80, 95th percentile ~150."
        )
    if headlines:
        parts.append("")
        parts.append("Recent macro/geopolitical headlines (top 20):")
        for i, h in enumerate(headlines, 1):
            line = f"{i}. {h.get('headline', '')}"
            if h.get("source"):
                line += f" [{h['source']}]"
            parts.append(line)
    parts.append("")
    parts.append("Return JSON matching the schema. No prose, no markdown.")
    return "\n".join(parts)


def _normalize_response(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    try:
        stress = int(raw.get("stress_score") or 0)
        stress = max(0, min(100, stress))
    except Exception:
        return None
    themes = raw.get("active_themes") or []
    if not isinstance(themes, list):
        themes = []
    normalized_themes: list[dict[str, Any]] = []
    for t in themes[:5]:
        if isinstance(t, dict) and t.get("theme"):
            normalized_themes.append({
                "theme": str(t["theme"])[:200],
                "severity": (t.get("severity") or "med")[:20],
                "regions": list(t.get("regions") or [])[:5],
            })
    regions = raw.get("regions_in_focus") or []
    if not isinstance(regions, list):
        regions = []
    return {
        "stress_score": stress,
        "active_themes": normalized_themes,
        "regions_in_focus": [str(r)[:60] for r in regions[:8]],
    }


def refresh_geopolitics() -> dict:
    """Daily entry point. Reads GPR + top headlines, runs Haiku, persists.
    Never raises."""
    if not getattr(settings, "GEOPOLITICS_ENABLED", True):
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        from ..db import get_engine
        from .macro_panel import get_signal
        eng = get_engine()

        gpr = None
        try:
            with eng.connect() as conn:
                gpr = get_signal("gpr_index", conn)
        except Exception:
            pass

        headlines = _fetch_top_headlines()

        prompt = _build_prompt(headlines, gpr)
        try:
            from ..integrations.openai_llm import complete_json
            raw = complete_json(
                "geopolitics",
                system=_SYSTEM_PROMPT,
                user=prompt,
                schema_hint=_SCHEMA_HINT,
                model=GEOPOLITICS_MODEL,
            )
        except Exception as e:
            log.warning("geopolitics: LLM call failed: %s", e)
            return {"ok": False, "reason": f"llm_error:{e}"}

        normalized = _normalize_response(raw)
        if not normalized:
            return {"ok": False, "reason": "invalid_response_schema"}

        asof = date.today().isoformat()
        with eng.connect() as conn:
            is_pg = conn.engine.dialect.name != "sqlite"
            params = {
                "asof": asof,
                "ss": int(normalized["stress_score"]),
                "gpr": float(gpr) if gpr is not None else None,
                "themes": json.dumps(normalized["active_themes"]),
                "raw": json.dumps(headlines[:20]),
                "mv": GEOPOLITICS_MODEL,
            }
            if is_pg:
                conn.execute(text("""
                    INSERT INTO geopolitics_state
                      (asof_date, stress_score, gpr_index, active_themes, raw_headlines, model_version)
                    VALUES (:asof, :ss, :gpr, CAST(:themes AS jsonb), CAST(:raw AS jsonb), :mv)
                    ON CONFLICT (asof_date)
                    DO UPDATE SET
                      stress_score  = EXCLUDED.stress_score,
                      gpr_index     = EXCLUDED.gpr_index,
                      active_themes = EXCLUDED.active_themes,
                      raw_headlines = EXCLUDED.raw_headlines,
                      model_version = EXCLUDED.model_version,
                      generated_at  = now()
                """), params)
            else:
                conn.execute(text("""
                    INSERT INTO geopolitics_state
                      (asof_date, stress_score, gpr_index, active_themes, raw_headlines, model_version)
                    VALUES (:asof, :ss, :gpr, :themes, :raw, :mv)
                    ON CONFLICT(asof_date)
                    DO UPDATE SET
                      stress_score  = excluded.stress_score,
                      gpr_index     = excluded.gpr_index,
                      active_themes = excluded.active_themes,
                      raw_headlines = excluded.raw_headlines,
                      model_version = excluded.model_version
                """), params)
            try:
                conn.commit()
            except Exception:
                pass
        log.info(
            "geopolitics: stress=%d themes=%d",
            normalized["stress_score"],
            len(normalized["active_themes"]),
        )
        return {"ok": True, "stress_score": normalized["stress_score"], "n_themes": len(normalized["active_themes"])}
    except Exception as e:
        log.exception("geopolitics: refresh failed: %s", e)
        return {"ok": False, "reason": str(e)}


def get_market_headlines(limit: int = 18) -> list[dict[str, Any]]:
    """Recent macro/market headlines (the Finnhub 'general' feed) for the daily
    brief's top-market-news pick. Prefers today's stored row (refreshed by the
    geopolitics job); falls back to a live fetch. Returns
    [{headline, source, url, datetime}]. Never raises."""
    try:
        from ..db import get_engine
        with get_engine().connect() as conn:
            row = conn.execute(text(
                "SELECT raw_headlines FROM geopolitics_state ORDER BY asof_date DESC LIMIT 1"
            )).fetchone()
        hl = row[0] if row else None
        if isinstance(hl, str):
            hl = json.loads(hl)
        if isinstance(hl, list) and hl:
            out = [h for h in hl if isinstance(h, dict) and h.get("headline")]
            if out:
                return out[:limit]
    except Exception as e:
        log.debug("get_market_headlines: stored read failed: %s", e)
    try:
        return _fetch_top_headlines(max_headlines=limit)
    except Exception:
        return []


def get_latest_geopolitics(conn=None) -> dict | None:
    """Read the latest geopolitics state. Returns None on empty/error."""
    owns_conn = conn is None
    if owns_conn:
        try:
            from ..db import get_engine
            conn = get_engine().connect()
        except Exception:
            return None
    try:
        row = conn.execute(text("""
            SELECT asof_date, stress_score, gpr_index, active_themes, regions_in_focus
            FROM geopolitics_state
            ORDER BY asof_date DESC
            LIMIT 1
        """)).fetchone() if False else conn.execute(text("""
            SELECT asof_date, stress_score, gpr_index, active_themes
            FROM geopolitics_state
            ORDER BY asof_date DESC
            LIMIT 1
        """)).fetchone()
        if not row:
            return None
        themes = row[3]
        if isinstance(themes, str):
            try:
                themes = json.loads(themes)
            except Exception:
                themes = []
        return {
            "asof_date": row[0],
            "stress_score": int(row[1]) if row[1] is not None else None,
            "gpr_index": float(row[2]) if row[2] is not None else None,
            "active_themes": themes or [],
        }
    except Exception as e:
        log.debug("get_latest_geopolitics failed: %s", e)
        return None
    finally:
        if owns_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
