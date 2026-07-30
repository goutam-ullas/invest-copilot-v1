"""Thematic cascade engine (Phase 5 of the top-down stack).

Two Sonnet calls per quarter:
  1. `identify_active_themes()` — given the latest macro_outlook +
     industry_outlook + sector_strategy, name 8-15 themes with their
     maturity, time horizon, and source citations.
  2. `trace_cascade(theme)` — for each named theme, emit a list of
     (industry, hop_distance, direction, magnitude, rationale) edges.

Persists to `theme_cascade` (theme metadata) and
`theme_industry_impact` (edges). Both tables keyed by `as_of_date`
+ theme_slug; edges add hop_distance + industry to the PK.

Disabled by default; activate with `THEME_CASCADE_ENABLED=1`.
Hard cost ceiling via `THEME_CASCADE_QUARTERLY_BUDGET_USD=$60`.

Theme persistence policy (per master plan): re-derive each quarter
in v1; revisit after 2 quarters of data.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..core.config import settings

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

THEME_CASCADE_ENABLED = os.getenv("THEME_CASCADE_ENABLED", "0").lower() in (
    "1", "true", "yes",
)
# Falls through to settings rather than re-declaring a default: a local literal
# shadows config.py silently, so the config default could be upgraded while this
# module stayed a generation behind with nothing reporting it.
THEME_CASCADE_MODEL = os.getenv("THEME_CASCADE_MODEL") or settings.THEME_CASCADE_MODEL
THEME_CASCADE_QUARTERLY_BUDGET_USD = float(
    os.getenv("THEME_CASCADE_QUARTERLY_BUDGET_USD", "60")
)
THEME_CASCADE_MAX_THEMES = int(os.getenv("THEME_CASCADE_MAX_THEMES", "15"))
THEME_CASCADE_CACHE_ENABLED = os.getenv(
    "THEME_CASCADE_CACHE_ENABLED", "1"
).lower() in ("1", "true", "yes")

# Sonnet 4.6 pricing per 1M tokens (USD).
_PRICE_INPUT = 3.00
_PRICE_OUTPUT = 15.00
_PRICE_CACHE_READ = 0.30
_PRICE_CACHE_CREATE = 3.75


# ---------------------------------------------------------------------------
# Validation enums
# ---------------------------------------------------------------------------

_VALID_MATURITIES = {"emerging", "accelerating", "mature", "decelerating"}
_VALID_DIRECTIONS = {"positive", "negative", "neutral"}


# ---------------------------------------------------------------------------
# Stage 1 — identify_active_themes
# ---------------------------------------------------------------------------

_IDENTIFY_SYSTEM_PROMPT = """You are a senior thematic strategist.

Given a snapshot of the current macro environment and the universe of
top-down industry views, name the 8-15 most material cross-sector
investment themes ACTIVE TODAY. Each theme should:

  - cut across at least 2 industries
  - have a named, quotable trigger (not vague "AI")
  - carry a maturity stage (emerging / accelerating / mature / decelerating)
  - have a time horizon in months (3-36)

Examples of well-formed themes:
  - "Generative AI infrastructure capex" (accelerating, 24mo)
  - "GLP-1 obesity TAM expansion" (accelerating, 18mo)
  - "Reshoring + CHIPS Act buildout" (mature, 30mo)
  - "Western de-dollarization hedge demand" (emerging, 36mo)

Avoid:
  - Generic single-word themes ("AI", "ESG")
  - Themes with no concrete trigger
  - Macro indicators dressed as themes
  - Themes that merely restate a widely-held narrative (no edge)

PRIORITIZE themes that connect to industries the snapshot flags with a
`variant` claim (a forward-demand read that DIVERGES from where the Street is
positioned) or an extreme `demand_supply_balance`. Those are where the
cross-sector value chain is MISPRICED — the only place a theme earns its keep.
A theme everyone already agrees on has no tradeable cross-sector edge.

