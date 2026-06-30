"""News classifier — Phase B of the news-driven event pipeline.

Reads `pending` rows from `news_articles_raw`, calls Haiku to extract
materiality + event metadata, and persists the structured output to
`news_events` plus a per-symbol fanout to `news_event_symbol_link`.

Three relevance tiers in the fanout:

- direct      — symbols Haiku named (validated against analyst_research)
- adjacent    — top 5 peers per direct symbol (from comps_analysis.peer_symbols)
- sector_wide — all covered symbols in the touched industries (only when
                severity is severe/high; capped per industry)

After persistence the raw row is marked `'classified'` (or `'skipped'`
for low-severity / non-material, `'failed'` for schema errors) so it
won't be re-picked on the next sweep.

Default OFF via NEWS_CLASSIFIER_ENABLED. No reads/writes outside
news_articles_raw / news_events / news_event_symbol_link / theme_*
unless the analyst_research / comps_analysis lookups happen — which
are read-only and graceful-fallback.

Phase C (`reanalysis_triggers.py`) consumes news_event_symbol_link;
this engine never touches it.
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..core.config import settings

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Haiku 4.5 pricing per 1M tokens (USD).
# ---------------------------------------------------------------------------

_PRICE_INPUT = 1.00
_PRICE_OUTPUT = 5.00
_PRICE_CACHE_READ = 0.10
_PRICE_CACHE_CREATE = 1.25


# ---------------------------------------------------------------------------
# Schema constants
# ---------------------------------------------------------------------------

_VALID_EVENT_TYPES = {
    "product_launch",
    "m_and_a",
    "regulatory_action",
    "management_change",
    "cyber_incident",
    "litigation",
    "customer_event",
    "supply_disruption",
    "geopolitical",
    "macro_pivot",
    # S3 — PDUFA target action date announcements (FDA accepts NDA/BLA
    # filing, sets target decision date). These are the highest-leverage
    # binary catalysts for pharma. Distinct from `regulatory_action`
    # (which covers approvals/rejections/warning-letters AFTER the date).
    "pdufa_target_date_assigned",
    "other",
}
_VALID_SEVERITIES = ("low", "medium", "high", "severe")
_SEVERITY_RANK: dict[str, int] = {s: i for i, s in enumerate(_VALID_SEVERITIES)}

# theme_industry_impact.magnitude is numeric in [0,1]; treat >=0.4 as
# "MEDIUM" and >=0.7 as "LARGE" for the boost rule in the plan.
_THEME_BOOST_MAGNITUDE_THRESHOLD = 0.4


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """You are a news-event triage analyst for a sell-side
research desk. Given one news article (headline + body excerpt), decide
whether it is MATERIAL — meaning it would plausibly move a covered
company's fundamentals, multiple, or near-term price by enough to
warrant re-running its valuation.

Be conservative. False positives are expensive — they cause dozens of
LA re-runs per material call. Examples of NON-material noise that
should return is_material=false: routine analyst price-target nudges
without rating change, quarterly dividend reaffirmations at the prior
rate, broad market commentary, opinion columns, secondary press
republishing of an already-known event, minor product feature updates,
celebrity-CEO social posts without business substance.

Examples of MATERIAL events: product launches at scale (AI chip GA,
flagship phone unveil), acquisitions/divestitures, FDA decisions,
regulatory enforcement actions, lawsuits with material damages,
guidance changes, C-suite departures, large customer wins/losses,
breaches/outages, supply-chain disruption affecting an industry, geo-
political pivots affecting trade, macro pivots (rate path, fiscal).

Output via the `submit_classification` tool with:
- is_material: bool — strict materiality call
- event_type (when material): one of product_launch, m_and_a,
  regulatory_action, management_change, cyber_incident, litigation,
  customer_event, supply_disruption, geopolitical, macro_pivot,
  pdufa_target_date_assigned, other.
  IMPORTANT: use `pdufa_target_date_assigned` ONLY when the article
  announces a NEW FDA-assigned target action date (PDUFA date) for an
  accepted NDA/BLA filing — phrases like "FDA accepted ... with PDUFA
  target action date of <date>" or "FDA assigned a PDUFA goal date of
  <date>". Approvals AT a PDUFA date are `regulatory_action`, not this.
- severity (when material): low | medium | high | severe — based on
  expected magnitude of price/fundamentals impact
- affected_symbols: list of <=10 uppercase US tickers DIRECTLY named
  or unambiguously implied. DO NOT invent peers. Use real listed
  tickers only.
- industries_touched: list of <=5 GICS industry-group names from the
  canonical set provided in the user message
- rationale: <=200 chars, plain English, what the event implies
- horizon_impact_days: integer 0-365 — when the impact would show up
  in fundamentals or price

When is_material=false, set event_type/severity to null, leave
affected_symbols/industries_touched as empty lists, and give a brief
rationale (<=200 chars).
"""


_TOOL_SCHEMA = {
    "name": "submit_classification",
    "description": (
        "Submit the materiality + event metadata for one news article. "
        "When is_material=false, only is_material + rationale are required."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "is_material": {"type": "boolean"},
            "event_type": {
                "type": ["string", "null"],
                "enum": [
                    "product_launch",
                    "m_and_a",
                    "regulatory_action",
                    "management_change",
                    "cyber_incident",
                    "litigation",
                    "customer_event",
                    "supply_disruption",
                    "geopolitical",
                    "macro_pivot",
                    "pdufa_target_date_assigned",
                    "other",
                    None,
                ],
            },
            "severity": {
                "type": ["string", "null"],
                "enum": ["low", "medium", "high", "severe", None],
            },
            "affected_symbols": {
                "type": "array",
                "maxItems": 10,
                "items": {"type": "string"},
            },
            "industries_touched": {
                "type": "array",
                "maxItems": 5,
                "items": {"type": "string"},
            },
            "rationale": {"type": "string"},
            "horizon_impact_days": {
                "type": "integer",
                "minimum": 0,
                "maximum": 365,
            },
        },
        "required": ["is_material", "rationale"],
    },
}


def _build_classification_prompt(article: dict[str, Any]) -> tuple[Any, str]:
    """Build (system, user_message) for the Haiku classification call.

    The system block is cacheable (static schema + instructions). The
    user message carries the per-article inputs plus the canonical
    industry list pulled at orchestration time.
    """
    from .news_sources._textutil import strip_html

    industries: list[str] = list(article.get("_canonical_industries") or [])
    # Strip any raw HTML/entities before building the LLM payload — covers
    # rows ingested before the source-level strip shipped.
    headline = strip_html(article.get("headline"))
    body = strip_html(article.get("body_excerpt"))
    source = (article.get("source") or "unknown").strip()
    hint = (article.get("related_symbols_hint") or "").strip()
    published_at = (article.get("published_at") or "").strip()

    payload = {
        "headline": headline[:500],
        "body_excerpt": body[:4000],
        "source": source,
        "published_at": published_at,
        "related_symbols_hint": hint or None,
        "canonical_industries": industries,
    }
    user = (
        "Classify this news article. Use industries_touched values ONLY "
        "from the canonical_industries list — anything outside it will "
        "be dropped downstream.\n\n"
        f"Article (JSON):\n{json.dumps(payload, default=str)}\n"
    )
    if settings.NEWS_INGESTION_ENABLED is None:  # placeholder no-op for static analyzers
        pass

    system_block: Any = [
        {"type": "text", "text": _SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}
    ]
    return system_block, user


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _validate_classification_schema(
    out: dict[str, Any],
    *,
    canonical_industries: set[str] | None = None,
    canonical_symbols: set[str] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Validate the Haiku tool-use payload. Returns (cleaned, None) or (None, reason).

    Filters:
    - affected_symbols: uppercased; intersected with `canonical_symbols`
      when provided (to drop hallucinations).
    - industries_touched: intersected with `canonical_industries` when
      provided.

    Both filtering steps preserve the order Haiku emitted, deduplicated.
    """
    if not isinstance(out, dict):
        return None, "not_dict"

    cleaned: dict[str, Any] = {}

    is_material = out.get("is_material")
    if not isinstance(is_material, bool):
        return None, "is_material_not_bool"
    cleaned["is_material"] = is_material

    rationale_raw = out.get("rationale")
    if not isinstance(rationale_raw, str) or not rationale_raw.strip():
        return None, "rationale_missing_or_not_string"
    cleaned["rationale"] = rationale_raw.strip()[:200]

    if is_material:
        et_raw = out.get("event_type")
        if not isinstance(et_raw, str):
            return None, "event_type_missing_for_material"
        et = et_raw.strip().lower()
        if et not in _VALID_EVENT_TYPES:
            return None, f"event_type_invalid:{et_raw}"
        cleaned["event_type"] = et

        sev_raw = out.get("severity")
        if not isinstance(sev_raw, str):
            return None, "severity_missing_for_material"
        sev = sev_raw.strip().lower()
        if sev not in _SEVERITY_RANK:
            return None, f"severity_invalid:{sev_raw}"
        cleaned["severity"] = sev
    else:
        cleaned["event_type"] = None
        cleaned["severity"] = None

    horizon_raw = out.get("horizon_impact_days")
    if horizon_raw is None:
        cleaned["horizon_impact_days"] = None
    else:
        try:
            horizon = int(horizon_raw)
        except (TypeError, ValueError):
            return None, f"horizon_impact_days_not_int:{horizon_raw!r}"
        if horizon < 0 or horizon > 365:
            return None, f"horizon_impact_days_out_of_range:{horizon}"
        cleaned["horizon_impact_days"] = horizon

    syms_raw = out.get("affected_symbols") or []
    if not isinstance(syms_raw, list):
        return None, "affected_symbols_not_list"
    if len(syms_raw) > 10:
        return None, f"affected_symbols_too_many:{len(syms_raw)}"
    seen_syms: set[str] = set()
    syms_kept: list[str] = []
    for s in syms_raw:
        if not isinstance(s, str):
            continue
        sym = s.strip().upper()
        if not sym or sym in seen_syms:
            continue
        if canonical_symbols is not None and sym not in canonical_symbols:
            continue
        seen_syms.add(sym)
        syms_kept.append(sym)
    cleaned["affected_symbols"] = syms_kept

    inds_raw = out.get("industries_touched") or []
    if not isinstance(inds_raw, list):
        return None, "industries_touched_not_list"
    if len(inds_raw) > 5:
        return None, f"industries_touched_too_many:{len(inds_raw)}"
    seen_inds: set[str] = set()
    inds_kept: list[str] = []
    for i in inds_raw:
        if not isinstance(i, str):
            continue
        ind = i.strip()
        if not ind or ind in seen_inds:
            continue
        if canonical_industries is not None and ind not in canonical_industries:
            continue
        seen_inds.add(ind)
        inds_kept.append(ind)
    cleaned["industries_touched"] = inds_kept

    return cleaned, None