Output via the `submit_theme_identification` tool — strict JSON shape.
"""


_IDENTIFY_TOOL = {
    "name": "submit_theme_identification",
    "description": "Submit the list of active cross-sector themes.",
    "input_schema": {
        "type": "object",
        "properties": {
            "themes": {
                "type": "array",
                "minItems": 4,
                "maxItems": 20,
                "items": {
                    "type": "object",
                    "properties": {
                        "theme_name": {"type": "string", "minLength": 4, "maxLength": 80},
                        "description": {"type": "string", "minLength": 30, "maxLength": 600},
                        "maturity": {
                            "type": "string",
                            "enum": ["emerging", "accelerating", "mature", "decelerating"],
                        },
                        "time_horizon_months": {"type": "integer", "minimum": 3, "maximum": 36},
                        "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                    },
                    "required": [
                        "theme_name", "description", "maturity",
                        "time_horizon_months", "confidence",
                    ],
                },
            },
        },
        "required": ["themes"],
    },
}


# ---------------------------------------------------------------------------
# Stage 2 — trace_cascade
# ---------------------------------------------------------------------------

_TRACE_SYSTEM_PROMPT = """You are a senior thematic strategist.

For ONE named theme, trace its impact across the GICS industry graph.
Emit a list of (industry, hop_distance, direction, magnitude, rationale)
edges via the `submit_theme_cascade` tool.

  - hop_distance ∈ [1, 3]:
    1 = direct exposure (e.g. semis benefit DIRECTLY from AI capex)
    2 = first-order downstream / supplier (e.g. data-center utilities)
    3 = second-order ripple (e.g. real estate near data centers)
  - direction ∈ {positive, negative, neutral}
  - magnitude ∈ [0.0, 1.0] — your conviction in the impact size
  - rationale: MUST state the CAUSAL MECHANISM as an explicit chain
    (e.g. "AI capex → data-center power demand → utilities revenue +
    grid-equipment orders"), NOT a label or restated theme name. If you
    cannot articulate the causal link, drop the edge.

Be thorough — surface non-obvious edges as well as the obvious ones.
Industries should be canonical GICS industry-group names (e.g.
"Semiconductors & Semiconductor Equipment", "Utilities").
Cap output at 12 edges; rank by magnitude.
"""


_TRACE_TOOL = {
    "name": "submit_theme_cascade",
    "description": "Submit the industry-impact edges for one theme.",
    "input_schema": {
        "type": "object",
        "properties": {
            "edges": {
                "type": "array",
                "minItems": 1,
                "maxItems": 12,
                "items": {
                    "type": "object",
                    "properties": {
                        "industry": {"type": "string", "minLength": 3, "maxLength": 100},
                        "hop_distance": {"type": "integer", "minimum": 1, "maximum": 3},
                        "direction": {"type": "string", "enum": ["positive", "negative", "neutral"]},
                        "magnitude": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                        "rationale": {"type": "string", "minLength": 20, "maxLength": 400},
                    },
                    "required": [
                        "industry", "hop_distance", "direction",
                        "magnitude", "rationale",
                    ],
                },
            },
        },
        "required": ["edges"],
    },
}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _validate_themes(themes_raw: Any) -> tuple[list[dict] | None, str | None]:
    if not isinstance(themes_raw, list):
        return None, "themes_not_list"
    if not (4 <= len(themes_raw) <= 20):
        return None, f"themes_count_out_of_range:{len(themes_raw)}"
    cleaned: list[dict] = []
    for i, t in enumerate(themes_raw):
        if not isinstance(t, dict):
            return None, f"theme_{i}_not_dict"
        name = (t.get("theme_name") or "").strip()
        if len(name) < 4:
            return None, f"theme_{i}_name_too_short"
        desc = (t.get("description") or "").strip()
        if len(desc) < 30:
            return None, f"theme_{i}_description_too_short"
        mat = (t.get("maturity") or "").strip().lower()
        if mat not in _VALID_MATURITIES:
            return None, f"theme_{i}_maturity_invalid:{mat}"
        try:
            horizon = int(t.get("time_horizon_months"))
        except (TypeError, ValueError):
            return None, f"theme_{i}_horizon_not_int"
        if not (3 <= horizon <= 36):
            return None, f"theme_{i}_horizon_out_of_range:{horizon}"
        try:
            conf = float(t.get("confidence"))
        except (TypeError, ValueError):
            return None, f"theme_{i}_confidence_not_numeric"
        if math.isnan(conf) or math.isinf(conf) or not (0.0 <= conf <= 1.0):
            return None, f"theme_{i}_confidence_out_of_range:{conf}"
        cleaned.append({
            "theme_name": name,
            "description": desc,
            "maturity": mat,
            "time_horizon_months": horizon,
            "confidence": conf,
        })
    return cleaned, None


def _validate_edges(edges_raw: Any) -> tuple[list[dict] | None, str | None]:
    if not isinstance(edges_raw, list):
        return None, "edges_not_list"
    if not (1 <= len(edges_raw) <= 12):
        return None, f"edges_count_out_of_range:{len(edges_raw)}"
    cleaned: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for i, e in enumerate(edges_raw):
        if not isinstance(e, dict):
            return None, f"edge_{i}_not_dict"
        ind = (e.get("industry") or "").strip()
        if len(ind) < 3:
            return None, f"edge_{i}_industry_invalid"
        try:
            hop = int(e.get("hop_distance"))
        except (TypeError, ValueError):
            return None, f"edge_{i}_hop_distance_not_int"
        if not (1 <= hop <= 3):
            return None, f"edge_{i}_hop_distance_out_of_range:{hop}"
        # Dedupe by (industry, hop_distance) — same industry can recur
        # at different hops only.
        key = (ind.lower(), hop)
        if key in seen:
            return None, f"edge_{i}_duplicate:({ind}, hop={hop})"
        seen.add(key)
        direction = (e.get("direction") or "").strip().lower()
        if direction not in _VALID_DIRECTIONS:
            return None, f"edge_{i}_direction_invalid:{direction}"
        try:
            mag = float(e.get("magnitude"))
        except (TypeError, ValueError):
            return None, f"edge_{i}_magnitude_not_numeric"
        if math.isnan(mag) or math.isinf(mag) or not (0.0 <= mag <= 1.0):
            return None, f"edge_{i}_magnitude_out_of_range:{mag}"
        rationale = (e.get("rationale") or "").strip()
        if len(rationale) < 20:
            return None, f"edge_{i}_rationale_too_short"
        cleaned.append({
            "industry": ind,
            "hop_distance": hop,
            "direction": direction,
            "magnitude": mag,
            "rationale": rationale,
        })
    return cleaned, None


# ---------------------------------------------------------------------------
# Slug helper
# ---------------------------------------------------------------------------

def _slugify(name: str) -> str:
    """Generate a stable lowercase slug from a theme name."""
    s = name.lower().strip()
    s = re.sub(r"[^a-z0-9]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s[:80] or "theme"


# ---------------------------------------------------------------------------
# Sonnet calls
# ---------------------------------------------------------------------------

def _build_identification_user_message(snapshot: dict[str, Any]) -> str:
    """Render the macro/industry/sector inputs for the identification call."""
    return (
        "Identify the 8-15 most material active cross-sector themes given:\n\n"
        f"Snapshot (JSON):\n{json.dumps(snapshot, default=str)}\n"
    )


def identify_active_themes(
    snapshot: dict[str, Any],
    *,
    model: str | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """Sonnet call. Returns themes list + cost telemetry. Never raises."""
    use_model = model or THEME_CASCADE_MODEL

    if client is None:
        try:
            import anthropic
        except Exception as e:
            return {"ok": False, "reason": f"anthropic_sdk_missing:{e}",
                    "cost_usd": 0.0, "raw_usage": {}}
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            return {"ok": False, "reason": "anthropic_api_key_missing",
                    "cost_usd": 0.0, "raw_usage": {}}
        try:
            client = anthropic.Anthropic(api_key=api_key, timeout=120.0)
        except Exception as e:
            return {"ok": False, "reason": f"anthropic_client_init:{e}",
                    "cost_usd": 0.0, "raw_usage": {}}

    user_msg = _build_identification_user_message(snapshot)
    if THEME_CASCADE_CACHE_ENABLED:
        system_arg: Any = [
            {"type": "text", "text": _IDENTIFY_SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}
        ]
        tool_arg = dict(_IDENTIFY_TOOL)
        tool_arg["cache_control"] = {"type": "ephemeral"}
        tools_arg = [tool_arg]
    else:
        system_arg = _IDENTIFY_SYSTEM_PROMPT
        tools_arg = [_IDENTIFY_TOOL]

    try:
        response = client.messages.create(
            model=use_model,
            max_tokens=3000,
            system=system_arg,
            tools=tools_arg,
            tool_choice={"type": "tool", "name": "submit_theme_identification"},
            messages=[{"role": "user", "content": user_msg}],
        )
    except Exception as e:
        log.warning("theme_cascade identify api error: %s", e)
        return {"ok": False, "reason": f"api_error:{e}", "cost_usd": 0.0, "raw_usage": {}}

    raw: dict[str, Any] = {}
    for block in getattr(response, "content", []) or []:
        if getattr(block, "type", "") == "tool_use":
            raw = dict(getattr(block, "input", {}) or {})
            break

    cost_usd, raw_usage = _harvest_cost(response)

    cleaned, err = _validate_themes(raw.get("themes"))
    if cleaned is None:
        log.warning("theme_cascade identify schema invalid: %s", err)
        return {"ok": False, "reason": f"schema_invalid:{err}",
                "cost_usd": cost_usd, "raw_usage": raw_usage}

    return {
        "ok": True, "themes": cleaned,
        "cost_usd": cost_usd, "raw_usage": raw_usage,
    }


def _build_trace_user_message(theme: dict[str, Any], snapshot: dict[str, Any]) -> str:
    return (
        f"Trace the industry-cascade impact of: {theme['theme_name']}\n\n"
        f"Theme description: {theme.get('description')}\n"
        f"Maturity: {theme.get('maturity')}; horizon: {theme.get('time_horizon_months')}mo\n\n"
        f"Industry universe + macro context (JSON):\n"
        f"{json.dumps(snapshot, default=str)}"
    )


def trace_cascade(
    theme: dict[str, Any],
    snapshot: dict[str, Any],
    *,
    model: str | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """Sonnet call for a single theme. Returns edges + cost telemetry."""
    use_model = model or THEME_CASCADE_MODEL

    if client is None:
        try:
            import anthropic
        except Exception as e:
            return {"ok": False, "reason": f"anthropic_sdk_missing:{e}",
                    "cost_usd": 0.0, "raw_usage": {}}
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            return {"ok": False, "reason": "anthropic_api_key_missing",
                    "cost_usd": 0.0, "raw_usage": {}}
        try:
            client = anthropic.Anthropic(api_key=api_key, timeout=120.0)
        except Exception as e:
            return {"ok": False, "reason": f"anthropic_client_init:{e}",
                    "cost_usd": 0.0, "raw_usage": {}}

    user_msg = _build_trace_user_message(theme, snapshot)
    if THEME_CASCADE_CACHE_ENABLED:
        system_arg: Any = [
            {"type": "text", "text": _TRACE_SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}
        ]
        tool_arg = dict(_TRACE_TOOL)
        tool_arg["cache_control"] = {"type": "ephemeral"}
        tools_arg = [tool_arg]
    else:
        system_arg = _TRACE_SYSTEM_PROMPT
        tools_arg = [_TRACE_TOOL]

    try:
        response = client.messages.create(
            model=use_model,
            max_tokens=2000,
            system=system_arg,
            tools=tools_arg,
            tool_choice={"type": "tool", "name": "submit_theme_cascade"},
            messages=[{"role": "user", "content": user_msg}],
        )
    except Exception as e:
        log.warning("theme_cascade trace %s api error: %s", theme.get("theme_name"), e)
        return {"ok": False, "reason": f"api_error:{e}", "cost_usd": 0.0, "raw_usage": {}}

    raw: dict[str, Any] = {}
    for block in getattr(response, "content", []) or []:
        if getattr(block, "type", "") == "tool_use":
            raw = dict(getattr(block, "input", {}) or {})
            break

    cost_usd, raw_usage = _harvest_cost(response)

    cleaned, err = _validate_edges(raw.get("edges"))
    if cleaned is None:
        log.warning("theme_cascade trace %s schema invalid: %s",
                    theme.get("theme_name"), err)
        return {"ok": False, "reason": f"schema_invalid:{err}",
                "cost_usd": cost_usd, "raw_usage": raw_usage}

    return {
        "ok": True, "edges": cleaned,
        "cost_usd": cost_usd, "raw_usage": raw_usage,
    }


def _harvest_cost(response: Any) -> tuple[float, dict[str, int]]:
    usage_obj = getattr(response, "usage", None)
    in_t = int(getattr(usage_obj, "input_tokens", 0) or 0)
    out_t = int(getattr(usage_obj, "output_tokens", 0) or 0)
    cr_t = int(getattr(usage_obj, "cache_read_input_tokens", 0) or 0)
    cc_t = int(getattr(usage_obj, "cache_creation_input_tokens", 0) or 0)
    cost_usd = (
        in_t * _PRICE_INPUT + out_t * _PRICE_OUTPUT
        + cr_t * _PRICE_CACHE_READ + cc_t * _PRICE_CACHE_CREATE
    ) / 1_000_000.0
    return cost_usd, {
        "input_tokens": in_t, "output_tokens": out_t,
        "cache_read_input_tokens": cr_t, "cache_creation_input_tokens": cc_t,
    }


# ---------------------------------------------------------------------------
# Snapshot loader
# ---------------------------------------------------------------------------

def _load_snapshot(conn) -> dict[str, Any]:
    """Pack the latest macro / industry / sector context for the LLM."""
    snap: dict[str, Any] = {"macro": {}, "industries": [], "sectors": []}

    # Defensive: clear any pre-aborted tx state so each sub-query can run.
    try:
        conn.rollback()
    except Exception:
        pass

    try:
        with conn.begin_nested():
            mrows = conn.execute(text("""
                SELECT indicator, horizon, value, central_tendency_low, central_tendency_high,
                       source, as_of_date
                FROM macro_outlook
                ORDER BY as_of_date DESC
                LIMIT 100
            """)).fetchall()
            seen: set[tuple[str, str]] = set()
            for r in mrows:
                key = (r[0], r[1])
                if key in seen:
                    continue
                seen.add(key)
                snap["macro"][f"{r[0]}_{r[1]}"] = {
                    "value": float(r[2]) if r[2] is not None else None,
                    "low": float(r[3]) if r[3] is not None else None,
                    "high": float(r[4]) if r[4] is not None else None,
                    "source": r[5], "as_of_date": r[6],
                }
    except Exception as e:
        log.debug("theme_cascade snapshot macro: %s", e)

    try:
        with conn.begin_nested():
            irows = conn.execute(text("""
                SELECT io.industry, io.demand_growth_3y, io.cycle_position,
                       io.regulatory_pressure, io.confidence_score,
                       io.demand_supply_balance, io.variant_vs_consensus_json
                FROM industry_outlook io
                JOIN (
                  SELECT industry, MAX(as_of_date) AS max_dt
                  FROM industry_outlook
                  GROUP BY industry
                ) latest ON latest.industry = io.industry AND latest.max_dt = io.as_of_date
            """)).fetchall()

            def _variant_claim(raw):
                # Phase 2: surface the industry's variant-vs-consensus claim
                # so identification can anchor themes on mispriced forward demand.
                try:
                    vc = json.loads(raw) if isinstance(raw, str) else (raw or {})
                except Exception:
                    vc = {}
                if isinstance(vc, dict) and vc.get("has_variant") and vc.get("claim"):
                    return vc.get("claim")
                return None

            snap["industries"] = [
                {
                    "industry": r[0],
                    "demand_growth_3y": float(r[1]) if r[1] is not None else None,
                    "cycle_position": r[2],
                    "regulatory_pressure": r[3],
                    "confidence_score": float(r[4]) if r[4] is not None else None,
                    "demand_supply_balance": float(r[5]) if r[5] is not None else None,
                    "variant": _variant_claim(r[6]),
                }
                for r in irows
            ]
    except Exception as e:
        log.debug("theme_cascade snapshot industries: %s", e)

    try:
        with conn.begin_nested():
            srows = conn.execute(text("""
                SELECT ss.sector, ss.composite_score, ss.recommendation,
                       ss.market_implied_view
                FROM sector_strategy ss
                JOIN (
                  SELECT sector, MAX(as_of_date) AS max_dt
                  FROM sector_strategy
                  GROUP BY sector
                ) latest ON latest.sector = ss.sector AND latest.max_dt = ss.as_of_date
            """)).fetchall()
            snap["sectors"] = [
                {
                    "sector": r[0],
                    "composite_score": float(r[1]) if r[1] is not None else None,
                    "recommendation": r[2],
                    "market_implied_view": r[3],
                }
                for r in srows
            ]
    except Exception as e:
        log.debug("theme_cascade snapshot sectors: %s", e)

    return snap


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _persist_theme(
    *,
    as_of_date: str,
    theme: dict[str, Any],
    sources: dict[str, Any],
    cost_usd: float,
    in_t: int,
    out_t: int,
    conn,
) -> str:
    """Upsert a theme_cascade row, return the slug."""
    slug = _slugify(theme["theme_name"])
    is_sqlite = conn.engine.dialect.name == "sqlite"
    params = {
        "as_of": as_of_date, "slug": slug,
        "name": theme["theme_name"], "desc": theme["description"],
        "mat": theme["maturity"],
        "horizon": int(theme["time_horizon_months"]),
        "conf": float(theme["confidence"]),
        "src": json.dumps(sources or {}, default=str),
        "cost": float(cost_usd), "in_t": int(in_t), "out_t": int(out_t),
    }
    try:
        if is_sqlite:
            conn.execute(text("""
                INSERT INTO theme_cascade
                  (as_of_date, theme_slug, theme_name, theme_description,
                   maturity, time_horizon_months, confidence, sources_json,
                   sonnet_cost_usd, sonnet_input_tokens, sonnet_output_tokens)
                VALUES (:as_of, :slug, :name, :desc, :mat, :horizon, :conf,
                        :src, :cost, :in_t, :out_t)
                ON CONFLICT(as_of_date, theme_slug) DO UPDATE SET
                  theme_name           = excluded.theme_name,
                  theme_description    = excluded.theme_description,
                  maturity             = excluded.maturity,
                  time_horizon_months  = excluded.time_horizon_months,
                  confidence           = excluded.confidence,
                  sources_json         = excluded.sources_json,
                  sonnet_cost_usd      = excluded.sonnet_cost_usd,
                  sonnet_input_tokens  = excluded.sonnet_input_tokens,
                  sonnet_output_tokens = excluded.sonnet_output_tokens,
                  ingested_at          = CURRENT_TIMESTAMP
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO theme_cascade
                  (as_of_date, theme_slug, theme_name, theme_description,
                   maturity, time_horizon_months, confidence, sources_json,
                   sonnet_cost_usd, sonnet_input_tokens, sonnet_output_tokens)
                VALUES (:as_of, :slug, :name, :desc, :mat, :horizon, :conf,
                        CAST(:src AS jsonb), :cost, :in_t, :out_t)
                ON CONFLICT (as_of_date, theme_slug) DO UPDATE SET
                  theme_name           = EXCLUDED.theme_name,
                  theme_description    = EXCLUDED.theme_description,
                  maturity             = EXCLUDED.maturity,
                  time_horizon_months  = EXCLUDED.time_horizon_months,
                  confidence           = EXCLUDED.confidence,
                  sources_json         = EXCLUDED.sources_json,
                  sonnet_cost_usd      = EXCLUDED.sonnet_cost_usd,
                  sonnet_input_tokens  = EXCLUDED.sonnet_input_tokens,
                  sonnet_output_tokens = EXCLUDED.sonnet_output_tokens,
                  ingested_at          = now()
            """), params)
        try:
            conn.commit()
        except Exception:
            pass
    except Exception as e:
        log.warning("theme_cascade persist theme %s failed: %s", slug, e)
    return slug


def _persist_edges(
    *,
    as_of_date: str,
    theme_slug: str,
    edges: list[dict[str, Any]],
    conn,
) -> int:
    """Upsert edges; return the count written."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    n = 0
    for e in edges:
        params = {
            "as_of": as_of_date, "slug": theme_slug,
            "ind": e["industry"], "hop": int(e["hop_distance"]),
            "dir": e["direction"], "mag": float(e["magnitude"]),
            "rat": e["rationale"],
        }
        try:
            if is_sqlite:
                conn.execute(text("""
                    INSERT INTO theme_industry_impact
                      (as_of_date, theme_slug, industry, hop_distance,
                       direction, magnitude, rationale)
                    VALUES (:as_of, :slug, :ind, :hop, :dir, :mag, :rat)
                    ON CONFLICT(as_of_date, theme_slug, industry, hop_distance)
                    DO UPDATE SET
                      direction = excluded.direction,
                      magnitude = excluded.magnitude,
                      rationale = excluded.rationale
                """), params)
            else:
                conn.execute(text("""
                    INSERT INTO theme_industry_impact
                      (as_of_date, theme_slug, industry, hop_distance,
                       direction, magnitude, rationale)
                    VALUES (:as_of, :slug, :ind, :hop, :dir, :mag, :rat)
                    ON CONFLICT (as_of_date, theme_slug, industry, hop_distance)
                    DO UPDATE SET
                      direction = EXCLUDED.direction,
                      magnitude = EXCLUDED.magnitude,
                      rationale = EXCLUDED.rationale
                """), params)
            n += 1
        except Exception as ex:
            log.warning("theme_cascade persist edge %s/%s/%s failed: %s",
                        theme_slug, e.get("industry"), e.get("hop_distance"), ex)
    try:
        conn.commit()
    except Exception:
        pass
    return n


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

def refresh_theme_cascade(
    *,
    force_themes: list[dict[str, Any]] | None = None,
    client: Any | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Run the quarterly theme cascade.

    `force_themes` skips the identification call and uses the provided
    list — used for tests and one-off backfills.

    Returns: {ok, skipped?, themes_attempted, themes_succeeded,
              edges_written, total_cost_usd, errors}
    """
    if not THEME_CASCADE_ENABLED:
        return {
            "ok": True, "skipped": True, "reason": "feature_disabled",
            "themes_attempted": 0, "themes_succeeded": 0,
            "edges_written": 0, "total_cost_usd": 0.0, "errors": [],
        }

    from ..db import get_engine
    eng = get_engine()
    today = _today_iso()

    cumulative_cost = 0.0
    errors: list[str] = []
    edges_written = 0
    succeeded = 0

    with eng.connect() as conn:
        snapshot = _load_snapshot(conn)

        if force_themes is None:
            ident = identify_active_themes(snapshot, model=model, client=client)
            cumulative_cost += float(ident.get("cost_usd") or 0.0)
            if not ident.get("ok"):
                errors.append(f"identify:{ident.get('reason')}")
                return {
                    "ok": True, "themes_attempted": 0, "themes_succeeded": 0,
                    "edges_written": 0, "total_cost_usd": cumulative_cost,
                    "errors": errors,
                }
            themes = ident["themes"][:THEME_CASCADE_MAX_THEMES]
        else:
            themes = list(force_themes)[:THEME_CASCADE_MAX_THEMES]

        for theme in themes:
            if cumulative_cost >= THEME_CASCADE_QUARTERLY_BUDGET_USD:
                msg = (
                    f"budget_exceeded:{cumulative_cost:.2f}>="
                    f"{THEME_CASCADE_QUARTERLY_BUDGET_USD:.2f}; "
                    f"halting before {theme.get('theme_name')}"
                )
                log.warning("theme_cascade %s", msg)
                errors.append(msg)
                break

            tr = trace_cascade(theme, snapshot, model=model, client=client)
            cumulative_cost += float(tr.get("cost_usd") or 0.0)
            if not tr.get("ok"):
                errors.append(f"{theme.get('theme_name')}:{tr.get('reason')}")
                continue

            slug = _persist_theme(
                as_of_date=today, theme=theme,
                sources={"snapshot_macro_count": len(snapshot.get("macro") or {}),
                         "snapshot_industry_count": len(snapshot.get("industries") or []),
                         "snapshot_sector_count": len(snapshot.get("sectors") or [])},
                cost_usd=float(tr.get("cost_usd") or 0.0),
                in_t=int((tr.get("raw_usage") or {}).get("input_tokens", 0)),
                out_t=int((tr.get("raw_usage") or {}).get("output_tokens", 0)),
                conn=conn,
            )
            n = _persist_edges(as_of_date=today, theme_slug=slug,
                                edges=tr["edges"], conn=conn)
            edges_written += n
            succeeded += 1

    return {
        "ok": True,
        "themes_attempted": len(themes) if 'themes' in dir() else 0,
        "themes_succeeded": succeeded,
        "edges_written": edges_written,
        "total_cost_usd": cumulative_cost,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _today_iso() -> str:
    return datetime.now(tz=timezone.utc).date().isoformat()