# ---------------------------------------------------------------------------
# Theme severity boost (deterministic post-Haiku)
# ---------------------------------------------------------------------------

def _apply_theme_severity_boost(
    cleaned: dict[str, Any],
    *,
    conn,
) -> dict[str, Any]:
    """Bump severity one level when an active theme has a MEDIUM/LARGE
    impact (numeric magnitude >= 0.4) on any of the touched industries.

    Reads the most-recent `as_of_date` row in `theme_industry_impact`
    per industry. Falls back gracefully when the table is empty (Phase
    5 not run yet) — returns `cleaned` unchanged.

    The boost reason is logged and stamped onto `cleaned` as
    `_theme_boost_applied` so callers can include it in observability;
    not persisted to the DB schema.
    """
    if not settings.NEWS_CLASSIFIER_THEME_BOOST_ENABLED:
        return cleaned
    if not cleaned.get("is_material"):
        return cleaned
    sev = cleaned.get("severity")
    if not sev or sev == "severe":
        return cleaned
    inds = cleaned.get("industries_touched") or []
    if not inds:
        return cleaned

    placeholders = ",".join(f":i{i}" for i in range(len(inds)))
    params = {f"i{i}": ind for i, ind in enumerate(inds)}
    try:
        rows = conn.execute(text(f"""
            SELECT industry, magnitude
            FROM theme_industry_impact
            WHERE industry IN ({placeholders})
        """), params).fetchall()
    except Exception as e:
        log.debug("news_classifier theme boost lookup failed: %s", e)
        return cleaned

    boosted_industry: str | None = None
    boosted_magnitude: float | None = None
    for r in rows:
        try:
            mag = float(r[1]) if r[1] is not None else 0.0
        except (TypeError, ValueError):
            continue
        if mag >= _THEME_BOOST_MAGNITUDE_THRESHOLD:
            boosted_industry = r[0]
            boosted_magnitude = mag
            break

    if boosted_industry is None:
        return cleaned

    rank = _SEVERITY_RANK[sev]
    if rank >= _SEVERITY_RANK["severe"]:
        return cleaned
    new_sev = _VALID_SEVERITIES[rank + 1]
    cleaned["severity"] = new_sev
    cleaned["_theme_boost_applied"] = {
        "industry": boosted_industry,
        "magnitude": boosted_magnitude,
        "from": sev,
        "to": new_sev,
    }
    log.info(
        "news_classifier: theme boost %s -> %s via industry=%s magnitude=%.2f",
        sev,
        new_sev,
        boosted_industry,
        boosted_magnitude or 0.0,
    )
    return cleaned


# ---------------------------------------------------------------------------
# Symbol fanout
# ---------------------------------------------------------------------------

def _compute_symbol_fanout(
    cleaned: dict[str, Any],
    *,
    conn,
) -> list[tuple[str, str]]:
    """Return [(symbol, relevance), ...] for the persisted fanout.

    Three tiers:
    - direct: cleaned["affected_symbols"] (already filtered to canonical)
    - adjacent: top 5 peers per direct (from comps_analysis.peer_symbols)
    - sector_wide: all symbols in analyst_research with industry IN
      cleaned["industries_touched"], ONLY when severity in {severe, high},
      capped per-industry at NEWS_CLASSIFIER_FANOUT_SECTOR_WIDE_CAP.

    Order respects dedup: a symbol present at multiple tiers wins the
    strongest tier (direct > adjacent > sector_wide).
    """
    if not cleaned.get("is_material"):
        return []

    direct: list[str] = list(cleaned.get("affected_symbols") or [])
    direct_set = set(direct)

    adjacent: list[str] = []
    adjacent_set: set[str] = set()
    for sym in direct:
        peers = _fetch_peers_for(sym, conn=conn)
        for p in peers[:5]:
            if p in direct_set or p in adjacent_set:
                continue
            adjacent.append(p)
            adjacent_set.add(p)

    sector_wide: list[str] = []
    sector_wide_set: set[str] = set()
    severity = cleaned.get("severity")
    industries = cleaned.get("industries_touched") or []
    if severity in {"severe", "high"} and industries:
        cap = max(1, int(settings.NEWS_CLASSIFIER_FANOUT_SECTOR_WIDE_CAP))
        for ind in industries:
            try:
                rows = conn.execute(text("""
                    SELECT DISTINCT symbol FROM analyst_research
                    WHERE industry = :ind AND symbol IS NOT NULL AND symbol != ''
                    LIMIT :cap
                """), {"ind": ind, "cap": cap}).fetchall()
            except Exception as e:
                log.debug("news_classifier sector_wide lookup failed for %s: %s", ind, e)
                continue
            for r in rows:
                s = (r[0] or "").strip().upper()
                if not s:
                    continue
                if s in direct_set or s in adjacent_set or s in sector_wide_set:
                    continue
                sector_wide.append(s)
                sector_wide_set.add(s)

    out: list[tuple[str, str]] = []
    for s in direct:
        out.append((s, "direct"))
    for s in adjacent:
        out.append((s, "adjacent"))
    for s in sector_wide:
        out.append((s, "sector_wide"))
    return out


def _fetch_peers_for(symbol: str, *, conn) -> list[str]:
    """Pull the most-recent peer_symbols list from comps_analysis.

    `peer_symbols` is JSON in Postgres / TEXT-as-JSON in SQLite. Returns
    [] when no comps row exists or when the JSON is malformed.
    """
    try:
        row = conn.execute(text("""
            SELECT peer_symbols
            FROM comps_analysis
            WHERE symbol = :sym
            ORDER BY run_ts DESC
            LIMIT 1
        """), {"sym": symbol}).fetchone()
    except Exception as e:
        log.debug("news_classifier peer lookup failed for %s: %s", symbol, e)
        return []
    if not row or row[0] is None:
        return []
    raw = row[0]
    try:
        if isinstance(raw, str):
            data = json.loads(raw)
        else:
            data = raw
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    out: list[str] = []
    for s in data:
        if not isinstance(s, str):
            continue
        sym = s.strip().upper()
        if sym:
            out.append(sym)
    return out


# ---------------------------------------------------------------------------
# Canonical reference lookups
# ---------------------------------------------------------------------------

def _load_canonical_industries(conn) -> set[str]:
    """Return distinct industry names from `industry_outlook`.

    Empty-set fallback when the table is missing (pre-Phase-2). Phase B
    still works — Haiku-emitted industries will all be filtered out and
    sector_wide fanout silently produces nothing.
    """
    try:
        rows = conn.execute(text(
            "SELECT DISTINCT industry FROM industry_outlook "
            "WHERE industry IS NOT NULL AND industry != ''"
        )).fetchall()
    except Exception as e:
        log.debug("news_classifier _load_canonical_industries failed: %s", e)
        return set()
    return {str(r[0]) for r in rows if r and r[0]}


def _load_canonical_symbols(conn) -> set[str]:
    """Return distinct symbols present in analyst_research."""
    try:
        rows = conn.execute(text(
            "SELECT DISTINCT symbol FROM analyst_research "
            "WHERE symbol IS NOT NULL AND symbol != ''"
        )).fetchall()
    except Exception as e:
        log.debug("news_classifier _load_canonical_symbols failed: %s", e)
        return set()
    return {str(r[0]).strip().upper() for r in rows if r and r[0]}


# ---------------------------------------------------------------------------
# Single-article classification (Haiku call)
# ---------------------------------------------------------------------------

def _classify_one_article(
    article: dict[str, Any],
    *,
    model: str | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """Single Haiku call. Returns:

    On success: {"ok": True, "raw_view": dict, "haiku_cost_usd": float,
                 "haiku_input_tokens": int, "haiku_output_tokens": int,
                 "raw_usage": dict}
    On failure: {"ok": False, "reason": str, ... cost telemetry ...}

    Never raises.
    """
    use_model = model or settings.NEWS_CLASSIFIER_HAIKU_MODEL
    if client is None:
        try:
            from ..llm.registry import resolve_llm
            resolved = resolve_llm("news_classifier", legacy_model=use_model)
            use_model = resolved.model
            if resolved.provider == "openai":
                from ..integrations.openai_llm import complete_json
                system_arg, user_msg = _build_classification_prompt(article)
                schema_hint = {
                    name: json.dumps(spec, default=str)
                    for name, spec in (_TOOL_SCHEMA.get("input_schema", {}).get("properties", {}) or {}).items()
                }
                raw_view = complete_json(
                    "news_classifier",
                    system_arg,
                    user_msg,
                    schema_hint,
                    model=use_model,
                )
                return {
                    "ok": True,
                    "raw_view": raw_view,
                    "haiku_cost_usd": 0.0,
                    "haiku_input_tokens": 0,
                    "haiku_output_tokens": 0,
                    "raw_usage": {"provider": "openai", "model": use_model},
                }
        except Exception as e:
            log.warning("news_classifier provider-resolved call failed: %s", e)
            return {
                "ok": False,
                "reason": f"provider_resolve_error:{e}",
                "haiku_cost_usd": 0.0,
                "haiku_input_tokens": 0,
                "haiku_output_tokens": 0,
                "raw_usage": {},
            }

    if client is None:
        try:
            import anthropic
        except Exception as e:
            log.warning("news_classifier: anthropic SDK missing: %s", e)
            return {
                "ok": False,
                "reason": "anthropic_sdk_missing",
                "haiku_cost_usd": 0.0,
                "haiku_input_tokens": 0,
                "haiku_output_tokens": 0,
                "raw_usage": {},
            }
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            return {
                "ok": False,
                "reason": "anthropic_api_key_missing",
                "haiku_cost_usd": 0.0,
                "haiku_input_tokens": 0,
                "haiku_output_tokens": 0,
                "raw_usage": {},
            }
        try:
            client = anthropic.Anthropic(api_key=api_key, timeout=60.0)
        except Exception as e:
            return {
                "ok": False,
                "reason": f"anthropic_client_init:{e}",
                "haiku_cost_usd": 0.0,
                "haiku_input_tokens": 0,
                "haiku_output_tokens": 0,
                "raw_usage": {},
            }

    system_arg, user_msg = _build_classification_prompt(article)
    tool_arg = dict(_TOOL_SCHEMA)
    tool_arg["cache_control"] = {"type": "ephemeral"}

    try:
        response = client.messages.create(
            model=use_model,
            max_tokens=600,
            system=system_arg,
            tools=[tool_arg],
            tool_choice={"type": "tool", "name": "submit_classification"},
            messages=[{"role": "user", "content": user_msg}],
        )
    except Exception as e:
        log.warning("news_classifier api error: %s", e)
        return {
            "ok": False,
            "reason": f"api_error:{e}",
            "haiku_cost_usd": 0.0,
            "haiku_input_tokens": 0,
            "haiku_output_tokens": 0,
            "raw_usage": {},
        }

    raw_view: dict[str, Any] = {}
    for block in getattr(response, "content", []) or []:
        if getattr(block, "type", "") == "tool_use":
            raw_view = dict(getattr(block, "input", {}) or {})
            break

    usage_obj = getattr(response, "usage", None)
    in_t = int(getattr(usage_obj, "input_tokens", 0) or 0)
    out_t = int(getattr(usage_obj, "output_tokens", 0) or 0)
    cr_t = int(getattr(usage_obj, "cache_read_input_tokens", 0) or 0)
    cc_t = int(getattr(usage_obj, "cache_creation_input_tokens", 0) or 0)
    cost_usd = (
        in_t * _PRICE_INPUT
        + out_t * _PRICE_OUTPUT
        + cr_t * _PRICE_CACHE_READ
        + cc_t * _PRICE_CACHE_CREATE
    ) / 1_000_000.0
    raw_usage = {
        "input_tokens": in_t,
        "output_tokens": out_t,
        "cache_read_input_tokens": cr_t,
        "cache_creation_input_tokens": cc_t,
    }

    if not raw_view:
        return {
            "ok": False,
            "reason": "no_tool_use_block",
            "haiku_cost_usd": cost_usd,
            "haiku_input_tokens": in_t,
            "haiku_output_tokens": out_t,
            "raw_usage": raw_usage,
        }

    return {
        "ok": True,
        "raw_view": raw_view,
        "haiku_cost_usd": cost_usd,
        "haiku_input_tokens": in_t,
        "haiku_output_tokens": out_t,
        "raw_usage": raw_usage,
    }


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _persist_event(
    article_id: int,
    cleaned: dict[str, Any],
    fanout: list[tuple[str, str]],
    *,
    haiku_cost_usd: float,
    haiku_input_tokens: int,
    haiku_output_tokens: int,
    conn,
) -> bool:
    """Idempotent insert into news_events + news_event_symbol_link.

    Marks the source raw row `'classified'`. Never raises.
    """
    is_sqlite = conn.engine.dialect.name == "sqlite"
    affected_csv = ",".join(cleaned.get("affected_symbols") or []) or None
    industries_csv = ",".join(cleaned.get("industries_touched") or []) or None
    is_material_int = 1 if cleaned.get("is_material") else 0

    params = {
        "article_id": int(article_id),
        "is_material": is_material_int,
        "event_type": cleaned.get("event_type"),
        "severity": cleaned.get("severity"),
        "affected_symbols": affected_csv,
        "industries_touched": industries_csv,
        "rationale": cleaned.get("rationale"),
        "horizon_impact_days": cleaned.get("horizon_impact_days"),
        "cost": float(haiku_cost_usd or 0.0),
        "in_t": int(haiku_input_tokens or 0),
        "out_t": int(haiku_output_tokens or 0),
    }

    try:
        if is_sqlite:
            conn.execute(text("""
                INSERT INTO news_events
                  (article_id, is_material, event_type, severity,
                   affected_symbols, industries_touched, rationale,
                   horizon_impact_days, haiku_cost_usd,
                   haiku_input_tokens, haiku_output_tokens)
                VALUES (:article_id, :is_material, :event_type, :severity,
                        :affected_symbols, :industries_touched, :rationale,
                        :horizon_impact_days, :cost,
                        :in_t, :out_t)
                ON CONFLICT(article_id) DO UPDATE SET
                  is_material         = excluded.is_material,
                  event_type          = excluded.event_type,
                  severity            = excluded.severity,
                  affected_symbols    = excluded.affected_symbols,
                  industries_touched  = excluded.industries_touched,
                  rationale           = excluded.rationale,
                  horizon_impact_days = excluded.horizon_impact_days,
                  haiku_cost_usd      = excluded.haiku_cost_usd,
                  haiku_input_tokens  = excluded.haiku_input_tokens,
                  haiku_output_tokens = excluded.haiku_output_tokens,
                  classified_at       = CURRENT_TIMESTAMP
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO news_events
                  (article_id, is_material, event_type, severity,
                   affected_symbols, industries_touched, rationale,
                   horizon_impact_days, haiku_cost_usd,
                   haiku_input_tokens, haiku_output_tokens)
                VALUES (:article_id, :is_material, :event_type, :severity,
                        :affected_symbols, :industries_touched, :rationale,
                        :horizon_impact_days, :cost,
                        :in_t, :out_t)
                ON CONFLICT (article_id) DO UPDATE SET
                  is_material         = EXCLUDED.is_material,
                  event_type          = EXCLUDED.event_type,
                  severity            = EXCLUDED.severity,
                  affected_symbols    = EXCLUDED.affected_symbols,
                  industries_touched  = EXCLUDED.industries_touched,
                  rationale           = EXCLUDED.rationale,
                  horizon_impact_days = EXCLUDED.horizon_impact_days,
                  haiku_cost_usd      = EXCLUDED.haiku_cost_usd,
                  haiku_input_tokens  = EXCLUDED.haiku_input_tokens,
                  haiku_output_tokens = EXCLUDED.haiku_output_tokens,
                  classified_at       = now()
            """), params)
    except Exception as e:
        log.warning("news_classifier _persist_event id=%s failed: %s", article_id, e)
        try:
            conn.rollback()
        except Exception:
            pass
        return False

    for sym, relevance in fanout:
        try:
            if is_sqlite:
                conn.execute(text("""
                    INSERT INTO news_event_symbol_link (article_id, symbol, relevance)
                    VALUES (:aid, :sym, :rel)
                    ON CONFLICT(article_id, symbol) DO UPDATE SET
                      relevance = excluded.relevance
                """), {"aid": int(article_id), "sym": sym, "rel": relevance})
            else:
                conn.execute(text("""
                    INSERT INTO news_event_symbol_link (article_id, symbol, relevance)
                    VALUES (:aid, :sym, :rel)
                    ON CONFLICT (article_id, symbol) DO UPDATE SET
                      relevance = EXCLUDED.relevance
                """), {"aid": int(article_id), "sym": sym, "rel": relevance})
        except Exception as e:
            log.warning(
                "news_classifier link insert id=%s sym=%s failed: %s",
                article_id, sym, e,
            )

    try:
        conn.execute(text(
            "UPDATE news_articles_raw SET classification_status='classified' "
            "WHERE id = :aid"
        ), {"aid": int(article_id)})
    except Exception as e:
        log.warning("news_classifier mark classified id=%s failed: %s", article_id, e)

    try:
        conn.commit()
    except Exception:
        pass
    return True


def _skip_article(
    article_id: int,
    reason: str,
    *,
    conn,
    status: str = "skipped",
) -> None:
    """Mark a raw row `'skipped'` or `'failed'` so it won't be re-picked.

    `status` should be `'skipped'` for non-material / below-floor and
    `'failed'` for schema validation errors.
    """
    try:
        conn.execute(text(
            "UPDATE news_articles_raw SET classification_status=:status "
            "WHERE id = :aid"
        ), {"status": status, "aid": int(article_id)})
        try:
            conn.commit()
        except Exception:
            pass
    except Exception as e:
        log.warning(
            "news_classifier _skip_article id=%s status=%s reason=%s failed: %s",
            article_id, status, reason, e,
        )


# ---------------------------------------------------------------------------
# Quarterly cost accounting
# ---------------------------------------------------------------------------

def _quarter_start_iso(now: datetime | None = None) -> str:
    """ISO-8601 timestamp of the start of the calendar quarter containing `now` (UTC)."""
    n = now or datetime.now(tz=timezone.utc)
    q_start_month = ((n.month - 1) // 3) * 3 + 1
    return datetime(n.year, q_start_month, 1, tzinfo=timezone.utc).isoformat()


def _current_quarter_cost_usd(conn) -> float:
    """Sum of haiku_cost_usd in news_events since the start of the current
    calendar quarter. Returns 0.0 on read failure."""
    try:
        row = conn.execute(text("""
            SELECT COALESCE(SUM(haiku_cost_usd), 0.0)
            FROM news_events
            WHERE classified_at >= :since
        """), {"since": _quarter_start_iso()}).fetchone()
        return float(row[0] or 0.0) if row else 0.0
    except Exception as e:
        log.debug("news_classifier _current_quarter_cost_usd failed: %s", e)
        return 0.0


# ---------------------------------------------------------------------------
# Top-level entry
# ---------------------------------------------------------------------------

def run_news_classification(
    *,
    batch_size: int | None = None,
    client: Any | None = None,
    model: str | None = None,
    symbol: str | None = None,
    since: str | None = None,
) -> dict[str, Any]:
    """Process up to `batch_size` pending rows from news_articles_raw.

    When `symbol` is supplied, only pending rows whose `related_symbols_hint`
    contains that ticker are classified — used by the historical backfill so a
    per-symbol drain surfaces that symbol's older articles instead of burning
    the budget on the newest-first global firehose.

    Short-circuits to skipped=True when NEWS_CLASSIFIER_ENABLED is off.

    For each row:
    1. Call Haiku to classify.
    2. Validate schema; on error mark `'failed'` and continue.
    3. If `is_material=false` or severity below floor, mark `'skipped'`.
    4. Apply theme severity boost (deterministic).
    5. Compute fanout (direct + adjacent + sector_wide).
    6. Persist event + fanout; mark raw row `'classified'`.

    Returns:
        {"ok": bool, "skipped"?: bool, "reason"?: str,
         "processed": int, "material": int, "skipped_count": int,
         "failed": int, "total_cost_usd": float, "errors": list[str]}
    Never raises.
    """
    if not settings.NEWS_CLASSIFIER_ENABLED:
        return {
            "ok": True,
            "skipped": True,
            "reason": "feature_disabled",
            "processed": 0,
            "material": 0,
            "skipped_count": 0,
            "failed": 0,
            "total_cost_usd": 0.0,
            "errors": [],
        }

    bs = int(batch_size or settings.NEWS_CLASSIFIER_BATCH_SIZE)
    if bs <= 0:
        bs = 50

    floor = (settings.NEWS_CLASSIFIER_SEVERITY_FLOOR or "medium").strip().lower()
    if floor not in _SEVERITY_RANK:
        floor = "medium"
    floor_rank = _SEVERITY_RANK[floor]

    from ..db import get_engine

    eng = get_engine()
    with eng.connect() as conn:
        canonical_industries = _load_canonical_industries(conn)
        canonical_symbols = _load_canonical_symbols(conn)

        sym_filter = (symbol or "").strip().upper()
        params: dict[str, Any] = {"lim": bs}
        sym_clause = ""
        if sym_filter:
            # Polygon tags each article with its tickers in related_symbols_hint
            # (comma-joined). Match the ticker as a whole token to avoid e.g.
            # 'V' matching 'NVDA'. Cross-dialect: wrap both sides in commas.
            sym_clause = (
                " AND (',' || REPLACE(UPPER(COALESCE(related_symbols_hint,'')), ' ', '') || ',') "
                "LIKE :symtok"
            )
            params["symtok"] = f"%,{sym_filter},%"
        # Optional recency floor — classify only articles newer than `since`
        # (ISO date/datetime). Used by the cost-capped backfill to limit a
        # symbol's classification to a 1-year horizon instead of its full
        # history, so a fixed budget covers more symbols.
        since_clause = ""
        if since:
            since_clause = " AND published_at >= :since"
            params["since"] = since
        try:
            rows = conn.execute(text(f"""
                SELECT id, url, source, headline, body_excerpt,
                       published_at, related_symbols_hint
                FROM news_articles_raw
                WHERE classification_status = 'pending'{sym_clause}{since_clause}
                ORDER BY published_at DESC
                LIMIT :lim
            """), params).fetchall()
        except Exception as e:
            log.warning("news_classifier select pending failed: %s", e)
            return {
                "ok": False,
                "reason": f"select_pending:{e}",
                "processed": 0,
                "material": 0,
                "skipped_count": 0,
                "failed": 0,
                "total_cost_usd": 0.0,
                "errors": [str(e)],
            }

        budget_cap = float(settings.NEWS_CLASSIFIER_QUARTERLY_BUDGET_USD)
        prior_quarter_cost = _current_quarter_cost_usd(conn)
        cumulative_cost = 0.0
        processed = 0
        material = 0
        skipped_count = 0
        failed = 0
        errors: list[str] = []

        for row in rows:
            if (prior_quarter_cost + cumulative_cost) >= budget_cap:
                msg = (
                    f"budget_exceeded:{prior_quarter_cost + cumulative_cost:.2f}>="
                    f"{budget_cap:.2f}; halting"
                )
                log.warning("news_classifier %s", msg)
                errors.append(msg)
                break

            article_id = int(row[0])
            article = {
                "id": article_id,
                "url": row[1],
                "source": row[2],
                "headline": row[3],
                "body_excerpt": row[4],
                "published_at": row[5],
                "related_symbols_hint": row[6],
                "_canonical_industries": sorted(canonical_industries),
            }
            processed += 1

            try:
                result = _classify_one_article(article, model=model, client=client)
            except Exception as e:
                log.warning("news_classifier classify id=%s crashed: %s", article_id, e)
                errors.append(f"id={article_id}:crash:{e}")
                _skip_article(article_id, f"crash:{e}", conn=conn, status="failed")
                failed += 1
                continue

            cumulative_cost += float(result.get("haiku_cost_usd") or 0.0)

            if not result.get("ok"):
                reason = result.get("reason") or "unknown"
                errors.append(f"id={article_id}:{reason}")
                _skip_article(article_id, reason, conn=conn, status="failed")
                failed += 1
                continue

            cleaned, err = _validate_classification_schema(
                result.get("raw_view") or {},
                canonical_industries=canonical_industries or None,
                canonical_symbols=canonical_symbols or None,
            )
            if cleaned is None:
                errors.append(f"id={article_id}:schema_invalid:{err}")
                _skip_article(article_id, f"schema_invalid:{err}", conn=conn, status="failed")
                failed += 1
                continue

            if not cleaned["is_material"]:
                _skip_article(article_id, "not_material", conn=conn, status="skipped")
                skipped_count += 1
                continue

            cleaned = _apply_theme_severity_boost(cleaned, conn=conn)
            sev_rank = _SEVERITY_RANK.get(cleaned.get("severity") or "low", 0)
            if sev_rank < floor_rank:
                _skip_article(
                    article_id,
                    f"below_severity_floor:{cleaned.get('severity')}",
                    conn=conn,
                    status="skipped",
                )
                skipped_count += 1
                continue

            fanout = _compute_symbol_fanout(cleaned, conn=conn)

            ok = _persist_event(
                article_id,
                cleaned,
                fanout,
                haiku_cost_usd=float(result.get("haiku_cost_usd") or 0.0),
                haiku_input_tokens=int(result.get("haiku_input_tokens") or 0),
                haiku_output_tokens=int(result.get("haiku_output_tokens") or 0),
                conn=conn,
            )
            if not ok:
                errors.append(f"id={article_id}:persist_failed")
                _skip_article(article_id, "persist_failed", conn=conn, status="failed")
                failed += 1
                continue
            material += 1

    log.info(
        "news_classifier: processed=%d material=%d skipped=%d failed=%d cost_usd=%.4f",
        processed, material, skipped_count, failed, cumulative_cost,
    )

    return {
        "ok": True,
        "processed": processed,
        "material": material,
        "skipped_count": skipped_count,
        "failed": failed,
        "total_cost_usd": cumulative_cost,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# Misc
# ---------------------------------------------------------------------------

def _utc_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


# Convenience for ad-hoc smoke usage:
#   from app.engines.news_classifier import run_news_classification
#   run_news_classification(batch_size=3)
__all__ = [
    "run_news_classification",
    "_build_classification_prompt",
    "_classify_one_article",
    "_validate_classification_schema",
    "_apply_theme_severity_boost",
    "_compute_symbol_fanout",
    "_persist_event",
    "_skip_article",
]
