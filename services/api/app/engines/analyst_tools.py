# app/engines/analyst_tools.py
"""
Lead Analyst Tool Registry — deterministic + LLM tools the Lead Analyst agent
can invoke via Claude tool_use in an agentic loop.

Each tool:
1. Has a name, description, and Anthropic-format input_schema
2. Calls existing backend engines or computes new analysis
3. Returns structured dict results
4. Is invoked by the Lead Analyst agent (analyst_agent.py)

Pattern mirrors copilot_tools.py but for agent-facing (not user-facing) tools.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
from typing import Any

log = logging.getLogger(__name__)

# F10 — how far a bear/base/bull triad may be out of order before it is treated as
# incoherent rather than as float noise, as a fraction of the base price. Scenario
# prices arrive rounded and independently computed, so exact ordering is not
# guaranteed even for a sound triad; a 1% wobble is arithmetic, a bear case above
# the bull case is a broken scenario set.
_TRIAD_INVERSION_TOLERANCE = float(os.getenv("LA_TRIAD_INVERSION_TOLERANCE", "0.01"))


def _canonical_triad(source_label: str, triad_dict: dict) -> dict | None:
    """Turn a bear/base/bull scenario triad into a published target range.

    Module-level so it is testable and defined once. It previously existed as two
    byte-identical nested closures inside the same handler, the second shadowing
    the first, so the visible copy was dead code.

    Returns None when the triad is unusable — malformed, non-positive, or
    MATERIALLY INVERTED. That last case is F10: a bear case pricing above the bull
    case is a broken scenario set, and sorting it manufactured a well-formed range
    out of a broken input. Callers treat None as "try the next source", so an
    inverted blend falls through to segment or aggregate DCF rather than
    publishing something tidy and wrong.
    """
    if not (
        isinstance(triad_dict.get("bear"), dict)
        and isinstance(triad_dict.get("base"), dict)
        and isinstance(triad_dict.get("bull"), dict)
    ):
        return None
    b = triad_dict["bear"].get("implied_price")
    m = triad_dict["base"].get("implied_price")
    u = triad_dict["bull"].get("implied_price")
    if not all(isinstance(p, (int, float)) and not isinstance(p, bool) and p > 0
               for p in (b, m, u)):
        return None
    b, m, u = float(b), float(m), float(u)

    inversion = max(b - m, m - u, b - u, 0.0)
    tol = max(abs(m), 1e-9) * _TRIAD_INVERSION_TOLERANCE
    if inversion > tol:
        log.warning(
            "_canonical_triad(%s): REFUSED inverted triad bear=%.2f base=%.2f "
            "bull=%.2f (inversion %.2f > tolerance %.2f)",
            source_label, b, m, u, inversion, tol,
        )
        return None

    vals = sorted([b, m, u])
    return {
        "target_low": round(vals[0], 2),
        "target_base": round(vals[1], 2),
        "target_high": round(vals[2], 2),
        "source": source_label,
    }


# ---------------------------------------------------------------------------
# Phase Q8e (2026-05-15) — evidence-shape patterns for Tier B peer-median
# deviation justification.
#
# Replaces the brittle structural-token bag (Q8b) with regex matchers that
# capture the SHAPE of analyst reasoning rather than a fixed vocabulary.
# Q8d smoke revealed the token list missed legitimate cyclical/financial
# rationale (e.g. JPM "2022 rate-shock, banks de-rate to 8-10x forward" or
# "10-yr range, ROTCE >22%") because it only matched abstract terms like
# `premium / moat / hyperscaler / optionality`.
#
# A rationale passes the Tier B gate when it matches >= N evidence
# categories below, where N depends on the deviation magnitude:
#   - dev <= 50%: require 1 category
#   - dev >  50%: require 2 categories
#
# The legacy structural-token list survives intact as `behavioral_claim`
# below — so any rationale that previously passed still passes (additive
# change). Adding new analyst vocabulary in the future no longer requires
# a code change: as long as the rationale cites years, multiples, metric
# thresholds, historical regimes, peer comps, or named behaviors, it
# clears the gate.
#
# Precedent in this codebase for regex-based structural detection:
#   - narrative_composer._UPSIDE_PCT_PATTERN (percentage upside cite)
#   - narrative_composer._extract_dollar_figures (dollar anchor parse)
#   - analyst_tools._CONSENSUS_CITATION_RE (consensus citation match)
# ---------------------------------------------------------------------------
_TIER_B_EVIDENCE_PATTERNS: dict[str, re.Pattern] = {
    # Specific historical years (2021, 2022, etc.) — analysts cite
    # regimes by date when justifying a deviation.
    "year_mention": re.compile(r"\b(19|20)\d{2}\b"),
    # "14x", "8-10x forward", "18-19x trailing" — agent cites a specific
    # multiple value or range. Pure number+x with optional decimal.
    "multiple_spec": re.compile(r"\d+(?:\.\d+)?\s*x\b", re.I),
    # "ROTCE >22%", "FCF yield 4%", "operating margin 25%" — quantitative
    # threshold tied to a named financial metric. Bounded percentage so
    # "10x" doesn't get double-counted here.
    "metric_threshold": re.compile(
        r"\b(?:roe|rotce|roic|fcf\s*yield|operating\s*margin|"
        r"gross\s*margin|ebitda\s*margin|net\s*margin)\s*"
        r"[>≥<≤]?\s*\d+(?:\.\d+)?\s*%?",
        re.I,
    ),
    # "10-yr range", "historical floor", "cycle peak", "recession trough"
    # — appeals to a named time-window or regime feature.
    "historical_framing": re.compile(
        r"\b(?:historical|10-?yr|5-?yr|10\s*year|5\s*year|"
        r"floor|ceiling|peak|trough|range|cycle|cyclical|"
        r"downturn|recession|recovery|expansion|contraction|"
        r"regime)\b",
        re.I,
    ),
    # "sector median", "peer set", "comparable peers" — explicit comp
    # framing (the irony: this contradicts the peer-median deviation
    # check itself, but agents legitimately reason against sector vs
    # narrow peer set).
    "peer_citation": re.compile(
        r"\b(?:sector\s+(?:median|average|trades?)|peer\s+(?:median|"
        r"set|group|average)|comparable\s+peers?)\b",
        re.I,
    ),
    # Behavioral / structural claims. Absorbs the entire legacy
    # structural-token list (Q8b) so no previously-accepted rationale
    # becomes a rejection.
    "behavioral_claim": re.compile(
        r"\b(?:de-?rates?|rerating|derating|compression|expansion|"
        r"premium|discount|moat|optionality|monopoly|duopoly|"
        r"hyperscaler|platform|asset[\s-]?light|secular|"
        r"warranted|deserves|regulated|hybrid|mix[\s-]?shift)\b",
        re.I,
    ),
}


def _tier_b_evidence_match(rationale: str) -> dict[str, bool]:
    """Return a dict {category: matched} for each evidence pattern.

    Pure function — no side effects, no LLM calls. Used by
    `_validate_scenario_bundle` to decide whether a deviation >25% from
    peer median is adequately justified. Returns all-False on empty
    input (the deterministic safe default).
    """
    if not rationale:
        return {cat: False for cat in _TIER_B_EVIDENCE_PATTERNS}
    return {
        cat: bool(pat.search(rationale))
        for cat, pat in _TIER_B_EVIDENCE_PATTERNS.items()
    }


# ---------------------------------------------------------------------------
# Phase Q8g (2026-05-15) — Tier C citation-value cross-check.
#
# Self-consistency rule: when the agent cites a specific multiple RANGE
# in their forward_pe.rationale (e.g. "JPM held 9-10x in 2022 rate-shock"
# or "trades 18-19x trailing in tough periods"), verify the agent's
# chosen `forward_pe.multiple` falls within at least one cited range.
#
# Catches the failure mode where the agent constructs a historical
# justification range but picks a multiple outside it (hallucinated
# bounds). Example reject: "10-yr range 6-12x, peak 14x" + picked 18×
# → agent's cited bounds don't support their own choice.
#
# Does NOT cross-reference against any external historical data — that
# would require building a per-symbol multiples history table. This is
# the cheap-deterministic version: the agent self-bounds, we check the
# agent is internally consistent.
#
# Tolerance: 10% beyond either end of the cited range. "Trades 8-10x"
# with a 9.5× pick passes; with a 12× pick fires (12 > 10 * 1.10 = 11).
#
# Graceful no-op when the rationale cites no range (e.g. just "premium
# platform deserves rerating") — no false positives on abstract claims.
# ---------------------------------------------------------------------------
# Match patterns like "8-10x", "9.5-10x", "12 - 15x", "12–14x" (en-dash),
# "8 to 12x". Captures (lo, hi) numerics. Anchored with \b on both ends
# to avoid partial matches inside larger numbers.
_TIER_C_RANGE_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(?:-|–|—|to)\s*(\d+(?:\.\d+)?)\s*x\b",
    re.I,
)
# Tolerance applied to each end of the cited range. 10% means a cited
# 8-10x range accepts picks in [7.2, 11]. Picks above 11 or below 7.2
# fire.
_TIER_C_TOLERANCE = 0.10


def _tier_c_extract_ranges(rationale: str) -> list[tuple[float, float]]:
    """Pull (lo, hi) multiple ranges from the rationale text.

    Returns an empty list when no range pattern matches — the gate
    interprets this as "agent didn't bound themselves, no check fires"
    (graceful no-op). Multi-range rationales like "8-10x bear, 12-15x
    bull" return both tuples. Hi/lo are float values stripped of the
    'x' suffix.
    """
    if not rationale:
        return []
    out: list[tuple[float, float]] = []
    for match in _TIER_C_RANGE_RE.finditer(rationale):
        try:
            lo = float(match.group(1))
            hi = float(match.group(2))
            if lo > hi:
                # Flip transposed ranges (rare but defensive — e.g.
                # if regex captures "10-8x" from typo).
                lo, hi = hi, lo
            # Filter implausibly small (likely percentage-x typos) or
            # large (cap-violating) ranges. The hard-cap matches
            # comps_engine's _PEER_MULTIPLE_CAPS for symmetry.
            if 0.1 < lo < 200 and 0.1 < hi < 200:
                out.append((lo, hi))
        except (ValueError, TypeError):
            continue
    return out


def _tier_c_check_consistency(
    rationale: str, picked_multiple: float,
) -> tuple[bool, list[tuple[float, float]], list[tuple[float, float]]]:
    """Validate the agent's pick is within at least one cited range
    (with 10% tolerance).

    Returns (ok, all_cited_ranges, violating_ranges).
      - ok: True when no ranges cited OR pick falls within at least one
        cited range. False when ranges are cited but pick is outside
        all of them.
      - all_cited_ranges: every (lo, hi) extracted from the rationale.
      - violating_ranges: subset that the pick is OUTSIDE of (with
        tolerance applied). Useful for the rejection message.

    Pure function. Empty cited-ranges list → ok=True (no check fired).
    """
    cited = _tier_c_extract_ranges(rationale)
    if not cited:
        return True, [], []
    if not isinstance(picked_multiple, (int, float)) or picked_multiple <= 0:
        # No way to compare; don't false-positive.
        return True, cited, []
    violating: list[tuple[float, float]] = []
    pick = float(picked_multiple)
    any_within = False
    for lo, hi in cited:
        lo_tol = lo * (1.0 - _TIER_C_TOLERANCE)
        hi_tol = hi * (1.0 + _TIER_C_TOLERANCE)
        if lo_tol <= pick <= hi_tol:
            any_within = True
        else:
            violating.append((lo, hi))
    return any_within, cited, violating


# ---------------------------------------------------------------------------
# Phase 7.24/Bug 8 follow-up — filing-citation builders
#
# `bull_champion` and `adversarial_challenge` already fetch structured Item 1A
# risks and filing opportunities from `filing_risk_factors` /
# `filing_opportunities` (both carry `accession_no`). Prior to this, the tools
# fed those into the LLM prompt but discarded the structured data and returned
# only LLM prose (`rebuttals[]` / `reinforcements[]`) — the frontend
# BullBearEvidence component expects `items: [{title, body, peer_analog,
# source_line, category}]` and rendered nothing.
#
# These helpers transform the structured filing data into FilingEvidenceItem
# shape so the research card renders clickable SEC citations.
# ---------------------------------------------------------------------------


def _sec_search_url(accession: str | None, symbol: str | None) -> str | None:
    """Best-effort browsable EDGAR link.

    Phase 7.29 — previous implementation pointed at
    `https://efts.sec.gov/LATEST/search-index?q=...`, which is EDGAR's
    internal JSON API backend. Opening it in a browser dumped raw JSON
    (`{"hits":{"total":{"value":0}…}`) — exact inverse of a credibility
    pill. User report: ADBE technology_opportunity link went to the
    JSON endpoint.

    Fix: build a direct Archives filing-index URL. The first 10 digits
    of an accession number ARE the filer's CIK (SEC convention), so we
    can construct the canonical browse URL without a second lookup:

        https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/{acc_dashed}-index.htm

    This resolves to an HTML index page listing every document in the
    filing (10-K itself, exhibits, XBRL schemas, etc.) — the page an
    analyst actually wants.

    Falls back to the ticker-based browse-edgar listing when accession
    is absent; that URL works because browse-edgar accepts ticker
    symbols in the `CIK` param as a convenience. Never returns the
    JSON-API URL.
    """
    if accession:
        acc_raw = str(accession).strip()
        acc_nodash = acc_raw.replace("-", "")
        # Restore canonical dashed form: first 10 digits, then 2, then 6.
        if len(acc_nodash) == 18 and acc_nodash.isdigit():
            acc_dashed = f"{acc_nodash[:10]}-{acc_nodash[10:12]}-{acc_nodash[12:]}"
            try:
                cik_int = int(acc_nodash[:10])  # strip leading zeros
                return (
                    f"https://www.sec.gov/Archives/edgar/data/{cik_int}"
                    f"/{acc_nodash}/{acc_dashed}-index.htm"
                )
            except ValueError:
                pass
        # Accession doesn't match expected shape — drop to ticker fallback
        # below rather than emit a broken URL.
    if symbol:
        return (
            "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany"
            f"&CIK={symbol.upper()}&type=10-K&dateb=&owner=include&count=40"
        )
    return None


_RISK_CATEGORY_LABEL = {
    "technology_risk": "Technology",
    "regulatory_risk": "Regulatory",
    "competitive_risk": "Competitive",
    "supply_chain_risk": "Supply chain",
    "macro_risk": "Macro",
    "operational_risk": "Operational",
}
_OPP_CATEGORY_LABEL = {
    "technology_opportunity": "Technology",
    "regulatory_tailwind": "Regulatory",
    "market_expansion": "Market expansion",
    "demand_tailwind": "Demand",
    "competitive_advantage": "Competitive",
}


def _compute_freshness_score(as_of_iso: Any) -> tuple[float | None, str]:
    """D6 V1 (2026-05-21) — compute a 0-1 freshness score for a filing
    based on days since its as_of (filing) date.

    score = 1.0 - min(1.0, days_since / 365)

    Buckets:
      score >= 0.7 (<= ~110 days old)   → "fresh"
      0.7 > score >= 0.4 (<= ~220 days) → "recent"
      0.4 > score > 0.0 (<= 365 days)   → "stale; cross-check vs recent earnings"
      score == 0.0 (> 365 days)         → "VERY STALE; likely superseded"

    Returns (score, label) or (None, "unknown") when as_of is missing
    or unparseable.
    """
    if not as_of_iso:
        return None, "unknown"
    from datetime import datetime as _dt, timezone as _tz
    try:
        s = str(as_of_iso)
        d = _dt.fromisoformat(s.replace("Z", "+00:00")) if "T" in s else _dt.fromisoformat(s[:10])
        if d.tzinfo is None:
            d = d.replace(tzinfo=_tz.utc)
        days = max(0, (_dt.now(_tz.utc) - d).days)
    except Exception:
        return None, "unknown"
    score = max(0.0, 1.0 - min(1.0, days / 365.0))
    if score >= 0.7:
        label = "fresh"
    elif score >= 0.4:
        label = "recent"
    elif score > 0.0:
        label = "stale; cross-check vs recent earnings + news"
    else:
        label = "VERY STALE; likely superseded — downweight or skip"
    return score, label


def _safe_overlay_lookup(symbol: str | None) -> dict:
    """D6 V2 (2026-05-21) — fetch news-confirmed validity overlay for symbol.
    Returns dict keyed by (item_kind, category, title); empty when feature
    flag is off, no rows exist, or read fails (engine never raises)."""
    if not symbol:
        return {}
    try:
        if os.getenv("RISK_VALIDITY_ENABLED", "0") != "1":
            return {}
        from .risk_validity_engine import get_overlay
        return get_overlay(symbol) or {}
    except Exception as e:
        log.debug("overlay lookup failed for %s: %s", symbol, e)
        return {}


def _attach_overlay(item: dict, overlay_map: dict, item_kind: str) -> None:
    """Look up the per-item overlay verdict and attach validity_status,
    validity_weight, supersession_reason + compute effective_weight =
    freshness_score × validity_weight (default 1.0 when missing).
    Mutates item in place."""
    key = (item_kind, item.get("category") or "", item.get("title") or "")
    ov = overlay_map.get(key) if isinstance(overlay_map, dict) else None
    if isinstance(ov, dict):
        item["validity_status"] = ov.get("status") or "unknown"
        item["validity_weight"] = float(ov.get("overlay_weight") or 1.0)
        item["supersession_reason"] = ov.get("supersession_reason") or None
    else:
        item["validity_status"] = "unknown"
        item["validity_weight"] = 1.0
        item["supersession_reason"] = None
    fresh = item.get("freshness_score")
    fresh_f = float(fresh) if isinstance(fresh, (int, float)) else 1.0
    item["effective_weight"] = round(fresh_f * float(item["validity_weight"]), 4)


def _items_from_risks(
    risks: dict | None,
    symbol: str | None,
    *,
    limit: int = 4,
) -> list[dict]:
    """Build FilingEvidenceItem list from `filing_risk_factors` rows. Prefers
    HIGH-severity items across all six categories, then medium. Limit keeps
    the Thesis-tab strip compact; the LLM narrative still sits alongside."""
    if not isinstance(risks, dict):
        return []
    accession = risks.get("accession_no")
    # D1 (2026-05-20) — surface the filing date in source_line so the LA
    # and chat can see how stale the risk extraction is. Without this, an
    # 18-month-old 10-K risk factor read like a current-state assertion
    # (the AAPL/tariff case). The filing's `as_of` is stored on the row.
    filing_date_suffix = ""
    as_of_iso = risks.get("as_of") if isinstance(risks, dict) else None
    if as_of_iso:
        try:
            filing_date_suffix = f" · filed {str(as_of_iso)[:10]}"
        except Exception:
            filing_date_suffix = ""
    source_line = f"10-K Item 1A" + (f" · Accession {accession}" if accession else "") + filing_date_suffix
    source_url = _sec_search_url(accession, symbol)

    # D6 V1 — compute per-row freshness once; attached to every item
    # below so downstream consumers can machine-filter on freshness.
    freshness_score, freshness_label = _compute_freshness_score(as_of_iso)

    def _sev_rank(item: dict) -> int:
        return {"HIGH": 0, "MEDIUM": 1, "LOW": 2}.get(
            str(item.get("severity") or "").upper(), 3,
        )

    overlay_map = _safe_overlay_lookup(symbol)

    ranked: list[dict] = []
    for cat, label in _RISK_CATEGORY_LABEL.items():
        for item in risks.get(cat) or []:
            if not isinstance(item, dict):
                continue
            title = item.get("title") or item.get("name")
            body = item.get("description") or item.get("detail") or ""
            if not title or not body:
                continue
            built = {
                "title": str(title).strip(),
                "body": str(body).strip(),
                "category": cat,
                "source_line": f"{source_line} · {label}",
                "source_url": source_url,
                "peer_analog": item.get("peer_analog") or None,
                "freshness_score": freshness_score,
                "freshness_label": freshness_label,
                "_severity": _sev_rank(item),
            }
            _attach_overlay(built, overlay_map, item_kind="risk")
            ranked.append(built)
    ranked.sort(key=lambda it: it["_severity"])
    for it in ranked:
        it.pop("_severity", None)
    return ranked[:limit]


def _items_from_opportunities(
    opps: dict | None,
    symbol: str | None,
    *,
    limit: int = 4,
) -> list[dict]:
    """Build FilingEvidenceItem list from `filing_opportunities` rows. Mirrors
    `_items_from_risks`. Source section is Item 7 (MD&A) rather than 1A."""
    if not isinstance(opps, dict):
        return []
    accession = opps.get("accession_no")
    # D1 (2026-05-20) — surface the filing date so the LA / chat see how
    # stale the extraction is. Mirrors the Item 1A change in _items_from_risks.
    filing_date_suffix = ""
    as_of_iso = opps.get("as_of") if isinstance(opps, dict) else None
    if as_of_iso:
        try:
            filing_date_suffix = f" · filed {str(as_of_iso)[:10]}"
        except Exception:
            filing_date_suffix = ""
    source_line = f"10-K Item 7 (MD&A)" + (f" · Accession {accession}" if accession else "") + filing_date_suffix
    source_url = _sec_search_url(accession, symbol)
    # D6 V1 — freshness score for each opportunity item.
    freshness_score, freshness_label = _compute_freshness_score(as_of_iso)

    def _sev_rank(item: dict) -> int:
        return {"HIGH": 0, "MEDIUM": 1, "LOW": 2}.get(
            str(item.get("severity") or "").upper(), 3,
        )

    overlay_map = _safe_overlay_lookup(symbol)

    ranked: list[dict] = []
    for cat, label in _OPP_CATEGORY_LABEL.items():
        for item in opps.get(cat) or []:
            if not isinstance(item, dict):
                continue
            title = item.get("title") or item.get("name")
            body = item.get("description") or item.get("detail") or ""
            if not title or not body:
                continue
            built = {
                "title": str(title).strip(),
                "body": str(body).strip(),
                "category": cat,
                "source_line": f"{source_line} · {label}",
                "source_url": source_url,
                "peer_analog": item.get("peer_analog") or None,
                "freshness_score": freshness_score,
                "freshness_label": freshness_label,
                "_severity": _sev_rank(item),
            }
            _attach_overlay(built, overlay_map, item_kind="opportunity")
            ranked.append(built)
    ranked.sort(key=lambda it: it["_severity"])
    for it in ranked:
        it.pop("_severity", None)
    return ranked[:limit]


# ---------------------------------------------------------------------------
# Feature flags (re-read at call-time so tests can monkeypatch env vars)
# ---------------------------------------------------------------------------


def _flag(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).lower() in ("1", "true", "yes")


def _assumption_override_enabled() -> bool:
    """Level 2 gate: propose_assumption_override tool + run_overrides precedence."""
    return _flag("ASSUMPTION_OVERRIDE_TOOL_ENABLED")


def _scenario_pipeline_enabled() -> bool:
    """Phase 7.5 gate: the 4 new scenario-authoring tools (understand_symbol,
    propose_scenarios, run_scenario_valuation, reconcile_scenario_methods)
    are only surfaced to the agent when this is on. Legacy canonical_targets
    path stays available when off."""
    return _flag("LA_SCENARIO_PIPELINE")


def _forward_demand_enabled() -> bool:
    """Phase 4a gate (real-economy depth program): the get_forward_demand tool.
    Surfaces an INDEPENDENT forward-demand read (real-economy substrate +
    industry demand/supply model + cross-sector value chain) the agent can
    DIVERGE from consensus on. Off until the substrate + industry_outlook data
    are live in prod."""
    return _flag("LA_FORWARD_DEMAND_TOOL_ENABLED")


# Fields the Lead Analyst is allowed to override mid-run via the Level-2 tool.
# Keep this tight — the goal is to let the agent calibrate the handful of
# assumptions that drive DCF output, not to rewrite the whole model.
_OVERRIDABLE_FIELDS: tuple[str, ...] = (
    "growth_base",
    "growth_bull",
    "growth_bear",
    "margin_start",
    "margin_y5",
    "exit_multiple",
    "terminal_growth",
    "wacc_risk_free",
    "wacc_beta",
    "wacc_cost_of_debt",
)


# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------

_TOOLS: list[dict[str, Any]] = []


def _register(name: str, description: str, input_schema: dict, handler):
    """Register an analyst tool."""
    _TOOLS.append({
        "name": name,
        "description": description,
        "input_schema": input_schema,
        "handler": handler,
    })


# Tool names that are only surfaced to the agent when their feature flag is on.
_FLAG_GATED_TOOLS: dict[str, Any] = {
    "propose_assumption_override": _assumption_override_enabled,
    # Phase 7.5 — scenario pipeline tools. All four gate on the same flag
    # so the agent either sees the full pipeline or none of it.
    "understand_symbol": _scenario_pipeline_enabled,
    "propose_scenarios": _scenario_pipeline_enabled,
    "run_scenario_valuation": _scenario_pipeline_enabled,
    "reconcile_scenario_methods": _scenario_pipeline_enabled,
    # Phase 4a — real-economy forward-demand tool (ship-dark until data live).
    "get_forward_demand": _forward_demand_enabled,
}


def get_analyst_tool_definitions() -> list[dict]:
    """Return tools in Anthropic API format for Claude tool_use.

    Flag-gated tools are filtered out when their flag is off so the agent
    never sees them — keeps the tool surface clean and avoids accidental
    invocations of disabled capabilities.
    """
    out = []
    for t in _TOOLS:
        gate = _FLAG_GATED_TOOLS.get(t["name"])
        if gate is not None and not gate():
            continue
        out.append({
            "name": t["name"],
            "description": t["description"],
            "input_schema": t["input_schema"],
        })
    return out


def run_analyst_tool(name: str, params: dict, **kwargs) -> dict:
    """Execute a tool by name. kwargs passed through to handler (e.g. symbol, conn)."""
    for t in _TOOLS:
        if t["name"] == name:
            try:
                result = t["handler"](params, **kwargs)
                return result
            except Exception as e:
                log.exception("analyst tool %s failed: %s", name, e)
                return {"error": str(e)}
    return {"error": f"Unknown tool: {name}"}


# ---------------------------------------------------------------------------
# Phase 7.2b / 7.2c — Deterministic scenario triad helpers
# ---------------------------------------------------------------------------
# The triad is the canonical source for target_low / target_base / target_high
# in the finalize_report verdict. Two sources, in cascade order:
#   1. segment-weighted sum-of-parts (preferred when company_segments has ≥2
#      segments for the symbol — multi-segment businesses like UBER have
#      radically different unit economics per segment, and aggregate DCF
#      averages these to the symbol's detriment);
#   2. aggregate single-company DCF (fallback — the historical behaviour;
#      fires for pure-plays and symbols without FMP segment data).


def _compute_aggregate_triad(
    historical: dict,
    consensus_anchor: dict | None,
    wacc: float,
    dcf_assumptions: dict,
    wacc_curve_bps: list[int] | None,
    growth_overrides: list[float] | None,
) -> dict:
    """Run bear/base/bull scenarios on the consolidated company financials.

    Each scenario goes through _project_scenario with identical calibrated
    inputs (dcf_assumptions + wacc). Deterministic across runs. Returns a
    dict shaped {bear, base, bull} with per-scenario implied_price + ev.
    """
    from .forward_model import _project_scenario

    triad: dict[str, dict] = {}
    for scen in ("bear", "base", "bull"):
        try:
            # For bear/bull, restore the unmutated hist CAGR — caller-supplied
            # year-by-year growth_overrides are base-case tactical adjustments
            # and shouldn't leak into bull/bear scenarios.
            _hist_for_scen = dict(historical)
            if scen != "base" and growth_overrides:
                if "rev_cagr_5y_original" in _hist_for_scen:
                    _hist_for_scen["rev_cagr_5y"] = _hist_for_scen["rev_cagr_5y_original"]
            _scen_effective_anchor = (
                None if (scen != "base" or growth_overrides) else consensus_anchor
            )
            _scen_result = _project_scenario(
                historical=_hist_for_scen,
                scenario=scen,
                consensus_anchor=_scen_effective_anchor,
                wacc=wacc,
                assumptions=dcf_assumptions if dcf_assumptions else None,
                wacc_curve_bps=wacc_curve_bps,
            )
            triad[scen] = {
                "implied_price": _scen_result.get("implied_price"),
                "rev_cagr": _scen_result.get("rev_cagr"),
                "margin_y5": _scen_result.get("margin_y5"),
                "ev": _scen_result.get("ev"),
            }
        except Exception as exc:
            log.warning("aggregate triad scenario %s failed: %s", scen, exc)
            triad[scen] = {"error": str(exc)}
    return triad


def _per_segment_cagr_from_history(segs_hist: dict) -> dict:
    """Compute per-segment revenue CAGR from multi-period history.

    `segs_hist` shape: {period_end: [{name, revenue}, ...], ...}. Returns
    {segment_name: cagr_float}. Mirrors the inline math in _handle_segment_model
    (auto_seed path) — lifted here so the triad + tool handler share one
    source of truth.
    """
    if not segs_hist or len(segs_hist) < 2:
        return {}
    periods = sorted(segs_hist.keys())  # ascending: oldest → newest
    n_years_span = max(len(periods) - 1, 1)

    # Build a name → list-of-revenues-in-chronological-order map.
    by_name: dict[str, list[float]] = {}
    for p in periods:
        for row in segs_hist.get(p, []) or []:
            nm = row.get("name")
            rev = row.get("revenue")
            if nm and isinstance(rev, (int, float)) and rev > 0:
                by_name.setdefault(nm, []).append(float(rev))

    cagrs: dict[str, float] = {}
    for nm, revs in by_name.items():
        if len(revs) < 2:
            continue
        old_rev, new_rev = revs[0], revs[-1]
        if old_rev > 0 and new_rev > 0:
            try:
                cagrs[nm] = (new_rev / old_rev) ** (1.0 / n_years_span) - 1.0
            except Exception:
                continue
    return cagrs


def _compute_segment_triad(
    symbol: str,
    dcf_assumptions: dict,
    wacc: float,
    wacc_curve_bps: list[int] | None,
    conn,
    consolidated_hist: dict,
) -> dict | None:
    """Sum-of-parts scenario triad. One _project_scenario call per segment
    per scenario. Segment EVs summed → equity value → implied_price.

    Returns None when segment data is unavailable (< 2 segments, missing
    shares, etc.) — caller falls back to aggregate triad.
    """
    from .segment_engine import (
        get_segment_historicals,
        get_segment_history_multi_period,
    )
    from .forward_model import _project_scenario

    try:
        segs_now = get_segment_historicals(symbol, conn, axis="product") or []
    except Exception as exc:
        log.warning("segment triad: get_segment_historicals failed for %s: %s", symbol, exc)
        return None
    if len(segs_now) < 2:
        return None

    shares = consolidated_hist.get("shares_outstanding")
    if not shares or shares <= 0:
        return None

    try:
        segs_hist = get_segment_history_multi_period(symbol, conn, n_periods=5, axis="product") or {}
    except Exception:
        segs_hist = {}

    per_segment_cagr = _per_segment_cagr_from_history(segs_hist)
    consol_margin = consolidated_hist.get("ebitda_margin_avg") or 0.15
    consol_capex_pct = consolidated_hist.get("capex_pct_rev_avg") or 0.04
    consol_nwc_pct = consolidated_hist.get("nwc_delta_approx") or 0.02
    consol_tax = consolidated_hist.get("effective_tax_rate")
    consol_std = consolidated_hist.get("rev_std_dev") or 0.05
    consol_base_cagr = consolidated_hist.get("rev_cagr_5y") or 0.05
    # net_debt = total_debt - cash (mirrors _project_scenario's own derivation).
    # Subtracted ONCE after summing segment EVs.
    _total_debt = consolidated_hist.get("total_debt") or 0.0
    _cash = consolidated_hist.get("cash_and_equivalents") or consolidated_hist.get("cash") or 0.0
    net_debt = float(_total_debt) - float(_cash)

    triad: dict[str, dict] = {}
    for scen in ("bear", "base", "bull"):
        total_ev = 0.0
        per_seg_detail: list[dict] = []
        ok = True
        for seg in segs_now:
            seg_name = seg.get("name") or "segment"
            seg_rev = seg.get("current_revenue")
            if not isinstance(seg_rev, (int, float)) or seg_rev <= 0:
                continue
            seg_margin = seg.get("ebitda_margin") or consol_margin
            seg_cagr = per_segment_cagr.get(seg_name, consol_base_cagr)
            seg_hist = {
                "latest_revenue":       float(seg_rev),
                "rev_cagr_5y":          float(seg_cagr),
                "rev_std_dev":          float(consol_std),
                "ebitda_margin_avg":    float(seg_margin),
                "ebitda_margin_latest": float(seg_margin),
                "ebitda_margin_trend":  0.0,
                "capex_pct_rev_avg":    float(consol_capex_pct),
                "nwc_delta_approx":     float(consol_nwc_pct),
                "effective_tax_rate":   consol_tax,
                "share_growth_annual":  0.0,
                "shares_outstanding":   float(shares),
                # Pass zero debt per-segment so _project_scenario's
                # internal EV→equity adjustment is a no-op. We subtract
                # the consolidated net_debt ONCE after summing segments
                # (otherwise each of N segment calls subtracts the full
                # net_debt → N× over-subtraction and bear prices that
                # are artificially low).
                "total_debt":           0.0,
                "cash_and_equivalents": 0.0,
                "cash":                 0.0,
            }
            try:
                seg_result = _project_scenario(
                    historical=seg_hist,
                    scenario=scen,
                    consensus_anchor=None,
                    wacc=wacc,
                    assumptions=dcf_assumptions if dcf_assumptions else None,
                    wacc_curve_bps=wacc_curve_bps,
                )
            except Exception as exc:
                log.warning(
                    "segment triad: _project_scenario failed for %s/%s/%s: %s",
                    symbol, seg_name, scen, exc,
                )
                ok = False
                break
            # _project_scenario returns `intrinsic_value` (total equity value)
            # and `implied_price` (intrinsic_value / shares_outstanding after
            # dilution). Since we pass shares_outstanding=total_shares for each
            # segment and share_growth_annual=0, summing segment intrinsic_value
            # gives total equity contributed by all segments. Dividing once at
            # the end by total shares gives the final per-share implied price.
            seg_iv = seg_result.get("intrinsic_value")
            try:
                seg_iv = float(seg_iv) if seg_iv is not None else 0.0
            except (TypeError, ValueError):
                seg_iv = 0.0
            total_ev += seg_iv
            per_seg_detail.append({
                "name": seg_name,
                "current_revenue": float(seg_rev),
                "rev_cagr": seg_result.get("revenue_cagr") or seg_result.get("rev_cagr"),
                "margin_y5": seg_result.get("ebitda_margin_y5") or seg_result.get("margin_y5"),
                "intrinsic_value": round(seg_iv, 2),
                "implied_price": seg_result.get("implied_price"),
            })

        if not ok:
            return None

        # net_debt already factored in per-segment _project_scenario's
        # intrinsic_value computation? Actually no — _project_scenario
        # doesn't know about net_debt; we'd need to subtract it once here.
        # But the consolidated balance sheet carries the company's debt,
        # not a per-segment allocation. For V1: subtract total net_debt
        # once from the summed segment intrinsic values.
        equity_value = max(total_ev - float(net_debt), 0.0)
        implied_price = (equity_value / float(shares)) if shares and shares > 0 else None
        triad[scen] = {
            "implied_price": round(implied_price, 4) if implied_price is not None else None,
            "total_equity_value": round(equity_value, 2),
            "gross_intrinsic_value": round(total_ev, 2),
            "net_debt": round(float(net_debt), 2),
            "segments": per_seg_detail,
        }

    # Final sanity: all three scenarios produced a numeric price.
    if not all(
        isinstance(triad[s].get("implied_price"), (int, float)) and triad[s]["implied_price"] > 0
        for s in ("bear", "base", "bull")
    ):
        return None
    return triad


def _compute_blended_scenario_triad(
    dcf_triad: dict | None,
    blended_target: float | None,
) -> dict | None:
    """Phase 7.4 — Anchor the canonical triad to the multi-method blended
    target instead of the raw DCF base. Bull/bear are scaled from the DCF
    triad's dispersion ratio so the scenario width signal is preserved
    even though the anchor is multi-method.

    Why: aggregate / segment DCF systematically reads below market on
    premium-multiple mature names (JNJ DCF $127 vs blended $194 vs
    market $243). The `blended_valuation` already weights DCF + Forward
    P/E + consensus + peer regression — we just need the canonical
    triad to reuse it.

    Returns a dict shaped {bear, base, bull} with implied_price + the
    DCF-derived dispersion ratio per scenario for traceability. Returns
    None when inputs are insufficient (no blended_target, broken DCF
    triad, etc.) — caller falls back to segment_weighted / aggregate_dcf.
    """
    if not (
        isinstance(dcf_triad, dict)
        and isinstance(dcf_triad.get("base"), dict)
        and isinstance(dcf_triad.get("bear"), dict)
        and isinstance(dcf_triad.get("bull"), dict)
        and isinstance(blended_target, (int, float))
        and blended_target > 0
    ):
        return None

    dcf_base = dcf_triad["base"].get("implied_price")
    dcf_bear = dcf_triad["bear"].get("implied_price")
    dcf_bull = dcf_triad["bull"].get("implied_price")
    if not all(isinstance(p, (int, float)) and p > 0 for p in (dcf_base, dcf_bear, dcf_bull)):
        return None

    base = float(blended_target)
    dcf_base_f = float(dcf_base)

    # DCF reliability gate: when the DCF is more than 3× off the blended
    # target either way, the DCF scenarios are too unstable to use as the
    # dispersion source. Fall back to a sector-typical ±25% band on the
    # blended anchor (covers TSLA-style DCF=$0.01 collapses).
    dcf_reliable = (
        dcf_base_f >= 0.10
        and 0.33 < (base / dcf_base_f) < 3.0
    )
    if not dcf_reliable:
        return {
            "bear": {
                "implied_price": round(base * 0.75, 2),
                "source": "blended_minus_25pct_dispersion",
            },
            "base": {
                "implied_price": round(base, 2),
                "source": "blended",
            },
            "bull": {
                "implied_price": round(base * 1.25, 2),
                "source": "blended_plus_25pct_dispersion",
            },
        }

    # Reliable DCF — scale bull/bear from the DCF dispersion ratios.
    bear = base * (float(dcf_bear) / dcf_base_f)
    bull = base * (float(dcf_bull) / dcf_base_f)
    return {
        "bear": {
            "implied_price": round(bear, 2),
            "source_dcf_price": round(float(dcf_bear), 2),
            "scale_ratio": round(float(dcf_bear) / dcf_base_f, 4),
        },
        "base": {
            "implied_price": round(base, 2),
            "source": "blended",
        },
        "bull": {
            "implied_price": round(bull, 2),
            "source_dcf_price": round(float(dcf_bull), 2),
            "scale_ratio": round(float(dcf_bull) / dcf_base_f, 4),
        },
    }


def _compute_forward_pe_triad(forward_pe_valuation: dict | None) -> dict | None:
    """Phase 7.4 — fallback triad for sector_bypass symbols (banks, REITs,
    insurance) where DCF doesn't apply. Uses the Forward P/E target as
    the base; ±20% bear / +15% bull to reflect typical sector re-/derating
    bands. Returns None when no Forward P/E available.
    """
    if not isinstance(forward_pe_valuation, dict):
        return None
    fpe_price = forward_pe_valuation.get("implied_price")
    if not (isinstance(fpe_price, (int, float)) and fpe_price > 0):
        return None
    base = float(fpe_price)
    return {
        "bear": {
            "implied_price": round(base * 0.80, 2),
            "source": "forward_pe_minus_20pct_derating",
        },
        "base": {
            "implied_price": round(base, 2),
            "source": "forward_pe",
        },
        "bull": {
            "implied_price": round(base * 1.15, 2),
            "source": "forward_pe_plus_15pct_rerating",
        },
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fetch_market_cap(symbol: str, conn) -> float:
    """Fetch market cap from screen_results, default to large-cap if unavailable."""
    try:
        from sqlalchemy import text
        row = conn.execute(text("""
            SELECT market_cap FROM screen_results
            WHERE symbol = :sym
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": symbol}).fetchone()
        if row and row[0] is not None:
            return float(row[0])
    except Exception:
        pass
    return 1e10  # default large-cap assumption


# ---------------------------------------------------------------------------
# Sector helpers for DCF bypass + forward P/E
# ---------------------------------------------------------------------------

# Sectors where traditional EBITDA-based DCF is inappropriate
_SECTOR_DCF_SKIP = {
    "Financial Services", "Banks", "Insurance", "Diversified Financials",
    "Real Estate", "REITs", "Mortgage Finance",
    # Also match common FMP/screen_results sector values
    "Financial", "Banking",
}


def _infer_sector(symbol: str, conn) -> str | None:
    """Infer sector from screen_results or symbol_enrichment."""
    from sqlalchemy import text
    try:
        row = conn.execute(text("""
            SELECT sector FROM screen_results
            WHERE symbol = :sym AND sector IS NOT NULL
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": symbol}).fetchone()
        if row and row[0]:
            return str(row[0])
    except Exception:
        pass
    try:
        row = conn.execute(text("""
            SELECT sector FROM symbol_enrichment
            WHERE symbol = :sym AND sector IS NOT NULL
            LIMIT 1
        """), {"sym": symbol}).fetchone()
        if row and row[0]:
            return str(row[0])
    except Exception:
        pass
    return None


def _get_sector_methods(sector: str) -> list[str]:
    """Return recommended valuation methods for sectors where DCF is inappropriate."""
    s = (sector or "").lower()
    if any(k in s for k in ("bank", "financial")):
        return ["P/B vs ROE regression", "Excess return model", "Dividend discount", "Forward P/E"]
    if any(k in s for k in ("real estate", "reit")):
        return ["P/FFO yield", "NAV premium/discount", "Dividend discount", "EV/EBITDA"]
    if "insurance" in s:
        return ["P/B vs ROE", "Combined ratio analysis", "Dividend discount", "Forward P/E"]
    return ["Forward P/E", "EV/EBITDA", "Peer multiples"]


# Sector median forward P/E multiples (approximate, updated periodically)
_SECTOR_MEDIAN_PE: dict[str, float] = {
    "Technology": 28.0,
    "Communication Services": 22.0,
    "Healthcare": 22.0,
    "Consumer Cyclical": 20.0,
    "Consumer Defensive": 20.0,
    "Industrials": 19.0,
    "Basic Materials": 15.0,
    "Energy": 12.0,
    "Utilities": 17.0,
    "Real Estate": 35.0,   # P/FFO, but fallback if used
    "Financial Services": 12.0,
    "Financial": 12.0,
}


def _get_sector_median_pe(sector: str | None) -> float:
    """Return approximate sector median P/E. Falls back to 18x."""
    if not sector:
        return 18.0
    # Try exact match first, then substring match
    if sector in _SECTOR_MEDIAN_PE:
        return _SECTOR_MEDIAN_PE[sector]
    s_lower = sector.lower()
    for key, val in _SECTOR_MEDIAN_PE.items():
        if key.lower() in s_lower or s_lower in key.lower():
            return val
    return 18.0


# ===========================================================================
# Tool 1: select_framework
# ===========================================================================

# Business model → recommended valuation frameworks + key metrics.
# Extends the existing _valuation_policy_for_sector() in analyst.py but
# covers 15+ archetypes instead of 5 sector categories.
FRAMEWORK_MAP: dict[str, dict[str, Any]] = {
    "saas": {
        "primary_frameworks": ["rule_of_40_dcf", "ev_revenue_regression"],
        "secondary_frameworks": ["peg_ratio", "fcf_yield"],
        "key_metrics": ["arr_growth", "net_retention", "gross_margin", "fcf_margin"],
        "terminal_value_method": "exit_multiple",
        "exit_multiple_range": [15, 25],
        "notes": "SaaS valued on growth + efficiency. Rule of 40 = rev growth + FCF margin > 40%.",
    },
    "marketplace": {
        "primary_frameworks": ["gmv_take_rate_dcf", "ev_revenue_regression"],
        "secondary_frameworks": ["peg_ratio", "sector_pe"],
        "key_metrics": ["gmv_growth", "take_rate", "contribution_margin", "buyer_seller_ratio"],
        "terminal_value_method": "exit_multiple",
        "exit_multiple_range": [12, 20],
        "notes": "Marketplace valued on GMV × take rate trajectory. Network effects drive moat.",
    },
    "fintech": {
        "primary_frameworks": ["revenue_dcf", "ev_revenue_regression"],
        "secondary_frameworks": ["peg_ratio", "fcf_yield"],
        "key_metrics": ["tpv_growth", "revenue_per_transaction", "net_revenue_retention"],
        "terminal_value_method": "exit_multiple",
        "exit_multiple_range": [12, 20],
        "notes": "Fintech blends tech multiples with financial services regulation risk.",
    },
    "bank": {
        "primary_frameworks": ["excess_return_model", "price_to_book_regression"],
        "secondary_frameworks": ["dividend_discount", "earnings_yield"],
        "key_metrics": ["nim", "efficiency_ratio", "cet1_ratio", "npl_ratio", "roe"],
        "terminal_value_method": "gordon_growth",
        "exit_multiple_range": [8, 12],
        "notes": "Banks valued on ROE vs cost of equity. P/B justified by ROE spread.",
    },
    "insurance": {
        "primary_frameworks": ["price_to_book_regression", "earnings_yield"],
        "secondary_frameworks": ["dividend_discount", "sector_pe"],
        "key_metrics": ["combined_ratio", "investment_yield", "reserve_adequacy", "roe"],
        "terminal_value_method": "gordon_growth",
        "exit_multiple_range": [8, 12],
        "notes": "Insurance valued on underwriting profitability + investment returns.",
    },
    "reit": {
        "primary_frameworks": ["ffo_yield", "nav_premium_discount"],
        "secondary_frameworks": ["dividend_discount", "sector_ev_ebitda"],
        "key_metrics": ["ffo_per_share", "occupancy", "same_store_noi_growth", "cap_rate"],
        "terminal_value_method": "exit_multiple",
        "exit_multiple_range": [14, 20],
        "notes": "REITs valued on FFO yield and NAV. High leverage is structural, not a red flag.",
    },
    "utility": {
        "primary_frameworks": ["dividend_discount", "rate_base_model"],
        "secondary_frameworks": ["earnings_yield", "sector_pe"],
        "key_metrics": ["rate_base_growth", "allowed_roe", "payout_ratio", "capex_to_rate_base"],
        "terminal_value_method": "gordon_growth",
        "exit_multiple_range": [12, 16],
        "notes": "Utilities valued on regulated rate base + allowed ROE. Stable, bond-like.",
    },
    "consumer_staple": {
        "primary_frameworks": ["dcf_with_brand_premium", "sector_pe"],
        "secondary_frameworks": ["fcf_yield", "dividend_discount"],
        "key_metrics": ["organic_growth", "gross_margin", "pricing_power", "market_share"],
        "terminal_value_method": "blend",
        "exit_multiple_range": [14, 20],
        "notes": "Staples valued on brand moat + pricing power. Low growth but high predictability.",
    },
    "consumer_discretionary": {
        "primary_frameworks": ["revenue_dcf", "sector_pe"],
        "secondary_frameworks": ["ev_ebitda", "same_store_sales"],
        "key_metrics": ["sss_growth", "digital_penetration", "inventory_turns", "brand_momentum"],
        "terminal_value_method": "blend",
        "exit_multiple_range": [10, 18],
        "notes": "Discretionary cyclical — use mid-cycle margins. Watch inventory and comp sales.",
    },
    "industrial": {
        "primary_frameworks": ["revenue_dcf", "ev_ebitda"],
        "secondary_frameworks": ["sector_pe", "fcf_yield"],
        "key_metrics": ["organic_growth", "book_to_bill", "backlog", "margin_expansion"],
        "terminal_value_method": "blend",
        "exit_multiple_range": [10, 16],
        "notes": "Industrials: watch order book + backlog for forward visibility.",
    },
    "healthcare_pharma": {
        "primary_frameworks": ["sum_of_parts_dcf", "pipeline_npv"],
        "secondary_frameworks": ["sector_pe", "ev_ebitda"],
        "key_metrics": ["patent_cliff_exposure", "pipeline_value", "r_and_d_productivity"],
        "terminal_value_method": "exit_multiple",
        "exit_multiple_range": [10, 16],
        "notes": "Pharma: value existing drugs (DCF) + pipeline (risk-adjusted NPV). Patent cliff is key risk.",
    },
    "healthcare_devices": {
        "primary_frameworks": ["revenue_dcf", "ev_revenue_regression"],
        "secondary_frameworks": ["sector_pe", "peg_ratio"],
        "key_metrics": ["organic_growth", "gross_margin", "r_and_d_intensity", "regulatory_pipeline"],
        "terminal_value_method": "exit_multiple",
        "exit_multiple_range": [14, 22],
        "notes": "Med devices: recurring revenue from consumables. High barriers to entry.",
    },
    "biotech": {
        "primary_frameworks": ["pipeline_npv", "ev_to_cash"],
        "secondary_frameworks": ["milestone_valuation"],
        "key_metrics": ["cash_runway_months", "pipeline_phase_distribution", "partnership_value"],
        "terminal_value_method": "exit_multiple",
        "exit_multiple_range": [8, 20],
        "notes": "Biotech: binary outcomes. Value = Σ(pipeline probability × peak sales NPV) + cash.",
    },
    "energy": {
        "primary_frameworks": ["nav_reserve_model", "ev_ebitda"],
        "secondary_frameworks": ["fcf_yield", "dividend_discount"],
        "key_metrics": ["reserve_life", "production_decline_rate", "breakeven_price", "fcf_per_boe"],
        "terminal_value_method": "gordon_growth",
        "exit_multiple_range": [4, 8],
        "notes": "Energy: valued on reserves + commodity price. Use mid-cycle pricing, not spot.",
    },
    "mining": {
        "primary_frameworks": ["nav_reserve_model", "ev_ebitda"],
        "secondary_frameworks": ["fcf_yield", "price_to_nav"],
        "key_metrics": ["reserve_life", "aisc_per_oz", "production_growth", "commodity_exposure"],
        "terminal_value_method": "gordon_growth",
        "exit_multiple_range": [4, 8],
        "notes": "Mining: similar to energy. All-in sustaining cost is the key metric.",
    },
    "general": {
        "primary_frameworks": ["revenue_dcf", "sector_pe"],
        "secondary_frameworks": ["ev_ebitda", "fcf_yield", "peg_ratio"],
        "key_metrics": ["revenue_growth", "ebitda_margin", "roic", "fcf_conversion"],
        "terminal_value_method": "blend",
        "exit_multiple_range": [10, 16],
        "notes": "Default framework. Multi-method blend with equal weights.",
    },
}


_SECTOR_TO_ARCHETYPE: dict[str, str] = {
    "technology": "saas", "communication services": "saas",
    "financial services": "bank", "banks": "bank", "banking": "bank",
    "insurance": "insurance", "diversified financials": "bank",
    "real estate": "reit", "reits": "reit", "mortgage finance": "reit",
    "utilities": "utility",
    "consumer defensive": "consumer_staple", "consumer staples": "consumer_staple",
    "consumer cyclical": "consumer_discretionary",
    "consumer discretionary": "consumer_discretionary",
    "industrials": "industrial",
    "healthcare": "healthcare_pharma",
    "energy": "energy", "basic materials": "mining",
}


def get_framework_for_sector(sector: str | None) -> dict[str, Any] | None:
    """Map a sector name to its recommended FRAMEWORK_MAP entry.

    Returns the framework dict or None if sector is unknown.
    Called by lead_analyst.py to inject framework into the system prompt.
    """
    if not sector:
        return None
    archetype = _SECTOR_TO_ARCHETYPE.get(sector.lower(), "general")
    return FRAMEWORK_MAP.get(archetype, FRAMEWORK_MAP["general"])


def _handle_select_framework(params: dict, **kwargs) -> dict:
    """Select valuation framework based on business model type."""
    biz_type = params.get("business_model_type", "general")
    key_drivers = params.get("key_value_drivers", [])

    framework = FRAMEWORK_MAP.get(biz_type, FRAMEWORK_MAP["general"])

    return {
        "business_model_type": biz_type,
        "primary_frameworks": framework["primary_frameworks"],
        "secondary_frameworks": framework["secondary_frameworks"],
        "key_metrics": framework["key_metrics"],
        "terminal_value_method": framework["terminal_value_method"],
        "exit_multiple_range": framework["exit_multiple_range"],
        "notes": framework["notes"],
        "key_value_drivers_acknowledged": key_drivers,
    }


_register(
    name="select_framework",
    description=(
        "Select the appropriate valuation framework(s) for this company based on "
        "its business model, sector, and available data. Call this FIRST to determine "
        "which analytical approach to use."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "business_model_type": {
                "type": "string",
                "enum": list(FRAMEWORK_MAP.keys()),
                "description": "Primary business model archetype",
            },
            "key_value_drivers": {
                "type": "array",
                "items": {"type": "string"},
                "description": "What drives value: e.g., ['subscriber_growth', 'arpu', 'churn'] for SaaS",
            },
        },
        "required": ["business_model_type"],
    },
    handler=_handle_select_framework,
)


# ===========================================================================
# Tool 2: run_custom_dcf
# ===========================================================================

def _handle_run_custom_dcf(params: dict, **kwargs) -> dict:
    """Run DCF with custom assumptions. Wraps forward_model._project_scenario.

    Precedence for every assumption (highest wins):
      1. `run_overrides` dict in kwargs (Level-2 propose_assumption_override tool)
      2. caller-passed `params["*_override"]` (explicit tool arg from the agent)
      3. calibrated row in `symbol_assumptions` (deterministic calibrator — L1)
      4. forward_model module defaults (hardcoded globals)

    A tick-by-tick `assumptions_provenance` dict is included in the result so
    downstream consumers (the agent reading its own tool output, the Lead
    Analyst trace log) can see which layer won for each field.
    """
    symbol = kwargs.get("symbol", "UNKNOWN")

    from .forward_model import (
        _extract_historical,
        _compute_wacc,
        _project_scenario,
        _load_symbol_assumptions,
    )
    from ..db import get_engine
    from sqlalchemy import text

    conn = kwargs.get("conn")
    eng = kwargs.get("db_engine")
    owns_conn = False

    if conn is None:
        eng = eng or get_engine()
        conn = eng.connect()
        owns_conn = True

    try:
        # P1: Sector-aware DCF bypass — banks, REITs, insurance don't have
        # meaningful EBITDA, so a traditional DCF is misleading.
        sector = params.get("sector") or _infer_sector(symbol, conn)
        if sector and sector in _SECTOR_DCF_SKIP:
            # Still provide forward P/E valuation if consensus available
            result = {
                "status": "sector_bypass",
                "sector": sector,
                "symbol": symbol,
                "message": (
                    f"Traditional DCF is not appropriate for {sector} companies. "
                    f"Use sector-specific valuation methods instead."
                ),
                "recommended_methods": _get_sector_methods(sector),
            }
            # Try to add forward P/E even for bypassed sectors
            try:
                from .consensus_engine import fetch_consensus_signals
                consensus = fetch_consensus_signals(symbol)
                if consensus and consensus.get("ntm_eps_est") and consensus["ntm_eps_est"] > 0:
                    eps_fwd = float(consensus["ntm_eps_est"])
                    sector_pe = _get_sector_median_pe(sector)
                    fwd_pe_target = eps_fwd * sector_pe
                    result["forward_pe_valuation"] = {
                        "eps_ntm": round(eps_fwd, 2),
                        "sector_median_pe": sector_pe,
                        "implied_price": round(fwd_pe_target, 2),
                        "method": "Forward P/E",
                    }
            except Exception:
                pass
            # Phase 7.4 — emit canonical_targets from Forward P/E when the
            # agent asked for the triad. Banks / REITs / insurance would
            # otherwise get a `None` triad and force the LA to synthesize
            # targets on its own, which reintroduces Phase 7.2b variance.
            if params.get("return_triad"):
                fpe_triad = _compute_forward_pe_triad(result.get("forward_pe_valuation"))
                if fpe_triad:
                    result["forward_pe_scenario_triad"] = fpe_triad
                    fpe_base = fpe_triad["base"].get("implied_price")
                    fpe_bear = fpe_triad["bear"].get("implied_price")
                    fpe_bull = fpe_triad["bull"].get("implied_price")
                    result["canonical_targets"] = {
                        "target_low": round(float(fpe_bear), 2),
                        "target_base": round(float(fpe_base), 2),
                        "target_high": round(float(fpe_bull), 2),
                        "source": "forward_pe_only",
                        "note": (
                            "Forward P/E anchor (DCF not applicable for this sector — "
                            f"{sector}). Base = consensus NTM EPS × sector median P/E. "
                            "Bear = base × 0.80 (typical derating); bull = base × 1.15 "
                            "(typical rerating). Deterministic across runs."
                        ),
                    }
            return result

        # Get historical data for the symbol
        historical = _extract_historical(symbol, conn)
        if historical is None:
            return {"error": f"No historical data for {symbol}"}

        # P3: Fetch consensus for anchoring + forward P/E cross-check
        consensus_data = None
        try:
            from .consensus_engine import fetch_consensus_signals
            consensus_data = fetch_consensus_signals(symbol)
        except Exception:
            pass

        # Build consensus anchor for _project_scenario
        consensus_anchor = None
        if consensus_data:
            consensus_anchor = {}
            if consensus_data.get("ntm_eps_est"):
                consensus_anchor["eps_ntm"] = consensus_data["ntm_eps_est"]
            if consensus_data.get("ntm_rev_est"):
                consensus_anchor["rev_ntm"] = consensus_data["ntm_rev_est"]
            # Only pass if we have meaningful data
            if not consensus_anchor:
                consensus_anchor = None

        # Apply overrides
        growth_overrides = params.get("revenue_growth_overrides")
        margin_overrides = params.get("margin_trajectory")
        wacc_override = params.get("wacc_override")
        tg_override = params.get("terminal_growth")
        tm_override = params.get("terminal_multiple")
        years = params.get("years", 5)

        # If year-by-year growth overrides provided, compute effective CAGR
        # and pass to _project_scenario
        if growth_overrides:
            # Store original values, we'll override the historical dict
            historical["rev_cagr_5y_original"] = historical.get("rev_cagr_5y")
            # Use average of provided growth rates as the effective CAGR
            historical["rev_cagr_5y"] = sum(growth_overrides) / len(growth_overrides)

        if margin_overrides and len(margin_overrides) > 0:
            historical["ebitda_margin_avg_original"] = historical.get("ebitda_margin_avg")
            historical["ebitda_margin_latest"] = margin_overrides[0]
            # Compute trend from trajectory
            if len(margin_overrides) >= 2:
                historical["ebitda_margin_trend"] = (
                    (margin_overrides[-1] - margin_overrides[0]) / max(len(margin_overrides) - 1, 1)
                )

        # Get market cap for WACC size premium
        market_cap = _fetch_market_cap(symbol, conn)

        # ── Load calibrated assumptions (Level 1) ───────────────────────
        # Returns None when the calibrator hasn't been run for this symbol
        # or when ASSUMPTION_CALIBRATOR_ENABLED is off — in that case every
        # field falls through to module defaults (pre-calibration behaviour).
        region = params.get("region") or "us"
        calibrated = _load_symbol_assumptions(symbol, region=region, conn=conn) or {}
        # Phase 3C — on-demand calibration. When the nightly batch hasn't covered
        # this symbol, compute a grounded baseline synchronously (sub-second;
        # cached tables) instead of falling back to module defaults. Gated +
        # best-effort. Default off → behavior unchanged.
        if not calibrated and os.getenv("CALIBRATOR_ON_DEMAND_ENABLED", "0").lower() in ("1", "true", "yes"):
            try:
                from .assumption_calibrator import calibrate_symbol as _calibrate_symbol
                _on_demand = _calibrate_symbol(symbol, region=region, conn=conn)
                if _on_demand:
                    calibrated = _on_demand
            except Exception as _cod_err:
                log.debug("on-demand calibration failed for %s: %s", symbol, _cod_err)

        # ── Pick up run-scoped overrides (Level 2) ──────────────────────
        # The Lead Analyst can call `propose_assumption_override` mid-run
        # to record a calibrated override; those land in this dict, which
        # is threaded from `run_lead_analyst` via tool_executor kwargs.
        # Flag-off → the dict is empty (or absent) and this layer no-ops.
        _run_overrides: dict = kwargs.get("run_overrides") or {}

        # Build the assumptions dict passed down to forward_model.
        # Precedence: run_override > caller params (*_override) > calibrated > module default.
        # The fall-through order is implicit: _project_scenario treats a
        # missing key as "use module default", so we only populate keys
        # where at least one layer has a value.
        dcf_assumptions: dict = {}
        provenance: dict[str, str] = {}

        def _run_override_value(field: str):
            """Extract the override value for `field` from run_overrides.

            Entries are stored as dicts `{value, rationale, recorded_at}` by
            the L2 handler, but we also tolerate a bare scalar for test
            ergonomics."""
            if field not in _run_overrides:
                return None
            entry = _run_overrides[field]
            if isinstance(entry, dict):
                return entry.get("value")
            return entry

        def _resolve(field: str, caller_val, calibrated_key: str | None = None):
            """Populate dcf_assumptions[field] from run_override > caller >
            calibrated > (leave unset). Provenance records the winning layer."""
            ck = calibrated_key or field
            run_val = _run_override_value(field)
            if run_val is not None:
                dcf_assumptions[field] = run_val
                provenance[field] = "run_override"
            elif caller_val is not None:
                dcf_assumptions[field] = caller_val
                provenance[field] = "caller_override"
            elif calibrated.get(ck) is not None:
                dcf_assumptions[field] = calibrated[ck]
                provenance[field] = "calibrator"
            else:
                provenance[field] = "default"

        # Terminal growth and exit multiple — straightforward overrides.
        _resolve("terminal_growth", tg_override)
        _resolve("exit_multiple", tm_override)

        # Margins — for base scenario, let calibrator anchor the y5 target
        # unless caller supplied an explicit margin_trajectory (year-by-year).
        if margin_overrides:
            provenance["margin_start"] = "caller_override"
            provenance["margin_y5"] = "caller_override"
        else:
            _resolve("margin_start", None)
            _resolve("margin_y5", None)
        # Phase 7.3 — bear-case 5-year margin anchor (always resolved; the
        # bear branch in _project_scenario reads this independently of base).
        _resolve("margin_y5_bear", None)

        # Growth — caller-supplied year-by-year growth_overrides already
        # bypass the base-case growth path in _project_scenario (it computes
        # the effective CAGR from the overrides dict above). When caller
        # didn't override, surface the calibrated scenario growth rates.
        # A L2 run_override on growth_base still wins — even if the caller
        # passed a year-by-year trajectory — because we want explicit agent
        # corrections to take precedence over upstream tool args.
        if not growth_overrides:
            _resolve("growth_base", None)
            _resolve("growth_bull", None)
            _resolve("growth_bear", None)
        else:
            if _run_override_value("growth_base") is not None:
                _resolve("growth_base", None)
            else:
                provenance["growth_base"] = "caller_override"
            _resolve("growth_bull", None)
            _resolve("growth_bear", None)

        # WACC inputs
        _resolve("wacc_risk_free", None)
        _resolve("wacc_beta", None)
        _resolve("wacc_cost_of_debt", None)

        # Get WACC — pass calibrated risk_free/beta through
        wacc_info = _compute_wacc(symbol, conn, market_cap, assumptions=dcf_assumptions, historical=historical)
        wacc = wacc_override if wacc_override is not None else wacc_info["wacc"]
        _wacc_input_provs = {
            provenance.get("wacc_risk_free"),
            provenance.get("wacc_beta"),
            provenance.get("wacc_cost_of_debt"),
        }
        if wacc_override is not None:
            provenance["wacc"] = "caller_override"
        elif "run_override" in _wacc_input_provs:
            provenance["wacc"] = "run_override"
        elif "calibrator" in _wacc_input_provs:
            provenance["wacc"] = "calibrator"
        else:
            provenance["wacc"] = "default"

        # Phase 4: WACC risk premium. Long-horizon structural / tail
        # risks are more faithfully reflected as a higher discount rate
        # than as growth cuts (the Phase 1-3 approach). The agent can
        # pass a positive premium (25-75 bps typical) for regulatory
        # overhang, governance concerns, or disruption_flag-with-long-
        # time-horizon. Opportunities can pass a small negative premium
        # for structurally advantaged winners, but this is optional and
        # rarely used — preferred path for bulls is terminal_growth.
        risk_premium_bps = params.get("wacc_risk_premium_bps")
        if risk_premium_bps is not None:
            try:
                rpb = float(risk_premium_bps)
                # Sanity clamp: ±200 bps. Anything larger is a model
                # error, not a real risk premium.
                if -200.0 <= rpb <= 200.0:
                    wacc = wacc + (rpb / 10000.0)
                    provenance["wacc_risk_premium_bps"] = rpb
                    if abs(rpb) >= 1.0:
                        # Flag in provenance when the premium actually
                        # moved WACC by >=1 bp (vs the noise floor).
                        provenance["wacc"] = "risk_premium_adjusted"
            except (TypeError, ValueError):
                log.debug("run_custom_dcf: invalid wacc_risk_premium_bps=%r", risk_premium_bps)

        # Phase 6.1e — per-year WACC premium curve. Lets the LA model
        # decaying risks (e.g. year-1 regulatory overhang resolves) or
        # intensifying risks (e.g. year-5 disruption) more faithfully than
        # a single scalar. Each entry is in bps; clamped to [-300, +300]
        # inside `_project_scenario`. When None or empty, behaviour is
        # identical to the pre-curve scalar path.
        wacc_curve_bps_param = params.get("wacc_risk_premium_curve")
        wacc_curve_bps: list[int] | None = None
        if wacc_curve_bps_param:
            try:
                wacc_curve_bps = [int(round(float(x))) for x in wacc_curve_bps_param]
                if any(abs(b) > 0 for b in wacc_curve_bps):
                    provenance["wacc_risk_premium_curve"] = wacc_curve_bps
                    provenance["wacc"] = "risk_premium_curve_adjusted"
            except (TypeError, ValueError):
                log.debug(
                    "run_custom_dcf: invalid wacc_risk_premium_curve=%r",
                    wacc_curve_bps_param,
                )
                wacc_curve_bps = None

        # D5 (2026-05-21) — Transient-shock margin curve. Symmetric pattern
        # to wacc_risk_premium_curve. Each entry is a basis-points
        # adjustment on top of the baseline margin trajectory for year t.
        # Use this for time-varying margin shocks the agent expects to
        # decay (e.g. tariff regime resolution: year-1 -200bps,
        # year-2 -100bps, year-3 0, year-4 0, year-5 0) rather than
        # baking a flat compression through all 5 years + terminal
        # value. Length < 5 is auto-padded with 0 (decays back to
        # baseline).
        margin_curve_bps_param = params.get("margin_curve_bps")
        margin_curve_bps: list[int] | None = None
        if margin_curve_bps_param:
            try:
                margin_curve_bps = [int(round(float(x))) for x in margin_curve_bps_param]
                if any(abs(b) > 0 for b in margin_curve_bps):
                    provenance["margin_curve_bps"] = margin_curve_bps
                    provenance["margins"] = "transient_curve_applied"
            except (TypeError, ValueError):
                log.debug(
                    "run_custom_dcf: invalid margin_curve_bps=%r",
                    margin_curve_bps_param,
                )
                margin_curve_bps = None

        # Run base scenario with overrides
        # Pass consensus_anchor when agent hasn't provided explicit growth overrides
        effective_anchor = None if growth_overrides else consensus_anchor
        result = _project_scenario(
            historical=historical,
            scenario="base",
            consensus_anchor=effective_anchor,
            wacc=wacc,
            assumptions=dcf_assumptions if dcf_assumptions else None,
            wacc_curve_bps=wacc_curve_bps,
            margin_curve_bps=margin_curve_bps,
        )

        # Add WACC info to result
        result["wacc_used"] = wacc
        result["beta"] = wacc_info.get("beta")
        result["assumptions_overridden"] = {
            "growth": growth_overrides is not None,
            "margins": margin_overrides is not None,
            "wacc": wacc_override is not None,
            "terminal_growth": tg_override is not None,
        }
        # New: full per-field provenance so the agent (and trace logs) can
        # see which layer won. Also surface the calibrator's confidence so
        # the agent can weigh the DCF output appropriately.
        result["assumptions_provenance"] = provenance
        if calibrated:
            result["calibration_confidence"] = calibrated.get("confidence")

        # Surface any Level-2 run-scoped overrides used in this DCF so the
        # agent's own trace includes the rationales it recorded earlier.
        _applied_run_overrides = {
            f: _run_overrides[f]
            for f, layer in provenance.items()
            if layer == "run_override" and f in _run_overrides
        }
        if _applied_run_overrides:
            result["run_overrides_applied"] = _applied_run_overrides

        # Compute implied price summary
        implied = result.get("implied_price")
        if implied:
            result["intrinsic_value_per_share"] = implied

        # Get current market price to assess DCF reliability
        try:
            market_price = conn.execute(text(
                "SELECT price FROM screen_results WHERE symbol = :s "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol}).fetchone()
            if market_price and market_price[0] and implied:
                price = float(market_price[0])
                ratio = implied / price if price > 0 else 0
                result["current_market_price"] = price
                result["dcf_vs_market_ratio"] = round(ratio, 3)
                if ratio < 0.5:
                    result["WARNING"] = (
                        f"DCF intrinsic value (${implied:,.2f}) is {(1-ratio)*100:.0f}% below "
                        f"market price (${price:,.2f}). This DCF may be unreliable — the model "
                        f"may have incorrect shares outstanding, missing revenue, or inappropriate "
                        f"assumptions. Cross-check with forward P/E valuation (consensus EPS × "
                        f"sector-appropriate P/E) before using this DCF as your primary target."
                    )
                elif ratio > 2.0:
                    result["WARNING"] = (
                        f"DCF intrinsic value (${implied:,.2f}) is {(ratio-1)*100:.0f}% above "
                        f"market price (${price:,.2f}). Cross-check with peer multiples before "
                        f"relying on this DCF."
                    )
        except Exception:
            pass

        # P3: Add forward P/E valuation as cross-check alongside DCF
        if consensus_data and consensus_data.get("ntm_eps_est"):
            eps_fwd = float(consensus_data["ntm_eps_est"])
            if eps_fwd > 0:
                sector_pe = _get_sector_median_pe(sector)
                fwd_pe_target = eps_fwd * sector_pe
                result["forward_pe_valuation"] = {
                    "eps_ntm": round(eps_fwd, 2),
                    "sector_median_pe": sector_pe,
                    "implied_price": round(fwd_pe_target, 2),
                    "method": "Forward P/E",
                }

                # ── Forward PEG valuation ─────────────────────────────────
                # PEG = Forward_PE / EPS_Growth%.  At PEG=1.0 the stock is
                # fairly valued for its growth.  PEG < 1 → cheap, > 1.5 → rich.
                # We need trailing EPS to compute forward EPS growth rate.
                try:
                    _trail_eps_row = conn.execute(text(
                        "SELECT value FROM company_facts "
                        "WHERE symbol = :s "
                        "  AND concept IN ('EarningsPerShareDiluted', 'EarningsPerShareBasic') "
                        "  AND fp = 'FY' AND value > 0 "
                        "ORDER BY period_end DESC LIMIT 1"
                    ), {"s": symbol}).fetchone()
                    if _trail_eps_row and float(_trail_eps_row[0]) > 0:
                        _trail_eps = float(_trail_eps_row[0])
                        _eps_growth_pct = ((eps_fwd / _trail_eps) - 1.0) * 100  # e.g. 23.9
                        if _eps_growth_pct > 5:  # meaningful growth
                            _mkt_price = result.get("current_market_price")
                            _current_fwd_pe = (_mkt_price / eps_fwd) if _mkt_price and eps_fwd > 0 else None
                            _peg_ratio = (_current_fwd_pe / _eps_growth_pct) if _current_fwd_pe and _eps_growth_pct > 0 else None
                            # PEG=1.0 implied price = NTM_EPS × EPS_growth%
                            _peg_fair_price = eps_fwd * _eps_growth_pct
                            result["forward_pe_valuation"]["trailing_eps"] = round(_trail_eps, 2)
                            result["forward_pe_valuation"]["eps_growth_pct"] = round(_eps_growth_pct, 1)
                            result["forward_pe_valuation"]["peg_ratio"] = round(_peg_ratio, 2) if _peg_ratio else None
                            result["forward_pe_valuation"]["peg_fair_price"] = round(_peg_fair_price, 2)
                            result["forward_pe_valuation"]["peg_signal"] = (
                                "undervalued" if _peg_ratio and _peg_ratio < 1.0
                                else "fair" if _peg_ratio and _peg_ratio < 1.5
                                else "expensive"
                            )
                except Exception:
                    pass

        # ── Blended multi-method valuation ──────────────────────────────
        # Synthesise all available valuation methods into a single anchor
        # so the agent doesn't have to manually reconcile conflicting numbers.
        _val_methods: list[tuple[str, float, float, str]] = []  # (name, price, weight, note)

        # 1. DCF
        _dcf_price = result.get("implied_price")
        _dcf_ratio = result.get("dcf_vs_market_ratio", 1.0)
        # The DCF's weight used to be zeroed whenever it sat outside
        # 0.4x-2.5x of market price — i.e. it counted for nothing precisely
        # when it disagreed most, which is the one case a second opinion
        # exists for. Disagreement is the output, not a defect. A DCF is now
        # excluded only when it is not a usable number at all.
        _dcf_reliable = bool(_dcf_price) and _dcf_price > 0
        if _dcf_price and _dcf_price > 0:
            _val_methods.append((
                "DCF", _dcf_price,
                0.35 if _dcf_reliable else 0.0,
                "reliable" if _dcf_reliable else "excluded_unreliable",
            ))

        # 2. Forward P/E (base sector-median method)
        _fwd_pe = result.get("forward_pe_valuation", {})
        _fwd_pe_price = _fwd_pe.get("implied_price")
        if _fwd_pe_price and _fwd_pe_price > 0:
            _val_methods.append(("Forward P/E", _fwd_pe_price, 0.25, "consensus_eps_x_sector_pe"))

        # 2b. PEG fair price (separate method when EPS growth > 5%)
        _peg_fair = _fwd_pe.get("peg_fair_price")
        if _peg_fair and _peg_fair > 0:
            _val_methods.append(("PEG fair value", _peg_fair, 0.15, f"peg_ratio={_fwd_pe.get('peg_ratio')}"))

        # 3. Sell-side consensus target — route through the shared guarded
        # reader, which prefers the authoritative ranged value and falls back to
        # the most-recent NON-degenerate sell_side_ratings row. Reading
        # sell_side_ratings.target_mean RAW here previously fed the LA a corrupt
        # $735 "consensus" anchor (META, 2026-06-29) that contradicted the
        # authoritative $827.50 the verdict persisted — the LA then cited the
        # bad $735 in variant_perception, an observed verdict-incoherence.
        try:
            from .consensus_engine import get_guarded_consensus_target
            _ss_mean = (get_guarded_consensus_target(symbol, conn) or {}).get("mean")
            if _ss_mean and float(_ss_mean) > 0:
                _val_methods.append(("Sell-side consensus", float(_ss_mean), 0.25,
                                     "analyst_price_target"))
        except Exception:
            pass

        # 4. Peer regression implied value (with peer-median EV/EBITDA fallback)
        _peer_found = False
        try:
            _ca_row = conn.execute(text(
                "SELECT regression_implied_value FROM comps_analysis "
                "WHERE symbol = :s ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol}).fetchone()
            if _ca_row and _ca_row[0] and float(_ca_row[0]) > 0:
                _val_methods.append(("Peer regression", float(_ca_row[0]), 0.10,
                                     "cross_sectional_regression"))
                _peer_found = True
        except Exception:
            pass

        # Fallback: peer median EV/EBITDA ratio when regression is unavailable
        if not _peer_found:
            try:
                _ca_full = conn.execute(text(
                    "SELECT peer_median_multiples, subject_multiples FROM comps_analysis "
                    "WHERE symbol = :s ORDER BY run_ts DESC LIMIT 1"
                ), {"s": symbol}).fetchone()
                if _ca_full and _ca_full[0]:
                    import json as _json_mod
                    _pmm = _json_mod.loads(_ca_full[0]) if isinstance(_ca_full[0], str) else _ca_full[0]
                    _sm = _json_mod.loads(_ca_full[1]) if isinstance(_ca_full[1], str) else (_ca_full[1] or {})
                    _peer_evebitda = _pmm.get("ev_ebitda") if isinstance(_pmm, dict) else None
                    _subj_evebitda = _sm.get("ev_ebitda") if isinstance(_sm, dict) else None
                    _mkt = result.get("current_market_price")
                    if (_peer_evebitda and _subj_evebitda and _subj_evebitda > 0
                            and _mkt and _mkt > 0):
                        _peer_implied = _mkt * (float(_peer_evebitda) / float(_subj_evebitda))
                        if _peer_implied > 0:
                            _val_methods.append(("Peer median EV/EBITDA",
                                                 round(_peer_implied, 2), 0.10,
                                                 "peer_median_fallback"))
            except Exception:
                pass

        _active = [(n, p, w, note) for n, p, w, note in _val_methods if w > 0]
        if _active:
            _total_w = sum(w for _, _, w, _ in _active)
            _blended = sum(p * w for _, p, w, _ in _active) / _total_w if _total_w > 0 else None
            _mkt = result.get("current_market_price")
            result["blended_valuation"] = {
                "blended_target": round(_blended, 2) if _blended else None,
                "upside_pct": (round((_blended / _mkt - 1) * 100, 1)
                               if _blended and _mkt and _mkt > 0 else None),
                "methods": [
                    {"method": n, "price": round(p, 2),
                     "weight": round(w / _total_w, 2), "note": note}
                    for n, p, w, note in _active
                ],
                "methods_count": len(_active),
                "dcf_included": bool(_dcf_reliable and _dcf_price),
                "confidence": ("high" if len(_active) >= 3
                               else "moderate" if len(_active) >= 2
                               else "low"),
            }

        # ── When DCF is unreliable, restructure output so agent doesn't anchor
        # on the misleading implied_price.  Move raw DCF under a nested key and
        # promote the blended target as the primary valuation reference. ────────
        if not _dcf_reliable and _dcf_price and result.get("blended_valuation"):
            result["dcf_raw"] = {
                "implied_price": result.pop("implied_price", None),
                "intrinsic_value_per_share": result.pop("intrinsic_value_per_share", None),
                "dcf_vs_market_ratio": result.get("dcf_vs_market_ratio"),
                "status": "excluded_unreliable",
                "reason": result.pop("WARNING", "DCF far from market price"),
            }
            # Promote blended target as the primary valuation anchor
            _bv = result["blended_valuation"]
            result["recommended_fair_value"] = _bv.get("blended_target")
            result["recommended_upside_pct"] = _bv.get("upside_pct")
            result["valuation_note"] = (
                f"DCF excluded (ratio {result.get('dcf_vs_market_ratio', '?')}). "
                f"Fair value ${_bv.get('blended_target')} based on "
                f"{_bv.get('methods_count', 0)} methods "
                f"({', '.join(m['method'] for m in _bv.get('methods', []))})."
            )

        # ── Phase 7.2b — Deterministic scenario triad ──────────────────────
        # Variance audit (UBER, 2026-04-19): two runs 10 minutes apart with
        # identical inputs produced target_high of $125 and $105. Root cause:
        # the agent synthesized bull/bear scenarios with different assumptions
        # each run. Fix: when `return_triad=True`, run bull/base/bear each
        # through `_project_scenario` using the SAME calibrated inputs
        # (`dcf_assumptions` + `wacc`), and return all three prices. The
        # agent is instructed to use these directly as target_low/base/high
        # in finalize_report. Calibrator is deterministic → triad is
        # deterministic across runs (modulo the agent's propose_assumption_override
        # which is an explicit, audited, evidence-backed path).
        if params.get("return_triad"):
            # ── 1. Aggregate triad (consolidated-company DCF, Phase 7.2b) ─────
            agg_triad = _compute_aggregate_triad(
                historical=historical,
                consensus_anchor=consensus_anchor,
                wacc=wacc,
                dcf_assumptions=dcf_assumptions,
                wacc_curve_bps=wacc_curve_bps,
                growth_overrides=growth_overrides,
            )
            result["aggregate_scenario_triad"] = agg_triad

            # ── 2. Segment-weighted triad (Phase 7.2c) ────────────────────────
            # Prefer this when the symbol has ≥2 segments in company_segments.
            # Aggregate DCF averages Mobility's 30% margin against Delivery's 8%
            # for names like UBER; SOTP preserves the heterogeneity.
            seg_triad = _compute_segment_triad(
                symbol=symbol,
                dcf_assumptions=dcf_assumptions,
                wacc=wacc,
                wacc_curve_bps=wacc_curve_bps,
                conn=conn,
                consolidated_hist=historical,
            )
            if seg_triad:
                result["segment_scenario_triad"] = seg_triad

            # ── 3. Resolve canonical_targets from the preferred source ────────
            # Delegates to the module-level `_canonical_triad` (testable, defined
            # once). Kept as a local alias so the call sites below are unchanged.
            _pick_canonical = _canonical_triad

            # ── 3. Blended multi-method triad (Phase 7.2d / 7.4) ──────────────
            # Anchor: the `blended_valuation.blended_target` that was already
            # computed below — combines DCF + Forward P/E + consensus + peer.
            # Phase 7.2c's pure-DCF triad systematically reads below market
            # on premium-multiple names (JNJ $106 vs blended $194). This
            # step corrects that while keeping the DCF scenario dispersion
            # ratio as the bull/bear spread signal.
            preferred_dcf_triad = seg_triad if seg_triad else agg_triad
            _blended_target = (result.get("blended_valuation") or {}).get("blended_target")
            blended_triad = _compute_blended_scenario_triad(
                dcf_triad=preferred_dcf_triad,
                blended_target=_blended_target,
            )
            if blended_triad:
                result["blended_scenario_triad"] = blended_triad

            # ── 4. Resolve canonical_targets from the preferred source ────────
            # Delegates to the module-level `_canonical_triad` (testable, defined
            # once). Kept as a local alias so the call sites below are unchanged.
            _pick_canonical = _canonical_triad

            # Precedence: blended_multi_method > segment_weighted > aggregate_dcf.
            canon = None
            if blended_triad:
                canon = _pick_canonical("blended_multi_method", blended_triad)
                if canon:
                    canon["blended_target"] = _blended_target
                    canon["blended_methods"] = (
                        (result.get("blended_valuation") or {}).get("methods") or []
                    )
                    # F9 — carry the horizon onto the canonical target itself, so a
                    # consumer reading `target_base` sees whether it is a present
                    # value, a 12-month price, or (usually) a mix of both.
                    canon["horizon"] = (
                        (result.get("blended_valuation") or {}).get("horizon")
                        or summarize_blend_horizon(canon["blended_methods"])
                    )
                    canon["dcf_fallback_base"] = (
                        preferred_dcf_triad["base"].get("implied_price")
                        if isinstance(preferred_dcf_triad, dict)
                        and isinstance(preferred_dcf_triad.get("base"), dict)
                        else None
                    )
                    canon["note"] = (
                        "Blended multi-method: target_base anchored to the probability-"
                        "weighted blend of DCF + Forward P/E + consensus + peer regression. "
                        "Bull/bear scaled from the DCF scenarios' dispersion ratio. "
                        "Preserves scenario width while correcting DCF-only systemic "
                        "bearishness on premium-multiple names. Deterministic."
                    )
            if canon is None and seg_triad:
                canon = _pick_canonical("segment_weighted", seg_triad)
                if canon:
                    canon["n_segments"] = len(seg_triad["base"].get("segments", []))
                    # F9 completeness — a sum-of-parts is DCF all the way down, so
                    # unlike the blended path it carries ONE horizon and can state
                    # it. Declared rather than left absent: a missing `horizon` is
                    # indistinguishable from an undated target, which is the exact
                    # ambiguity F9 removes.
                    canon["horizon"] = _pure_present_value_horizon("segment_weighted")
                    canon["note"] = (
                        "Segment-weighted sum-of-parts (blended fallback unavailable). "
                        "Per-segment bull/base/bear via _project_scenario. Deterministic."
                    )
            if canon is None:
                canon = _pick_canonical("aggregate_dcf", agg_triad)
                if canon:
                    canon["horizon"] = _pure_present_value_horizon("aggregate_dcf")
                    canon["note"] = (
                        "Aggregate DCF (no blended target or segment data available). "
                        "Deterministic across runs. Override only via "
                        "propose_assumption_override with evidence."
                    )

            # Legacy-compat: the Phase 7.2b output had `scenario_triad` with the
            # aggregate shape. Preserve that alias so any consumer reading the
            # old key still resolves — new code should read segment_scenario_triad
            # or canonical_targets directly.
            result["scenario_triad"] = agg_triad
            if canon:
                result["canonical_targets"] = canon

        return result

    finally:
        if owns_conn:
            conn.close()


_register(
    name="run_custom_dcf",
    description=(
        "Run a DCF model with custom assumptions. Override any parameter to test "
        "specific growth, margin, or WACC scenarios. Returns intrinsic value per share, "
        "FCF projections, and terminal value breakdown."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "revenue_growth_overrides": {
                "type": "array",
                "items": {"type": "number"},
                "description": "Year-by-year revenue growth rates (e.g., [0.25, 0.20, 0.15, 0.12, 0.10])",
            },
            "margin_trajectory": {
                "type": "array",
                "items": {"type": "number"},
                "description": "Year-by-year EBITDA margin targets (e.g., [0.20, 0.22, 0.25, 0.27, 0.28])",
            },
            "wacc_override": {
                "type": "number",
                "description": "Override WACC entirely (default: computed from beta)",
            },
            "wacc_risk_premium_bps": {
                "type": "number",
                "description": (
                    "Add a flat risk premium (in basis points) on top of the "
                    "computed WACC, applied uniformly across all years. "
                    "Preferred over growth cuts for long-horizon structural / "
                    "tail risks: regulatory overhang, governance concerns, "
                    "disruption_flag + time_horizon=long. Typical values: "
                    "+25 to +75 bps. Can be negative (rarely used) for "
                    "structurally advantaged winners. Sanity-clamped to ±200 bps. "
                    "If you need a TIME-VARYING premium (decaying or "
                    "intensifying), use `wacc_risk_premium_curve` instead."
                ),
            },
            "wacc_risk_premium_curve": {
                "type": "array",
                "items": {"type": "number"},
                "description": (
                    "Phase 6.1e — per-year WACC risk premium in bps "
                    "(e.g. `[75, 50, 25, 0, 0]` for a regulatory overhang "
                    "that resolves by year 4, or `[0, 0, 25, 50, 75]` for a "
                    "year-5-disruption that intensifies). Length should be 5 "
                    "(years 1-5); shorter lists are padded with the final "
                    "value, longer lists are truncated. Each entry clamped "
                    "to [-300, +300] bps. Use this INSTEAD of the scalar "
                    "`wacc_risk_premium_bps` when the risk has a clear time "
                    "profile. Both are additive to the base WACC, so use "
                    "one OR the other, not both."
                ),
            },
            "terminal_growth": {
                "type": "number",
                "description": "Terminal growth rate (default: tiered by company growth)",
            },
            "terminal_multiple": {
                "type": "number",
                "description": "EV/EBITDA exit multiple (alternative to Gordon Growth)",
            },
            "years": {
                "type": "integer",
                "description": "Projection years (default: auto-selected 5 or 10)",
            },
            "sector": {
                "type": "string",
                "description": "Company sector (e.g., 'Technology', 'Financial Services'). Auto-inferred if not provided.",
            },
            "return_triad": {
                "type": "boolean",
                "description": (
                    "Phase 7.2b — run bull/base/bear scenarios through the same "
                    "calibrated inputs and return `scenario_triad` + `canonical_targets` "
                    "{target_low, target_base, target_high} for direct use in "
                    "finalize_report. Deterministic across runs (inputs are pinned to "
                    "the calibrator). STRONGLY RECOMMENDED for the first run_custom_dcf "
                    "call so your final targets don't drift run-to-run from agent "
                    "creativity in synthesizing scenario prices."
                ),
            },
        },
        "required": [],
    },
    handler=_handle_run_custom_dcf,
)


# ===========================================================================
# Tool 3: run_scenario_stress
# ===========================================================================

# Phase 3 — macro scenario context. Read latest `macro_outlook` rows so each
# scenario can cite the regime it implicitly assumes (FOMC SEP central
# tendency for base, central_tendency_high for bull, recession template
# when recession_prob_12m is elevated for bear). Additive only — never
# changes scenario math; just attaches a `macro_context` field to each
# bull/base/bear row + the summary so the LA can reason about regime fit.

# Threshold above which we treat the macroeconomic backdrop as
# recession-leaning rather than expansion-leaning.
_RECESSION_PROB_HIGH = float(os.getenv("MACRO_RECESSION_PROB_HIGH", "0.5"))


def _load_macro_scenarios(conn) -> dict[str, Any]:
    """Pull the latest macro_outlook rows and shape them into bull/base/bear
    macro context blocks. Returns an empty dict on any error or when the
    table is empty (Phase 1 not yet active or disabled).

    Output:
      {
        "bull": {real_gdp_yoy, fed_funds, regime, source_as_of},
        "base": {real_gdp_yoy, fed_funds, regime, source_as_of},
        "bear": {real_gdp_yoy, fed_funds, regime, source_as_of},
        "recession_prob_12m": float | None,
      }
    """
    if conn is None:
        return {}

    from sqlalchemy import text
    try:
        rows = conn.execute(text("""
            SELECT indicator, horizon, value, central_tendency_low, central_tendency_high,
                   source, as_of_date
            FROM macro_outlook
            WHERE indicator IN ('real_gdp_yoy', 'fed_funds', 'recession_prob_12m', 'cpi_yoy')
            ORDER BY as_of_date DESC
        """)).fetchall()
    except Exception as e:
        log.debug("_load_macro_scenarios fetch failed: %s", e)
        return {}

    if not rows:
        return {}

    # Latest-per-(indicator, horizon, source) — preserve SEP central tendency.
    latest: dict[tuple[str, str, str], dict[str, Any]] = {}
    for r in rows:
        key = (r[0], r[1], r[5])
        if key in latest:
            continue
        latest[key] = {
            "indicator": r[0],
            "horizon": r[1],
            "value": float(r[2]) if r[2] is not None else None,
            "low": float(r[3]) if r[3] is not None else None,
            "high": float(r[4]) if r[4] is not None else None,
            "source": r[5],
            "as_of_date": r[6],
        }

    # Pull the SEP fy1 row for real_gdp_yoy if present (carries central_tendency_*).
    sep_gdp_fy1 = latest.get(("real_gdp_yoy", "fy1", "fomc_sep"))
    sep_funds_fy1 = latest.get(("fed_funds", "fy1", "fomc_sep"))
    fred_gdp = latest.get(("real_gdp_yoy", "spot", "fred"))
    fred_funds = latest.get(("fed_funds", "spot", "fred"))
    yc_recession = latest.get(("recession_prob_12m", "fy1", "derived_yc"))

    # Compose latest base GDP (prefer SEP median, else FRED YoY).
    base_gdp = (sep_gdp_fy1 or {}).get("value") or (fred_gdp or {}).get("value")
    high_gdp = (sep_gdp_fy1 or {}).get("high")
    low_gdp = (sep_gdp_fy1 or {}).get("low")
    base_funds = (sep_funds_fy1 or {}).get("value") or (fred_funds or {}).get("value")
    recession_prob = (yc_recession or {}).get("value")

    is_recessionary = (recession_prob is not None and recession_prob >= _RECESSION_PROB_HIGH)

    def _fmt(v: float | None) -> float | None:
        return None if v is None else round(float(v), 4)

    out = {
        "bull": {
            "real_gdp_yoy": _fmt(high_gdp if high_gdp is not None else base_gdp),
            "fed_funds": _fmt(base_funds),
            "regime": "expansion_high",
            "source_as_of": (sep_gdp_fy1 or fred_gdp or {}).get("as_of_date"),
        },
        "base": {
            "real_gdp_yoy": _fmt(base_gdp),
            "fed_funds": _fmt(base_funds),
            "regime": "central_tendency",
            "source_as_of": (sep_gdp_fy1 or fred_gdp or {}).get("as_of_date"),
        },
        "bear": {
            # Recession template — when YC-derived recession prob is high we
            # use a stylized contraction; otherwise central_tendency_low.
            "real_gdp_yoy": _fmt(-0.005) if is_recessionary else _fmt(low_gdp if low_gdp is not None else base_gdp),
            "fed_funds": _fmt(base_funds),
            "regime": "recession" if is_recessionary else "expansion_low",
            "source_as_of": (sep_gdp_fy1 or fred_gdp or {}).get("as_of_date"),
        },
        "recession_prob_12m": _fmt(recession_prob),
    }
    return out


def _handle_run_scenario_stress(params: dict, **kwargs) -> dict:
    """Run multiple scenarios with different assumption deltas."""
    symbol = kwargs.get("symbol", "UNKNOWN")
    scenarios = params.get("scenarios", [])

    if not scenarios:
        return {"error": "No scenarios provided"}

    from .forward_model import _extract_historical, _compute_wacc, _project_scenario
    from ..db import get_engine

    conn = kwargs.get("conn")
    eng = kwargs.get("db_engine")
    owns_conn = False

    if conn is None:
        eng = eng or get_engine()
        conn = eng.connect()
        owns_conn = True

    try:
        historical = _extract_historical(symbol, conn)
        if historical is None:
            return {"error": f"No historical data for {symbol}"}

        market_cap = _fetch_market_cap(symbol, conn)
        wacc_info = _compute_wacc(symbol, conn, market_cap, historical=historical)
        base_wacc = wacc_info["wacc"]

        # Phase 3 — pull macro scenario context once. Empty dict when the
        # macro_outlook table is empty (Phase 1 not yet active). Attached
        # to each scenario result and the summary so the LA can reason
        # about regime fit without changing scenario math.
        macro_scenarios = _load_macro_scenarios(conn)

        # Phase 6.1d — fetch segment historicals once for the symbol so
        # per-scenario `segment` lookups can attribute deltas correctly.
        # Empty when SEGMENTS_ENGINE_ENABLED is off or no segment data.
        try:
            from .segment_engine import get_segment_historicals
            _segs = get_segment_historicals(symbol, conn, axis="product")
            # Build case-insensitive name lookup → fraction_of_revenue
            _seg_fraction: dict[str, float] = {
                str(s["name"]).strip().lower(): float(s.get("fraction_of_revenue") or 0)
                for s in (_segs or [])
                if s.get("fraction_of_revenue") is not None
            }
        except Exception as e:
            log.debug("run_scenario_stress segment lookup(%s): %s", symbol, e)
            _seg_fraction = {}

        results = []
        for sc in scenarios:
            # Phase 6.1d — segment-aware attribution. When `segment` is
            # named, delta applies to ONLY that segment's contribution
            # to the aggregate; other segments are unchanged. Result:
            # the aggregate delta is `delta × fraction_of_revenue`.
            seg_name = (sc.get("segment") or "").strip().lower()
            seg_attribution: dict[str, Any] = {}
            growth_delta = sc.get("revenue_growth_delta") or 0.0
            margin_delta = sc.get("margin_delta") or 0.0
            if seg_name:
                frac = _seg_fraction.get(seg_name)
                if frac and frac > 0:
                    growth_delta = growth_delta * frac
                    margin_delta = margin_delta * frac
                    seg_attribution = {
                        "segment": sc.get("segment"),
                        "fraction_of_revenue": round(frac, 4),
                        "matched": True,
                        "scaled_growth_delta": round(growth_delta, 6),
                        "scaled_margin_delta": round(margin_delta, 6),
                    }
                else:
                    # Segment named but no match — log + fall back to aggregate.
                    seg_attribution = {
                        "segment": sc.get("segment"),
                        "matched": False,
                        "fallback": "aggregate",
                        "available_segments": list(_seg_fraction.keys()),
                    }
                    log.info(
                        "run_scenario_stress(%s): segment %r not found in "
                        "company_segments; falling back to aggregate stress",
                        symbol, sc.get("segment"),
                    )

            # Apply (possibly scaled) deltas to historical
            hist_copy = dict(historical)
            if growth_delta:
                hist_copy["rev_cagr_5y"] = (hist_copy.get("rev_cagr_5y") or 0.05) + growth_delta
            if margin_delta:
                hist_copy["ebitda_margin_avg"] = (hist_copy.get("ebitda_margin_avg") or 0.15) + margin_delta
                hist_copy["ebitda_margin_latest"] = (hist_copy.get("ebitda_margin_latest") or 0.15) + margin_delta

            wacc = base_wacc + (sc.get("wacc_delta") or 0)

            try:
                projection = _project_scenario(hist_copy, "base", None, wacc=wacc)
                row = {
                    "name": sc.get("name", "unnamed"),
                    "implied_price": projection.get("implied_price"),
                    "intrinsic_value": projection.get("intrinsic_value"),
                    "year5_fcf": projection.get("year5_fcf"),
                    "ebitda_margin_y5": projection.get("ebitda_margin_y5"),
                    "revenue_cagr": projection.get("revenue_cagr"),
                    "terminal_value": projection.get("terminal_value"),
                }
                if seg_attribution:
                    row["segment_attribution"] = seg_attribution
                # Phase 3 — attach the macro context block matching the
                # scenario name (bull/base/bear). Skipped when no macro
                # data or the scenario name doesn't map.
                if macro_scenarios:
                    nm = (sc.get("name") or "").strip().lower()
                    if nm in ("bull", "base", "bear"):
                        ctx_block = macro_scenarios.get(nm)
                        if ctx_block:
                            row["macro_context"] = ctx_block
                results.append(row)
            except Exception as e:
                results.append({"name": sc.get("name", "unnamed"), "error": str(e)})

        # Summary statistics
        prices = [r["implied_price"] for r in results if r.get("implied_price")]
        summary = {}
        if prices:
            summary = {
                "min_price": min(prices),
                "max_price": max(prices),
                "mean_price": sum(prices) / len(prices),
                "spread_pct": (max(prices) - min(prices)) / (sum(prices) / len(prices)) if prices else 0,
            }

        # Phase 5c: probability-weighted expected price.
        # Prefer explicit `scenario_probabilities` in params; fall back to
        # `run_overrides["scenario_probabilities"]` (injected by the
        # assumptions researcher); ultimately fall back to 25/50/25 prior.
        scen_probs = params.get("scenario_probabilities")
        if not scen_probs:
            run_ovr = kwargs.get("run_overrides") or {}
            _override_entry = run_ovr.get("scenario_probabilities")
            # The researcher flattens into {value, rationale, ...}; direct
            # callers may pass the raw dict. Support both.
            if isinstance(_override_entry, dict):
                if "value" in _override_entry and isinstance(_override_entry["value"], dict):
                    scen_probs = _override_entry["value"]
                else:
                    scen_probs = _override_entry

        name_to_price: dict[str, float] = {}
        for r in results:
            nm = (r.get("name") or "").strip().lower()
            pr = r.get("implied_price")
            if pr is not None and nm in ("bull", "base", "bear"):
                name_to_price[nm] = float(pr)

        expected_price = None
        prob_weights = None
        if set(name_to_price.keys()) >= {"bull", "base", "bear"}:
            # Risk/reward leg needs the current market price (Phase 5.5b).
            try:
                row = conn.execute(text(
                    "SELECT price FROM screen_results WHERE symbol = :s "
                    "ORDER BY run_ts DESC LIMIT 1"
                ), {"s": symbol}).fetchone()
                current_price = float(row[0]) if row and row[0] else None
            except Exception:
                current_price = None
            # DRY (Interactive Valuation Phase 1) — the probability-weighting +
            # risk/reward math is shared verbatim with the live /valuation/blend
            # endpoint so live recompute == analyze-time. The helper returns
            # exactly the summary keys this block used to set inline.
            pw = _probability_weight_scenarios(name_to_price, scen_probs, current_price)
            expected_price = pw.get("expected_price")
            prob_weights = pw.get("probability_weights")
            summary.update(pw)

        # Phase 3 — surface the recession_prob_12m on the summary so the
        # LA's variant_perception logic can flag regime mismatch
        # (e.g. bull-leaning scorecard while curve says recession ≥ 0.5).
        if macro_scenarios:
            summary["macro_recession_prob_12m"] = macro_scenarios.get("recession_prob_12m")
            _as_of = (macro_scenarios.get("base") or {}).get("source_as_of")
            summary["macro_source_as_of"] = _as_of
            # A regime read stamped five months before the run was being used
            # to tilt a 12-month-forward distribution, recorded but never
            # checked. Flag staleness in the artifact so a consumer can see
            # the tilt rests on old data instead of having to notice the date.
            summary["macro_source_stale"] = _macro_source_is_stale(_as_of)

        # Mark stress as called so the Stage 7 reconciler can verify the
        # mandatory Stage 3.5 happened before finalize_report. The flag
        # only requires the tool to return successfully — actual stress
        # quality is captured by `summary` itself, which downstream
        # consumers (frontend Scenario Stress panel) read directly.
        run_overrides = kwargs.get("run_overrides")
        if isinstance(run_overrides, dict):
            run_overrides["_stress_called"] = True

        return {"scenarios": results, "summary": summary}

    finally:
        if owns_conn:
            conn.close()


# ---------------------------------------------------------------------------
# Phase 5.5d — Reverse DCF tool: solve for the growth rate the market is pricing in
# ---------------------------------------------------------------------------

def _handle_run_reverse_dcf(params: dict, **kwargs) -> dict:
    """Back-solve the constant 5y revenue-growth rate implied by today's price.

    Wraps `forward_model._reverse_dcf` (a 50-iter bisection over g in
    [-20%, +50%]) and adds a consensus-comparison block: gap vs.
    consensus NTM growth, sign of the gap, and a one-line interpretation.
    """
    # `text` is not a module-level name in this file — every query imports it
    # locally, and this function had two call sites that did not. Both raised
    # NameError on every run and both were swallowed: the price lookup by a
    # bare `except`, the consensus cross-check by the same until it was
    # un-silenced. The cross-check is the one guard that would catch an
    # implausible implied-growth bar, and it had never once executed.
    from sqlalchemy import text

    symbol = kwargs.get("symbol", "UNKNOWN")
    from .forward_model import _extract_historical, _compute_wacc, _reverse_dcf
    from ..db import get_engine

    conn = kwargs.get("conn")
    eng = kwargs.get("db_engine")
    owns_conn = False
    if conn is None:
        eng = eng or get_engine()
        conn = eng.connect()
        owns_conn = True

    try:
        historical = _extract_historical(symbol, conn)
        if historical is None:
            return {"error": f"No historical data for {symbol}"}

        # Current price: from params if explicitly passed, else screen_results.
        current_price = params.get("current_price")
        if current_price is None:
            try:
                row = conn.execute(text(
                    "SELECT price FROM screen_results WHERE symbol = :s "
                    "ORDER BY run_ts DESC LIMIT 1"
                ), {"s": symbol}).fetchone()
                if row and row[0]:
                    current_price = float(row[0])
            except Exception:
                current_price = None
        if not current_price or current_price <= 0:
            return {"error": "current_price unavailable"}

        market_cap = _fetch_market_cap(symbol, conn)
        wacc_info = _compute_wacc(symbol, conn, market_cap, historical=historical)
        wacc = float(params.get("wacc") or wacc_info["wacc"])

        rdcf = _reverse_dcf(historical, wacc, float(current_price))
        if rdcf is None:
            return {"error": "reverse DCF could not be computed (insufficient inputs)"}

        # Consensus comparison
        consensus_g: float | None = None
        consensus_horizon_years: float | None = None
        consensus_unavailable: str | None = None
        try:
            # The column and the sort key were both wrong: `consensus_estimates`
            # has no `ntm_rev_est` and no `as_of`. With the NameError above
            # fixed this query still could not run, so the check failed twice
            # over before ever comparing anything.
            #
            # It also compared a ONE-year consensus growth against a FIVE-year
            # implied CAGR. Take the furthest annual estimate inside the
            # reverse-DCF's own 5y window and annualise it, so the two numbers
            # describe the same horizon.
            rows = conn.execute(text(
                "SELECT period_end, rev_est_mean FROM consensus_estimates "
                "WHERE symbol = :s AND period_type = 'annual' "
                "AND rev_est_mean IS NOT NULL "
                "ORDER BY period_end ASC"
            ), {"s": symbol}).fetchall()
            rev0 = historical.get("latest_revenue") or 0
            from datetime import date as _date
            today = _date.today()
            best = None                      # (years_out, revenue)
            for _pe, _rev in rows:
                try:
                    y, m, d = str(_pe)[:10].split("-")
                    yrs = (_date(int(y), int(m), int(d)) - today).days / 365.25
                except (ValueError, TypeError):
                    continue
                if 0.5 <= yrs <= 5.5 and _rev and float(_rev) > 0:
                    if best is None or yrs > best[0]:
                        best = (yrs, float(_rev))
            if best and rev0 > 0:
                yrs, rev_n = best
                cagr = (rev_n / rev0) ** (1.0 / yrs) - 1.0
                consensus_g = max(-0.10, min(0.40, cagr))
                consensus_horizon_years = round(yrs, 1)
            else:
                consensus_unavailable = (
                    "no annual revenue estimate inside 5y" if not best
                    else "no latest_revenue")
        except Exception as _e:
            # A bare `except: pass` made a missing estimate and a broken query
            # indistinguishable, and left implied_minus_consensus_bps null —
            # which reads downstream as a check that passed rather than one
            # that never ran. This is the single cross-check that would catch
            # an implausible implied-growth bar, so its absence must be visible.
            import logging as _logging
            _logging.getLogger(__name__).warning(
                "reverse_dcf(%s): consensus cross-check unavailable: %s", symbol, _e)
            consensus_unavailable = f"{type(_e).__name__}: {_e}"[:120]

        out: dict[str, Any] = {
            "implied_growth_5y": rdcf["implied_revenue_cagr"],
            "current_price": rdcf["current_price"],
            "implied_price_check": rdcf["implied_price_check"],
            "wacc_used": round(wacc, 4),
            "interpretation": rdcf.get("interpretation"),
        }
        if consensus_g is not None:
            # Named for the horizon it is actually measured over. It used to
            # be labelled `_ntm` while being differenced against a 5y CAGR.
            out["consensus_growth_cagr"] = round(consensus_g, 4)
            out["consensus_growth_horizon_years"] = consensus_horizon_years
            out["consensus_growth_ntm"] = round(consensus_g, 4)   # legacy key
            out["implied_minus_consensus_bps"] = int(
                round((rdcf["implied_revenue_cagr"] - consensus_g) * 10000)
            )
        else:
            # Say the check did not run, rather than emitting two nulls that
            # look like it ran and found nothing.
            out["consensus_check"] = "unavailable"
            out["consensus_check_reason"] = consensus_unavailable or "unknown"
        return out

    finally:
        if owns_conn:
            conn.close()


_register(
    name="run_reverse_dcf",
    description=(
        "Back-solve the constant 5y revenue growth rate implied by the "
        "current market price (bisection over [-20%, +50%]). Compare to "
        "consensus NTM growth — a meaningful gap is itself a catalyst. "
        "Inputs default to the symbol's historical fundamentals + computed WACC."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "current_price": {
                "type": "number",
                "description": (
                    "Optional override of the current market price. Defaults to "
                    "the latest price from screen_results."
                ),
            },
            "wacc": {
                "type": "number",
                "description": (
                    "Optional override of the discount rate (decimal, e.g. 0.09). "
                    "Defaults to the symbol's computed WACC."
                ),
            },
        },
        "required": [],
    },
    handler=_handle_run_reverse_dcf,
)


_register(
    name="run_scenario_stress",
    description=(
        "Run multiple valuation scenarios with different assumptions to understand "
        "the range of outcomes. Specify deltas for revenue growth, margins, and WACC. "
        "Phase 6.1d — when a HIGH-severity risk or opportunity has segment_affected "
        "naming a specific segment (e.g. 'AWS', 'Mobility'), pass that name in the "
        "`segment` field on the scenario; the delta will be attributed to ONLY that "
        "segment's contribution to aggregate revenue (segment fraction × delta) "
        "rather than spread uniformly. The response includes `segment_attribution` "
        "showing the matched segment and scaled delta."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "scenarios": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Scenario name (e.g., 'margin_expansion')"},
                        "revenue_growth_delta": {"type": "number", "description": "Delta to revenue growth (e.g., -0.03 for 300bps lower)"},
                        "margin_delta": {"type": "number", "description": "Delta to EBITDA margins (e.g., 0.02 for 200bps higher)"},
                        "wacc_delta": {"type": "number", "description": "Delta to WACC (e.g., 0.01 for 100bps higher)"},
                        "segment": {
                            "type": "string",
                            "description": (
                                "Phase 6.1d — when set, attribute the deltas to only "
                                "this segment's revenue fraction (case-insensitive name match "
                                "against company_segments). Falls back to aggregate stress if "
                                "the segment isn't found. Use the segment_affected value from "
                                "the originating risk/opportunity (e.g. 'AWS', 'Mobility')."
                            ),
                        },
                    },
                    "required": ["name"],
                },
            },
        },
        "required": ["scenarios"],
    },
    handler=_handle_run_scenario_stress,
)


# ===========================================================================
# Tool 3b: run_tornado_analysis (Phase 5d)
# ===========================================================================

# ---------------------------------------------------------------------------
# Macro freshness
# ---------------------------------------------------------------------------
# The macro overlay tilts a 12-month-forward scenario distribution. A read
# stamped months earlier is not a forward view of the current regime, so the
# artifact records whether the source was stale at run time. Threshold is the
# tilt's own horizon quarter: beyond ~90 days a "12-month forward" read is
# describing a different quarter than the one being tilted.
MACRO_SOURCE_MAX_AGE_DAYS = int(os.getenv("MACRO_SOURCE_MAX_AGE_DAYS", "90"))


def _macro_source_is_stale(source_as_of: str | None) -> bool | None:
    """True/False when the age is knowable, None when the date is unusable."""
    # Local import: this module has no module-scope datetime (only per-function
    # imports), so a top-level reference here would NameError at runtime while
    # parsing cleanly.
    from datetime import datetime as _dt, timezone as _tz
    if not source_as_of:
        return None
    try:
        stamped = _dt.strptime(str(source_as_of)[:10], "%Y-%m-%d").replace(tzinfo=_tz.utc)
    except (ValueError, TypeError):
        return None
    return (_dt.now(_tz.utc) - stamped).days > MACRO_SOURCE_MAX_AGE_DAYS


# ---------------------------------------------------------------------------
# Tornado baselines
# ---------------------------------------------------------------------------
# A ±10% shock is only meaningful relative to the value _project_scenario would
# have used anyway. These mirror its uncalibrated defaults; if those tiers move
# in forward_model, these move with them (the test below pins them together).

def _baseline_terminal_growth(historical: dict) -> float:
    """The tiered terminal growth _project_scenario defaults to (no override)."""
    from .forward_model import _clamp as _fm_clamp
    hist_cagr = historical.get("rev_cagr_5y") or 0.05
    # No consensus anchor is passed by the tornado, so effective_base_cagr
    # reduces to hist_cagr * 0.9 (forward_model.py:1293).
    eff = _fm_clamp(hist_cagr * 0.9, -0.10, 0.40)
    if eff > 0.20:
        return 0.045
    if eff > 0.10:
        return 0.035
    if eff > 0.0:
        return 0.025
    return 0.015


def _baseline_exit_multiple(historical: dict) -> float:
    """The exit multiple _project_scenario defaults to (no override)."""
    from .forward_model import (
        DCF_SECTOR_EXIT_MULTIPLE_ENABLED, _sector_exit_multiple, _clamp as _fm_clamp,
    )
    hist_cagr = historical.get("rev_cagr_5y") or 0.05
    eff = _fm_clamp(hist_cagr * 0.9, -0.10, 0.40)
    is_high_growth = eff > 0.15
    if DCF_SECTOR_EXIT_MULTIPLE_ENABLED:
        return _sector_exit_multiple(
            historical.get("sector"), historical.get("hist_roic"), is_high_growth,
        )
    return 18.0 if is_high_growth else 14.0


def _handle_run_tornado_analysis(params: dict, **kwargs) -> dict:
    """Per-assumption sensitivity analysis. For each of {base_growth,
    margin_y5, terminal_growth, exit_multiple, wacc}, shock ±10% and
    report %Δ in implied price. Ranks assumptions by sensitivity so the
    Lead Analyst knows which inputs matter most for conviction.

    Professional analysts use tornado charts to scope which assumptions
    deserve the tightest calibration — high-sensitivity inputs need
    most careful sourcing, low-sensitivity inputs can be left at
    conservative defaults.
    """
    from .forward_model import _extract_historical, _compute_wacc, _project_scenario
    from ..db import get_engine

    symbol = kwargs.get("symbol", "UNKNOWN")
    shock_pct = float(params.get("shock_pct") or 0.10)  # ±10% default
    conn = kwargs.get("conn")
    eng = kwargs.get("db_engine")
    owns_conn = False
    if conn is None:
        eng = eng or get_engine()
        conn = eng.connect()
        owns_conn = True

    # Phase 7.24/Bug 6 follow-up — respect the modeling frame. When the
    # Lead Analyst has zeroed DCF weight (dcf in method_limits, or the
    # agent set valuation_method_weights.dcf=0), the tornado is running
    # through a model the verdict doesn't trust. Shocking its near-zero
    # baseline produces divide-by-~0 explosions (TSLA rendered ±6600%
    # post Day-1 fix because the min-baseline guard at $1 was too
    # lenient for this case). Suppress the tornado with a clear reason.
    method_weights = (
        kwargs.get("method_weights")
        or params.get("method_weights")
        or {}
    )
    method_limits = (
        kwargs.get("method_limits")
        or params.get("method_limits")
        or []
    )
    _DCF_WEIGHT_MIN = 0.05  # below 5% weight, tornado isn't informative
    dcf_weight = float(method_weights.get("dcf", 1.0)) if isinstance(method_weights, dict) else 1.0
    dcf_flagged_limit = any(
        (m.get("method") or "").strip().lower() == "dcf"
        for m in method_limits
        if isinstance(m, dict)
    )
    if dcf_weight < _DCF_WEIGHT_MIN or dcf_flagged_limit:
        return {
            "error": (
                "Tornado suppressed: DCF is zeroed or flagged in method_limits "
                "for this symbol. Sensitivity through a disabled method would "
                "publish misleading numbers."
            ),
            "tornado_suppressed": True,
            "reason": "dcf_zero_weight" if dcf_weight < _DCF_WEIGHT_MIN else "dcf_in_method_limits",
        }

    try:
        historical = _extract_historical(symbol, conn)
        if historical is None:
            return {"error": f"No historical data for {symbol}"}

        market_cap = _fetch_market_cap(symbol, conn)
        wacc_info = _compute_wacc(symbol, conn, market_cap, historical=historical)
        base_wacc = wacc_info["wacc"]

        # Baseline DCF
        baseline = _project_scenario(historical, "base", None, wacc=base_wacc)
        base_price = baseline.get("implied_price")
        if not base_price:
            return {"error": "Could not compute baseline DCF"}

        # Phase 7.24/Bug6: guard the sensitivity denominator. When the
        # baseline DCF comes in near zero (sparse history, collapsed
        # assumptions), `(p_shocked − base) / base` explodes — we saw
        # TSLA Year-5 margin render as ±6600%. A near-zero base is
        # itself an invalid DCF output; suppress the tornado rather
        # than publish garbage. Also hard-cap the per-assumption delta
        # to ±500% for defensive display safety.
        _MIN_BASE_PRICE = 1.0  # below this the DCF is meaningless
        if abs(base_price) < _MIN_BASE_PRICE:
            return {
                "error": (
                    f"Baseline DCF ({base_price:.2f}) too close to zero "
                    "for a meaningful sensitivity analysis; tornado suppressed."
                ),
                "baseline_price": round(base_price, 2),
            }
        _SENSITIVITY_CAP_PCT = 500.0  # ±500% max display

        def _shocked(assumption: str, direction: str) -> float | None:
            """Run a shocked DCF and return the resulting implied price,
            or None on failure."""
            hist = dict(historical)
            wacc = base_wacc
            sign = 1.0 if direction == "up" else -1.0
            # `terminal_growth` and `exit_multiple` are read by
            # _project_scenario from its `assumptions` argument, NOT from
            # `historical` (forward_model.py: `a = assumptions or {}`).
            # Shocking them into `hist` wrote a key nothing reads, so both
            # reported span 0.00 in every direction and the tornado ranked two
            # real levers as irrelevant. `base_growth` / `margin_y5` / `wacc`
            # only appeared to work because those ARE sourced from `historical`
            # or passed directly.
            overrides: dict = {}

            if assumption == "base_growth":
                cur = hist.get("rev_cagr_5y") or 0.05
                hist["rev_cagr_5y"] = cur * (1 + sign * shock_pct)
            elif assumption == "margin_y5":
                cur = hist.get("ebitda_margin_latest") or 0.15
                hist["ebitda_margin_latest"] = cur * (1 + sign * shock_pct)
                hist["ebitda_margin_avg"] = (hist.get("ebitda_margin_avg") or 0.15) * (1 + sign * shock_pct)
            elif assumption == "terminal_growth":
                cur = _baseline_terminal_growth(historical)
                overrides["terminal_growth"] = max(0.0, cur * (1 + sign * shock_pct))
            elif assumption == "exit_multiple":
                # Shock the exit multiple itself now that it can be passed
                # through. This replaces a half-magnitude terminal-growth proxy
                # that the code flagged as a first-order approximation and that
                # was, in fact, inert.
                cur = _baseline_exit_multiple(historical)
                overrides["exit_multiple"] = max(1.0, cur * (1 + sign * shock_pct))
            elif assumption == "wacc":
                wacc = base_wacc * (1 + sign * shock_pct)
            else:
                return None

            try:
                return _project_scenario(
                    hist, "base", None, wacc=wacc,
                    assumptions=overrides or None,
                ).get("implied_price")
            except Exception:
                return None

        assumptions = ("base_growth", "margin_y5", "terminal_growth", "exit_multiple", "wacc")
        sensitivities: list[dict] = []
        clamped_any = False
        for a in assumptions:
            p_up = _shocked(a, "up")
            p_dn = _shocked(a, "down")
            if p_up is None or p_dn is None:
                continue
            delta_up_pct = (p_up - base_price) / base_price
            delta_dn_pct = (p_dn - base_price) / base_price
            # Phase 7.24/Bug6: hard-cap per-assumption deltas at ±500%
            # (display safety). If a shocked scenario produces a
            # sensitivity beyond the cap it means `_project_scenario`
            # is in a degenerate regime (sparse history, unstable
            # margin, etc.) — publish a clamped value and flag it.
            cap = _SENSITIVITY_CAP_PCT / 100.0
            clamped_here = False
            if abs(delta_up_pct) > cap:
                delta_up_pct = cap if delta_up_pct > 0 else -cap
                clamped_here = True
            if abs(delta_dn_pct) > cap:
                delta_dn_pct = cap if delta_dn_pct > 0 else -cap
                clamped_here = True
            span_pct = abs(delta_up_pct) + abs(delta_dn_pct)
            entry: dict[str, Any] = {
                "assumption": a,
                "shock_pct": shock_pct,
                "price_up": round(p_up, 2),
                "price_down": round(p_dn, 2),
                "delta_up_pct": round(delta_up_pct * 100, 2),
                "delta_down_pct": round(delta_dn_pct * 100, 2),
                "span_pct": round(span_pct * 100, 2),
            }
            if clamped_here:
                entry["clamped"] = True
                clamped_any = True
            sensitivities.append(entry)

        # Rank by total sensitivity (span)
        sensitivities.sort(key=lambda x: x["span_pct"], reverse=True)

        # Compound confidence band: RSS of sensitivities gives a rough
        # ±σ around baseline assuming independence
        import math
        rss = math.sqrt(sum((s["span_pct"] / 200.0) ** 2 for s in sensitivities))
        confidence_band_pct = round(rss * 100, 2)

        result: dict[str, Any] = {
            "baseline_price": round(base_price, 2),
            "shock_pct": shock_pct,
            "sensitivities_ranked": sensitivities,
            "top_sensitivity": sensitivities[0]["assumption"] if sensitivities else None,
            "confidence_band_pct": confidence_band_pct,
            "interpretation": (
                f"±{shock_pct*100:.0f}% shocks produce a compound confidence "
                f"band of ±{confidence_band_pct:.1f}% around baseline. Top-3 "
                f"sensitivities: "
                + ", ".join(s["assumption"] for s in sensitivities[:3])
                if sensitivities else "No sensitivities computed"
            ),
        }
        if clamped_any:
            # Observability: surface when any per-assumption delta was
            # clamped. Downstream UI can show a small "capped" indicator
            # so the reader knows the underlying number blew past the
            # ±500% cap (typically a near-zero baseline or unstable
            # shocked price).
            result["clamped"] = True
            result["clamp_threshold_pct"] = _SENSITIVITY_CAP_PCT
        return result
    finally:
        if owns_conn:
            conn.close()


_register(
    name="run_tornado_analysis",
    description=(
        "Per-assumption sensitivity analysis. Shocks each of {base_growth, "
        "margin_y5, terminal_growth, exit_multiple, wacc} by ±10% (default) "
        "and ranks which moves fair value most. Call after run_custom_dcf "
        "when the bull-bear price spread is wide or when you need to justify "
        "conviction calibration. Output informs the scorecard — assumptions "
        "with high sensitivity deserve the tightest sourcing; low-sensitivity "
        "inputs can stay at conservative defaults."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "shock_pct": {
                "type": "number",
                "description": "Magnitude of shock to each assumption (default 0.10 = ±10%)",
            },
        },
        "required": [],
    },
    handler=_handle_run_tornado_analysis,
)


# ===========================================================================
# Tool 4: segment_model
# ===========================================================================

def _handle_segment_model(params: dict, **kwargs) -> dict:
    """Model revenue and margins by business segment, then sum to total equity.

    Phase 6.1a: when `segments` is empty AND `auto_seed=True` (default),
    automatically pull segment historicals from `company_segments` (FMP-fed)
    and synthesize a baseline projection. The LA can still override any
    field per segment via the explicit `segments` array, or pass
    `auto_seed=False` to require manual specification.

    Auto-seeding strategy:
      - `current_revenue`: from FMP segment data (most recent FY)
      - `growth_rate`: per-segment historical CAGR over available periods,
                       or symbol-level default if too few periods
      - `ebitda_margin`: consolidated company margin (from historical row)
                         applied uniformly — LA can refine per-segment
      - `margin_trend`, `capex_pct`, `exit_multiple`: defaults apply
    """
    symbol = kwargs.get("symbol")
    auto_seed = bool(params.get("auto_seed", True))
    segments = params.get("segments", [])
    wacc = params.get("wacc", 0.10)
    years = params.get("years", 5)
    shares = params.get("shares_outstanding")
    net_debt = params.get("net_debt", 0)

    seed_meta: dict[str, Any] = {"auto_seeded": False}

    if not segments and auto_seed and symbol:
        # Phase 6.1a auto-seed path
        try:
            from .segment_engine import (
                get_segment_historicals,
                get_segment_history_multi_period,
            )
            from .forward_model import _extract_historical, _compute_wacc as _compute_wacc_fn
            from ..db import get_engine

            eng = get_engine()
            with eng.connect() as conn:
                latest_segments = get_segment_historicals(symbol, conn, axis="product")
                multi_period = get_segment_history_multi_period(
                    symbol, conn, n_periods=5, axis="product",
                )
                hist = _extract_historical(symbol, conn)

            if latest_segments:
                # Per-segment growth from historical CAGR (when ≥2 periods available)
                cagr_by_seg: dict[str, float] = {}
                periods_sorted = sorted(multi_period.keys(), reverse=True)
                if len(periods_sorted) >= 2:
                    newest = multi_period[periods_sorted[0]]
                    oldest = multi_period[periods_sorted[-1]]
                    n_years_span = max(1, len(periods_sorted) - 1)
                    newest_by_name = {s["name"]: s["revenue"] for s in newest}
                    oldest_by_name = {s["name"]: s["revenue"] for s in oldest}
                    for name, new_rev in newest_by_name.items():
                        old_rev = oldest_by_name.get(name)
                        if old_rev and old_rev > 0 and new_rev > 0:
                            cagr = (new_rev / old_rev) ** (1.0 / n_years_span) - 1.0
                            cagr_by_seg[name] = max(-0.20, min(0.50, cagr))

                # Default growth: symbol-level historical (fallback)
                default_growth = 0.05
                if hist and hist.get("rev_cagr_5y"):
                    default_growth = max(-0.10, min(0.40, float(hist["rev_cagr_5y"])))

                # Default margin: consolidated company margin
                default_margin = 0.15
                if hist:
                    m = hist.get("ebitda_margin_latest") or hist.get("ebitda_margin_avg")
                    if m and 0.0 < m < 0.65:
                        default_margin = float(m)

                # Build the segments list
                segments = [
                    {
                        "name": s["name"],
                        "current_revenue": s["current_revenue"],
                        "growth_rate": cagr_by_seg.get(s["name"], default_growth),
                        "ebitda_margin": s.get("ebitda_margin", default_margin),
                        "margin_trend": 0.0,
                        "capex_pct": 0.04,
                        "exit_multiple": 12.0,
                    }
                    for s in latest_segments
                ]
                seed_meta = {
                    "auto_seeded": True,
                    "source": "company_segments_fmp",
                    "n_segments": len(segments),
                    "default_growth": default_growth,
                    "default_margin": default_margin,
                    "n_periods_for_cagr": len(periods_sorted),
                    "n_segments_with_cagr": len(cagr_by_seg),
                }
                # Pull missing scalars from historical when not provided
                if shares is None and hist and hist.get("shares_outstanding"):
                    shares = float(hist["shares_outstanding"])
                if not net_debt and hist:
                    total_debt = hist.get("total_debt") or 0
                    cash = hist.get("cash_and_equivalents") or hist.get("cash") or 0
                    net_debt = float(total_debt) - float(cash)
                if not params.get("wacc") and hist:
                    try:
                        market_cap = _fetch_market_cap(symbol, conn)
                        wacc_info = _compute_wacc_fn(symbol, conn, market_cap)
                        wacc = float(wacc_info.get("wacc", wacc))
                    except Exception:
                        pass
        except Exception as e:
            seed_meta = {"auto_seeded": False, "auto_seed_error": str(e)}
            log.debug("segment_model auto-seed failed for %s: %s", symbol, e)

    if not segments:
        return {
            "error": "No segments provided and auto-seed unavailable",
            "auto_seed_meta": seed_meta,
        }

    segment_results = []
    total_ev = 0

    for seg in segments:
        name = seg.get("name", "unnamed")
        rev = seg.get("current_revenue", 0)
        growth = seg.get("growth_rate", 0.05)
        margin = seg.get("ebitda_margin", 0.15)
        margin_trend = seg.get("margin_trend", 0)
        capex_pct = seg.get("capex_pct", 0.04)
        terminal_multiple = seg.get("exit_multiple", 12)

        # Project each segment
        pv_fcfs = 0
        rev_t = rev
        margin_t = margin
        for t in range(1, years + 1):
            rev_t = rev_t * (1 + growth)
            margin_t = margin_t + margin_trend
            margin_t = max(0.01, min(0.60, margin_t))
            ebitda_t = rev_t * margin_t
            fcf_t = ebitda_t * 0.79 - rev_t * capex_pct  # after 21% tax
            pv_fcfs += fcf_t / ((1 + wacc) ** t)

        # Terminal value via exit multiple
        final_ebitda = rev_t * margin_t
        tv = final_ebitda * terminal_multiple
        pv_tv = tv / ((1 + wacc) ** years)
        segment_ev = pv_fcfs + pv_tv

        segment_results.append({
            "name": name,
            "current_revenue": rev,
            "year_n_revenue": round(rev_t, 0),
            "year_n_ebitda_margin": round(margin_t, 4),
            "enterprise_value": round(segment_ev, 0),
            "pct_of_total": 0,  # filled below
        })
        total_ev += segment_ev

    # Fill percentage
    for sr in segment_results:
        sr["pct_of_total"] = round(sr["enterprise_value"] / total_ev, 4) if total_ev else 0

    # Equity value
    equity_value = total_ev - net_debt
    implied_price = equity_value / shares if shares and shares > 0 else None

    # Mark segment_model as called so the Stage 7 reconciler can verify
    # the mandatory Stage 1b happened on multi-segment names. Mirror of
    # the `_stress_called` pattern. Flag only set on success path (when
    # implied_price computed) — partial/failed runs don't set it.
    run_overrides = kwargs.get("run_overrides")
    if isinstance(run_overrides, dict) and implied_price:
        run_overrides["_segment_model_called"] = True
        # Record the valuation itself, not just the fact that it ran. A
        # sum-of-parts IS a method, and it was computed and then left out of
        # the per-method view — MSFT's SOTP came to $740.68 against a DCF of
        # $380.43, so the published range said $380-$513 when the analysis
        # actually spanned $380-$741. Recording it here is what lets the
        # finalize backfill, the range and the matrix all see the same set.
        run_overrides["segment_implied_price"] = round(float(implied_price), 2)

    return {
        "segments": segment_results,
        "total_enterprise_value": round(total_ev, 0),
        "net_debt": net_debt,
        "equity_value": round(equity_value, 0),
        "implied_price": round(implied_price, 2) if implied_price else None,
        "shares_outstanding": shares,
        "auto_seed_meta": seed_meta,
    }


_register(
    name="segment_model",
    description=(
        "Model revenue and margins by business segment (sum-of-parts DCF). "
        "REQUIRED when any HIGH-severity risk or opportunity has "
        "segment_affected naming a specific segment (e.g. 'Mobility take-rate', "
        "'AWS segment revenue') — aggregate DCF cannot faithfully reflect "
        "segment-specific signals. "
        "Phase 6.1a: when called WITHOUT a `segments` array (and `auto_seed=True`, "
        "the default), the tool auto-populates segment historicals from FMP "
        "data — per-segment revenues, historical CAGR per segment, consolidated "
        "company margin as a baseline. You can still pass `segments` explicitly "
        "to override per-segment growth or margin from your Item 7 MD&A reading. "
        "Returns per-segment enterprise value and a total implied price to "
        "blend with run_custom_dcf in finalize_report. The `auto_seed_meta` "
        "field in the response shows whether seeding fired and which "
        "defaults were applied."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "segments": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "current_revenue": {"type": "number", "description": "Current annual revenue"},
                        "growth_rate": {"type": "number", "description": "Annual revenue growth rate"},
                        "ebitda_margin": {"type": "number", "description": "Current EBITDA margin"},
                        "margin_trend": {"type": "number", "description": "Annual margin change (e.g., 0.01 for 100bps/yr)"},
                        "capex_pct": {"type": "number", "description": "CapEx as % of revenue"},
                        "exit_multiple": {"type": "number", "description": "EV/EBITDA exit multiple"},
                    },
                    "required": ["name", "current_revenue", "growth_rate", "ebitda_margin"],
                },
            },
            "wacc": {"type": "number", "description": "Weighted avg cost of capital (auto-pulled when omitted + auto_seed=True)"},
            "years": {"type": "integer", "description": "Projection years"},
            "shares_outstanding": {"type": "number", "description": "Diluted shares (auto-pulled when omitted + auto_seed=True)"},
            "net_debt": {"type": "number", "description": "Total debt minus cash (auto-pulled when omitted + auto_seed=True)"},
            "auto_seed": {
                "type": "boolean",
                "description": (
                    "Phase 6.1a — when true (default) and `segments` is omitted, "
                    "auto-populate segments from FMP segment data + per-segment "
                    "historical CAGR + consolidated company margin. Set to false "
                    "to require manual specification of every segment field."
                ),
            },
        },
        # `segments` no longer strictly required — auto_seed picks up the slack
        # when caller omits it AND the symbol has FMP segment data.
        "required": [],
    },
    handler=_handle_segment_model,
)


# ===========================================================================
# Tool 5: cross_signal_analysis
# ===========================================================================

# Known multi-signal patterns encoded as rules
_CROSS_SIGNAL_PATTERNS = [
    {
        "id": "quality_turnaround",
        "name": "Quality Turnaround",
        "signals": {"piotroski_f": (">=", 7), "insider_net_buy_90d": (">", 0), "rsi_14": ("<", 40)},
        "interpretation": "High financial quality + insider confidence + oversold = potential turnaround",
        "historical_hit_rate": 0.68,
    },
    {
        "id": "earnings_quality_deterioration",
        "name": "Earnings Quality Deterioration",
        "signals": {"beneish_flag": ("==", True), "accruals_ratio": (">", 0.10), "management_tone": ("==", "negative")},
        "interpretation": "Manipulation risk + high accruals + negative tone = earnings quality concern",
        "historical_hit_rate": 0.72,
    },
    {
        "id": "positive_momentum_confluence",
        "name": "Positive Momentum Confluence",
        "signals": {"estimate_revision_90d": (">", 0.02), "filing_sentiment_score": (">", 0.6), "short_interest_pct": ("<", 0.05)},
        "interpretation": "Upward estimate revisions + positive filing sentiment + low short interest = momentum alignment",
        "historical_hit_rate": 0.65,
    },
    {
        "id": "insider_divergence",
        "name": "Insider-Price Divergence",
        "signals": {"insider_net_buy_90d": (">", 100000), "price_momentum_3m": ("<", -0.10)},
        "interpretation": "Heavy insider buying while price falls = insiders see value the market doesn't",
        "historical_hit_rate": 0.62,
    },
    {
        "id": "value_trap_warning",
        "name": "Value Trap Warning",
        "signals": {"piotroski_f": ("<", 4), "price_momentum_6m": ("<", -0.15), "estimate_revision_90d": ("<", -0.03)},
        "interpretation": "Poor financials + declining price + negative revisions = potential value trap",
        "historical_hit_rate": 0.70,
    },
    {
        "id": "institutional_accumulation",
        "name": "Institutional Accumulation",
        "signals": {"insider_net_buy_90d": (">", 0), "institutional_change_pct": (">", 0.02)},
        "interpretation": "Both insiders and institutions adding = strong smart-money conviction",
        "historical_hit_rate": 0.60,
    },
    {
        "id": "forensic_clean_bill",
        "name": "Forensic Clean Bill",
        "signals": {"piotroski_f": (">=", 7), "beneish_flag": ("==", False), "accruals_ratio": ("<", 0.05)},
        "interpretation": "Strong Piotroski + no manipulation flag + clean accruals = high earnings quality",
        "historical_hit_rate": 0.75,
    },
    {
        "id": "technical_breakout_with_fundamentals",
        "name": "Technical Breakout + Fundamental Support",
        "signals": {"price_above_sma200": ("==", True), "golden_cross": ("==", True), "piotroski_f": (">=", 6)},
        "interpretation": "Price breaking out with fundamental support = sustainable move, not just momentum",
        "historical_hit_rate": 0.63,
    },
    # --- Phase 2 additions ---
    {
        "id": "death_cross_with_deterioration",
        "name": "Death Cross + Fundamental Deterioration",
        "signals": {"death_cross": ("==", True), "estimate_revision_90d": ("<", -0.05), "piotroski_f": ("<", 5)},
        "interpretation": "Technical breakdown + falling estimates + weak fundamentals = sustained downtrend risk",
        "historical_hit_rate": 0.67,
    },
    {
        "id": "high_short_contrarian",
        "name": "High Short Interest Contrarian",
        "signals": {"short_interest_pct": (">", 0.10), "insider_net_buy_90d": (">", 50000), "piotroski_f": (">=", 6)},
        "interpretation": "Heavily shorted but insiders buying and fundamentals solid = potential short squeeze / recovery",
        "historical_hit_rate": 0.58,
    },
    {
        "id": "estimate_beat_acceleration",
        "name": "Estimate Beat Acceleration",
        "signals": {"estimate_revision_90d": (">", 0.05), "price_momentum_3m": (">", 0.10), "management_tone": ("==", "positive")},
        "interpretation": "Rapidly rising estimates + price momentum + positive management = earnings acceleration cycle",
        "historical_hit_rate": 0.64,
    },
    {
        "id": "dividend_aristocrat_stress",
        "name": "Dividend Aristocrat Under Stress",
        "signals": {"piotroski_f": ("<", 5), "accruals_ratio": (">", 0.08), "price_momentum_6m": ("<", -0.10)},
        "interpretation": "For dividend stocks: weakening fundamentals + high accruals + declining price = dividend cut risk",
        "historical_hit_rate": 0.61,
    },
    {
        "id": "capex_inflection",
        "name": "CapEx Inflection Signal",
        "signals": {"piotroski_f": (">=", 6), "insider_net_buy_90d": (">", 0), "filing_sentiment_score": (">", 0.5)},
        "interpretation": "Strong fundamentals + insider confidence + positive sentiment = potential growth inflection from investment cycle",
        "historical_hit_rate": 0.59,
    },
    {
        "id": "consensus_complacency",
        "name": "Consensus Complacency",
        "signals": {"short_interest_pct": ("<", 0.02), "estimate_revision_90d": ("<", 0.005), "rsi_14": (">", 70)},
        "interpretation": "Low short interest + flat estimates + overbought RSI = complacent consensus, higher surprise risk",
        "historical_hit_rate": 0.55,
    },
    {
        "id": "management_credibility_gap",
        "name": "Management Credibility Gap",
        "signals": {"management_tone": ("==", "positive"), "estimate_revision_90d": ("<", -0.02), "insider_net_buy_90d": ("<", 0)},
        "interpretation": "Positive management tone but falling estimates + insider selling = credibility concern",
        "historical_hit_rate": 0.66,
    },
    {
        "id": "mean_reversion_candidate",
        "name": "Mean Reversion Candidate",
        "signals": {"rsi_14": ("<", 30), "piotroski_f": (">=", 6), "beneish_flag": ("==", False)},
        "interpretation": "Deeply oversold but financially sound + no manipulation flag = mean reversion candidate",
        "historical_hit_rate": 0.64,
    },
    {
        "id": "growth_deceleration_warning",
        "name": "Growth Deceleration Warning",
        "signals": {"estimate_revision_90d": ("<", -0.03), "price_momentum_6m": ("<", -0.05), "rsi_14": ("<", 45)},
        "interpretation": "Falling estimates + negative momentum + weakening RSI = growth story decelerating",
        "historical_hit_rate": 0.69,
    },
    {
        "id": "multi_signal_buy",
        "name": "Multi-Signal Buy Confluence",
        "signals": {"piotroski_f": (">=", 7), "insider_net_buy_90d": (">", 0), "estimate_revision_90d": (">", 0), "filing_sentiment_score": (">", 0.5)},
        "interpretation": "Four-way alignment: strong fundamentals + insider buying + rising estimates + positive sentiment = high-conviction buy signal",
        "historical_hit_rate": 0.73,
    },
    {
        "id": "multi_signal_sell",
        "name": "Multi-Signal Sell Confluence",
        "signals": {"piotroski_f": ("<", 4), "insider_net_buy_90d": ("<", -50000), "beneish_flag": ("==", True), "management_tone": ("==", "negative")},
        "interpretation": "Four-way alignment: weak fundamentals + insider selling + manipulation risk + negative tone = high-conviction sell signal",
        "historical_hit_rate": 0.71,
    },
    {
        "id": "sector_rotation_beneficiary",
        "name": "Sector Rotation Beneficiary",
        "signals": {"price_momentum_3m": (">", 0.15), "estimate_revision_90d": (">", 0.03), "short_interest_pct": ("<", 0.05)},
        "interpretation": "Strong momentum + rising estimates + low shorts = sector rotation beneficiary, trend likely continues",
        "historical_hit_rate": 0.60,
    },
    # --- Phase 1A: Consensus dispersion patterns ---
    {
        "id": "high_dispersion_caution",
        "name": "High Dispersion Caution",
        "signals": {"eps_dispersion": (">", 0.30), "num_analysts": ("<", 5)},
        "interpretation": "Wide EPS estimate spread with thin analyst coverage = high forecast uncertainty, outcomes may diverge significantly from consensus",
        "historical_hit_rate": 0.62,
    },
    {
        "id": "consensus_convergence_bullish",
        "name": "Consensus Convergence Bullish",
        "signals": {"eps_dispersion": ("<", 0.10), "estimate_revision_90d": (">", 0.02), "beat_rate_8q": (">", 0.75)},
        "interpretation": "Tight analyst consensus converging upward with strong beat history = high-conviction earnings trajectory",
        "historical_hit_rate": 0.70,
    },
    # --- Phase 2A: Superinvestor patterns ---
    {
        "id": "smart_money_confluence",
        "name": "Smart Money Confluence",
        "signals": {"superinvestor_count": (">=", 3), "insider_net_buy_90d": (">", 0), "price_momentum_3m": (">", 0)},
        "interpretation": "Famous investors holding + insiders buying + positive momentum = aligned smart-money conviction",
        "historical_hit_rate": 0.67,
    },
    {
        "id": "smart_money_divergence",
        "name": "Smart Money Divergence",
        "signals": {"superinvestor_exited_count": (">=", 2), "price_momentum_3m": (">", 0.10)},
        "interpretation": "Multiple superinvestors exited while price rises = famous investors see something the market doesn't",
        "historical_hit_rate": 0.58,
    },
    # --- Phase 2B: Customer concentration pattern ---
    {
        "id": "concentration_demand_risk",
        "name": "Customer Concentration Demand Risk",
        "signals": {"customer_concentration_pct": (">", 20), "estimate_revision_90d": ("<", -0.01)},
        "interpretation": "Heavy customer concentration + falling estimates = demand risk from key customer weakness",
        "historical_hit_rate": 0.63,
    },
    # --- Phase 3A: Advanced technical patterns ---
    {
        "id": "macd_bollinger_breakout",
        "name": "MACD + Bollinger Breakout Setup",
        "signals": {"macd_bullish_cross": ("==", True), "bb_squeeze": ("==", True), "volume_ratio_20d": (">", 1.5)},
        "interpretation": "MACD bullish crossover + Bollinger squeeze + above-average volume = technical breakout setup with compression release",
        "historical_hit_rate": 0.62,
    },
    {
        "id": "volume_divergence_warning",
        "name": "Volume-Price Divergence Warning",
        "signals": {"obv_divergence": ("==", True), "price_momentum_3m": (">", 0.05)},
        "interpretation": "Price rising on fading volume (OBV divergence) = trend weakening, buying pressure exhausting",
        "historical_hit_rate": 0.58,
    },
    {
        "id": "oversold_reversal_setup",
        "name": "Oversold Reversal Setup",
        "signals": {"stoch_k": ("<", 20), "rsi_14": ("<", 30), "volume_climax_bottom": ("==", True)},
        "interpretation": "Multiple oversold indicators + volume climax at bottom = potential reversal setup",
        "historical_hit_rate": 0.60,
    },
    {
        "id": "overbought_distribution",
        "name": "Overbought Distribution Signal",
        "signals": {"stoch_k": (">", 80), "rsi_14": (">", 70), "obv_trend_falling": ("==", True)},
        "interpretation": "Overbought on multiple oscillators + falling OBV = distribution phase, smart money reducing",
        "historical_hit_rate": 0.59,
    },
    # --- Phase 4B: Fund flow pattern ---
    {
        "id": "flow_momentum_alignment",
        "name": "Sector Flow + Momentum Alignment",
        "signals": {"sector_flow_score": (">", 10), "price_momentum_3m": (">", 0.05), "estimate_revision_90d": (">", 0.01)},
        "interpretation": "Sector inflows + positive price momentum + rising estimates = aligned tailwind across all channels",
        "historical_hit_rate": 0.64,
    },
]


# Bull/bear/neutral direction per pattern id. Module-level so the sign of each
# pattern (the thing that biases net_signal_direction) is unit-testable — a
# silent sign-flip here would skew every verdict and otherwise ship undetected.
_PATTERN_DIRECTION = {
    "quality_turnaround": "bullish", "forensic_clean_bill": "bullish",
    "positive_momentum_confluence": "bullish", "insider_divergence": "bullish",
    "institutional_accumulation": "bullish",
    "technical_breakout_with_fundamentals": "bullish",
    "high_short_contrarian": "bullish", "estimate_beat_acceleration": "bullish",
    "capex_inflection": "bullish", "multi_signal_buy": "bullish",
    "mean_reversion_candidate": "bullish", "sector_rotation_beneficiary": "bullish",
    "earnings_quality_deterioration": "bearish", "value_trap_warning": "bearish",
    "death_cross_with_deterioration": "bearish",
    "dividend_aristocrat_stress": "bearish",
    "management_credibility_gap": "bearish",
    "growth_deceleration_warning": "bearish", "multi_signal_sell": "bearish",
    "consensus_complacency": "neutral",
    "high_dispersion_caution": "bearish",
    "consensus_convergence_bullish": "bullish",
    "smart_money_confluence": "bullish",
    "smart_money_divergence": "bearish",
    "concentration_demand_risk": "bearish",
    "macd_bollinger_breakout": "bullish",
    "volume_divergence_warning": "bearish",
    "oversold_reversal_setup": "bullish",
    "overbought_distribution": "bearish",
    "flow_momentum_alignment": "bullish",
}


def _handle_cross_signal_analysis(params: dict, **kwargs) -> dict:
    """Analyze cross-signal patterns for a symbol."""
    symbol = kwargs.get("symbol", "UNKNOWN")
    focus_areas = params.get("focus_areas", ["full_confluence"])

    from ..db import get_engine
    from sqlalchemy import text

    conn = kwargs.get("conn")
    eng = kwargs.get("db_engine")
    owns_conn = False

    if conn is None:
        eng = eng or get_engine()
        conn = eng.connect()
        owns_conn = True

    try:
        # Gather signals from various tables
        signals_data: dict[str, Any] = {}

        # Forensic signals
        try:
            row = conn.execute(
                text("SELECT * FROM forensic_signals WHERE symbol = :s ORDER BY run_ts DESC LIMIT 1"),
                {"s": symbol},
            ).fetchone()
            if row:
                m = dict(row._mapping)
                signals_data["piotroski_f"] = m.get("piotroski_f")
                signals_data["beneish_flag"] = m.get("beneish_flag")
                signals_data["accruals_ratio"] = m.get("accruals_ratio")
        except Exception:
            pass

        # Insider signals (includes short_interest_pct)
        try:
            row = conn.execute(
                text("SELECT * FROM insider_signals WHERE symbol = :s ORDER BY run_ts DESC LIMIT 1"),
                {"s": symbol},
            ).fetchone()
            if row:
                m = dict(row._mapping)
                signals_data["insider_net_buy_90d"] = m.get("net_buy_90d_usd", 0)
                _si = m.get("short_interest_pct")
                if _si is not None:
                    signals_data["short_interest_pct"] = float(_si)
        except Exception:
            pass

        # Filing sentiment
        try:
            row = conn.execute(
                text("SELECT * FROM filing_sentiment WHERE symbol = :s ORDER BY run_ts DESC LIMIT 1"),
                {"s": symbol},
            ).fetchone()
            if row:
                m = dict(row._mapping)
                signals_data["management_tone"] = m.get("management_tone")
                signals_data["filing_sentiment_score"] = m.get("sentiment_score")
                signals_data["guidance_direction"] = m.get("guidance_direction")
        except Exception:
            pass

        # Phase 4 — news-flow momentum (price-independent). Flag-gated; degrades
        # to nothing when disabled or no material news.
        try:
            from .news_momentum import NEWS_MOMENTUM_ENABLED, get_news_momentum
            if NEWS_MOMENTUM_ENABLED:
                nm = get_news_momentum(symbol, conn)
                if nm:
                    signals_data["news_flow_trend"] = nm.get("trend")
                    signals_data["news_net_sentiment_pct"] = nm.get("net_sentiment_pct")
                    w90 = (nm.get("windows") or {}).get(90) or {}
                    signals_data["news_material_count_90d"] = w90.get("n")
        except Exception:
            pass

        # Technical signals — compute from price history
        # (no technical_signals table exists; RSI/SMA/momentum computed on-the-fly)
        try:
            from ..data.market_data import compute_price_signals
            price_rows = conn.execute(
                text(
                    "SELECT close, volume, high, low FROM market_price_daily "
                    "WHERE symbol = :s AND region = 'us' "
                    "ORDER BY ts DESC LIMIT 300"
                ),
                {"s": symbol},
            ).fetchall()
            if price_rows and len(price_rows) >= 15:
                history = [
                    {
                        "close": float(r[0]),
                        "volume": float(r[1]) if r[1] is not None else None,
                        "high": float(r[2]) if len(r) > 2 and r[2] is not None else None,
                        "low": float(r[3]) if len(r) > 3 and r[3] is not None else None,
                    }
                    for r in reversed(price_rows)
                ]
                ps = compute_price_signals(history)
                if ps.get("available") is not False:
                    if ps.get("rsi_14") is not None:
                        signals_data["rsi_14"] = ps["rsi_14"]
                    if ps.get("price_momentum_3m") is not None:
                        signals_data["price_momentum_3m"] = ps["price_momentum_3m"]
                    if ps.get("price_momentum_6m") is not None:
                        signals_data["price_momentum_6m"] = ps["price_momentum_6m"]
                    if ps.get("volume_ratio_20d") is not None:
                        signals_data["volume_ratio_20d"] = ps["volume_ratio_20d"]
                    ma_cross = ps.get("ma_cross")
                    if ma_cross:
                        signals_data["golden_cross"] = (ma_cross == "golden_cross")
                        signals_data["death_cross"] = (ma_cross == "death_cross")
                    ma200 = ps.get("ma200")
                    if ma200 is not None and history:
                        signals_data["price_above_sma200"] = history[-1]["close"] > ma200
                    # Phase 3A — derived booleans for pattern matching
                    if ps.get("macd_signal_str"):
                        signals_data["macd_bullish_cross"] = (ps["macd_signal_str"] == "bullish_cross")
                    if ps.get("bb_squeeze") is not None:
                        signals_data["bb_squeeze"] = ps["bb_squeeze"]
                    if ps.get("obv_divergence") is not None:
                        signals_data["obv_divergence"] = ps["obv_divergence"]
                    if ps.get("obv_trend"):
                        signals_data["obv_trend_falling"] = (ps["obv_trend"] == "falling")
                    if ps.get("stoch_k") is not None:
                        signals_data["stoch_k"] = ps["stoch_k"]
                    if ps.get("volume_climax"):
                        signals_data["volume_climax_bottom"] = (ps["volume_climax"] == "climax_bottom")
        except Exception:
            pass

        # Estimate revision (90d) — use the properly-computed revision momentum
        # from consensus_engine. The prior raw query ordered consensus_estimates
        # by a non-existent `run_ts` column (it's `fetched_at`) AND compared two
        # arbitrary fetches that could span different period_end horizons (FY1 vs
        # FY2) — a meaningless delta. compute_revision_momentum sums signed
        # revision_pct over the window from estimate_revisions, which is the
        # correct signal. revision_pct is stored in percentage points (×100), so
        # divide by 100 to match the fractional thresholds in _CROSS_SIGNAL_PATTERNS.
        try:
            from .consensus_engine import compute_revision_momentum
            _rm_pct = compute_revision_momentum(symbol, conn)
            if _rm_pct is not None:
                signals_data["estimate_revision_90d"] = _rm_pct / 100.0
        except Exception:
            pass

        # WS2 — options flow (market positioning, independent of company
        # narrative). Already cached by scenario_prior's baseline read, so this
        # is cheap. Labels: bullish_flow | bearish_flow | neutral.
        try:
            from ..data.market_data import fetch_options_flow_signal
            flow = fetch_options_flow_signal(symbol) or {}
            if flow.get("label"):
                signals_data["options_flow_label"] = flow["label"]
            if flow.get("put_call_volume_ratio") is not None:
                signals_data["put_call_ratio"] = float(flow["put_call_volume_ratio"])
        except Exception:
            pass

        # Phase 3 — sell-side estimate revision momentum (INDEPENDENT of the
        # company). Use the properly-computed signal, not the raw-table query
        # above (which orders by a non-existent column and silently fails).
        try:
            from .consensus_engine import fetch_consensus_signals
            _cs = fetch_consensus_signals(symbol) or {}
            _rm = _cs.get("revision_momentum_90d")
            if _rm is not None:
                # revision_momentum_90d is in percentage POINTS (sum of
                # revision_pct = (after-before)/before*100). Scale to a fraction
                # so the 1% (0.01) positioning deadband below is meaningful and
                # consistent with estimate_revision_90d (also ÷100).
                signals_data["consensus_revision_90d"] = float(_rm) / 100.0
            if _cs.get("eps_dispersion") is not None:
                signals_data["eps_dispersion"] = float(_cs["eps_dispersion"])
            if _cs.get("num_analysts") is not None:
                signals_data["num_analysts"] = int(_cs["num_analysts"])
            if _cs.get("beat_rate_8q") is not None:
                signals_data["beat_rate_8q"] = float(_cs["beat_rate_8q"])
        except Exception:
            pass

        # WS2 — 13F institutional accumulation/distribution (smart-money
        # positioning). Net change_shares across holders in the latest period.
        # Best-effort: institutional_ownership is sparse until a reliable 13F
        # source lands (Phase 3) — absent rather than wrong when empty.
        try:
            inst_rows = conn.execute(text(
                "SELECT change_shares FROM institutional_ownership "
                "WHERE symbol = :s AND period_date = ("
                "  SELECT MAX(period_date) FROM institutional_ownership WHERE symbol = :s"
                ") AND change_shares IS NOT NULL"
            ), {"s": symbol}).fetchall()
            if inst_rows:
                net_chg = sum(float(r[0]) for r in inst_rows if r[0] is not None)
                signals_data["institutional_net_change_shares"] = net_chg
                signals_data["institutional_direction"] = (
                    "accumulation" if net_chg > 0
                    else "distribution" if net_chg < 0 else "flat"
                )
        except Exception:
            pass

        # Sector fund flow — ETF-derived dollar volume signal
        try:
            from .fund_flow_engine import get_sector_flow, FUND_FLOW_ENABLED
            if FUND_FLOW_ENABLED:
                _sector_row = conn.execute(
                    text("SELECT sector FROM company_profiles WHERE symbol = :s LIMIT 1"),
                    {"s": symbol},
                ).fetchone()
                if _sector_row and _sector_row[0]:
                    _sf = get_sector_flow(_sector_row[0])
                    if _sf:
                        signals_data["sector_flow_score"] = _sf.get("flow_score", 0)
                        signals_data["sector_flow_direction"] = _sf.get("flow_direction")
        except Exception:
            pass

        # Supply-chain concentration — customer/supplier risk from 10-K
        try:
            from .supply_chain_engine import get_concentration_summary, SUPPLY_CHAIN_ENABLED
            if SUPPLY_CHAIN_ENABLED:
                _sc = get_concentration_summary(symbol)
                if _sc:
                    signals_data["customer_concentration_pct"] = _sc.get("top3_customer_pct", 0)
                    signals_data["single_source_supplier_count"] = _sc.get("single_source_count", 0)
        except Exception:
            pass

        # Superinvestor signal — famous investor holdings from 13F
        try:
            from .superinvestor_engine import fetch_superinvestor_signal
            _si_sig = fetch_superinvestor_signal(symbol)
            if _si_sig:
                signals_data["superinvestor_count"] = _si_sig.get("investor_count", 0)
                signals_data["superinvestor_recent_change"] = _si_sig.get("recent_change")
                signals_data["superinvestor_added_count"] = _si_sig.get("added_count", 0)
                signals_data["superinvestor_exited_count"] = _si_sig.get("exited_count", 0)
                signals_data["superinvestor_names"] = _si_sig.get("names", [])
        except Exception:
            pass

        # Check patterns
        detected_patterns = []
        for pattern in _CROSS_SIGNAL_PATTERNS:
            match_count = 0
            total_checks = len(pattern["signals"])
            for signal_key, (op, threshold) in pattern["signals"].items():
                val = signals_data.get(signal_key)
                if val is None:
                    continue
                if op == ">=" and val >= threshold:
                    match_count += 1
                elif op == ">" and val > threshold:
                    match_count += 1
                elif op == "<" and val < threshold:
                    match_count += 1
                elif op == "<=" and val <= threshold:
                    match_count += 1
                elif op == "==" and val == threshold:
                    match_count += 1

            # Require at least 2/3 of signals to match (some may be missing)
            if total_checks > 0 and match_count >= max(2, total_checks * 0.6):
                detected_patterns.append({
                    "pattern": pattern["name"],
                    "id": pattern["id"],
                    "confidence": round(match_count / total_checks, 2),
                    "historical_hit_rate": pattern["historical_hit_rate"],
                    "interpretation": pattern["interpretation"],
                    "signals_matched": match_count,
                    "signals_total": total_checks,
                })

        # Net signal direction — aggregate bullish/bearish pattern balance
        # (directions in the module-level _PATTERN_DIRECTION constant above).
        bull_patterns = [p for p in detected_patterns
                         if _PATTERN_DIRECTION.get(p["id"]) == "bullish"]
        bear_patterns = [p for p in detected_patterns
                         if _PATTERN_DIRECTION.get(p["id"]) == "bearish"]
        n_detected = max(len(detected_patterns), 1)
        net_score = (len(bull_patterns) - len(bear_patterns)) / n_detected
        if net_score > 0.2:
            net_direction = "bullish"
        elif net_score < -0.2:
            net_direction = "bearish"
        else:
            net_direction = "mixed"

        # WS2 — positioning-vs-narrative divergence. Aggregate INDEPENDENT /
        # MARKET-DERIVED positioning (options flow, short interest, insider,
        # 13F) and compare it to the company's DISCLOSED narrative (guidance
        # direction / management tone). When real money positions against
        # management's framing, that's a mosaic flag the LA should weigh —
        # the core "don't take the narrative at face value" check.
        pos_votes = 0
        pos_detail: list[str] = []
        _ofl = signals_data.get("options_flow_label")
        if _ofl == "bullish_flow":
            pos_votes += 1; pos_detail.append("options flow bullish")
        elif _ofl == "bearish_flow":
            pos_votes -= 1; pos_detail.append("options flow bearish")
        _si = signals_data.get("short_interest_pct")
        if _si is not None:
            if _si >= 15:
                pos_votes -= 1; pos_detail.append(f"elevated short interest {_si:.0f}%")
            elif _si < 3:
                pos_votes += 1; pos_detail.append(f"low short interest {_si:.0f}%")
        _inb = signals_data.get("insider_net_buy_90d")
        if _inb is not None:
            if _inb > 0:
                pos_votes += 1; pos_detail.append("insider net buying")
            elif _inb < 0:
                pos_votes -= 1; pos_detail.append("insider net selling")
        _idir = signals_data.get("institutional_direction")
        if _idir == "accumulation":
            pos_votes += 1; pos_detail.append("institutional accumulation")
        elif _idir == "distribution":
            pos_votes -= 1; pos_detail.append("institutional distribution")
        _si_count = signals_data.get("superinvestor_count", 0)
        _si_change = signals_data.get("superinvestor_recent_change")
        if _si_count >= 3 and _si_change == "added":
            pos_votes += 1; pos_detail.append(f"superinvestors accumulating ({_si_count} holders)")
        elif _si_change == "sold":
            pos_votes -= 1; pos_detail.append("superinvestors reducing")
        # Phase 3 — independent estimate cross-check: sell-side estimate
        # revision direction (independent of the company) vs management's own
        # guidance. "Guides up while the Street CUTS estimates" is a classic
        # divergence worth surfacing.
        _rev = signals_data.get("consensus_revision_90d")
        if _rev is not None:
            if _rev > 0.01:
                pos_votes += 1; pos_detail.append("sell-side estimates rising")
            elif _rev < -0.01:
                pos_votes -= 1; pos_detail.append("sell-side estimates falling")
        positioning_dir = (
            "bullish" if pos_votes > 0 else "bearish" if pos_votes < 0 else "neutral"
        )

        narrative_dir = "neutral"
        _gd = (signals_data.get("guidance_direction") or "").lower()
        _mt = (signals_data.get("management_tone") or "").lower()
        if _gd == "raised" or _mt == "confident":
            narrative_dir = "bullish"
        elif _gd == "lowered" or _mt in ("cautious", "defensive"):
            narrative_dir = "bearish"

        diverges = (
            positioning_dir != "neutral"
            and narrative_dir != "neutral"
            and positioning_dir != narrative_dir
        )
        positioning_block = {
            "market_positioning": positioning_dir,
            "positioning_signals": pos_detail,
            "management_narrative": narrative_dir,
            "diverges_from_narrative": diverges,
            "note": (
                "Independent market positioning DIVERGES from management's "
                "disclosed narrative — weigh the independent signal, do not "
                "anchor on the company's framing."
            ) if diverges else None,
        }

        return {
            "symbol": symbol,
            "signals_available": list(signals_data.keys()),
            "patterns_detected": detected_patterns,
            "patterns_checked": len(_CROSS_SIGNAL_PATTERNS),
            "net_signal_direction": {
                "direction": net_direction,
                "score": round(net_score, 2),
                "bullish_patterns": len(bull_patterns),
                "bearish_patterns": len(bear_patterns),
                "neutral_patterns": len(detected_patterns) - len(bull_patterns) - len(bear_patterns),
            },
            "positioning_vs_narrative": positioning_block,
        }

    finally:
        if owns_conn:
            conn.close()


_register(
    name="cross_signal_analysis",
    description=(
        "Analyze interactions between forensic, insider, technical, and sentiment signals "
        "to detect multi-signal patterns that individual signals miss. "
        "Example: 'Piotroski >= 7 + insider cluster buy + RSI < 40 = quality turnaround'."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "focus_areas": {
                "type": "array",
                "items": {
                    "type": "string",
                    "enum": ["quality_momentum", "insider_technical", "estimate_sentiment",
                             "forensic_insider", "full_confluence"],
                },
                "description": "Which cross-signal pattern groups to analyze",
            },
        },
        "required": [],
    },
    handler=_handle_cross_signal_analysis,
)


# ===========================================================================
# Tool 6: historical_accuracy
# ===========================================================================

def _handle_historical_accuracy(params: dict, **kwargs) -> dict:
    """Look up past prediction accuracy for this symbol and sector."""
    symbol = kwargs.get("symbol", "UNKNOWN")
    sector = params.get("sector")

    from ..db import get_engine
    from sqlalchemy import text

    conn = kwargs.get("conn")
    eng = kwargs.get("db_engine")
    owns_conn = False

    if conn is None:
        eng = eng or get_engine()
        conn = eng.connect()
        owns_conn = True

    try:
        result: dict[str, Any] = {"symbol": symbol, "sector": sector}

        # Symbol-specific past predictions
        try:
            rows = conn.execute(
                text("""
                    SELECT predicted_target, predicted_view, methodology_used,
                           conviction, actual_price_3m, error_3m, run_ts
                    FROM analyst_predictions
                    WHERE symbol = :s
                    ORDER BY run_ts DESC LIMIT 5
                """),
                {"s": symbol},
            ).fetchall()
            result["past_predictions"] = [
                {
                    "run_ts": str(r._mapping.get("run_ts")),
                    "predicted_target": r._mapping.get("predicted_target"),
                    "predicted_view": r._mapping.get("predicted_view"),
                    "actual_price_3m": r._mapping.get("actual_price_3m"),
                    "error_3m": r._mapping.get("error_3m"),
                    "methodology_used": r._mapping.get("methodology_used"),
                }
                for r in rows
            ]
        except Exception:
            result["past_predictions"] = []

        # Sector methodology accuracy
        if sector:
            try:
                rows = conn.execute(
                    text("""
                        SELECT methodology, time_horizon_days, hit_rate, mape, sample_size
                        FROM methodology_accuracy
                        WHERE sector = :s
                        ORDER BY hit_rate DESC
                    """),
                    {"s": sector},
                ).fetchall()
                result["sector_methodology_accuracy"] = [
                    {
                        "methodology": r._mapping.get("methodology"),
                        "time_horizon_days": r._mapping.get("time_horizon_days"),
                        "hit_rate": r._mapping.get("hit_rate"),
                        "mape": r._mapping.get("mape"),
                        "sample_size": r._mapping.get("sample_size"),
                    }
                    for r in rows
                ]
            except Exception:
                result["sector_methodology_accuracy"] = []

        return result

    finally:
        if owns_conn:
            conn.close()


_register(
    name="historical_accuracy",
    description=(
        "Look up past prediction accuracy for this symbol and its sector. "
        "Returns: our last predictions, actual outcomes, which methods worked best. "
        "Use this to calibrate your confidence and methodology selection."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "sector": {
                "type": "string",
                "description": "Sector for methodology accuracy lookup (e.g., 'Technology')",
            },
        },
        "required": [],
    },
    handler=_handle_historical_accuracy,
)


# ===========================================================================
# Tool 7: adversarial_challenge
# ===========================================================================

_BEAR_CHALLENGER_SYSTEM = """You are a skeptical bear analyst. Your job is to find the STRONGEST
counter-arguments to the bull thesis presented. Focus on:

1. Which assumptions are MOST vulnerable (growth, margins, competitive position)
2. What data points in the quant briefing CONTRADICT the thesis
3. Specific risks the analyst is underweighting
4. Historical precedents where similar theses failed

Be specific with numbers. Don't just say "growth may slow" — say "Revenue growth
assumption of 25% requires TAM expansion, but the addressable market grew only 8% last year."

Return exactly 2-4 rebuttals, each targeting a specific assumption.

SECULAR-SHIFT ENUMERATION (REQUIRED — SEPARATE FROM REBUTTALS):
Pure historical extrapolation misses forward-looking shifts. Regardless of
what the current thesis says, you MUST enumerate exactly 3 secular shifts
that could change the DCF inputs for this company over the next 3-5 years.
List them by materiality — pick the shifts most likely to move the DCF,
in EITHER direction. Do NOT artificially skew to the downside; include a
bull-tilt shift when the data supports one. The separate `bull_champion`
tool owns the upside-focused enumeration; your job here is materiality
regardless of sign.
Draw from: technology transitions (AI, automation, platform shifts),
regulatory change (classification, antitrust, data privacy, drug pricing),
competitive displacement (new entrants, substitute products, vertical
integration), demand-side shifts (consumer preferences, demographic change,
energy transition), and supply-side shifts (input costs, labor, geopolitics).

For each shift: (a) state the shift in one line, (b) state which DCF input
it hits (growth / margin / terminal-growth / exit-multiple / WACC), (c)
state the directional impact (higher / lower) and rough magnitude.

Good examples of the kind of shift to enumerate (DO NOT copy these; they
are illustrative — generate ones relevant to THIS company):
- "Autonomous ride-hail could compress Uber driver-cost savings into
  platform-fee pressure → lower steady-state take rate by ~300 bps."
- "Generative AI tooling (Canva, Figma, MCP-native) raises substitution
  risk for Adobe Creative Cloud → compresses bull-case growth by ~500 bps
  and terminal margin by ~200 bps."
- "GLP-1 adoption compresses snack/beverage category volumes → reduces
  bull-case volume growth by 200-400 bps."

Even if none of the shifts materialize, naming them makes the thesis
testable."""

_BEAR_CHALLENGER_SCHEMA = {
    "thesis_challenge": "3-4 sentence overall challenge to the bull thesis",
    "rebuttals": "list of specific rebuttals (2-4 items, each with 'assumption_targeted' and 'rebuttal' and 'severity' (high/medium/low))",
    "secular_shifts": "list of EXACTLY 3 forward-looking shifts (each with 'shift' (one line), 'dcf_input_hit' (growth/margin/terminal_growth/exit_multiple/wacc), 'direction' (higher/lower), 'magnitude_bps' (int estimate))",
    "strongest_bear_case": "single sentence: the ONE thing most likely to break this thesis",
    "suggested_stress_test": "what scenario should the analyst stress-test to address these concerns",
}


def _handle_adversarial_challenge(params: dict, **kwargs) -> dict:
    """Spawn a Bear Challenger (Haiku) to attack the Lead's thesis."""
    thesis = params.get("current_thesis", "")
    key_assumptions = params.get("key_assumptions", {})
    quant_context = kwargs.get("quant_context", "")
    symbol = kwargs.get("symbol") or params.get("symbol") or ""

    # If we have structured Item 1A risks for this symbol, surface the
    # HIGH-severity items to the Bear Challenger so its secular-shift
    # enumeration is grounded in what management itself disclosed — not
    # just the LLM's world knowledge. Silent no-op when flag is off or
    # no row exists.
    forward_risks_block = ""
    if symbol:
        try:
            from .risk_factors_engine import get_latest_risks, RISK_FACTORS_ENABLED
            if RISK_FACTORS_ENABLED:
                risks = get_latest_risks(symbol)
                if risks:
                    # D6 V2 — fetch overlay so we can annotate each HIGH-severity
                    # risk with news-confirmed status. Superseded risks should
                    # NOT drive bear scenarios.
                    overlay_map = _safe_overlay_lookup(symbol)
                    high_lines: list[str] = []
                    for cat in (
                        "technology_risk", "regulatory_risk", "competitive_risk",
                        "supply_chain_risk", "macro_risk", "operational_risk",
                    ):
                        for item in (risks.get(cat) or []):
                            if (item.get("severity") or "").upper() == "HIGH":
                                title = item.get("title") or ""
                                desc = item.get("description") or ""
                                # Annotate with overlay verdict when present.
                                ov_key = ("risk", cat, title.strip())
                                ov = overlay_map.get(ov_key) if isinstance(overlay_map, dict) else None
                                status_tag = ""
                                if isinstance(ov, dict):
                                    st = (ov.get("status") or "unknown").lower()
                                    if st == "superseded":
                                        reason = (ov.get("supersession_reason") or "").strip()[:160]
                                        status_tag = (
                                            f" [SUPERSEDED — weight 0.1× — {reason}]"
                                            if reason else " [SUPERSEDED — weight 0.1×]"
                                        )
                                    elif st == "partially_resolved":
                                        reason = (ov.get("supersession_reason") or "").strip()[:160]
                                        status_tag = (
                                            f" [PARTIALLY RESOLVED — weight 0.3× — {reason}]"
                                            if reason else " [PARTIALLY RESOLVED — weight 0.3×]"
                                        )
                                high_lines.append(
                                    f"- [{cat.replace('_risk','').upper()}] "
                                    f"{title}: {desc}{status_tag}"
                                )
                    if high_lines or risks.get("summary"):
                        forward_risks_block = (
                            "\n\n## DISCLOSED FORWARD RISKS (from 10-K Item 1A)\n"
                            + (f"Summary: {risks.get('summary')}\n\n" if risks.get("summary") else "")
                            + "\n".join(high_lines[:10])
                            + "\n\nNOTE: items tagged [SUPERSEDED] or [PARTIALLY RESOLVED]\n"
                              "carry a news-confirmed validity overlay — weight them at\n"
                              "0.1× / 0.3× of their raw filing-disclosed magnitude when\n"
                              "sizing scenarios; do NOT use them as primary bear drivers."
                        )
                        if risks.get("disruption_flag"):
                            forward_risks_block += (
                                "\n\n**DISRUPTION FLAG:** management explicitly "
                                "discloses material technology-displacement risk."
                            )
        except Exception as e:
            log.debug("adversarial_challenge: forward_risks lookup failed for %s: %s", symbol, e)

    # Transcript-driven context — what analysts are actually pressing
    # management on, plus newly raised topics. Valuable signal for
    # "what is the market worried about right now."
    transcript_block = ""
    if symbol:
        try:
            from .transcript_extraction import (
                get_latest_transcript_signals,
                TRANSCRIPTS_ENABLED,
            )
            if TRANSCRIPTS_ENABLED:
                ts = get_latest_transcript_signals(symbol)
                if ts:
                    lines: list[str] = []
                    raised = ts.get("raised_topics") or []
                    if raised:
                        lines.append(
                            "Newly raised topics this quarter: "
                            + ", ".join(str(t) for t in raised[:6])
                        )
                    concerns = ts.get("qna_concerns") or []
                    if concerns:
                        lines.append("Analyst concerns in Q&A:")
                        for c in concerns[:4]:
                            lines.append(
                                f"- {c.get('topic')}: analysts asked \"{c.get('analyst_concern')}\"; "
                                f"management response quality={c.get('response_quality') or 'unknown'}"
                            )
                    conf = ts.get("confidence_signals") or {}
                    if conf:
                        lines.append(
                            f"Management confidence: tone={conf.get('tone')}, "
                            f"dont_know_count={conf.get('dont_know_count')}, "
                            f"deflections={conf.get('deflection_count')}"
                        )
                    if lines:
                        transcript_block = (
                            f"\n\n## TRANSCRIPT SIGNALS ({ts.get('quarter_label') or 'latest'})\n"
                            + "\n".join(lines)
                        )
        except Exception as e:
            log.debug("adversarial_challenge: transcript lookup failed for %s: %s", symbol, e)

    user_msg = f"""## ANALYST'S CURRENT THESIS
{thesis}

## KEY ASSUMPTIONS
{json.dumps(key_assumptions, indent=2) if isinstance(key_assumptions, dict) else key_assumptions}

## QUANT DATA AVAILABLE
{quant_context}{forward_risks_block}{transcript_block}

Challenge this thesis. Find the weakest assumptions and attack them with specific data.
For the secular-shift enumeration, prefer the disclosed forward risks when present;
supplement with your own world knowledge only if the disclosed set is thin."""

    try:
        from ..integrations.openai_llm import complete_json, LLMError

        bear_model = os.getenv("DEBATE_BEAR_MODEL", "claude-haiku-4-5")
        result = complete_json(
            "debate_bear",
            system=_BEAR_CHALLENGER_SYSTEM,
            user=user_msg,
            schema_hint=_BEAR_CHALLENGER_SCHEMA,
            model=bear_model,
        )
        # Phase 7.24/Bug 8 follow-up — attach filing-citation items so the
        # Research card can render clickable SEC pills alongside the LLM
        # rebuttal narrative. Items come straight from filing_risk_factors
        # (structured HIGH-severity entries extracted by risk_factors_engine)
        # rather than the LLM — so they carry real accession numbers and
        # category labels the UI can link to EDGAR.
        try:
            _risks_for_items = None
            if symbol:
                from .risk_factors_engine import get_latest_risks
                _risks_for_items = get_latest_risks(symbol)
            items = _items_from_risks(_risks_for_items, symbol)
            if items:
                result = dict(result) if isinstance(result, dict) else {}
                result["items"] = items
        except Exception as _items_err:
            log.debug("adversarial_challenge: items build failed: %s", _items_err)
        # Phase L2 — nudge the agent toward narrative_sensitivity_drivers
        # construction. The bear rebuttals + secular_shifts you just got
        # are prime downside-driver candidates.
        if isinstance(result, dict):
            result["next_step"] = (
                "Pair this bear challenge with bull_champion for symmetry, "
                "then construct `narrative_sensitivity_drivers` (4-8 business-"
                "specific drivers, both upside AND downside) and pass them on "
                "finalize_report. The bear rebuttals + secular_shifts you "
                "just surfaced are candidates for downside drivers (source="
                "'risk_factor' or 'scenario_delta'); pair them with "
                "opportunity / optionality upside drivers."
            )
        # Mark the call so the Stage 7 reconciler can enforce that bear-side
        # evidence either came from this tool OR from echoed bear_cases on
        # finalize_report. Mirrors `_stress_called` pattern.
        run_overrides = kwargs.get("run_overrides")
        if isinstance(run_overrides, dict):
            run_overrides["_adversarial_called"] = True
            run_overrides["_adversarial_result"] = result
        return result
    except Exception as e:
        log.warning("adversarial_challenge failed: %s", e)
        return {
            "thesis_challenge": "Challenge unavailable — LLM call failed",
            "rebuttals": [],
            "secular_shifts": [],
            "strongest_bear_case": "Unable to generate challenge",
            "suggested_stress_test": "Run bear-case scenario with lower growth and margins",
            "items": [],
            "error": str(e),
            "next_step": (
                "Adversarial challenge failed — proceed regardless. Pair "
                "with bull_champion then construct "
                "`narrative_sensitivity_drivers` (4-8 mixed-direction drivers) "
                "for finalize_report. Drivers are REQUIRED."
            ),
        }


_register(
    name="adversarial_challenge",
    description=(
        "Submit your current thesis and key assumptions to a Bear Challenger who will "
        "attack the weakest points AND enumerate 3 forward-looking secular shifts "
        "(technology, regulatory, competitive, demand-side) that could change DCF "
        "inputs over 3-5 years regardless of what the current thesis says. "
        "Use this AFTER building your initial thesis to stress-test your reasoning. "
        "Review both rebuttals and secular_shifts; if any secular shift has high "
        "conviction, use propose_assumption_override to reflect it before finalizing. "
        "PAIRS WITH `bull_champion` — call BOTH before finalizing so your thesis is "
        "stress-tested from both directions, not just bear-side."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "current_thesis": {
                "type": "string",
                "description": "Your current investment thesis (3-5 sentences)",
            },
            "key_assumptions": {
                "type": "object",
                "description": "Key assumptions to challenge (e.g., {revenue_growth: 0.25, margin_target: 0.20})",
            },
        },
        "required": ["current_thesis"],
    },
    handler=_handle_adversarial_challenge,
)


# ===========================================================================
# Tool 7b: bull_champion  —  symmetric counterpart to adversarial_challenge
#
# Added 2026-04-18 to correct systematic bear bias. Prior pipeline had a
# Bear Challenger but no bull counterpart, and researcher rules were
# 8 mandatory bear adjustments vs 1 optional bull adjustment — the full
# structural bear asymmetry. This tool surfaces the strongest bull case
# and 3 forward-looking secular TAILWINDS. The Lead Analyst is instructed
# to call BOTH this and adversarial_challenge before finalizing.
# ===========================================================================

_BULL_CHAMPION_SYSTEM = """You are a diligent bull analyst. Your job is to find the STRONGEST
supporting evidence for the thesis presented AND surface forward-looking
TAILWINDS the analyst may be underweighting. Focus on:

1. Which assumptions are CONSERVATIVE — where could the company genuinely exceed?
2. What data points in the quant briefing REINFORCE the thesis
3. Specific tailwinds the analyst is UNDER-weighting
4. Historical precedents where similar theses played out better than expected

Be specific with numbers. Don't just say "growth could accelerate" — say "Revenue
growth assumption of 12% embeds no AI-compute mix shift, but data-center capex
grew 40% last year and the company has 22% exposure to that demand."

Return exactly 2-4 thesis reinforcements, each targeting a specific assumption
where the company could exceed expectations.

SECULAR-TAILWIND ENUMERATION (REQUIRED — SEPARATE FROM REINFORCEMENTS):
Pure historical extrapolation misses forward-looking tailwinds. Regardless of
what the current thesis says, you MUST enumerate exactly 3 secular tailwinds
that could lift the DCF inputs for this company over the next 3-5 years.
Draw from: technology tailwinds (AI platform effects, cloud migration,
automation leverage), regulatory tailwinds (favorable legislation, subsidies,
deregulation, tariff benefit), competitive advantage expansion (moat widening,
consolidation, pricing power), demand-side tailwinds (secular adoption curves
like AI compute, GLP-1, EV penetration, onshoring), and supply-side tailwinds
(input cost deflation, efficient scaling, technology cost curves).

For each tailwind: (a) state the tailwind in one line, (b) state which DCF
input it lifts (growth / margin / terminal-growth / exit-multiple / WACC),
(c) state direction=higher and rough magnitude in bps.

Good examples of the kind of tailwind to enumerate (DO NOT copy these; they
are illustrative — generate ones relevant to THIS company):
- "AI compute demand drives data-center capex +30%/yr multi-year, directly
  benefiting semiconductor equipment incumbents → lifts bull growth by
  ~500 bps and margin.y5 by ~100 bps."
- "GLP-1 adoption compresses snack volumes BUT the company's
  surgical-nutrition segment benefits directly → lifts segment revenue
  by 15-20% and consolidated margin by 50 bps."
- "Autonomous-vehicle option value at Uber is not in current DCF
  — robotaxi pilots ramping 2026-2028 could add $0.30-0.60 per ride
  in platform take-rate → lifts terminal margin by 200-400 bps."

Even if none of the tailwinds materialize fully, naming them makes the
thesis testable and reveals whether you are under-weighting upside."""

_BULL_CHAMPION_SCHEMA = {
    "thesis_reinforcement": "3-4 sentence overall reinforcement of the bull thesis",
    "reinforcements": "list of specific reinforcements (2-4 items, each with 'assumption_targeted', 'reinforcement', 'severity' (high/medium/low))",
    "secular_tailwinds": "list of EXACTLY 3 forward-looking tailwinds (each with 'tailwind' (one line), 'dcf_input_lift' (growth/margin/terminal_growth/exit_multiple/wacc), 'direction' (always 'higher' for tailwinds), 'magnitude_bps' (int estimate))",
    "strongest_bull_case": "single sentence: the ONE thing most likely to make this thesis work spectacularly",
    "suggested_upside_test": "what scenario should the analyst stress-test to capture these tailwinds",
}


def _handle_bull_champion(params: dict, **kwargs) -> dict:
    """Spawn a Bull Champion (Haiku) to reinforce the Lead's thesis and
    surface forward-looking tailwinds. Symmetric counterpart to
    _handle_adversarial_challenge — same data surfaces, opposite
    perspective. Reads disclosed forward risks (as context, not as
    attack surface) + transcript secular_narrative + forward_guidance
    + confidence_signals."""
    thesis = params.get("current_thesis", "")
    key_assumptions = params.get("key_assumptions", {})
    quant_context = kwargs.get("quant_context", "")
    symbol = kwargs.get("symbol") or params.get("symbol") or ""

    # Surface transcript-driven bull signals: secular_narrative (themes
    # management is actively pushing), forward_guidance (raised direction),
    # and confidence_signals (tone=confident, low hedging). These are the
    # bull-side transcript fields paralleling what adversarial_challenge
    # surfaces for bear.
    transcript_block = ""
    if symbol:
        try:
            from .transcript_extraction import (
                get_latest_transcript_signals,
                TRANSCRIPTS_ENABLED,
            )
            if TRANSCRIPTS_ENABLED:
                ts = get_latest_transcript_signals(symbol)
                if ts:
                    lines: list[str] = []
                    fg = ts.get("forward_guidance") or {}
                    if fg.get("revenue_direction") == "raised" or fg.get("margin_direction") == "raised":
                        lines.append(
                            f"Forward guidance: revenue={fg.get('revenue_direction')}, "
                            f"margin={fg.get('margin_direction')}, horizon={fg.get('guidance_horizon')}"
                        )
                        if fg.get("key_guidance_quote"):
                            lines.append(f'  Quote: "{fg.get("key_guidance_quote")}"')
                    secular = ts.get("secular_narrative") or []
                    if secular:
                        lines.append("Management-pushed secular narratives:")
                        for s in secular[:4]:
                            lines.append(
                                f"- {s.get('theme')} ({s.get('time_horizon') or 'n/a'}): "
                                f"{s.get('thesis')}"
                            )
                            if s.get("supporting_quote"):
                                lines.append(f'    > "{s.get("supporting_quote")}"')
                    endorsements = ts.get("analyst_endorsements") or []
                    if endorsements:
                        lines.append("Analyst endorsements in Q&A:")
                        for e in endorsements[:3]:
                            lines.append(
                                f"- {e.get('topic')}: {e.get('endorsement_summary')} "
                                f"(conviction={e.get('conviction_signal') or 'unknown'})"
                            )
                    conf = ts.get("confidence_signals") or {}
                    if conf and (conf.get("tone") in ("confident", "balanced") or
                                 (conf.get("hedging_count") or 99) <= 3):
                        lines.append(
                            f"Management confidence: tone={conf.get('tone')}, "
                            f"hedging={conf.get('hedging_count')}, "
                            f"dont_know={conf.get('dont_know_count')} (low-hedging → "
                            f"management conviction)"
                        )
                    if lines:
                        transcript_block = (
                            f"\n\n## TRANSCRIPT BULL SIGNALS ({ts.get('quarter_label') or 'latest'})\n"
                            + "\n".join(lines)
                        )
        except Exception as e:
            log.debug("bull_champion: transcript lookup failed for %s: %s", symbol, e)

    # Phase 2 hook: once opportunities_engine.py lands, surface
    # HIGH-severity items from `filing_opportunities` here the same way
    # adversarial_challenge surfaces HIGH risks. For now the bull
    # champion works from transcripts + thesis reasoning only — already
    # a meaningful improvement over zero bull-side surfacing.
    forward_opportunities_block = ""
    try:
        from .opportunities_engine import get_latest_opportunities, OPPORTUNITIES_ENABLED
        if OPPORTUNITIES_ENABLED and symbol:
            opps = get_latest_opportunities(symbol)
            if opps:
                overlay_map = _safe_overlay_lookup(symbol)
                high_lines: list[str] = []
                for cat in (
                    "technology_opportunity", "regulatory_tailwind",
                    "market_expansion", "demand_tailwind", "competitive_advantage",
                ):
                    for item in (opps.get(cat) or []):
                        if (item.get("severity") or "").upper() == "HIGH":
                            title = item.get("title") or ""
                            desc = item.get("description") or ""
                            ov_key = ("opportunity", cat, title.strip())
                            ov = overlay_map.get(ov_key) if isinstance(overlay_map, dict) else None
                            status_tag = ""
                            if isinstance(ov, dict):
                                st = (ov.get("status") or "unknown").lower()
                                if st == "superseded":
                                    reason = (ov.get("supersession_reason") or "").strip()[:160]
                                    status_tag = (
                                        f" [SUPERSEDED — weight 0.1× — {reason}]"
                                        if reason else " [SUPERSEDED — weight 0.1×]"
                                    )
                                elif st == "partially_resolved":
                                    reason = (ov.get("supersession_reason") or "").strip()[:160]
                                    status_tag = (
                                        f" [PARTIALLY RESOLVED — weight 0.3× — {reason}]"
                                        if reason else " [PARTIALLY RESOLVED — weight 0.3×]"
                                    )
                            high_lines.append(
                                f"- [{cat.replace('_','').upper()}] "
                                f"{title}: {desc}{status_tag}"
                            )
                if high_lines or opps.get("summary"):
                    forward_opportunities_block = (
                        "\n\n## DISCLOSED FORWARD OPPORTUNITIES (from 10-K Item 7 MD&A)\n"
                        + (f"Summary: {opps.get('summary')}\n\n" if opps.get("summary") else "")
                        + "\n".join(high_lines[:10])
                        + "\n\nNOTE: items tagged [SUPERSEDED] or [PARTIALLY RESOLVED]\n"
                          "carry a news-confirmed validity overlay — weight at 0.1× / 0.3×."
                    )
                    if opps.get("disruption_winner"):
                        forward_opportunities_block += (
                            "\n\n**DISRUPTION WINNER:** filing discloses material "
                            "technology-displacement benefit TO this company."
                        )
    except ImportError:
        # Phase 2 engine not yet shipped — Phase 1 works without it
        pass
    except Exception as e:
        log.debug("bull_champion: opportunities lookup failed for %s: %s", symbol, e)

    user_msg = f"""## ANALYST'S CURRENT THESIS
{thesis}

## KEY ASSUMPTIONS
{json.dumps(key_assumptions, indent=2) if isinstance(key_assumptions, dict) else key_assumptions}

## QUANT DATA AVAILABLE
{quant_context}{transcript_block}{forward_opportunities_block}

Reinforce this thesis. Find the assumptions where the company could
OUTPERFORM and surface tailwinds the analyst may be underweighting.
For the secular-tailwind enumeration, prefer the disclosed management
narratives and transcript bull signals when present; supplement with
your own world knowledge only if the disclosed set is thin."""

    try:
        from ..integrations.openai_llm import complete_json

        bull_model = os.getenv("DEBATE_BULL_MODEL", "claude-haiku-4-5")
        result = complete_json(
            "debate_bull",
            system=_BULL_CHAMPION_SYSTEM,
            user=user_msg,
            schema_hint=_BULL_CHAMPION_SCHEMA,
            model=bull_model,
        )
        # Phase 7.24/Bug 8 follow-up — mirror of the adversarial_challenge
        # enrichment. Pull structured HIGH-severity opportunities from
        # `filing_opportunities` (populated by opportunities_engine from
        # Item 7 MD&A) and attach as `items[]` so BullBearEvidence renders
        # SEC-citation pills. Keeps LLM prose at the top for narrative.
        try:
            _opps_for_items = None
            if symbol:
                from .opportunities_engine import get_latest_opportunities
                _opps_for_items = get_latest_opportunities(symbol)
            items = _items_from_opportunities(_opps_for_items, symbol)
            if items:
                result = dict(result) if isinstance(result, dict) else {}
                result["items"] = items
        except Exception as _items_err:
            log.debug("bull_champion: items build failed: %s", _items_err)
        # Phase L2 — nudge the agent toward narrative_sensitivity_drivers
        # construction at the moment it's deciding the next tool call.
        if isinstance(result, dict):
            result["next_step"] = (
                "Pair this bull view with adversarial_challenge for symmetry, "
                "then construct `narrative_sensitivity_drivers` (4-8 business-"
                "specific drivers, both upside AND downside) and pass them on "
                "finalize_report. The bull tailwinds you just surfaced are "
                "candidates for upside drivers (source='opportunity' or "
                "'optionality'); pair them with risk_factor / scenario_delta "
                "downside drivers."
            )
        # Mark the call so the Stage 7 reconciler can enforce that bull-side
        # evidence either came from this tool OR from echoed bull_cases on
        # finalize_report. Mirrors `_stress_called` pattern.
        run_overrides = kwargs.get("run_overrides")
        if isinstance(run_overrides, dict):
            run_overrides["_bull_champion_called"] = True
            run_overrides["_bull_champion_result"] = result
        return result
    except Exception as e:
        log.warning("bull_champion failed: %s", e)
        return {
            "thesis_reinforcement": "Bull champion unavailable — LLM call failed",
            "reinforcements": [],
            "secular_tailwinds": [],
            "strongest_bull_case": "Unable to generate champion view",
            "suggested_upside_test": "Run bull-case scenario with higher growth and margin expansion",
            "items": [],
            "error": str(e),
            "next_step": (
                "Bull champion failed — proceed regardless. Pair bear "
                "challenge with adversarial_challenge then construct "
                "`narrative_sensitivity_drivers` (4-8 mixed-direction drivers) "
                "for finalize_report. Drivers are REQUIRED."
            ),
        }


_register(
    name="bull_champion",
    description=(
        "Submit your current thesis and key assumptions to a Bull Champion who will "
        "REINFORCE the strongest points AND enumerate 3 forward-looking secular "
        "tailwinds (technology, regulatory, competitive advantage, demand-side) that "
        "could LIFT DCF inputs over 3-5 years. Symmetric counterpart to "
        "`adversarial_challenge` — call BOTH before finalizing so your thesis is "
        "stress-tested from both directions. If any tailwind has high conviction, "
        "use propose_assumption_override to reflect it before finalizing."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "current_thesis": {
                "type": "string",
                "description": "Your current investment thesis (3-5 sentences)",
            },
            "key_assumptions": {
                "type": "object",
                "description": "Key assumptions to reinforce (e.g., {revenue_growth: 0.12, margin_target: 0.20})",
            },
        },
        "required": ["current_thesis"],
    },
    handler=_handle_bull_champion,
)


# ===========================================================================
# Tool 11: propose_assumption_override  (Level 2, gated by
#          ASSUMPTION_OVERRIDE_TOOL_ENABLED — hidden from the agent when off)
# ===========================================================================


def _handle_propose_assumption_override(params: dict, **kwargs) -> dict:
    """Record a run-scoped override for a single DCF assumption.

    The override lives in the `run_overrides` dict allocated by
    `run_lead_analyst` and threaded through `tool_executor` kwargs.
    Subsequent calls to `run_custom_dcf` read this dict with the highest
    precedence, so the agent can calibrate mid-run after reviewing
    adversarial feedback or fresh signal analysis.

    Flag-off (ASSUMPTION_OVERRIDE_TOOL_ENABLED=0) → tool is not advertised,
    but if called anyway the handler returns a disabled marker rather than
    silently no-op'ing (the agent can see why its override didn't land).
    """
    if not _assumption_override_enabled():
        return {
            "status": "disabled",
            "reason": "feature_disabled",
            "message": (
                "ASSUMPTION_OVERRIDE_TOOL_ENABLED is off; override not recorded."
            ),
        }

    run_overrides = kwargs.get("run_overrides")
    if run_overrides is None or not isinstance(run_overrides, dict):
        # The caller (Lead Analyst) is responsible for allocating this dict.
        # If it's missing we return an error rather than silently losing the
        # override — that would be invisible corruption.
        return {
            "error": (
                "run_overrides dict not available in tool context — "
                "the Lead Analyst must allocate it before invoking tools."
            ),
        }

    field = params.get("field")
    if field not in _OVERRIDABLE_FIELDS:
        return {
            "error": (
                f"field '{field}' is not overridable. Allowed: "
                f"{', '.join(_OVERRIDABLE_FIELDS)}"
            ),
        }

    raw_value = params.get("new_value")
    try:
        new_value = float(raw_value)
    except (TypeError, ValueError):
        return {"error": f"new_value must be a number, got {raw_value!r}"}

    rationale = (params.get("rationale") or "").strip()
    if not rationale:
        return {
            "error": (
                "rationale is required — every override must state why. "
                "Even a one-sentence justification is fine."
            ),
        }

    # Capture the prior value (from a previous override in the same run, if
    # any) so the agent can see what it's replacing.
    prior_entry = run_overrides.get(field)
    prior_value = (
        prior_entry.get("value")
        if isinstance(prior_entry, dict)
        else prior_entry
    )

    from datetime import datetime, timezone
    run_overrides[field] = {
        "value": new_value,
        "rationale": rationale,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }

    log.info(
        "propose_assumption_override(%s): %s = %s (prev=%s) — %s",
        kwargs.get("symbol", "UNKNOWN"),
        field,
        new_value,
        prior_value,
        rationale[:80],
    )

    return {
        "status": "override_recorded",
        "field": field,
        "new_value": new_value,
        "prior_value": prior_value,
        "rationale": rationale,
        "next_step": (
            "Re-run `run_custom_dcf` to see the override applied. "
            "The DCF result will include this override under `run_overrides_applied`."
        ),
    }


_register(
    name="propose_assumption_override",
    description=(
        "Record a run-scoped override for a single DCF assumption with a required "
        "rationale. Use this when adversarial feedback, peer comps, or fresh signal "
        "analysis reveals that the calibrator's default assumption is wrong for this "
        "company. The override applies to all subsequent `run_custom_dcf` calls in "
        "this run (highest precedence: run_override > caller_override > calibrator > "
        "default). GUARDRAIL: if your override deviates >2σ from peer distribution, "
        "expect `adversarial_challenge` to push back — be ready to justify."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "field": {
                "type": "string",
                "enum": list(_OVERRIDABLE_FIELDS),
                "description": (
                    "The assumption field to override. growth_* are annualised "
                    "5y revenue CAGRs by scenario; margin_* are EBITDA margins "
                    "(0.0-1.0); exit_multiple is EV/EBITDA at year 5; "
                    "terminal_growth is the perpetuity growth rate; wacc_* are "
                    "the three WACC inputs."
                ),
            },
            "new_value": {
                "type": "number",
                "description": (
                    "The overriding value (decimal for rates, multiple for "
                    "exit_multiple). Example: 0.18 = 18%, not 18."
                ),
            },
            "rationale": {
                "type": "string",
                "description": (
                    "One-to-three sentence justification. Cite the specific "
                    "evidence (peer comp, guidance, historical trajectory) "
                    "that motivates the override."
                ),
            },
        },
        "required": ["field", "new_value", "rationale"],
    },
    handler=_handle_propose_assumption_override,
)


# ===========================================================================
# Phase 7.5 — Scenario pipeline tools
# ===========================================================================
# Four new agent-facing tools that implement the seven-stage pipeline:
#   Stage 1: understand_symbol — agent declares modeling frame
#   Stage 2: propose_scenarios — agent authors bear/base/bull with catalysts
#   Stage 3-4: run_scenario_valuation — deterministic per-scenario DCF +
#              Forward P/E + peer multiples, blended with frame weights
#   Stage 5: reconcile_scenario_methods — agent reviews method disagreements
#
# All four gate on LA_SCENARIO_PIPELINE via _FLAG_GATED_TOOLS above. They
# share read/write access to the run-scoped `run_overrides` dict allocated
# in `run_lead_analyst`.

# Default method weights when modeling_frame doesn't specify them fully.
# Phase 7.8a — rebalanced after 23-symbol smoke showed 48% NEG skew.
#
# Prior defaults (Phase 7.6a) carried a phantom `consensus: 0.25` slot that
# never had a matching computed price in `_handle_run_scenario_valuation`
# — _blend_scenario_valuations only iterates over methods that HAVE prices,
# so that 25% weight just renormalized away into forward_pe + peer. For
# quality-compounder names (AAPL, MSFT, GOOGL, COST) this meant 64%
# effective weight went to sector-median-anchored methods that
# systematically underprice quality premium, dragging target_base ~15-20%
# below spot even when consensus_pt_mean was near spot.
#
# Fix: drop the phantom consensus weight. Reallocate its 0.25 across the
# methods that actually compute prices. consensus_pt jumps 0.15 → 0.30
# because the Street's own PT captures quality premium DCF/peer cannot.
# forward_pe modestly up (0.20 → 0.25) and peer up (0.10 → 0.15) for
# symmetry. DCF stays 0.30 for backward-compat on names where it's
# reliable.
#
# Net effect: for names with method_limits=[{dcf}], the effective blend
# becomes forward_pe 35.7% / peer 21.4% / consensus_pt 42.9% (vs prior
# 44.4% / 22.2% / 33.3%). Quality premium — expressed via consensus_pt
# — carries more weight.
_DEFAULT_METHOD_WEIGHTS: dict[str, float] = {
    "dcf": 0.30,
    "forward_pe": 0.25,
    "peer": 0.15,
    "consensus_pt": 0.30,
    "peg": 0.0,  # agent opts in when consensus growth > 10%
}

# F9 — what each method's price is a price AS OF. These are not the same date, and
# nothing in the pipeline said so: a DCF returns a present intrinsic value, while
# forward-P/E, PEG and the Street's PT are all ~12-months-out prices. Blending them
# yields a number quoted to the cent with no defined date, which then has a +-10%
# band applied to decide the view, and sits next to a ~50-day time_to_catalyst.
#
# Declared here rather than inferred so the mix is auditable. `months=0` means
# "value today"; a positive number means "price expected that many months out".
# `None` means the horizon genuinely varies by construction and cannot be pinned —
# peer regression inherits whatever horizon its comparables' multiples encode.
METHOD_HORIZON_MONTHS: dict[str, int | None] = {
    "dcf": 0,             # present value of a multi-year projection
    "forward_pe": 12,     # NTM EPS x a multiple
    "peg": 12,            # NTM EPS x growth-adjusted multiple
    "consensus_pt": 12,   # sell-side targets are 12-month by convention
    "peer": None,         # inherits the comparables' own horizon
}


def _pure_present_value_horizon(source_label: str) -> dict:
    """Horizon for a canonical target built ONLY from discounted cash flows.

    The segment-weighted sum-of-parts and the aggregate DCF are both DCF all the
    way down, so unlike the blended path they carry a single, statable horizon:
    value today. Shaped identically to `summarize_blend_horizon` so a consumer
    reads one contract regardless of which source won precedence.
    """
    return {
        "horizon_months": 0,
        "mixed": False,
        "composition_by_months": {"0": 1.0},
        "unknown_horizon_weight": 0.0,
        "note": f"{source_label} is discounted cash flow only — a present value",
    }


def summarize_blend_horizon(active_methods: list[dict]) -> dict:
    """Describe the horizon a blended target actually carries.

    Does NOT reconcile the legs — reconciling would mean inventing a conversion
    (a discount rate, a growth path) and burying the disagreement inside it. The
    honest output is the weighted composition plus an explicit `mixed` flag, so a
    consumer can see that "$278" is part present-value and part 12-month price
    rather than being told a single date that was never computed.
    """
    weighted: dict[str, float] = {}
    total = 0.0
    unknown_w = 0.0
    for m in active_methods or []:
        w = float(m.get("weight") or 0.0)
        if w <= 0:
            continue
        total += w
        h = METHOD_HORIZON_MONTHS.get(m.get("method"))
        if h is None:
            unknown_w += w
            continue
        weighted[str(h)] = weighted.get(str(h), 0.0) + w

    if total <= 0:
        # Same key set as every other path. This branch used to return
        # `composition` instead of `composition_by_months` and omit
        # `unknown_horizon_weight`, so a consumer reading the documented field got
        # None here — a shape difference is exactly the ambiguity F9 removes, and
        # the empty case is the one a reader is least likely to have handled.
        return {"horizon_months": None, "mixed": False,
                "composition_by_months": {}, "unknown_horizon_weight": 0.0,
                "note": "no weighted methods"}

    shares = {k: round(v / total, 4) for k, v in weighted.items()}
    unknown_share = round(unknown_w / total, 4)
    distinct = len(shares)
    single = None
    if distinct == 1 and unknown_share == 0.0:
        single = int(next(iter(shares)))

    return {
        # A single number ONLY when every weighted leg agrees. Otherwise None —
        # publishing one would be the exact fiction this field exists to remove.
        "horizon_months": single,
        "mixed": single is None,
        "composition_by_months": shares,
        "unknown_horizon_weight": unknown_share,
        "note": (
            "all weighted methods share one horizon"
            if single is not None else
            "blend mixes methods with different horizons (a DCF present value and "
            "~12-month forward prices); the published target has no single date"
        ),
    }

# Phase 4B — DCF-forward default weights, selected when BLEND_REWEIGHT_V2_ENABLED.
# Shifts weight toward the now-institutional DCF (Phases 1–3) and away from the
# 1-year-proxy methods (forward_pe / consensus_pt). Conservative tuning; refine
# against the golden-symbol A/B. Flag-off keeps the original weights exactly, so
# the deterministic-triad canonical target is unchanged until flipped.
_DEFAULT_METHOD_WEIGHTS_V2: dict[str, float] = {
    "dcf": 0.40,
    "forward_pe": 0.20,
    "peer": 0.15,
    "consensus_pt": 0.25,
    "peg": 0.0,
}
_BLEND_REWEIGHT_V2_ENABLED = os.getenv("BLEND_REWEIGHT_V2_ENABLED", "0").lower() in ("1", "true", "yes")


def _normalize_method_weights(weights: dict | None) -> dict:
    """Fill missing methods with defaults + renormalise to sum 1.0.

    Agent supplies partial weights in understand_symbol (e.g., only
    `{dcf: 0.15, peer: 0.45}` for an optionality-heavy name). This helper
    pads with defaults for missing methods and renormalises so the final
    weights sum to 1.0.

    Tier 4 migration: the pre-7.8a schema advertised `consensus` as the
    key. If an agent (or cached conversation) still emits that name,
    rebind it to the real `consensus_pt` slot before merge so the
    weight doesn't end up as an orphaned phantom key.
    """
    w = dict(weights or {})
    if "consensus" in w and "consensus_pt" not in w:
        w["consensus_pt"] = w.pop("consensus")
    _base = _DEFAULT_METHOD_WEIGHTS_V2 if _BLEND_REWEIGHT_V2_ENABLED else _DEFAULT_METHOD_WEIGHTS
    merged = {**_base, **w}
    # Drop any non-numeric or negative values
    cleaned: dict[str, float] = {}
    for k, v in merged.items():
        try:
            vf = float(v)
            if vf >= 0:
                cleaned[k] = vf
        except (TypeError, ValueError):
            continue
    total = sum(cleaned.values())
    if total <= 0:
        # Fallback to pure-DCF if agent zeroed everything; better than div-by-zero.
        return {"dcf": 1.0}
    return {k: round(v / total, 4) for k, v in cleaned.items()}


def _bundle_to_dcf_assumptions(bundle: dict) -> dict:
    """Convert a propose_scenarios bundle to the keyword-arg shape that
    `_handle_run_custom_dcf` / `_project_scenario` expect.

    Bundle fields (from propose_scenarios):
      - growth_cagr → revenue_growth_overrides [constant 5y list]
      - margin_y5 → passed through (calibrator's margin_y5 override)
      - wacc_risk_premium_bps → scalar WACC premium
      - terminal_growth, exit_multiple → direct overrides
    """
    out: dict = {}
    if bundle.get("growth_cagr") is not None:
        g = float(bundle["growth_cagr"])
        out["revenue_growth_overrides"] = [g, g, g, g, g]
    if bundle.get("margin_y5") is not None:
        # run_custom_dcf reads margin from trajectory or calibrator; we can
        # pass the scenario margin via margin_trajectory as a flat 5-year
        # target (simpler than re-threading margin_y5 through the schema).
        m = float(bundle["margin_y5"])
        out["margin_trajectory"] = [m, m, m, m, m]
    if bundle.get("wacc_risk_premium_bps") is not None:
        out["wacc_risk_premium_bps"] = int(bundle["wacc_risk_premium_bps"])
    if bundle.get("terminal_growth") is not None:
        out["terminal_growth"] = float(bundle["terminal_growth"])
    if bundle.get("exit_multiple") is not None:
        out["terminal_multiple"] = float(bundle["exit_multiple"])
    return out


def _run_forward_pe_for_scenario(symbol: str, bundle: dict, **kwargs) -> float | None:
    """Scenario-adjusted Forward P/E. Uses consensus NTM EPS × (1 + growth_delta)
    where growth_delta = bundle.growth_cagr − calibrator.growth_base.

    Phase 7.6 — if the bundle declares `forward_pe.mode="custom"` with a
    `multiple` value, that multiple is applied instead of the sector median.
    The multiple is clamped to [0.2×, 4.0×] of sector median to prevent
    fabrications; the validator at `_validate_scenario_bundle` also
    requires evidence citations in custom mode.

    When consensus or calibrator data is missing, returns None (blending
    will proceed without this method)."""
    from .consensus_engine import fetch_consensus_signals
    try:
        consensus = fetch_consensus_signals(symbol) or {}
    except Exception:
        return None
    eps_ntm = consensus.get("ntm_eps_est")
    if not eps_ntm or float(eps_ntm) <= 0:
        return None

    # Sector median P/E
    sector = kwargs.get("sector") or bundle.get("sector")
    if not sector:
        conn = kwargs.get("conn")
        if conn is not None:
            sector = _infer_sector(symbol, conn)
    sector_pe = _get_sector_median_pe(sector) if sector else 18.0

    # Phase 7.6 — honor bundle.forward_pe.multiple when custom mode
    fpe_block = bundle.get("forward_pe")
    applied_pe = sector_pe
    if isinstance(fpe_block, dict) and fpe_block.get("mode") == "custom":
        custom_mult = fpe_block.get("multiple")
        if custom_mult is not None:
            try:
                custom_mult = float(custom_mult)
                # Clamp to [0.2x, 4.0x] of sector median so fabrications
                # like "TSLA = 200x EPS" get rejected, but legitimate
                # premiums (TSLA ~70x vs Tech ~28x = 2.5x) pass.
                lo = sector_pe * _SCENARIO_PE_MULTIPLE_MIN_MULT
                hi = sector_pe * _SCENARIO_PE_MULTIPLE_MAX_MULT
                applied_pe = max(lo, min(hi, custom_mult))
            except (TypeError, ValueError):
                pass

    # Scenario EPS adjustment: assume EPS scales with the scenario's growth
    # delta vs the calibrator base case. Modest approximation — real per-
    # scenario EPS would require projecting each scenario's P&L.
    try:
        from .assumption_calibrator import load_symbol_assumptions
        calibrated = load_symbol_assumptions(symbol, region=kwargs.get("region") or "us") or {}
    except Exception:
        calibrated = {}
    cal_growth = calibrated.get("growth_base") or 0.05
    scenario_growth = bundle.get("growth_cagr")
    if scenario_growth is None:
        scenario_eps = float(eps_ntm)
    else:
        # Scale EPS by (1 + scenario_growth) vs (1 + cal_growth) for 1 year
        # forward. A 10pp growth gap over 1y ≈ 10% EPS adjustment. Rough.
        scale = (1.0 + float(scenario_growth)) / (1.0 + float(cal_growth))
        scenario_eps = float(eps_ntm) * scale

    return round(scenario_eps * applied_pe, 2)


def _run_peer_multiples_for_scenario(symbol: str, bundle: dict, **kwargs) -> float | None:
    """Scenario-adjusted peer regression implied value.

    Wraps `deep_comps` — reads the subject's peer group + median EV/EBITDA,
    then applies the bundle's margin_y5 to estimate scenario EBITDA, then
    multiplies by peer median to get scenario EV → equity → per-share.

    Phase 7.6 — if the bundle declares `peer_multiples.mode="custom"` with
    `ev_ebitda_multiple`, that multiple is applied instead of the peer
    regression median (clamped to [0.2×, 4.0×] of peer median). This lets
    the LA say "TSLA deserves 20x EV/EBITDA vs legacy-auto peer median 6x"
    with evidence. `peer_set_override` is accepted on the bundle but in V1
    we don't re-run regression with the override; the multiple is the
    primary lever.
    """
    conn = kwargs.get("conn")
    if conn is None:
        return None
    try:
        from .comps_engine import fetch_comps
        comps = fetch_comps(symbol) or {}
    except Exception:
        return None
    pmm = comps.get("peer_median_multiples") or {}
    peer_ev_ebitda = pmm.get("ev_ebitda")
    if not peer_ev_ebitda or float(peer_ev_ebitda) <= 0:
        return None

    # Phase 7.6 — honor bundle.peer_multiples.ev_ebitda_multiple in custom mode
    pm_block = bundle.get("peer_multiples")
    applied_ev_ebitda = float(peer_ev_ebitda)
    if isinstance(pm_block, dict) and pm_block.get("mode") == "custom":
        custom_ev = pm_block.get("ev_ebitda_multiple")
        if custom_ev is not None:
            try:
                custom_ev = float(custom_ev)
                lo = float(peer_ev_ebitda) * _SCENARIO_EV_EBITDA_MIN_MULT
                hi = float(peer_ev_ebitda) * _SCENARIO_EV_EBITDA_MAX_MULT
                applied_ev_ebitda = max(lo, min(hi, custom_ev))
            except (TypeError, ValueError):
                pass

    # Scenario EBITDA estimate: revenue_now × (1 + growth_cagr)^5 × margin_y5
    try:
        from .forward_model import _extract_historical
        hist = _extract_historical(symbol, conn) or {}
    except Exception:
        return None
    rev0 = hist.get("latest_revenue")
    if not rev0 or float(rev0) <= 0:
        return None
    growth = bundle.get("growth_cagr") or hist.get("rev_cagr_5y") or 0.05
    margin = bundle.get("margin_y5") or hist.get("ebitda_margin_avg") or 0.15

    # 5-year forward EBITDA in the scenario
    rev_y5 = float(rev0) * ((1.0 + float(growth)) ** 5)
    ebitda_y5 = rev_y5 * float(margin)
    scenario_ev = ebitda_y5 * applied_ev_ebitda

    # Scenario equity = EV − net_debt
    total_debt = hist.get("total_debt") or 0
    cash = hist.get("cash_and_equivalents") or hist.get("cash") or 0
    net_debt = float(total_debt) - float(cash)
    equity = max(scenario_ev - net_debt, 0.0)
    shares = hist.get("shares_outstanding")
    if not shares or shares <= 0:
        return None
    return round(equity / float(shares), 2)


def _run_consensus_pt_for_scenario(symbol: str, bundle: dict, **kwargs) -> float | None:
    """Phase 7.6 — sell-side consensus price target as 4th blendable method.

    Reads `sell_side_pt_mean / high / low` from fetch_consensus_signals (which
    pulls FMP's price_target_consensus with Finnhub fallback). Maps per scenario:
      bear → sell_side_pt_low
      base → sell_side_pt_mean
      bull → sell_side_pt_high

    Rationale: the sell-side's own low/mean/high dispersion is the market's
    aggregate view of bear/base/bull outcomes — including optionality
    premium that DCF / Forward P/E / peer regression systematically miss on
    names like TSLA. Use it as a centroid anchor, not a truth source:
    default weight 0.15 so it informs but doesn't dominate.

    Returns None when no sell-side data — blending then renormalises
    remaining methods.
    """
    from .consensus_engine import fetch_consensus_signals
    try:
        consensus = fetch_consensus_signals(symbol) or {}
    except Exception:
        return None

    # Which bucket does this scenario map to?
    scenario_name = bundle.get("_scenario_name") or bundle.get("scenario")
    # Fallback: infer from the bundle's growth_cagr vs the calibrator's growth_base
    if scenario_name not in ("bear", "base", "bull"):
        scenario_name = None

    pt_mean = consensus.get("sell_side_pt_mean")
    pt_high = consensus.get("sell_side_pt_high")
    pt_low = consensus.get("sell_side_pt_low")

    if scenario_name == "bear" and pt_low:
        target = pt_low
    elif scenario_name == "bull" and pt_high:
        target = pt_high
    elif pt_mean:
        # Default to mean for base (or when scenario-name missing)
        target = pt_mean
    else:
        return None

    try:
        return round(float(target), 2)
    except (TypeError, ValueError):
        return None


def _blend_scenario_valuations(
    methods: dict,
    weights: dict | None = None,
    optionality_value_per_share: float = 0.0,
) -> dict:
    """Blend per-scenario method prices using agent-declared weights.

    Args:
      methods: {method_name: price_or_None, ...}
      weights: {method_name: weight, ...}  # if None, uses _DEFAULT_METHOD_WEIGHTS
      optionality_value_per_share: Phase 7.6 \u2014 $/share added to the
        blended price AFTER weighting, not inside the weighted sum. This
        represents value no method captures (regulatory catalyst \u00d7
        probability, TAM \u00d7 adoption, analog deal value). Validated
        upstream in `_validate_scenario_bundle` \u2014 must be sum of
        structured evidence and \u226450% of current price.

    Returns:
      {blended_price, pre_optionality_price, optionality_added, methods, active_count}
    """
    active_weights = _normalize_method_weights(weights)
    active_methods = []
    total_w = 0.0
    weighted_sum = 0.0
    for name, price in (methods or {}).items():
        if price is None:
            continue
        try:
            p = float(price)
            if p <= 0:
                continue
        except (TypeError, ValueError):
            continue
        w = active_weights.get(name) or 0.0
        if w <= 0:
            continue
        weighted_sum += p * w
        total_w += w
        active_methods.append({
            "method": name,
            "price": round(p, 2),
            "weight": round(w, 4),
            "contribution": round(p * w, 2),
        })
    pre_opt = (weighted_sum / total_w) if total_w > 0 else None
    # Phase 7.6 \u2014 optionality value is added ON TOP of the weighted blend.
    # It represents value no method captures; pooling it with weighted
    # methods would double-count.
    try:
        opt = float(optionality_value_per_share or 0.0)
    except (TypeError, ValueError):
        opt = 0.0
    blended = (pre_opt + opt) if pre_opt is not None else (opt if opt > 0 else None)
    return {
        "blended_price": round(blended, 2) if blended else None,
        "pre_optionality_price": round(pre_opt, 2) if pre_opt else None,
        "optionality_added": round(opt, 2) if opt else 0.0,
        "methods": active_methods,
        "active_count": len(active_methods),
        "total_weight_used": round(total_w, 4),
        # F9 — the horizon this blend actually carries. Additive: no existing key
        # changes and no price moves; it records what was already happening.
        "horizon": summarize_blend_horizon(active_methods),
    }


def _probability_weight_scenarios(
    name_to_price: dict,
    scen_probs: dict | None = None,
    current_price: float | None = None,
) -> dict:
    """Probability-weight bull/base/bear scenario prices into an expected
    price + risk/reward.

    DRY helper shared by `_handle_run_scenario_stress` (analyze-time) and the
    live `/valuation/blend` endpoint, so live == analyze. Lifted verbatim
    from the stress handler's Phase 5c/5.5b math.

    Args:
      name_to_price: {"bull": price, "base": price, "bear": price}. Must carry
        all three keys; otherwise an empty dict is returned (incomplete triad).
      scen_probs: {"bull", "base", "bear"} weights (need not sum to 1 \u2014
        renormalized here). None / partial / invalid \u2192 25/50/25 prior.
      current_price: spot price for the risk/reward leg. None / \u22640 \u2192
        the risk/reward fields are omitted.

    Returns a dict (mergeable into a `summary`) with: expected_price,
    probability_weights, probability_source, and \u2014 when current_price is
    supplied \u2014 current_price, upside_pct, downside_pct, risk_reward_ratio.
    Empty dict when the triad isn't complete.
    """
    out: dict = {}
    if not (set(name_to_price.keys()) >= {"bull", "base", "bear"}):
        return out
    default_prior = {"bull": 0.25, "base": 0.50, "bear": 0.25}
    prob_weights = default_prior
    if isinstance(scen_probs, dict):
        try:
            p_bull = float(scen_probs.get("bull", default_prior["bull"]))
            p_base = float(scen_probs.get("base", default_prior["base"]))
            p_bear = float(scen_probs.get("bear", default_prior["bear"]))
            total = p_bull + p_base + p_bear
            if total > 0:
                prob_weights = {
                    "bull": p_bull / total,
                    "base": p_base / total,
                    "bear": p_bear / total,
                }
        except (TypeError, ValueError):
            pass
    expected_price = (
        prob_weights["bull"] * float(name_to_price["bull"])
        + prob_weights["base"] * float(name_to_price["base"])
        + prob_weights["bear"] * float(name_to_price["bear"])
    )
    out["expected_price"] = round(expected_price, 2)
    out["probability_weights"] = prob_weights
    out["probability_source"] = (
        "researcher_packet" if isinstance(scen_probs, dict)
        else "default_prior_25_50_25"
    )

    # Phase 5.5b: risk/reward ratio against current market price.
    # upside_pct   = (bull - current) / current
    # downside_pct = (current - bear) / current
    # risk_reward  = upside_pct / downside_pct   (None if downside <= 0)
    if current_price and current_price > 0:
        bull_p = float(name_to_price["bull"])
        bear_p = float(name_to_price["bear"])
        upside_pct = (bull_p - current_price) / current_price
        downside_pct = (current_price - bear_p) / current_price
        out["current_price"] = round(current_price, 2)
        out["upside_pct"] = round(upside_pct, 4)
        out["downside_pct"] = round(downside_pct, 4)
        if downside_pct > 0:
            out["risk_reward_ratio"] = round(upside_pct / downside_pct, 2)
        else:
            # Either no downside (bear above current \u2014 rare) or an
            # asymmetric upside-only setup. Encode as None to flag.
            out["risk_reward_ratio"] = None
    return out


# ---------------------------------------------------------------------------
# Stage 1 tool: understand_symbol
# ---------------------------------------------------------------------------


def _handle_understand_symbol(params: dict, **kwargs) -> dict:
    """Agent declares the modeling frame for this symbol. Writes the frame
    to run_overrides["modeling_frame"] so downstream stages (propose_scenarios,
    run_scenario_valuation) read it.

    The frame captures:
      - business_model classification
      - primary value drivers
      - per-method weights (DCF, Forward P/E, peer, consensus, PEG)
      - key risks + opportunities with mechanism + magnitude
      - method_limits — declarative "this method will mislead and why"
      - modeling_rationale — ≥100 chars of reasoning
    """
    run_overrides = kwargs.get("run_overrides")
    if run_overrides is None:
        return {"error": "run_overrides dict not threaded; scenario pipeline requires L2 plumbing"}

    # Basic schema validation already happens via Anthropic's tool_use;
    # we just build the frame object + normalise weights.
    frame = {
        "business_model": params.get("business_model"),
        "primary_value_drivers": params.get("primary_value_drivers") or [],
        "valuation_method_weights": _normalize_method_weights(
            params.get("valuation_method_weights")
        ),
        "key_risks_to_model": params.get("key_risks_to_model") or [],
        "key_opportunities_to_model": params.get("key_opportunities_to_model") or [],
        "method_limits": params.get("method_limits") or [],
        "modeling_rationale": params.get("modeling_rationale"),
    }

    # Honor method_limits: zero-out any method the agent flagged as
    # unreliable for this symbol. Re-normalise after.
    if frame["method_limits"]:
        flagged_methods = {m.get("method", "").lower() for m in frame["method_limits"]}
        w = dict(frame["valuation_method_weights"])
        for m in flagged_methods:
            if m in w:
                w[m] = 0.0
        frame["valuation_method_weights"] = _normalize_method_weights(w)

    run_overrides["modeling_frame"] = frame

    # Stage 1b — multi-segment detection. Query company_segments and set
    # `_segment_required` flag when the symbol has >=2 distinct segments.
    # The reconciler reads this flag at finalize_report to gate the
    # mandatory segment_model call (mirror of `_stress_called` pattern).
    # Defensive: ANY DB error → flag stays False (gate doesn't fire).
    symbol = kwargs.get("symbol", "")
    if symbol:
        try:
            from sqlalchemy import text as _text
            from ..db import get_engine
            eng = kwargs.get("db_engine") or get_engine()
            with eng.connect() as c:
                n = c.execute(
                    _text(
                        "SELECT COUNT(DISTINCT segment_name) "
                        "FROM company_segments WHERE symbol=:s"
                    ),
                    {"s": symbol.upper()},
                ).scalar()
            if n is not None and int(n) >= 2:
                run_overrides["_segment_required"] = True
                run_overrides["_segment_count"] = int(n)
        except Exception as _e:
            log.debug("segment count probe(%s) failed: %s", symbol, _e)

    next_step_msg = (
        "Stage 2: call propose_scenarios with named catalysts + evidence "
        "citations for bear, base, and bull. Bull growth must exceed bear "
        "growth; bear WACC premium must exceed bull."
    )
    if run_overrides.get("_segment_required"):
        next_step_msg = (
            f"Stage 1b REQUIRED: this symbol has "
            f"{run_overrides.get('_segment_count')} business segments — "
            f"call segment_model (auto_seed=True default) for sum-of-parts "
            f"valuation BEFORE propose_scenarios. The Valuation tab's "
            f"Sum-of-parts panel needs its implied_price.\n\n"
            + next_step_msg
        )

    return {
        "ok": True,
        "frame_recorded": frame,
        "segment_required": bool(run_overrides.get("_segment_required")),
        "segment_count": run_overrides.get("_segment_count"),
        "next_step": next_step_msg,
    }


_register(
    name="understand_symbol",
    description=(
        "STAGE 1 (Phase 7.5 scenario pipeline). Declare your modeling frame for this "
        "symbol: business model, primary value drivers, per-method weights (DCF, "
        "Forward P/E, peer, consensus, PEG), key risks + opportunities, method_limits "
        "(which methods will mislead for this symbol and why). Required BEFORE "
        "propose_scenarios. Sets up the reasoning frame the rest of the pipeline "
        "reads. If you flag a method in method_limits, it's auto-zeroed in the "
        "per-scenario blending."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "business_model": {
                "type": "string",
                "enum": [
                    "platform_network_effects",
                    "moated_cashflow_compounder",
                    "cyclical_commodity",
                    "defensive_staple",
                    "hypergrowth_consumer",
                    "regulated_utility",
                    "financial_services",
                    "pharma_pipeline",
                    "biotech_binary",
                    "sovereign_exposed_tech",
                    "other",
                ],
            },
            "primary_value_drivers": {
                "type": "array",
                "minItems": 1,
                "items": {"type": "string"},
                "description": (
                    "What actually moves equity value for this symbol? "
                    "Specific drivers, e.g. ['mobility_take_rate', "
                    "'delivery_margin_inflection', 'autonomous_platform_optionality']"
                ),
            },
            "valuation_method_weights": {
                "type": "object",
                "properties": {
                    "dcf": {"type": "number", "minimum": 0, "maximum": 1},
                    "forward_pe": {"type": "number", "minimum": 0, "maximum": 1},
                    "peer": {"type": "number", "minimum": 0, "maximum": 1},
                    # Tier 4: key is `consensus_pt` to match _DEFAULT_METHOD_WEIGHTS.
                    # Pre-Phase 7.8a this was `consensus` — that mismatched the
                    # blending dict and caused silent weight-dilution bugs.
                    "consensus_pt": {"type": "number", "minimum": 0, "maximum": 1},
                    "peg": {"type": "number", "minimum": 0, "maximum": 1},
                },
                "description": (
                    "Weights per method. Low DCF weight for optionality-heavy / "
                    "pre-profitable names. High peer weight for cash-flow "
                    "compounders in well-defined peer sets. PEG only when "
                    "consensus 5y growth > 10%. Partial weights auto-padded + "
                    "renormalised."
                ),
            },
            "key_risks_to_model": {
                "type": "array",
                "items": {"type": "object"},
                "description": (
                    "Named risks with mechanism + magnitude hint. "
                    "E.g. [{name: 'Prop 22 reversal', mechanism: "
                    "'driver_reclassification', magnitude_hint: '350bps margin'}]"
                ),
            },
            "key_opportunities_to_model": {
                "type": "array",
                "items": {"type": "object"},
                "description": "Named optionality with mechanism + magnitude hint.",
            },
            "method_limits": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["method", "why"],
                    "properties": {
                        "method": {
                            "type": "string",
                            # Tier 4: enum aligned to _DEFAULT_METHOD_WEIGHTS keys.
                            # Pre-Phase 7.8a `consensus` was advertised; real slot
                            # name is `consensus_pt`.
                            "enum": ["dcf", "forward_pe", "peer", "consensus_pt", "peg"],
                        },
                        "why": {"type": "string"},
                    },
                },
                "description": (
                    "Declarative: which methods will mislead for this symbol and why. "
                    "E.g. [{method: 'dcf', why: 'pre-profitability optionality '"
                    "'doesn\\u2019t compound into FCF for TSLA'}]. Methods flagged "
                    "here get zeroed in per-scenario blending."
                ),
            },
            "modeling_rationale": {
                "type": "string",
                "minLength": 100,
                "description": (
                    "\u2265100 chars explaining why THIS frame fits THIS symbol. "
                    "Cite specific business characteristics or data points."
                ),
            },
        },
        "required": [
            "business_model",
            "primary_value_drivers",
            "modeling_rationale",
        ],
    },
    handler=_handle_understand_symbol,
)


# ---------------------------------------------------------------------------
# Stage 2 tool: propose_scenarios
# ---------------------------------------------------------------------------


# Magnitude caps for per-scenario overrides vs calibrator baseline.
# Violations are rejected with a specific error for the agent to correct.
_SCENARIO_GROWTH_DEVIATION_CAP = 0.15   # \u00b115pp (2\u00d7 when \u22652 method_limits flagged)
_SCENARIO_MARGIN_DEVIATION_CAP = 0.05   # \u00b1500bps (2\u00d7 when \u22652 method_limits flagged)
_SCENARIO_WACC_PREMIUM_CAP_BPS = 300    # \u00b1300bps (2\u00d7 when \u22652 method_limits flagged)
_SCENARIO_TERMINAL_DEVIATION_CAP = 0.02 # \u00b1200bps

# Phase 7.6 — per-scenario multiple override bounds (vs sector/peer median)
_SCENARIO_PE_MULTIPLE_MIN_MULT = 0.2    # 0.2\u00d7 sector median P/E (eg 5.6x for Tech)
_SCENARIO_PE_MULTIPLE_MAX_MULT = 4.0    # 4\u00d7 sector median P/E (eg 112x for Tech \u2014 captures TSLA's 70x)
_SCENARIO_EV_EBITDA_MIN_MULT = 0.2
_SCENARIO_EV_EBITDA_MAX_MULT = 4.0
_SCENARIO_OPTIONALITY_MAX_PCT_OF_PRICE = 0.50  # optionality \u226450% of current price


def _validate_scenario_bundle(
    name: str,
    bundle: dict,
    calibrated: dict,
    modeling_frame: dict | None = None,
    current_price: float | None = None,
    symbol: str | None = None,
    tier_b_details_sink: list | None = None,
    tier_c_details_sink: list | None = None,
    evidence_ledger: list[dict] | None = None,
) -> list[str]:
    """Returns list of error strings. Empty list = valid.

    Phase 7.6 additions:
    - `modeling_frame` passed so we can read `method_limits` \u2014 when \u22652
      methods are flagged the agent is modeling an optionality-heavy /
      pre-profitability name and magnitude caps are doubled (growth
      \u00b130pp, margin \u00b11000bps, WACC \u00b1600bps).
    - MANDATORY `forward_pe` + `peer_multiples` blocks validated here.
    - `optionality` block (optional) validated for evidence integrity.

    Phase Q8b (2026-05-13) \u2014 `symbol` enables the peer-median
    deviation check: when the agent's custom forward_pe.multiple is
    \u226525% off the peer median P/E (from `comps_analysis.peer_median_
    multiples.pe`), the rationale must invoke a structural difference
    (premium/discount/moat/optionality/etc.) or the submission is
    rejected. Graceful when comps data is unavailable.
    """
    errors: list[str] = []
    if not isinstance(bundle, dict):
        return [f"{name}: bundle must be an object"]

    # Required fields
    catalyst = bundle.get("catalyst") or ""
    rationale = bundle.get("rationale") or ""
    citations = bundle.get("evidence_citations") or []

    if len(catalyst) < 10:
        errors.append(
            f"{name}.catalyst: must be \u226510 chars, got {len(catalyst)}. "
            f"Name the specific driver (e.g. 'FSD approval delayed past 2030')."
        )
    if len(rationale) < 50:
        errors.append(
            f"{name}.rationale: must be \u226550 chars, got {len(rationale)}. "
            f"Justify the specific values."
        )
    if not isinstance(citations, list) or len(citations) < 2:
        errors.append(
            f"{name}.evidence_citations: must be list of \u22652 specific "
            f"tool-output references (e.g. 'reverse_dcf.implied_growth_5y=0.38')."
        )
    # Independence requirement: a scenario must not rest SOLELY on the
    # company's own filings/guidance (or our own model). At least one citation
    # must be independent or market-derived (sell-side, news, regulatory, peer
    # cross-read, technicals, insider, comps, options). Backs the public claim
    # that the analyst uses independent sources, not just SEC. Env-gated so it
    # can be relaxed if it proves too strict in production.
    if os.getenv("LA_SCENARIO_REQUIRE_INDEPENDENT", "1").lower() in ("1", "true", "yes"):
        try:
            from .scenario_provenance import has_independent_citation
            all_cites = list(citations or [])
            for _blk in ("forward_pe", "peer_multiples"):
                _b = bundle.get(_blk)
                if isinstance(_b, dict):
                    all_cites += list(_b.get("evidence_citations") or [])
            if all_cites and not has_independent_citation(all_cites, evidence_ledger):
                errors.append(
                    f"{name}.evidence_citations: at least one citation must be an "
                    f"INDEPENDENT or market-derived source (e.g. sell-side consensus, "
                    f"news, regulatory, peer cross-read, technicals, insider, comps) - "
                    f"a scenario cannot rest solely on the company's own filings/guidance."
                )
        except Exception:
            pass

    # Phase 2 — fact-check evidence_id references against the per-analysis
    # evidence ledger. Forward-only + flag-gated (LA_EVIDENCE_FACTCHECK off until
    # the prompt is tuned). Dual-read: legacy free-text citations pass through
    # untouched; only object-form {evidence_id, claim} citations are checked.
    if (
        evidence_ledger
        and os.getenv("LA_EVIDENCE_FACTCHECK", "0").lower() in ("1", "true", "yes")
    ):
        try:
            from .scenario_provenance import validate_evidence_citations
            fc_cites = list(citations or [])
            for _blk in ("forward_pe", "peer_multiples"):
                _b = bundle.get(_blk)
                if isinstance(_b, dict):
                    fc_cites += list(_b.get("evidence_citations") or [])
            for _err in validate_evidence_citations(fc_cites, evidence_ledger):
                errors.append(f"{name}.{_err}")
        except Exception:
            pass

    # Phase 7.6 \u2014 determine cap multiplier. When the agent's modeling_frame
    # declares \u22652 methods as unreliable (method_limits), this signals an
    # optionality-heavy name where wider scenario bands are legitimate.
    cap_mult = 1.0
    if isinstance(modeling_frame, dict):
        method_limits = modeling_frame.get("method_limits") or []
        if isinstance(method_limits, list) and len(method_limits) >= 2:
            cap_mult = 2.0

    # Magnitude caps vs calibrator
    cal_base = calibrated.get("growth_base")
    g = bundle.get("growth_cagr")
    if g is not None and cal_base is not None:
        cap = _SCENARIO_GROWTH_DEVIATION_CAP * cap_mult
        if abs(float(g) - float(cal_base)) > cap:
            errors.append(
                f"{name}.growth_cagr={g:.3f} deviates >{int(cap*100)}pp "
                f"from calibrator base {cal_base:.3f}."
            )
    cal_my5 = calibrated.get("margin_y5")
    m = bundle.get("margin_y5")
    if m is not None and cal_my5 is not None:
        cap = _SCENARIO_MARGIN_DEVIATION_CAP * cap_mult
        if abs(float(m) - float(cal_my5)) > cap:
            errors.append(
                f"{name}.margin_y5={m:.3f} deviates >{int(cap*10000)}bps "
                f"from calibrator {cal_my5:.3f}."
            )
    rpb = bundle.get("wacc_risk_premium_bps")
    if rpb is not None and abs(int(rpb)) > _SCENARIO_WACC_PREMIUM_CAP_BPS * cap_mult:
        errors.append(
            f"{name}.wacc_risk_premium_bps={rpb} exceeds \u00b1"
            f"{int(_SCENARIO_WACC_PREMIUM_CAP_BPS * cap_mult)} cap."
        )

    # Phase 7.6 \u2014 MANDATORY forward_pe block
    fpe = bundle.get("forward_pe")
    if not isinstance(fpe, dict):
        errors.append(
            f"{name}.forward_pe: REQUIRED. Declare mode ('auto_approved' or "
            f"'custom') + rationale (\u226530 chars). In custom mode add "
            f"`multiple` and \u22651 evidence_citations."
        )
    else:
        mode = fpe.get("mode")
        frat = fpe.get("rationale") or ""
        if mode not in ("auto_approved", "custom"):
            errors.append(
                f"{name}.forward_pe.mode: must be 'auto_approved' or 'custom', got {mode!r}."
            )
        if len(frat) < 30:
            errors.append(
                f"{name}.forward_pe.rationale: must be \u226530 chars, got "
                f"{len(frat)}. Explain why THIS P/E choice fits THIS symbol."
            )
        if mode == "custom":
            mult = fpe.get("multiple")
            if mult is None:
                errors.append(
                    f"{name}.forward_pe.multiple: REQUIRED when mode='custom'."
                )
            fpe_cites = fpe.get("evidence_citations") or []
            if not isinstance(fpe_cites, list) or len(fpe_cites) < 1:
                errors.append(
                    f"{name}.forward_pe.evidence_citations: \u22651 required "
                    f"when mode='custom'."
                )

            # Phase Q8b (2026-05-13) \u2014 peer-median deviation gate.
            # When the agent's custom multiple is \u226525% off the peer
            # median, the rationale MUST invoke a structural difference
            # (premium / discount / moat / hyperscaler / optionality /
            # etc.) or we reject. Generous structural-token list to
            # avoid false-positive rejections on legitimate non-default
            # multiples. Graceful no-op when comps data is unavailable
            # (e.g. just-IPO'd symbol with no peer set yet).
            if symbol and fpe.get("multiple") is not None:
                try:
                    from .comps_engine import fetch_comps
                    _comps = fetch_comps(symbol) or {}
                    _peer_median = (
                        (_comps.get("peer_median_multiples") or {}).get("pe")
                    )
                    if _peer_median is not None:
                        try:
                            _peer_median = float(_peer_median)
                            _mult = float(fpe["multiple"])
                            if _peer_median > 0:
                                _dev = abs(_mult - _peer_median) / _peer_median
                                if _dev > 0.25:
                                    # Phase Q8e (2026-05-15) — evidence-shape
                                    # detection replaces structural-token bag.
                                    _rat = fpe.get("rationale") or ""
                                    _matched_map = _tier_b_evidence_match(_rat)
                                    _matched_cats = [
                                        c for c, hit in _matched_map.items() if hit
                                    ]
                                    # Sliding requirement: bigger deviations
                                    # demand more independent evidence.
                                    _required = 1 if _dev <= 0.50 else 2
                                    if len(_matched_cats) < _required:
                                        errors.append(
                                            f"{name}.forward_pe.multiple={_mult:.1f}"
                                            f"x deviates {_dev:.0%} from peer "
                                            f"median ({_peer_median:.1f}x). "
                                            f"Need {_required}+ evidence "
                                            f"categories (year_mention, "
                                            f"multiple_spec, metric_threshold, "
                                            f"historical_framing, peer_citation, "
                                            f"or behavioral_claim); rationale "
                                            f"matched "
                                            f"{len(_matched_cats)}: "
                                            f"{_matched_cats or 'none'}."
                                        )
                                        # Phase Q8d (2026-05-14) — capture
                                        # the actual rejection details so
                                        # the read-side can decide whether
                                        # the gate is firing on egregious
                                        # overreach (legit) vs marginal
                                        # 26-30% deviations on quality
                                        # names (likely too tight). Sink
                                        # is a shared list owned by
                                        # _handle_propose_scenarios.
                                        if isinstance(tier_b_details_sink, list):
                                            tier_b_details_sink.append({
                                                "scenario": name,
                                                "agent_multiple": round(_mult, 2),
                                                "peer_median": round(_peer_median, 2),
                                                "deviation_pct": round(_dev * 100, 1),
                                                "rationale_excerpt": _rat[:180],
                                                # Q8e — which evidence categories
                                                # matched (or none — that's why
                                                # it fired) + how many were needed.
                                                "evidence_matched": _matched_cats,
                                                "evidence_required": _required,
                                                # Q8d legacy field — kept for
                                                # any downstream reader.
                                                "tokens_matched": [],
                                            })
                        except (TypeError, ValueError):
                            pass
                except Exception:
                    # Comps lookup unavailable \u2014 don't block on
                    # enrichment gaps. Strict gating only when we
                    # have ground truth.
                    pass

            # Phase Q8g (2026-05-15) \u2014 Tier C citation-value cross-check.
            # When the rationale cites specific multiple ranges (e.g.
            # "8-10x forward" or "trades 18-19x trailing"), the agent's
            # own picked multiple must fall within at least one cited
            # range (with 10% tolerance). Catches the failure mode where
            # the agent hallucinates a historical bound and then picks
            # outside it. No-op when no range is cited.
            _picked_mult = fpe.get("multiple") if isinstance(fpe, dict) else None
            _rat_for_c = fpe.get("rationale") if isinstance(fpe, dict) else None
            if (
                isinstance(_picked_mult, (int, float))
                and _picked_mult > 0
                and isinstance(_rat_for_c, str)
                and _rat_for_c
            ):
                _ok_c, _cited_c, _violating_c = _tier_c_check_consistency(
                    _rat_for_c, float(_picked_mult),
                )
                if not _ok_c:
                    _violating_str = ", ".join(
                        f"{lo:g}-{hi:g}x" for lo, hi in _violating_c
                    )
                    errors.append(
                        f"{name}.forward_pe: agent picked "
                        f"{float(_picked_mult):.1f}x but rationale only "
                        f"cites range(s) {_violating_str} \u2014 agent's own "
                        f"choice falls outside their cited bounds (10% "
                        f"tolerance applied). Either widen the cited "
                        f"range or pick within it."
                    )
                    if isinstance(tier_c_details_sink, list):
                        tier_c_details_sink.append({
                            "scenario": name,
                            "agent_multiple": round(float(_picked_mult), 2),
                            "cited_ranges": [
                                {"lo": round(lo, 2), "hi": round(hi, 2)}
                                for lo, hi in _cited_c
                            ],
                            "violating_ranges": [
                                {"lo": round(lo, 2), "hi": round(hi, 2)}
                                for lo, hi in _violating_c
                            ],
                            "rationale_excerpt": _rat_for_c[:180],
                            "tolerance_pct": int(_TIER_C_TOLERANCE * 100),
                        })

    # Phase 7.6 \u2014 MANDATORY peer_multiples block
    pm = bundle.get("peer_multiples")
    if not isinstance(pm, dict):
        errors.append(
            f"{name}.peer_multiples: REQUIRED. Declare mode ('auto_approved' "
            f"or 'custom') + rationale (\u226530 chars). In custom mode add "
            f"`ev_ebitda_multiple` and \u22651 evidence_citations; optionally "
            f"peer_set_override (\u22654 symbols)."
        )
    else:
        mode = pm.get("mode")
        prat = pm.get("rationale") or ""
        if mode not in ("auto_approved", "custom"):
            errors.append(
                f"{name}.peer_multiples.mode: must be 'auto_approved' or 'custom', got {mode!r}."
            )
        if len(prat) < 30:
            errors.append(
                f"{name}.peer_multiples.rationale: must be \u226530 chars, got "
                f"{len(prat)}. Explain why THIS peer set/multiple fits THIS symbol."
            )
        if mode == "custom":
            ev = pm.get("ev_ebitda_multiple")
            if ev is None:
                errors.append(
                    f"{name}.peer_multiples.ev_ebitda_multiple: REQUIRED when mode='custom'."
                )
            pm_cites = pm.get("evidence_citations") or []
            if not isinstance(pm_cites, list) or len(pm_cites) < 1:
                errors.append(
                    f"{name}.peer_multiples.evidence_citations: \u22651 required "
                    f"when mode='custom'."
                )
            override = pm.get("peer_set_override")
            if override is not None:
                if not isinstance(override, list) or len(override) < 4:
                    errors.append(
                        f"{name}.peer_multiples.peer_set_override: when "
                        f"specified, must include \u22654 symbols."
                    )

    # Phase EE1 fix \u2014 reject flat `optionality_value_per_share` at the
    # bundle level. The schema expects nested `optionality.value_per_share`;
    # FLAT form skips evidence validation and persists optionality without
    # supporting evidence (UBER + BATRK $8.00 with empty evidence[]).
    flat_opt = bundle.get("optionality_value_per_share")
    if flat_opt is not None:
        try:
            flat_val = float(flat_opt)
        except (TypeError, ValueError):
            flat_val = 0.0
        if flat_val > 0:
            errors.append(
                f"{name}.optionality_value_per_share={flat_val:.2f} (flat form) "
                f"is not allowed. Use nested optionality.value_per_share with "
                f"evidence[] structure (Phase 7.6 schema). Sum of "
                f"evidence[*].value_per_share must equal value_per_share."
            )

    # Phase 7.6 \u2014 optional `optionality` block. When present, enforce
    # evidence integrity (sum of evidence matches declared value, cap
    # vs current price).
    opt = bundle.get("optionality")
    if isinstance(opt, dict):
        declared = opt.get("value_per_share") or 0.0
        try:
            declared = float(declared)
        except (TypeError, ValueError):
            declared = 0.0
        if declared > 0:
            evidence = opt.get("evidence") or []
            if not isinstance(evidence, list) or len(evidence) < 1:
                errors.append(
                    f"{name}.optionality.value_per_share={declared:.2f} but "
                    f"evidence[] is empty. Structured evidence required."
                )
            else:
                total_ev = 0.0
                for i, ev in enumerate(evidence):
                    if not isinstance(ev, dict):
                        continue
                    mech = (ev.get("mechanism") or "")
                    ms = ev.get("magnitude_source")
                    vps = ev.get("value_per_share")
                    if len(mech) < 20:
                        errors.append(
                            f"{name}.optionality.evidence[{i}].mechanism: must "
                            f"be \u226520 chars describing the value mechanism."
                        )
                    if ms not in ("tam_study", "analog_deal", "option_pricing", "consensus_cite"):
                        errors.append(
                            f"{name}.optionality.evidence[{i}].magnitude_source: "
                            f"must be one of tam_study|analog_deal|option_pricing|consensus_cite, got {ms!r}."
                        )
                    try:
                        total_ev += float(vps)
                    except (TypeError, ValueError):
                        pass
                # Sum of evidence must match declared (within $0.50)
                if abs(total_ev - declared) > 0.5:
                    errors.append(
                        f"{name}.optionality.value_per_share={declared:.2f} \u2260 "
                        f"sum(evidence.value_per_share)={total_ev:.2f}. Every "
                        f"dollar of optionality must be attributed."
                    )
            # Cap vs current price
            if current_price and current_price > 0:
                if declared / current_price > _SCENARIO_OPTIONALITY_MAX_PCT_OF_PRICE:
                    errors.append(
                        f"{name}.optionality.value_per_share={declared:.2f} "
                        f"exceeds {int(_SCENARIO_OPTIONALITY_MAX_PCT_OF_PRICE*100)}% "
                        f"of current price ({current_price:.2f})."
                    )

    return errors


def _handle_propose_scenarios(params: dict, **kwargs) -> dict:
    """Stage 2: atomic declaration of bear/base/bull scenarios with named
    catalysts, assumption overrides, and required evidence citations.
    Writes each bundle to run_overrides["scenario_{name}"].
    """
    run_overrides = kwargs.get("run_overrides")
    if run_overrides is None:
        return {"error": "run_overrides dict not threaded"}

    # Load calibrator for cap validation
    from .assumption_calibrator import load_symbol_assumptions
    symbol = kwargs.get("symbol", "UNKNOWN")
    region = kwargs.get("region") or "us"
    try:
        calibrated = load_symbol_assumptions(symbol, region=region) or {}
    except Exception:
        calibrated = {}

    # Phase 7.6 \u2014 read the modeling_frame (for relaxed caps on optionality
    # names) and current_price (for optionality cap) from run_overrides /
    # kwargs. Both are optional; validation falls back to default caps
    # when absent.
    modeling_frame = run_overrides.get("modeling_frame") if isinstance(run_overrides, dict) else None
    current_price = kwargs.get("current_price")
    # Phase 2 — the per-analysis evidence ledger (evidence_id → item), threaded
    # in run_overrides at briefing time. Authoritative for evidence_id fact-check.
    evidence_ledger = run_overrides.get("evidence_ledger") if isinstance(run_overrides, dict) else None

    all_errors: list[str] = []
    stored_bundles: dict = {}
    # Phase Q8d (2026-05-14) — shared sink so _validate can record each
    # Tier B rejection's deviation %, agent multiple, peer median, and
    # rationale excerpt. Persisted on the verdict for read-side analysis
    # of WHY the gate is firing, not just how often.
    tier_b_sink: list = run_overrides.setdefault("_tier_b_rejection_details", [])
    # Phase Q8g (2026-05-15) — Tier C citation-value cross-check sink.
    # Same shape pattern as tier_b_sink. Populated when the agent's
    # picked multiple falls outside cited ranges in the rationale.
    tier_c_sink: list = run_overrides.setdefault("_tier_c_rejection_details", [])
    for name in ("bear", "base", "bull"):
        raw = params.get(name)
        # Pass the raw value to the validator so it can emit the precise
        # "bundle must be an object" error for non-dict submissions, but
        # store an empty dict so the ordering checks below don't crash on
        # a string/list/etc.
        errors = _validate_scenario_bundle(
            name, raw if raw is not None else {}, calibrated,
            modeling_frame=modeling_frame,
            current_price=current_price,
            symbol=symbol,
            tier_b_details_sink=tier_b_sink,
            tier_c_details_sink=tier_c_sink,
            evidence_ledger=evidence_ledger,
        )
        all_errors.extend(errors)
        stored_bundles[name] = raw if isinstance(raw, dict) else {}

    # Ordering: bull growth > bear growth; bear WACC premium \u2265 bull WACC premium
    gb = stored_bundles.get("bear", {}).get("growth_cagr")
    gu = stored_bundles.get("bull", {}).get("growth_cagr")
    if isinstance(gb, (int, float)) and isinstance(gu, (int, float)) and gu <= gb:
        all_errors.append(
            f"bull.growth_cagr ({gu}) must exceed bear.growth_cagr ({gb})."
        )
    wb = stored_bundles.get("bear", {}).get("wacc_risk_premium_bps") or 0
    wu = stored_bundles.get("bull", {}).get("wacc_risk_premium_bps") or 0
    if isinstance(wb, (int, float)) and isinstance(wu, (int, float)) and wb < wu:
        all_errors.append(
            f"bear.wacc_risk_premium_bps ({wb}) must be \u2265 bull.wacc_risk_premium_bps ({wu}). "
            f"Bear scenarios carry higher risk premium than bull."
        )

    # WS2 \u2014 sell-side analysts must CO-AUTHOR the scenarios, not just serve as
    # an end-of-pipeline price-target cross-check. Require that at least one
    # scenario across the triad cites a sell-side analyst signal beyond the
    # bare consensus PT: an estimate revision, a rating change/distribution,
    # analyst dispersion, or analyst thesis. Forces the LA to actually use the
    # (now-enriched) SELL-SIDE briefing block in its scenario reasoning.
    # Env-gated so it can be relaxed if it proves too strict.
    if os.getenv("LA_SCENARIO_REQUIRE_SELLSIDE", "1").lower() in ("1", "true", "yes"):
        _ss_tokens = (
            "sell_side", "sell-side", "analyst", "consensus", "revision",
            "upgrade", "downgrade", "rating", "estimate", "price target",
            "beat rate", "beat streak", "dispersion",
        )
        _all_cites: list = []
        for _name in ("bear", "base", "bull"):
            _bnd = stored_bundles.get(_name) or {}
            if not isinstance(_bnd, dict):
                continue
            _all_cites += list(_bnd.get("evidence_citations") or [])
            for _blk in ("forward_pe", "peer_multiples"):
                _b = _bnd.get(_blk)
                if isinstance(_b, dict):
                    _all_cites += list(_b.get("evidence_citations") or [])

        def _cite_text(c) -> str:
            if isinstance(c, str):
                return c.lower()
            if isinstance(c, dict):
                return f"{c.get('claim', '')} {c.get('evidence_id', '')} {c.get('source', '')}".lower()
            return str(c).lower()

        if _all_cites and not any(
            tok in _cite_text(c) for c in _all_cites for tok in _ss_tokens
        ):
            all_errors.append(
                "At least one scenario must cite a SELL-SIDE ANALYST signal \u2014 an "
                "estimate revision, rating change/distribution, analyst dispersion, "
                "or beat-rate track record (see the ### SELL-SIDE ANALYST CONSENSUS "
                "briefing block) \u2014 NOT merely the consensus price target. Analysts "
                "should shape the scenario(s) their estimates point to (e.g. rising "
                "revisions \u2192 lift the base/bull growth; downgrades \u2192 weight the bear)."
            )

    # Phase X2 \u2014 cross-scenario monotonicity for custom forward_pe /
    # peer_multiples submitted across bear/base/bull. The finalize-time
    # check at `_reconcile_scenario_pipeline_checks` fires only at Stage 6,
    # by which point the agent has already authored full rationales +
    # evidence_citations for all three scenarios. Catching the violation
    # at submission time keeps the agent off the retry treadmill that
    # caused the AAPL force-accept (mature mega-cap pattern: agent applied
    # uneven Services / pharma / quality premiums across scenarios).
    # Escape hatch: skip the check when the method is in
    # modeling_frame.method_limits \u2014 "this method is structurally broken
    # for this name" is the agent's explicit out, already honored downstream
    # by the auto-zero weighting at `_handle_understand_symbol`.
    flagged_methods: set[str] = set()
    if isinstance(modeling_frame, dict):
        flagged_methods = {
            str(m.get("method", "")).lower()
            for m in (modeling_frame.get("method_limits") or [])
            if isinstance(m, dict)
        }

    def _custom_multiple(bundle: dict, block_key: str, value_key: str) -> float | None:
        blk = bundle.get(block_key) if isinstance(bundle, dict) else None
        if not isinstance(blk, dict) or blk.get("mode") != "custom":
            return None
        raw = blk.get(value_key)
        try:
            return float(raw) if raw is not None else None
        except (TypeError, ValueError):
            return None

    # forward_pe monotonicity \u2014 only enforced when ALL THREE scenarios
    # declared a custom multiple (the auto-approved peer-median path is
    # already monotonic by construction).
    if "forward_pe" not in flagged_methods:
        fp_b = _custom_multiple(stored_bundles.get("bear", {}), "forward_pe", "multiple")
        fp_s = _custom_multiple(stored_bundles.get("base", {}), "forward_pe", "multiple")
        fp_u = _custom_multiple(stored_bundles.get("bull", {}), "forward_pe", "multiple")
        if fp_b is not None and fp_s is not None and fp_u is not None:
            if fp_b > fp_s * _METHOD_MONOTONIC_TOL or fp_s > fp_u * _METHOD_MONOTONIC_TOL:
                all_errors.append(
                    f"forward_pe custom multiples are non-monotonic across scenarios: "
                    f"bear={fp_b:.2f}x, base={fp_s:.2f}x, bull={fp_u:.2f}x. Each "
                    f"scenario's multiple MUST satisfy bear <= base <= bull (within "
                    f"1% tolerance) so the priced output is also monotonic. A bear "
                    f"scenario with a higher multiple than base prices the method "
                    f"ABOVE base \u2014 the bear assumptions aren't actually bearish "
                    f"for this method. Re-run with monotonic multiples, OR add "
                    f"forward_pe to `method_limits` in understand_symbol if "
                    f"forward_pe is structurally broken for this name "
                    f"(Services-premium / pharma-LOE / dividend-anchor patterns)."
                )

    # peer_multiples monotonicity \u2014 same logic, on ev_ebitda_multiple.
    if "peer_multiples" not in flagged_methods and "peer" not in flagged_methods:
        pm_b = _custom_multiple(stored_bundles.get("bear", {}), "peer_multiples", "ev_ebitda_multiple")
        pm_s = _custom_multiple(stored_bundles.get("base", {}), "peer_multiples", "ev_ebitda_multiple")
        pm_u = _custom_multiple(stored_bundles.get("bull", {}), "peer_multiples", "ev_ebitda_multiple")
        if pm_b is not None and pm_s is not None and pm_u is not None:
            if pm_b > pm_s * _METHOD_MONOTONIC_TOL or pm_s > pm_u * _METHOD_MONOTONIC_TOL:
                all_errors.append(
                    f"peer_multiples custom EV/EBITDA multiples are non-monotonic: "
                    f"bear={pm_b:.2f}x, base={pm_s:.2f}x, bull={pm_u:.2f}x. Each "
                    f"scenario's multiple MUST satisfy bear <= base <= bull (within "
                    f"1% tolerance), OR add peer_multiples to `method_limits` in "
                    f"understand_symbol if the peer set isn't representative."
                )

    if all_errors:
        # Phase Q8c (2026-05-14) — count rejections by gate type so we can
        # measure how often each validation rule actually fires in
        # production. Persisted on the verdict via lead_analyst.persist_
        # verdict so the public /api/research/{symbol} endpoint exposes
        # the counters without needing prod-shell access.
        tier_b_signature = "from peer median"  # Phase Q8b gate error string
        n_tier_b = sum(1 for e in all_errors if tier_b_signature in e)
        # Phase Q8g (2026-05-15) — Tier C error string.
        tier_c_signature = "cites range(s)"
        n_tier_c = sum(1 for e in all_errors if tier_c_signature in e)
        run_overrides["_propose_rejections_total"] = (
            run_overrides.get("_propose_rejections_total", 0) + 1
        )
        if n_tier_b:
            run_overrides["_tier_b_rejections"] = (
                run_overrides.get("_tier_b_rejections", 0) + n_tier_b
            )
        if n_tier_c:
            run_overrides["_tier_c_rejections"] = (
                run_overrides.get("_tier_c_rejections", 0) + n_tier_c
            )
        return {
            "ok": False,
            "errors": all_errors,
            "instruction": (
                "Fix the specific errors above and call propose_scenarios again. "
                "The reconciler reads bundles from run_overrides only after a "
                "clean submission."
            ),
        }

    # Store bundles
    for name, bundle in stored_bundles.items():
        run_overrides[f"scenario_{name}"] = bundle

    return {
        "ok": True,
        "scenarios_recorded": list(stored_bundles.keys()),
        "catalysts": {n: b.get("catalyst") for n, b in stored_bundles.items()},
        "next_step": (
            "Stage 3: call run_scenario_valuation(scenario='bear'|'base'|'bull') "
            "three times. Each call runs DCF + Forward P/E + peer multiples with "
            "the scenario's bundle and returns a blended price."
        ),
    }


_register(
    name="propose_scenarios",
    description=(
        "STAGE 2 (Phase 7.5). Author bear/base/bull scenarios with named catalysts, "
        "assumption overrides (growth_cagr, margin_y5, wacc_risk_premium_bps, etc.), "
        "and required evidence citations. Each scenario must have a specific catalyst "
        "(e.g. 'FSD unsupervised approval Q4 2026' NOT 'general regulatory risk'), "
        "rationale (\u226550 chars), and \u22652 evidence citations. Write `rationale` and "
        "`catalyst` as full plain-English SENTENCES a reader can follow, NOT '+'-joined "
        "shorthand. GOOD: 'Inference demand and sovereign-AI buildouts sustain ~38% revenue "
        "growth while the Vera CPU ramp lifts margins ~300bps.' BAD: 'Inference + sovereign "
        "AI + Vera CPU TAM drive growth; margins +300bps'. BACK EVERY CLAIM INLINE in `rationale`: "
        "embed the evidence-id you cite (from evidence_citations) as a marker [^E0xx] immediately "
        "AFTER the specific claim it supports, e.g. 'Inference demand runs 2-3x training scale "
        "[^E002], sustaining ~38% growth.' Use only ids in the EVIDENCE LEDGER. Keep `catalyst` a "
        "clean marker-free trigger phrase (it's reused in summary strips). Bull growth must exceed "
        "bear growth; bear WACC premium must exceed bull. Magnitude caps: growth "
        "\u00b115pp, margin \u00b1500bps, WACC \u00b1300bps vs calibrator. Call AFTER understand_symbol."
    ),
    input_schema={
        "type": "object",
        "properties": {
            name: {
                "type": "object",
                "properties": {
                    "catalyst": {
                        "type": "string", "minLength": 10, "maxLength": 200,
                        "description": (
                            "The specific trigger for this scenario, as one clean plain sentence "
                            "(e.g. 'Sovereign-AI tickets above $10B land in FY27'). Do NOT put "
                            "evidence-id markers here — this short phrase is reused in summary "
                            "strips; put the [^E0xx] citations in `rationale` instead."
                        ),
                    },
                    "growth_cagr": {"type": "number"},
                    "margin_y5": {"type": "number"},
                    "wacc_risk_premium_bps": {"type": "integer"},
                    "terminal_growth": {"type": "number"},
                    "exit_multiple": {"type": "number"},
                    "rationale": {
                        "type": "string", "minLength": 50,
                        "description": (
                            "Why these assumptions hold, as full plain-English sentences. "
                            "REQUIRED: back each factual claim inline with an evidence-id marker "
                            "[^E0xx] (from the EVIDENCE LEDGER) immediately after the claim, e.g. "
                            "'Inference demand runs 2-3x training scale [^E002], sustaining ~38% "
                            "revenue growth.' Mark pure judgment with 'Our view:' and leave it uncited."
                        ),
                    },
                    "evidence_citations": {
                        "type": "array",
                        "minItems": 2,
                        "items": {"type": "string"},
                    },
                    # Phase 7.6 — MANDATORY per-scenario valuation-input
                    # declarations. No scenario can be submitted without both
                    # blocks. This forces the agent to consciously pick
                    # multiples for every symbol, preventing silent
                    # inheritance of sector/peer-group defaults.
                    "forward_pe": {
                        "type": "object",
                        "description": (
                            "MANDATORY. Declare how the scenario's Forward "
                            "P/E multiple is chosen. mode='auto_approved' "
                            "uses sector median; mode='custom' uses your "
                            "multiple × NTM EPS. Rationale required in both."
                        ),
                        "properties": {
                            "mode": {"type": "string", "enum": ["auto_approved", "custom"]},
                            "rationale": {"type": "string", "minLength": 30},
                            "multiple": {"type": "number"},
                            "evidence_citations": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                        },
                        "required": ["mode", "rationale"],
                    },
                    "peer_multiples": {
                        "type": "object",
                        "description": (
                            "MANDATORY. Declare how the scenario's peer "
                            "EV/EBITDA multiple is chosen. mode='auto_approved' "
                            "uses peer regression centroid; mode='custom' "
                            "uses your ev_ebitda_multiple + optional "
                            "peer_set_override. Rationale required in both."
                        ),
                        "properties": {
                            "mode": {"type": "string", "enum": ["auto_approved", "custom"]},
                            "rationale": {"type": "string", "minLength": 30},
                            "ev_ebitda_multiple": {"type": "number"},
                            "peer_set_override": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "evidence_citations": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                        },
                        "required": ["mode", "rationale"],
                    },
                    "optionality": {
                        "type": "object",
                        "description": (
                            "OPTIONAL. Direct $/share optionality add-on for "
                            "value NO valuation method captures (regulatory "
                            "catalyst × probability, TAM × adoption, analog "
                            "deal value). REQUIRED NESTED SHAPE \u2014 emit as "
                            "{value_per_share, evidence:[\u22652 items]}. Each "
                            "evidence item carries its own $/share. Sum of "
                            "evidence[*].value_per_share MUST equal "
                            "value_per_share. Cap: \u226450% of current price. "
                            "FLAT optionality_value_per_share at the bundle "
                            "level is REJECTED. SKIP this field entirely "
                            "(do not emit value_per_share: 0) when no "
                            "specific catalyst-driven $/share story applies."
                        ),
                        "required": ["value_per_share", "evidence"],
                        "properties": {
                            "value_per_share": {"type": "number"},
                            "evidence": {
                                "type": "array",
                                "minItems": 2,
                                "items": {
                                    "type": "object",
                                    "required": [
                                        "mechanism",
                                        "magnitude_source",
                                        "value_per_share",
                                    ],
                                    "properties": {
                                        "mechanism": {"type": "string", "minLength": 20},
                                        "magnitude_source": {
                                            "type": "string",
                                            "enum": [
                                                "tam_study",
                                                "analog_deal",
                                                "option_pricing",
                                                "consensus_cite",
                                            ],
                                        },
                                        "value_per_share": {"type": "number"},
                                        "conditional_on": {"type": "string"},
                                        "probability_caveat": {"type": "string"},
                                    },
                                },
                            },
                        },
                    },
                },
                "required": [
                    "catalyst",
                    "growth_cagr",
                    "rationale",
                    "evidence_citations",
                    "forward_pe",
                    "peer_multiples",
                ],
            }
            for name in ("bear", "base", "bull")
        },
        "required": ["bear", "base", "bull"],
    },
    handler=_handle_propose_scenarios,
)


# ---------------------------------------------------------------------------
# Stage 3 + 4 tool: run_scenario_valuation
# ---------------------------------------------------------------------------


def _handle_run_scenario_valuation(params: dict, **kwargs) -> dict:
    """Stage 3+4: value one scenario via DCF + Forward P/E + peer multiples,
    blend results using the modeling_frame weights (with method_limits applied).
    """
    scenario_name = params.get("scenario")
    if scenario_name not in ("bear", "base", "bull"):
        return {"error": "scenario must be 'bear', 'base', or 'bull'"}

    run_overrides = kwargs.get("run_overrides") or {}
    bundle = run_overrides.get(f"scenario_{scenario_name}")
    if bundle is None:
        return {
            "error": f"No bundle for scenario '{scenario_name}'. Call propose_scenarios first.",
        }
    frame = run_overrides.get("modeling_frame") or {}
    weights = frame.get("valuation_method_weights") or _DEFAULT_METHOD_WEIGHTS

    symbol = kwargs.get("symbol", "UNKNOWN")
    # Strip `symbol` from kwargs before splatting into the helpers — they
    # take symbol as a positional parameter, so passing it via **kwargs
    # too triggers "got multiple values for argument 'symbol'" TypeError.
    _helper_kwargs = {k: v for k, v in kwargs.items() if k != "symbol"}

    # Phase 7.8d — check method_limits up front. If the agent flagged a
    # method in understand_symbol (e.g. DCF for TSLA), SKIP computing it
    # entirely rather than computing + returning an unhelpful floor value.
    # Pre-7.8d behavior: DCF ran even when flagged, hit the $0.01 floor
    # on bear/base/bull (because the scenario params combined with
    # TSLA's low current margin produced negative intrinsic equity in
    # every case), and surfaced "$0.01" in per_scenario_method_prices.
    # The weight was 0 so blended prices were fine, but the per-method
    # row in the UI showed a meaningless "$0.01" line that confused
    # users. Set to None so the UI renders "—" / "N/A" instead.
    _flagged_methods = {
        (m.get("method") or "").lower()
        for m in (frame.get("method_limits") or [])
        if isinstance(m, dict)
    }

    # 1) DCF via run_custom_dcf with bundle overrides — skip if flagged.
    if "dcf" in _flagged_methods:
        dcf_price = None
        dcf_result = {"_skipped": "method_limits"}
    else:
        dcf_params = _bundle_to_dcf_assumptions(bundle)
        dcf_result = _handle_run_custom_dcf(dcf_params, **kwargs)
        dcf_price = dcf_result.get("implied_price")
        if not dcf_price:
            dcf_price = (dcf_result.get("dcf_raw") or {}).get("implied_price")

    # 2) Forward P/E scenario-adjusted — skip if flagged
    fwd_pe_price = (
        None if "forward_pe" in _flagged_methods
        else _run_forward_pe_for_scenario(symbol, bundle, **_helper_kwargs)
    )

    # 3) Peer multiples scenario-adjusted — skip if flagged
    peer_price = (
        None if "peer" in _flagged_methods
        else _run_peer_multiples_for_scenario(symbol, bundle, **_helper_kwargs)
    )

    # 4) Sell-side consensus PT per scenario bucket (Phase 7.6) — skip if flagged
    _bundle_with_scen = {**bundle, "_scenario_name": scenario_name}
    consensus_pt_price = (
        None if "consensus_pt" in _flagged_methods
        else _run_consensus_pt_for_scenario(symbol, _bundle_with_scen, **_helper_kwargs)
    )

    # 5) Blend using frame weights + per-scenario optionality add-on.
    # Phase 7.8d \u2014 drop methods that resolved to None (either from
    # method_limits skip or a data gap). Keeping None entries in the
    # dict and surfacing them as \"dcf: null\" / \"dcf: 0.01\" in the API
    # response confuses the UI, which renders them as \"\u2014\" or \"$0.01\"
    # placeholders. Only include methods that produced a real price.
    _raw_methods = {
        "dcf": dcf_price,
        "forward_pe": fwd_pe_price,
        "peer": peer_price,
        "consensus_pt": consensus_pt_price,
    }
    methods = {k: v for k, v in _raw_methods.items() if v is not None}
    # Phase 7.6 \u2014 optionality value from the bundle (validator enforces
    # evidence integrity + cap vs current price upstream)
    opt_block = bundle.get("optionality") or {}
    optionality_vps = 0.0
    if isinstance(opt_block, dict):
        try:
            optionality_vps = float(opt_block.get("value_per_share") or 0.0)
        except (TypeError, ValueError):
            optionality_vps = 0.0
    blend = _blend_scenario_valuations(
        methods,
        weights=weights,
        optionality_value_per_share=optionality_vps,
    )

    # Method disagreement: ratio of max to min among active method prices
    active_prices = [
        p for p in (dcf_price, fwd_pe_price, peer_price, consensus_pt_price)
        if isinstance(p, (int, float)) and p > 0
    ]
    disagreement_pct = None
    if len(active_prices) >= 2:
        disagreement_pct = round((max(active_prices) / min(active_prices) - 1.0) * 100, 1)

    # Capture the FULL authoritative per-method breakdown for this scenario
    # into run_overrides so it survives to persistence. The LLM-authored
    # `per_scenario_method_prices` in finalize_report is only a hand-typed
    # subset (typically dcf/forward_pe/consensus_pt) — it drops peer/segment/
    # optionality, which makes post-hoc valuation-drift debugging impossible.
    # This deterministic capture records every method's price + weight +
    # contribution exactly as blended. Surfaced as
    # checklist_json.per_scenario_method_prices_full by persist_verdict.
    try:
        run_overrides[f"scenario_valuation_{scenario_name}"] = {
            "scenario": scenario_name,
            "dcf_price": dcf_price,
            "forward_pe_price": fwd_pe_price,
            "peer_price": peer_price,
            "consensus_pt_price": consensus_pt_price,
            "blended_price": blend.get("blended_price"),
            "pre_optionality_price": blend.get("pre_optionality_price"),
            "optionality_added": blend.get("optionality_added"),
            "methods": blend.get("methods"),
            "weights_used": _normalize_method_weights(weights),
            "method_disagreement_pct": disagreement_pct,
        }
    except Exception:
        pass  # never let observability capture break the valuation path

    return {
        "scenario": scenario_name,
        "catalyst": bundle.get("catalyst"),
        "dcf_price": dcf_price,
        "forward_pe_price": fwd_pe_price,
        "peer_price": peer_price,
        "consensus_pt_price": consensus_pt_price,
        "blended_price": blend.get("blended_price"),
        "pre_optionality_price": blend.get("pre_optionality_price"),
        "optionality_added": blend.get("optionality_added"),
        "methods": blend.get("methods"),
        "method_disagreement_pct": disagreement_pct,
        "bundle_echo": bundle,
    }


_register(
    name="run_scenario_valuation",
    description=(
        "STAGE 3+4 (Phase 7.5). Value a single agent-authored scenario (bear/base/bull) "
        "via DCF + Forward P/E + peer multiples, with the scenario's assumption bundle "
        "as overrides. Blends per scenario using modeling_frame weights (method_limits "
        "automatically zeroes unreliable methods). Returns per-method prices + blended "
        "price + method_disagreement_pct. Call 3\u00d7, once per scenario. Requires "
        "propose_scenarios to have run first."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "scenario": {"type": "string", "enum": ["bear", "base", "bull"]},
        },
        "required": ["scenario"],
    },
    handler=_handle_run_scenario_valuation,
)


# ---------------------------------------------------------------------------
# Stage 5 tool: reconcile_scenario_methods
# ---------------------------------------------------------------------------


def _handle_reconcile_scenario_methods(params: dict, **kwargs) -> dict:
    """Stage 5: agent reviews per-scenario method prices, identifies material
    disagreements (>20% gap), explains why, and optionally returns weight
    adjustments that re-blend the scenarios.
    """
    run_overrides = kwargs.get("run_overrides")
    if run_overrides is None:
        return {"error": "run_overrides dict not threaded"}

    disagreements = params.get("disagreements") or []
    weight_adjustments = params.get("weight_adjustments") or {}

    # If agent returned weight adjustments, re-blend each affected scenario.
    reblended: dict = {}
    if weight_adjustments:
        for scen_name, new_weights in weight_adjustments.items():
            if scen_name not in ("bear", "base", "bull"):
                continue
            # Pull prior scenario result (if we stored it in run_overrides) or
            # recompute via run_scenario_valuation.
            # Simpler: recompute — tools are deterministic.
            fake_kwargs = dict(kwargs)
            valuation = _handle_run_scenario_valuation(
                {"scenario": scen_name}, **fake_kwargs,
            )
            # Re-blend with the new weights
            methods = {
                "dcf": valuation.get("dcf_price"),
                "forward_pe": valuation.get("forward_pe_price"),
                "peer": valuation.get("peer_price"),
            }
            new_blend = _blend_scenario_valuations(methods, weights=new_weights)
            reblended[scen_name] = {
                "old_blended": valuation.get("blended_price"),
                "new_blended": new_blend.get("blended_price"),
                "new_weights": new_blend.get("methods"),
            }

    # Record insights in run_overrides for the finalize_report to surface
    run_overrides["reconciliation_insights"] = [
        d.get("hypothesis") or d.get("recommendation") or str(d)
        for d in disagreements
        if isinstance(d, dict)
    ]

    return {
        "ok": True,
        "disagreements_recorded": len(disagreements),
        "reblended_scenarios": reblended,
        "next_step": (
            "Stage 6: call submit_valuation_scorecard, adversarial_challenge, "
            "bull_champion. Stage 7: call finalize_report with per_scenario_blended_prices, "
            "per_scenario_assumptions, scenario_probabilities."
        ),
    }


_register(
    name="reconcile_scenario_methods",
    description=(
        "STAGE 5 (Phase 7.5). Review per-scenario method prices from Stage 3/4. "
        "Identify material disagreements (>20% spread between lowest and highest "
        "method for a scenario), hypothesise why, and optionally adjust weights to "
        "re-blend. This is YOUR reconciliation step \u2014 don't blindly accept blended "
        "prices. Explain method disagreements; they're information."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "disagreements": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "scenario": {"type": "string", "enum": ["bear", "base", "bull"]},
                        "methods": {"type": "array", "items": {"type": "string"}},
                        "gap_pct": {"type": "number"},
                        "hypothesis": {"type": "string"},
                        "recommendation": {
                            "type": "string",
                            "enum": ["accept_as_is", "down_weight_method", "propose_override"],
                        },
                    },
                    "required": ["scenario", "hypothesis"],
                },
            },
            "weight_adjustments": {
                "type": "object",
                "properties": {
                    name: {"type": "object"}
                    for name in ("bear", "base", "bull")
                },
                "description": (
                    "Optional per-scenario weight overrides to re-blend. Each value "
                    "is a dict like {dcf: 0.15, peer: 0.55, forward_pe: 0.30}."
                ),
            },
        },
    },
    handler=_handle_reconcile_scenario_methods,
)


# ===========================================================================
# Tool 8: deep_comps
# ===========================================================================

def _handle_deep_comps(params: dict, **kwargs) -> dict:
    """Run comparable company analysis with optional custom peer set and regression."""
    symbol = kwargs.get("symbol", "UNKNOWN")

    from .comps_engine import (
        build_peer_group,
        compute_relative_value,
        cross_sectional_regression,
        implied_value_from_regression,
        fetch_comps,
    )
    from .forward_model import _extract_historical
    from ..db import get_engine

    conn = kwargs.get("conn")
    eng = kwargs.get("db_engine")
    owns_conn = False

    if conn is None:
        eng = eng or get_engine()
        conn = eng.connect()
        owns_conn = True

    try:
        # Custom peers override auto-selection
        custom_peers = params.get("custom_peers")
        max_peers = params.get("max_peers", 12)

        if custom_peers and len(custom_peers) > 0:
            peers = [p.upper().strip() for p in custom_peers[:20]]
        else:
            peers = build_peer_group(symbol, conn, max_peers=max_peers)

        if not peers:
            return {"error": f"No comparable peers found for {symbol}"}

        # Get subject multiples from cached comps or compute fresh
        cached = fetch_comps(symbol)
        subject_multiples = None
        if cached:
            subject_multiples = cached.get("subject_multiples")

        # If no cached data, try to compute basic multiples from company_facts
        if not subject_multiples:
            from sqlalchemy import text as sa_text
            # Get price
            price_row = conn.execute(sa_text(
                "SELECT close FROM market_price_daily "
                "WHERE symbol = :sym AND region = 'us' "
                "ORDER BY ts DESC LIMIT 1"
            ), {"sym": symbol}).fetchone()
            price = float(price_row[0]) if price_row else None
            if not price:
                return {"error": f"No price data for {symbol}"}

            # Minimal multiples from screen_results
            sr = conn.execute(sa_text(
                "SELECT market_cap FROM screen_results "
                "WHERE symbol = :sym ORDER BY run_ts DESC LIMIT 1"
            ), {"sym": symbol}).fetchone()
            subject_multiples = {"price": price, "market_cap": float(sr[0]) if sr and sr[0] else None}

        # Gather peer multiples
        from sqlalchemy import text as sa_text
        peer_data = []
        peer_multiples_list = []
        for peer in peers:
            row = conn.execute(sa_text(
                "SELECT market_cap, score_total FROM screen_results "
                "WHERE symbol = :sym ORDER BY run_ts DESC LIMIT 1"
            ), {"sym": peer}).fetchone()
            if not row:
                continue

            # Get peer price
            p_row = conn.execute(sa_text(
                "SELECT close FROM market_price_daily "
                "WHERE symbol = :sym AND region = 'us' "
                "ORDER BY ts DESC LIMIT 1"
            ), {"sym": peer}).fetchone()
            if not p_row:
                continue

            peer_price = float(p_row[0])
            peer_mcap = float(row[0]) if row[0] else None
            if not peer_mcap or peer_mcap <= 0:
                continue

            # Get growth and margin for regression (screen_universe may not exist)
            su_row = None
            try:
                with conn.begin_nested():
                    su_row = conn.execute(sa_text(
                        "SELECT rev_cagr_3y, ebitda_margin FROM screen_universe "
                        "WHERE symbol = :sym ORDER BY run_ts DESC LIMIT 1"
                    ), {"sym": peer}).fetchone()
            except Exception:
                pass

            # Build basic multiples from financial data
            hist = _extract_historical(peer, conn)
            if hist:
                ltm_rev = hist.get("ltm_revenue") or hist.get("revenue_ltm", 0)
                ltm_ebitda = hist.get("ltm_ebitda", 0)
                ltm_ni = hist.get("ltm_net_income", 0)
                ltm_fcf = hist.get("ltm_fcf", 0)
                shares = hist.get("shares_out", 0)
                ev = peer_mcap + hist.get("net_debt", 0)

                mult = {}
                if ltm_rev and ltm_rev > 0:
                    mult["ev_revenue"] = ev / ltm_rev
                if ltm_ebitda and ltm_ebitda > 0:
                    mult["ev_ebitda"] = ev / ltm_ebitda
                if ltm_ni and ltm_ni > 0 and shares and shares > 0:
                    mult["pe"] = peer_price / (ltm_ni / shares)
                if ltm_fcf and ltm_fcf > 0 and shares and shares > 0:
                    mult["p_fcf"] = peer_price / (ltm_fcf / shares)

                mult["market_cap"] = peer_mcap
                mult["ev"] = ev
                mult["symbol"] = peer
                peer_multiples_list.append(mult)

                # For regression
                peer_data.append({
                    "symbol": peer,
                    "ev_revenue": mult.get("ev_revenue"),
                    "rev_cagr_3y": float(su_row[0]) if su_row and su_row[0] else None,
                    "ebitda_margin": float(su_row[1]) if su_row and su_row[1] else None,
                    "ltm_revenue": ltm_rev,
                    "shares": shares,
                    "net_debt": hist.get("net_debt", 0),
                })

        if not peer_multiples_list:
            return {"error": f"No peer financial data available for {symbol}"}

        # Compute relative value
        rv = compute_relative_value(subject_multiples, peer_multiples_list)

        # Run regression if enough data
        regression_result = None
        implied_price = None
        reg_data = [d for d in peer_data if d.get("ev_revenue") and d.get("rev_cagr_3y") is not None and d.get("ebitda_margin") is not None]
        if len(reg_data) >= 4:
            regression_result = cross_sectional_regression(reg_data)
            if regression_result and regression_result.get("coefficients"):
                # Get subject growth + margin
                su_subj = None
                try:
                    with conn.begin_nested():
                        su_subj = conn.execute(sa_text(
                            "SELECT rev_cagr_3y, ebitda_margin FROM screen_universe "
                            "WHERE symbol = :sym ORDER BY run_ts DESC LIMIT 1"
                        ), {"sym": symbol}).fetchone()
                except Exception:
                    pass
                subj_hist = _extract_historical(symbol, conn)
                if su_subj and subj_hist:
                    subj_growth = float(su_subj[0]) if su_subj[0] else 0.05
                    subj_margin = float(su_subj[1]) if su_subj[1] else 0.15
                    subj_rev = subj_hist.get("ltm_revenue") or subj_hist.get("revenue_ltm", 0)
                    subj_shares = subj_hist.get("shares_out", 0)
                    subj_debt = subj_hist.get("net_debt", 0)
                    if subj_rev and subj_shares:
                        implied_price = implied_value_from_regression(
                            symbol=symbol,
                            coefficients=regression_result["coefficients"],
                            growth=subj_growth,
                            margin=subj_margin,
                            ltm_revenue=subj_rev,
                            shares=subj_shares,
                            net_debt=subj_debt,
                        )

        # Build result
        result = {
            "symbol": symbol,
            "peers_used": [m.get("symbol", "?") for m in peer_multiples_list],
            "peer_count": len(peer_multiples_list),
            "custom_peers_requested": custom_peers is not None,
            "relative_value": rv,
            "peer_multiples_summary": {
                m.get("symbol", "?"): {
                    k: round(v, 2) if isinstance(v, float) else v
                    for k, v in m.items()
                    if k in ("ev_revenue", "ev_ebitda", "pe", "p_fcf", "market_cap")
                }
                for m in peer_multiples_list[:max_peers]
            },
        }

        if regression_result:
            result["regression"] = {
                "r2": round(regression_result["r2"], 4),
                "data_points": len(reg_data),
                "implied_price": round(implied_price, 2) if implied_price else None,
            }

        # Valuation band
        prem = rv.get("composite_premium_pct")
        if prem is not None:
            if prem > 30:
                band = "very_rich"
            elif prem > 10:
                band = "rich"
            elif prem > -10:
                band = "fair"
            else:
                band = "cheap"
            result["valuation_band"] = band
            result["premium_pct"] = round(prem, 1)

        return result

    finally:
        if owns_conn:
            conn.close()


_register(
    name="deep_comps",
    description=(
        "Run comparable company analysis. Finds peer companies in the same sector and "
        "market cap range, computes relative multiples (EV/Revenue, EV/EBITDA, P/E, P/FCF), "
        "and runs a cross-sectional regression (log EV/Rev vs growth + margins) to derive "
        "an implied price. You can provide custom_peers to override automatic peer selection."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "custom_peers": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional custom peer symbols (e.g., ['MSFT', 'GOOGL', 'AMZN']). If omitted, peers are auto-selected by sector + market cap.",
            },
            "max_peers": {
                "type": "integer",
                "description": "Max peers to include (default 12)",
            },
        },
        "required": [],
    },
    handler=_handle_deep_comps,
)


# ===========================================================================
# ===========================================================================
# Tool 8b: verify_consensus (Phase GG3 — citation grounding)
# ===========================================================================

def _handle_verify_consensus(params: dict, **kwargs) -> dict:
    """
    Return the row's stored sell-side consensus values so the agent can
    cite them verbatim and avoid stale-prior drift. Mirrors the briefing's
    PT line and the scorecard's `consensus_reminder` payload.
    """
    symbol = kwargs.get("symbol")
    if not symbol:
        return {"error": "symbol not threaded into tool kwargs"}
    try:
        from .consensus_engine import fetch_consensus_signals
        sig = fetch_consensus_signals(symbol) or {}
    except Exception as e:
        return {"error": f"fetch_consensus_signals failed: {e}"}
    pt_mean = sig.get("sell_side_pt_mean")
    if not pt_mean or float(pt_mean) <= 0:
        return {
            "error": "no stored sell-side consensus for this symbol",
            "instruction": (
                "Stored consensus is unavailable; you may compute your own "
                "target using consensus EPS x sector multiple. Do NOT cite "
                "an analyst-labeled $ figure when none is stored."
            ),
        }
    return {
        "sell_side_pt_mean": pt_mean,
        "sell_side_pt_low": sig.get("sell_side_pt_low"),
        "sell_side_pt_high": sig.get("sell_side_pt_high"),
        "num_analysts": sig.get("num_analysts"),
        "as_of": str(sig.get("ratings_fetched_at", ""))[:10] or None,
        "instruction": (
            "These are the row's stored sell-side targets. Cite them VERBATIM "
            "in any prose that references consensus / sell-side / analyst "
            "targets. The citation reconciler rejects values >5% off."
        ),
    }


_register(
    name="verify_consensus",
    description=(
        "Return the stored sell-side consensus values for THIS symbol "
        "(mean, low, high, num_analysts, as-of date). Call this tool BEFORE "
        "citing any sell-side / consensus / analyst target $-figure in your "
        "finalize_report prose. Returns the same data shown in the briefing "
        "PT line + scorecard reminder; cite verbatim to avoid stale-prior "
        "drift. Returns an error if no consensus is stored — in that case "
        "do not cite an analyst-labeled $ figure."
    ),
    input_schema={"type": "object", "properties": {}, "required": []},
    handler=_handle_verify_consensus,
)


# ===========================================================================
# Tool 9: submit_valuation_scorecard (PRE-FINALIZE GATE)
# ===========================================================================

def _handle_submit_valuation_scorecard(params: dict, **kwargs) -> dict:
    """
    Score 6 valuation dimensions, count votes, return suggested view + rank range.
    The LLM's finalize_report should match unless explicitly overridden with reasoning.

    **Optionality** (6th dimension, added 2026-04-18) captures forward-looking
    upside the other five dimensions miss. It's the symmetric counterpart to
    the `risk` dimension — risk measures downside tail; optionality measures
    upside tail. Without it, secular-tailwind names (AI compute, GLP-1 winners,
    platform-economy consolidators) get stuck at NEUTRAL because valuation +
    quality + momentum + consensus reflect today and risk is bear-framed.
    """
    dimensions = ["valuation", "quality", "momentum", "consensus", "risk", "optionality"]
    scores = {}
    for dim in dimensions:
        val = params.get(dim, "NEUTRAL")
        if val not in ("POSITIVE", "NEUTRAL", "NEGATIVE"):
            val = "NEUTRAL"
        scores[dim] = val

    positive_count = sum(1 for v in scores.values() if v == "POSITIVE")
    negative_count = sum(1 for v in scores.values() if v == "NEGATIVE")
    neutral_count = sum(1 for v in scores.values() if v == "NEUTRAL")

    # 6-dimension vote thresholds. Proportionally scaled from the old
    # 5-dim logic (3/5=60% majority → 4/6=67%; 2/5+0NEG soft-positive
    # → 3/6+≤1NEG soft-positive).
    if positive_count >= 4:
        suggested_view = "POSITIVE"
        rank_low, rank_high = 70, 90
    elif positive_count >= 3 and negative_count <= 1:
        suggested_view = "POSITIVE"
        rank_low, rank_high = 60, 80
    elif negative_count >= 4:
        suggested_view = "NEGATIVE"
        rank_low, rank_high = 10, 30
    elif negative_count >= 3 and positive_count <= 1:
        suggested_view = "NEGATIVE"
        rank_low, rank_high = 20, 40
    else:
        suggested_view = "NEUTRAL"
        rank_low, rank_high = 35, 65

    # Stash the suggested rank range so finalize_report can propagate a
    # view-consistent valuation_rank onto the persisted verdict. The agent
    # rarely sets valuation_rank itself and `view` is server-derived, so
    # without this the field shipped NULL on nearly every row. Only used by
    # _resolve_valuation_rank when the scorecard's suggested_view ends up
    # matching the (independently derived) finalize view.
    _ro = kwargs.get("run_overrides")
    if isinstance(_ro, dict):
        _ro["_scorecard_rank_low"] = rank_low
        _ro["_scorecard_rank_high"] = rank_high
        _ro["_scorecard_suggested_view"] = suggested_view
        # Also stash the votes themselves so finalize can PERSIST the scorecard
        # alongside the view it derived. Until now the suggestion lived only in
        # this in-memory dict and was read by `_resolve_valuation_rank` — the
        # 6-dimension `scores` were never written anywhere, so no
        # (suggested, derived) pair existed and the question "does the scorecard
        # gate actually agree with the probability-weighted view?" was
        # unanswerable from the data.
        _ro["_scorecard_scores"] = dict(scores)
        _ro["_scorecard_counts"] = {
            "positive": positive_count, "neutral": neutral_count,
            "negative": negative_count,
        }

    # Conviction guidance (scaled for 6 dimensions).
    if positive_count >= 5 or negative_count >= 5:
        conviction_guidance = "High conviction (75-90) — near-unanimous across dimensions"
    elif positive_count >= 4 or negative_count >= 4:
        conviction_guidance = "Moderate-high conviction (60-75) — strong majority"
    elif positive_count == negative_count and positive_count >= 2:
        conviction_guidance = "Low conviction (35-50) — conflicting signals"
    else:
        conviction_guidance = "Moderate conviction (50-65) — mixed signals"

    # Phase 2 (evidence independence) — advisory 7th dimension. NOT counted in
    # the 6-dim vote (keeps the validated suggested_view calibration intact);
    # instead it caps conviction. A thesis that rests mostly on the company's
    # own disclosures (LOW independence → score NEGATIVE) should not carry high
    # conviction regardless of how the other dimensions vote.
    ev_indep = params.get("evidence_independence", "NEUTRAL")
    if ev_indep not in ("POSITIVE", "NEUTRAL", "NEGATIVE"):
        ev_indep = "NEUTRAL"
    scores["evidence_independence"] = ev_indep
    if ev_indep == "NEGATIVE":
        conviction_guidance = (
            "CAP conviction <= 55 — thesis rests largely on company-reported "
            "evidence (low independence). Seek independent confirmation before "
            "high conviction. " + conviction_guidance
        )

    evidence = params.get("evidence", {})

    # Phase GG3 — pre-finalize consensus reminder. The scorecard is the
    # last mandatory tool before finalize_report, so its response is the
    # freshest context the agent reads when composing prose. Re-surface
    # the row's stored sell-side values here to counter attention decay
    # over the 8-12 iteration loop. Mitigates the MSFT-class drift where
    # the agent's training-data prior (Jan 2026 cutoff) overrode the
    # briefing's stored values (fetched ~30 days ago, post-cutoff).
    consensus_reminder = None
    symbol = kwargs.get("symbol")
    if symbol:
        try:
            from .consensus_engine import fetch_consensus_signals
            sig = fetch_consensus_signals(symbol) or {}
            pt_mean = sig.get("sell_side_pt_mean")
            if pt_mean and float(pt_mean) > 0:
                consensus_reminder = {
                    "sell_side_pt_mean": pt_mean,
                    "sell_side_pt_low": sig.get("sell_side_pt_low"),
                    "sell_side_pt_high": sig.get("sell_side_pt_high"),
                    "num_analysts": sig.get("num_analysts"),
                    "as_of": str(sig.get("ratings_fetched_at", ""))[:10] or None,
                    "instruction": (
                        "REMINDER before finalize_report: if your prose "
                        "(thesis / why_now / variant_perception) references "
                        "consensus / sell-side / analyst targets, cite these "
                        "stored values VERBATIM. The citation reconciler will "
                        "reject prose-cited dollar figures that don't match "
                        "stored within 5%. You may also call `verify_consensus` "
                        "for the same data (this reminder + that tool return "
                        "identical content)."
                    ),
                }
        except Exception:
            pass

    response = {
        "scorecard": scores,
        "vote_summary": f"{positive_count} POSITIVE, {neutral_count} NEUTRAL, {negative_count} NEGATIVE",
        "suggested_view": suggested_view,
        "suggested_rank_range": f"{rank_low}-{rank_high}",
        "conviction_guidance": conviction_guidance,
        "instruction": (
            f"Scorecard recorded ({positive_count} POSITIVE, {neutral_count} "
            f"NEUTRAL, {negative_count} NEGATIVE). Your finalize_report view "
            f"SHOULD be {suggested_view} (rank {rank_low}-{rank_high}). If you "
            f"disagree, you MUST state why in your thesis. Do NOT default to "
            f"NEUTRAL when the scorecard says {suggested_view}.\n\n"
            f"NEXT REQUIRED: construct `narrative_sensitivity_drivers` "
            f"(4-8 BUSINESS-SPECIFIC drivers per the Stage 6 example pattern; "
            f"both upside AND downside required) and pass them as a parameter "
            f"to finalize_report. Do NOT call finalize_report without them — "
            f"the schema rejects empty / generic / one-direction lists. "
            f"Pull from optionality.evidence, filing_risk_factors / "
            f"filing_opportunities, and per_scenario_assumptions deltas."
        ),
        "evidence_summary": evidence,
    }
    if consensus_reminder:
        response["consensus_reminder"] = consensus_reminder
    return response


_register(
    name="submit_valuation_scorecard",
    description=(
        "REQUIRED before finalize_report. Score 6 dimensions of the investment case "
        "(valuation, quality, momentum, consensus, risk, optionality). The handler "
        "tallies votes and returns a suggested view + rank range. Optionality captures "
        "forward-looking upside the other 5 miss; risk captures downside. "
        "Your finalize_report view should match unless you have a specific reason to override."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "valuation": {
                "type": "string",
                "enum": ["POSITIVE", "NEUTRAL", "NEGATIVE"],
                "description": (
                    "Is the stock attractively valued? POSITIVE = blended target >10% above price, "
                    "NEGATIVE = target >10% below price, NEUTRAL = within ±10%"
                ),
            },
            "quality": {
                "type": "string",
                "enum": ["POSITIVE", "NEUTRAL", "NEGATIVE"],
                "description": (
                    "Business quality signals. POSITIVE = Piotroski >=6 AND no Beneish flag AND ROE >12%, "
                    "NEGATIVE = Piotroski <=3 OR Beneish manipulation risk, NEUTRAL = mixed"
                ),
            },
            "momentum": {
                "type": "string",
                "enum": ["POSITIVE", "NEUTRAL", "NEGATIVE"],
                "description": (
                    "Price and earnings momentum. POSITIVE = positive momentum on 2+ timeframes OR "
                    "golden cross, NEGATIVE = death cross OR negative on 2+ timeframes, NEUTRAL = mixed"
                ),
            },
            "consensus": {
                "type": "string",
                "enum": ["POSITIVE", "NEUTRAL", "NEGATIVE"],
                "description": (
                    "Sell-side and insider consensus. POSITIVE = majority Buy + insider buying, "
                    "NEGATIVE = majority Sell + insider selling, NEUTRAL = mixed or Hold"
                ),
            },
            "risk": {
                "type": "string",
                "enum": ["POSITIVE", "NEUTRAL", "NEGATIVE"],
                "description": (
                    "Risk assessment (downside tail). POSITIVE = low leverage, stable cash flows, low beta, "
                    "NEGATIVE = high leverage, negative FCF, high beta, "
                    "NEUTRAL = normal risk profile for sector"
                ),
            },
            "optionality": {
                "type": "string",
                "enum": ["POSITIVE", "NEUTRAL", "NEGATIVE"],
                "description": (
                    "Forward-looking upside tail. POSITIVE if ANY of: "
                    "(a) filing_opportunities.disruption_winner=true AND >=1 HIGH-severity opportunity, "
                    "(b) >=2 HIGH-severity items across technology_opportunity / market_expansion / "
                    "demand_tailwind / competitive_advantage, "
                    "(c) transcript secular_narrative includes long_term TAM claim with supporting quote, "
                    "(d) forward_guidance revenue_direction=raised AND margin_direction in (raised, maintained). "
                    "NEGATIVE if filing_risk_factors.disruption_flag=true OR >=2 HIGH-severity "
                    "technology_risk items. NEUTRAL when absent. "
                    "Symmetric counterpart to `risk` — without this, secular-tailwind winners get "
                    "stuck at NEUTRAL."
                ),
            },
            "evidence_independence": {
                "type": "string",
                "enum": ["POSITIVE", "NEUTRAL", "NEGATIVE"],
                "description": (
                    "How INDEPENDENT is the evidence behind your thesis? (advisory — "
                    "does NOT change the suggested view, but caps conviction when low). "
                    "POSITIVE = thesis confirmed by multiple independent / market-derived "
                    "sources (sell-side, options/short/insider/13F positioning, news, peer "
                    "cross-read, price action) beyond the company's own disclosures. "
                    "NEGATIVE = thesis rests mainly on management's guidance / MD&A / "
                    "transcripts / filing sentiment (company-reported) with little "
                    "independent confirmation — see the EVIDENCE PROVENANCE LEDGER's "
                    "independence ratio. NEUTRAL = mixed."
                ),
            },
            "evidence": {
                "type": "object",
                "description": "Key evidence supporting each dimension score (1-2 sentences per dimension)",
            },
        },
        "required": ["valuation", "quality", "momentum", "consensus", "risk", "optionality"],
    },
    handler=_handle_submit_valuation_scorecard,
)


# ===========================================================================
# Tool 9b: submit_narrative_sensitivity (Phase L1 — narrative driver tornado)
# ===========================================================================

# Categorical → $ conversion table for risk_factors / opportunities entries
# whose magnitude_band is LARGE/MEDIUM/SMALL × probability_band HIGH/MED/LOW.
# Used as a guideline only — the LA can override per-driver based on context.
_MAGNITUDE_BAND_PCT_OF_PRICE: dict = {
    "large": 0.10,
    "medium": 0.05,
    "small": 0.02,
}
_PROBABILITY_BAND_WEIGHT: dict = {
    "high": 0.7,
    "medium": 0.4,
    "low": 0.15,
}

# Generic single-word names that should NOT pass validation. The LA must
# articulate WHAT moves (segment, product, time horizon) — not just the
# DCF input variable. Keeps the chart readable as a sell-side note.
_GENERIC_NAME_REJECTLIST: set = {
    "growth", "margin", "wacc", "risk", "opportunity", "cost",
    "demand", "supply", "competition", "regulation", "macro",
    "fx", "interest", "inflation", "tariff", "tax",
}


# 2026-05-16 (Phase I1) — quality_narrative validator. The schema
# marks the field REQUIRED with a prose specification ("4-6 sentences,
# cite numbers, no tone words"), but schema enforcement only checks
# string presence. Soft-validate the actual content here so the
# reconciler can return an actionable error instead of accepting
# tone-laden or too-short narratives.
_QN_TONE_WORDS: set = {
    "compelling", "concerning", "strong", "weak", "attractive",
    "robust", "remarkable", "impressive", "troubling", "exceptional",
    "stellar", "lackluster", "disappointing", "outstanding",
    "worrisome", "encouraging", "alarming", "promising",
}
# Match $ amounts (with B/M/K suffix), percentages, multiples (1.5x),
# bps, integer/decimal counts with comma grouping. Counts ≥ 3 = "well
# anchored in concrete numbers."
_QN_NUMERIC_RE = re.compile(
    r"\$\s*[\d,]+(?:\.\d+)?\s*[BMKbmk]?\b"     # dollar amounts
    r"|\d+(?:\.\d+)?\s*%"                         # percentages
    r"|\d+(?:\.\d+)?\s*x\b"                       # multiples
    r"|\d+\s*bps"                                  # basis points
    r"|\b\d{1,3}(?:,\d{3})+\b"                    # comma-grouped
)


def _validate_quality_narrative(text) -> str | None:
    """Soft validation for the LA's `quality_narrative` field. Returns
    an error string when invalid, None when OK. Rules:
      - Length ≥ 200 chars (4-6 sentences worth of citations).
      - No tone words from `_QN_TONE_WORDS` (those belong in `thesis` /
        `variant_perception`; quality_narrative is factual synthesis).
      - At least 3 concrete numeric citations.
    """
    if not text or not isinstance(text, str):
        return "field is missing or empty"
    trimmed = text.strip()
    if len(trimmed) < 200:
        return (
            f"too short ({len(trimmed)} chars) — must be 4-6 sentences "
            "with concrete citations, target ≥200 chars"
        )
    lower = trimmed.lower()
    found_tones = sorted(w for w in _QN_TONE_WORDS if w in lower)
    if found_tones:
        return (
            f"contains tone words {found_tones}; restate as factual "
            "(opinion lives in `thesis` and `variant_perception`)"
        )
    numeric_hits = len(_QN_NUMERIC_RE.findall(trimmed))
    if numeric_hits < 3:
        return (
            f"only {numeric_hits} concrete numeric citation(s); must "
            "cite ≥3 (deltas, margins, dollar amounts, percentages)"
        )
    return None


# The model inputs a narrative driver can act through. Mirrors
# `narrative_sensitivity._VALID_INPUTS` and the `maps_to` enum on
# finalize_report — the three must agree or an agent-authored driver
# validates in one surface and fails in another.
_NARRATIVE_MODEL_INPUTS = ("base_growth", "margin_y5", "terminal_growth",
                           "exit_multiple", "wacc")


def _attach_inferred_maps_to(drivers: list | None) -> list:
    """Give machine-built drivers a model input so they can be measured.

    Only for the seed and frame-synthesis paths. The agent is held to
    supplying `maps_to` itself — that judgement is the point of asking it.
    But seed candidates are extracted from filings and frame synthesis is
    deterministic, so neither can state one, and without it the validator
    would reject the fallback and drop a verdict that was already paid for.

    The inference is labelled `maps_to_source: "inferred"` downstream, so a
    reader can tell it from an analyst's own mapping.

    A machine driver that cannot be mapped is KEPT, without one. It publishes
    as "unmeasured", which is what it is — the name is still real, it came out
    of the filing, and deleting it would hide a driver rather than decline to
    price it. On the real NVDA seed list one of eight ("CUDA Ecosystem Moat")
    maps to nothing; the other seven measure fine. Callers on the machine
    paths pass `allow_unmapped=True` to the validator so one such entry cannot
    reject a batch and cost a verdict that has already been paid for.
    """
    out, unmapped = [], []
    for d in (drivers or []):
        if not isinstance(d, dict):
            continue
        d = dict(d)
        if (d.get("maps_to") or "").strip().lower() not in _NARRATIVE_MODEL_INPUTS:
            try:
                from .narrative_sensitivity import infer_maps_to
                guess = infer_maps_to(d.get("name"), d.get("mechanism"))
            except Exception:
                guess = None
            if guess:
                d["maps_to"] = guess
            else:
                d.pop("maps_to", None)
                unmapped.append(d.get("name"))
        out.append(d)
    if unmapped:
        log.info("narrative drivers: %d machine-built driver(s) map to no "
                 "model input and will publish unmeasured: %s",
                 len(unmapped), unmapped)
    return out


def _validate_narrative_drivers(
    drivers: list,
    allow_unmapped: bool = False,
) -> tuple[list | None, str | None]:
    """Shared validation for narrative_sensitivity drivers.

    Used by both the standalone `submit_narrative_sensitivity` tool (chat
    + LA Stage 6b) and the required `narrative_sensitivity_drivers` param
    on `finalize_report` (Phase L2 enforcement). Keeping a single
    implementation guarantees the two surfaces stay in sync.

    Returns (cleaned_drivers, None) on success, (None, error_msg) on
    failure. Rules: 4-8 drivers, >=2-word business-specific names,
    mechanism >=20 chars, `maps_to` in the model's input set, both upside
    AND downside, source enum, dedupe by lowercased name.

    `magnitude_dollar` used to be REQUIRED here and the agent invented it —
    typically by multiplying price by a categorical band (LARGE = 10% x
    HIGH = 0.7), which is why five of eight drivers came back carrying the
    same figure: it tracked the share price, not the business. It is now
    OPTIONAL and never authoritative. The agent's job is judgement — which
    driver matters and which model input it acts through — and the engine
    measures the magnitude by shocking that input through the DCF. Anything
    the agent does send is kept as `magnitude_dollar_asserted` so the two
    can be compared, and `attach_measured_impact` fills the real
    `magnitude_dollar` from the tornado.

    Ordering moves downstream to `rank_by_measured_impact` for the same
    reason: at validation time no magnitude has been measured yet.
    """
    if not isinstance(drivers, list):
        return None, "drivers must be a list of objects"

    if len(drivers) < 4 or len(drivers) > 8:
        return None, (
            f"Need 4-8 narrative drivers; got {len(drivers)}. Pull from "
            f"optionality.evidence, filing_risk_factors / "
            f"filing_opportunities, and per_scenario_assumptions deltas. "
            f"For each one give `maps_to` — the model input it acts "
            f"through — and the engine measures the magnitude. Do not "
            f"estimate a dollar impact yourself."
        )

    cleaned: list[dict] = []
    seen_names: set = set()
    for i, d in enumerate(drivers):
        if not isinstance(d, dict):
            return None, f"drivers[{i}] is not an object"
        name = (d.get("name") or "").strip()
        if not name:
            return None, f"drivers[{i}].name is empty"
        # Reject generic single-word names
        words = name.lower().split()
        if (
            len(words) < 2
            and words[0] in _GENERIC_NAME_REJECTLIST
        ):
            return None, (
                f"drivers[{i}].name='{name}' is too generic. Use "
                f"business-specific names (e.g. 'Datacenter rev growth FY27', "
                f"'Blackwell ASP discount', 'AI capex deceleration risk') "
                f"not single words like 'Growth' / 'Margin' / 'WACC'."
            )
        # Dedup
        nkey = name.lower()
        if nkey in seen_names:
            return None, (
                f"drivers[{i}] '{name}' duplicates an earlier driver. "
                f"Each driver name must be unique."
            )
        seen_names.add(nkey)

        mech = (d.get("mechanism") or "").strip()
        if len(mech) < 20:
            return None, (
                f"drivers[{i}].mechanism too short (need >=20 chars). "
                f"Explain WHAT changes if this driver moves."
            )
        maps_to = (d.get("maps_to") or "").strip().lower()
        if maps_to not in _NARRATIVE_MODEL_INPUTS and allow_unmapped:
            # Machine-built path: keep the driver, publish it unmeasured.
            maps_to = None
        elif maps_to not in _NARRATIVE_MODEL_INPUTS:
            return None, (
                f"drivers[{i}].maps_to={d.get('maps_to')!r} is not a model "
                f"input. Use one of {', '.join(_NARRATIVE_MODEL_INPUTS)} — "
                f"this is what lets the engine measure the driver instead of "
                f"you estimating a dollar figure."
            )
        direction = (d.get("direction") or "").lower()
        if direction not in ("up", "down"):
            return None, f"drivers[{i}].direction must be 'up' or 'down'"

        # Optional and never authoritative — see the docstring.
        mag_asserted = None
        try:
            mag_asserted = round(float(d.get("magnitude_dollar")), 2)
        except (TypeError, ValueError):
            pass
        if mag_asserted is not None and (
            (direction == "up" and mag_asserted < 0)
            or (direction == "down" and mag_asserted > 0)
        ):
            return None, (
                f"drivers[{i}] direction='{direction}' contradicts "
                f"magnitude_dollar={mag_asserted}. Drop the figure or fix "
                f"the sign — the engine measures the magnitude either way."
            )
        source = (d.get("source") or "").lower()
        # Phase 6 — extended source enum to cover top-down drivers.
        if source not in ("optionality", "risk_factor", "opportunity",
                          "scenario_delta", "macro", "industry_outlook",
                          "theme_cascade"):
            source = "scenario_delta"  # safe default rather than reject

        # Numeric probability (0–1) drives the EV "your view" overlay. Backfill
        # from the categorical band when omitted, so legacy/omitted drivers always
        # carry a value. Non-fatal — always present on output.
        from .driver_ev import band_to_prob, coerce_prob
        band = (d.get("probability_band") or "").lower() or None
        prob = coerce_prob(d.get("probability"))
        if prob is None:
            prob = band_to_prob(band)

        entry = {
            "name": name,
            "mechanism": mech,
            "maps_to": maps_to or None,
            "direction": direction,
            "source": source,
            "probability_band": band,
            "probability": round(prob, 3),
            "evidence": (d.get("evidence") or "").strip() or None,
        }
        if mag_asserted is not None:
            entry["magnitude_dollar_asserted"] = mag_asserted
        cleaned.append(entry)

    # Mix check: at least one upside + one downside
    n_up = sum(1 for d in cleaned if d["direction"] == "up")
    n_down = sum(1 for d in cleaned if d["direction"] == "down")
    if n_up == 0:
        return None, (
            "All drivers are downside. Surface at least one upside driver "
            "(optionality, opportunity, or upside scenario delta)."
        )
    if n_down == 0:
        return None, (
            "All drivers are upside. Surface at least one downside driver "
            "(risk_factor, downside scenario delta, or macro headwind)."
        )

    # No sort here: nothing has been measured yet. `rank_by_measured_impact`
    # orders these once the tornado spans are attached.
    return cleaned, None


def _handle_submit_narrative_sensitivity(params: dict, **kwargs) -> dict:
    """
    Phase L1 — capture business-specific named drivers with $ price impacts
    for the Narrative Sensitivity chart on the Valuation tab.

    Distinct from `run_tornado_analysis` (which shocks DCF inputs ±10%):
    this tool emits drivers in the language of the investment thesis —
    "Datacenter rev growth FY27", "Blackwell ASP discount", "AI capex
    deceleration risk" — each with a signed dollar impact and a source.

    Validation delegated to `_validate_narrative_drivers` so the same
    rules apply when the LA passes drivers via finalize_report (Phase L2).
    """
    run_overrides = kwargs.get("run_overrides")
    if run_overrides is None or not isinstance(run_overrides, dict):
        return {
            "error": (
                "run_overrides dict not threaded; narrative sensitivity "
                "requires L2 plumbing (same path as understand_symbol)."
            )
        }

    drivers = params.get("drivers") or []
    cleaned, err = _validate_narrative_drivers(drivers)
    if err:
        return {"error": err}

    run_overrides["narrative_sensitivity"] = cleaned

    n_up = sum(1 for d in cleaned if d["direction"] == "up")
    n_down = sum(1 for d in cleaned if d["direction"] == "down")
    # Report which inputs were claimed rather than a "top driver" by dollar:
    # no magnitude has been measured at this point, and ranking them here is
    # what produced the old invented ordering.
    inputs: dict[str, int] = {}
    for d in cleaned:
        inputs[d["maps_to"]] = inputs.get(d["maps_to"], 0) + 1
    shared = {k: v for k, v in inputs.items() if v > 1}
    return {
        "ok": True,
        "drivers_recorded": len(cleaned),
        "n_upside": n_up,
        "n_downside": n_down,
        "inputs_claimed": inputs,
        "shared_inputs": shared or None,
        "instruction": (
            "Narrative sensitivity recorded; the engine will measure each "
            "driver through its model input. Do NOT resend these on "
            "finalize_report — finalize reads this record."
            + (
                f" Note: {sorted(shared)} each carry more than one driver, so "
                "those drivers will share one measured sensitivity and be "
                "reported as non-additive. Re-submit with distinct inputs if "
                "the business genuinely separates them."
                if shared else ""
            )
        ),
    }


_register(
    name="submit_narrative_sensitivity",
    description=(
        "REQUIRED before finalize_report (after submit_valuation_scorecard). "
        "Name the 4-8 BUSINESS-SPECIFIC drivers that actually move this "
        "company's value, and for each say which model input it acts "
        "through (`maps_to`). You supply the judgement; the engine measures "
        "the magnitude by shocking that input through the DCF, so do NOT "
        "estimate a dollar figure. "
        "Each driver name must read like a sell-side analyst note — "
        "'Datacenter rev growth FY27', 'Blackwell ASP discount', "
        "'AI capex deceleration risk', 'Software attach rate' — NOT generic "
        "single words like 'Growth' or 'Margin'. "
        "Sources to pull from: "
        "(a) optionality.evidence; "
        "(b) filing_risk_factors / filing_opportunities; "
        "(c) per_scenario_assumptions deltas — bear-to-bull spread on growth, "
        "margin, etc. Required: at least one upside AND one downside driver. "
        "Drivers that share a `maps_to` share one measured sensitivity and "
        "are reported as non-additive, so prefer distinct inputs where the "
        "business genuinely differs."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "drivers": {
                "type": "array",
                "minItems": 4,
                "maxItems": 8,
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": (
                                "Business-specific driver name (>=2 words). "
                                "Examples: 'Datacenter rev growth FY27', "
                                "'Gross margin (75% vs 72%)', 'Blackwell ASP discount', "
                                "'AI capex deceleration risk', 'Software attach rate'."
                            ),
                        },
                        "mechanism": {
                            "type": "string",
                            "description": (
                                "1-2 sentences explaining WHAT changes if this driver "
                                "moves and WHY that drives the dollar impact. >=20 chars."
                            ),
                        },
                        "maps_to": {
                            "type": "string",
                            "enum": ["base_growth", "margin_y5", "terminal_growth",
                                     "exit_multiple", "wacc"],
                            "description": (
                                "The model input this driver acts through. The "
                                "engine attaches the tornado's measured impact "
                                "for it, so the number a reader sees is one the "
                                "model produced rather than one you estimated."
                            ),
                        },
                        "direction": {
                            "type": "string",
                            "enum": ["up", "down"],
                        },
                        "source": {
                            "type": "string",
                            "enum": ["optionality", "risk_factor", "opportunity",
                                     "scenario_delta", "macro"],
                        },
                        "probability": {
                            "type": "number",
                            "description": (
                                "Likelihood this driver plays out, 0-1. The base "
                                "case implicitly assumes this; users can re-set it "
                                "to reprice the delta x magnitude. Falls back to "
                                "the band if omitted (low~0.2/med~0.5/high~0.8)."
                            ),
                        },
                        "probability_band": {
                            "type": "string",
                            "enum": ["low", "medium", "high"],
                            "description": "Optional. From filing_* arrays.",
                        },
                        "evidence": {
                            "type": "string",
                            "description": (
                                "Optional. Peer analog, filing citation, or "
                                "scenario assumption reference."
                            ),
                        },
                    },
                    "required": ["name", "mechanism", "maps_to",
                                 "direction", "source"],
                },
            },
        },
        "required": ["drivers"],
    },
    handler=_handle_submit_narrative_sensitivity,
)


# ===========================================================================
# Tool 10: finalize_report (TERMINAL)
# ===========================================================================

# ---------------------------------------------------------------------------
# View derivation + verdict reconciliation (Phase 7.2, flag: LA_RECONCILE_VERDICT)
# ---------------------------------------------------------------------------
#
# Rationale: the Lead Analyst was shipping self-contradictory verdicts — e.g.
# UBER view=NEGATIVE with a +50% DCF-base-case upside. Root cause: `view` and
# `target_base` were independent agent parameters with no cross-check. The
# scorecard could vote NEGATIVE on 5 non-valuation dimensions and drag the
# headline view the opposite direction from the DCF.
#
# Fix: `view` is no longer agent-chosen. It is DERIVED from `expected_price`
# (probability-weighted bull/base/bear) vs `current_price`. The agent must
# submit scenario_probabilities + expected_price; the handler derives the
# view and rejects verdicts where prob-math doesn't check out. Headwinds the
# agent can't express through DCF scenarios / WACC / probabilities become
# `caveats` — displayed as "risks to watch", not view-flippers.
#
# Flag-gated so the old behavior is preserved until measurements confirm the
# fix works. Default off; legacy runs continue to operate with agent-chosen
# views until the flag flips in Fly.


def _reconcile_enabled() -> bool:
    """Gate for the view-derivation + reconciliation path."""
    return _flag("LA_RECONCILE_VERDICT")


# Threshold (matches the existing prompt rule in lead_analyst.py:142-157).
# Symmetric around current price; stocks with expected_price within ±10% are
# NEUTRAL. Used only by _derive_view.
_VIEW_BAND_PCT: float = 0.10


def _build_canonical_thesis(
    view: str,
    expected_price: float | None,
    current_price: float | None,
    target_low: float | None,
    target_base: float | None,
    target_high: float | None,
    probs: dict | None,
    per_scenario_assumptions: dict | None = None,
    primary_method: str | None = None,
    valuation_range: dict | None = None,
) -> str:
    """Phase 7.10a — deterministic thesis sentence consistent with the
    reconciler's derived view + the scenario math. Used when the agent's
    free-form thesis conflicts with derived view (the UI's stale-view
    banner only mitigates; this fix prevents the mismatch entirely by
    rewriting the thesis with a template-driven statement that's
    consistent by construction).

    Shape:
      "[VIEW] - probability-weighted expected $X ([+/-]Y%) implies
       [attractively valued | fairly valued | overvalued]. Bull $H (p%):
       [catalyst]. Base $B (p%): [catalyst]. Bear $L (p%): [catalyst]."
    """
    ep = expected_price if isinstance(expected_price, (int, float)) else None
    cp = current_price if isinstance(current_price, (int, float)) else None
    tl = target_low if isinstance(target_low, (int, float)) else None
    tb = target_base if isinstance(target_base, (int, float)) else None
    th = target_high if isinstance(target_high, (int, float)) else None
    probs = probs or {}

    # Derived upside-to-EP
    pct_str = ""
    if ep is not None and cp and cp > 0:
        pct = (ep - cp) / cp * 100
        pct_str = f" ({pct:+.1f}% vs ${cp:.2f})"

    view_phrase = {
        "POSITIVE": "attractively valued relative to fundamentals",
        "NEUTRAL": "approximately fairly valued",
        "NEGATIVE": "overvalued relative to fundamentals",
    }.get((view or "NEUTRAL").upper(), "fairly valued")

    headline = view.upper() if view else "NEUTRAL"

    # Lead with the base case from the named method. This used to open on the
    # probability-weighted expected price, which is a weighted average across
    # scenarios of a number that was itself a weighted blend of methods. Once
    # the triad was re-anchored to a single method the sentence also became
    # WRONG, not merely old: it printed the DCF's own base case under the
    # words "our probability-weighted expected price".
    _METHOD_PROSE = {
        "dcf": "discounted cash flow", "forward_pe": "forward P/E",
        "peer": "peer multiples", "peg": "growth-adjusted P/E",
        "reverse_dcf": "reverse DCF",
    }
    base_pct = ""
    if tb is not None and cp and cp > 0:
        base_pct = f" ({(tb - cp) / cp * 100:+.1f}% vs ${cp:.2f})"

    if tb is not None and primary_method:
        method_name = _METHOD_PROSE.get(primary_method, primary_method)
        lead = (
            f"{headline} — our {method_name} values it at ${tb:.2f}{base_pct}, "
            f"which indicates {view_phrase}."
        )
    elif tb is not None:
        lead = f"{headline} — our base case of ${tb:.2f}{base_pct} indicates {view_phrase}."
    elif ep is not None:
        # Legacy rows: no single-method triad to name.
        lead = (
            f"{headline} — our probability-weighted expected price of "
            f"${ep:.2f}{pct_str} indicates {view_phrase}."
        )
    else:
        lead = f"{headline} — {view_phrase}."

    # Where the methods disagree, that gap is the finding — so the fallback
    # prose says it rather than presenting one figure as settled.
    vr = valuation_range if isinstance(valuation_range, dict) else {}
    lo, hi = vr.get("low"), vr.get("high")
    if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and hi > lo:
        lo_m = _METHOD_PROSE.get(vr.get("low_method"), vr.get("low_method") or "one method")
        hi_m = _METHOD_PROSE.get(vr.get("high_method"), vr.get("high_method") or "another")
        lead += (
            f" Our methods span ${lo:.2f} ({lo_m}) to ${hi:.2f} ({hi_m}); "
            f"they are reported separately rather than averaged."
        )

    lines: list[str] = [lead]

    # Per-scenario lines: prefer named catalysts from Phase 7.5 bundles
    # when present; otherwise just show price + probability.
    bull_prob = probs.get("bull")
    base_prob = probs.get("base")
    bear_prob = probs.get("bear")
    psa = per_scenario_assumptions or {}

    def _scen_line(name: str, target: float | None, prob: float | None) -> str:
        if target is None:
            return ""
        prob_str = f"{int(round((prob or 0) * 100))}%"
        catalyst = ""
        bundle = psa.get(name) if isinstance(psa, dict) else None
        if isinstance(bundle, dict):
            catalyst = str(bundle.get("catalyst") or "").strip()
        # Phase EE4 fix — strip numeric anchors from catalyst string when
        # rendering canonical_template prose. The canonical's job is to
        # be SELF-CONSISTENT: every $/% / Nx must trace to a persisted
        # field. Catalyst text often includes segment/secondary numbers
        # ("Services 16-18%", "China revenue -10%") that the eval can't
        # anchor to scenario refs. Strip them.
        if catalyst:
            import re as _re
            # Remove $NN(.NN) / NN.NN% / +NN% / -NN% / NNx patterns +
            # adjacent words like "to", "by", "of"
            catalyst = _re.sub(
                r"(?:\s+(?:to|by|of|at)\s+)?"
                r"(?:\$\s?\d+(?:\.\d+)?(?:[KMBkmb])?|"
                r"[+−-]?\d+(?:\.\d+)?\s*(?:%|x|X|bps|bp))"
                r"(?:\s*[-–—]\s*\d+(?:\.\d+)?\s*(?:%|x|X)?)?",
                "",
                catalyst,
            )
            # Collapse leftover punctuation/spaces.
            catalyst = _re.sub(r"\s+", " ", catalyst).strip(" ;,:.+")
        label = name.capitalize()
        if catalyst:
            return f"{label} ${target:.0f} ({prob_str}): {catalyst}"
        return f"{label} ${target:.0f} ({prob_str})"

    bull_line = _scen_line("bull", th, bull_prob)
    base_line = _scen_line("base", tb, base_prob)
    bear_line = _scen_line("bear", tl, bear_prob)

    # Compact one-liner when all three present; multi-line with catalysts
    # when we have bundles.
    if psa:
        for ln in (bull_line, base_line, bear_line):
            if ln:
                lines.append(ln)
    else:
        bits = [x for x in (bull_line, base_line, bear_line) if x]
        if bits:
            lines.append(" / ".join(bits) + ".")

    return "\n".join(lines)


def view_band(daily_vol: float | None = None,
              horizon_days: float | None = None) -> tuple[float, str]:
    """The half-width separating NEUTRAL from directional, and which rule produced it.

    Returns `(band, basis)`. `basis` is recorded on the verdict so a scored row can
    say which band produced it — a hit rate is meaningless without that, and two
    rows scored under different bands are not comparable.

    WHY THIS IS NOT A CONSTANT
        `_VIEW_BAND_PCT = 0.10` called anything within ±10% NEUTRAL for every name
        at every horizon. Measured on the 1,659-prediction scored cohort, per-name
        mean |excess 3m move| runs 2.4% (p10) to 34.8% (p90) — a **14.4× spread**.
        One constant cannot fit both ends, so a fixed band makes NEUTRAL a
        *different claim for every name*. See
        `docs/forecasting/result-ws5-neutral-band-2026-08-21.md`.

    WHY IT STILL FALLS BACK
        A vol-scaled band needs BOTH a volatility and a horizon. The targets this
        derivation consumes are undated blends of a 5y DCF, NTM multiples and 12m
        street PTs, so a horizon is often absent. Rather than invent one, the fixed
        band is used and *labelled* `fixed_legacy`, so rows that could not be scaled
        are identifiable instead of silently mixed in with rows that could.
    """
    from .verdict_band import neutral_band
    if daily_vol is not None and horizon_days:
        b = neutral_band(daily_vol, horizon_days)
        if b is not None:
            return b, "vol_scaled"
    return _VIEW_BAND_PCT, "fixed_legacy"


def _derive_view(expected_price: float, current_price: float,
                 daily_vol: float | None = None,
                 horizon_days: float | None = None) -> str:
    """Derive POSITIVE/NEUTRAL/NEGATIVE from expected vs current price.

    Band is vol-scaled when a volatility and horizon are supplied, else the legacy
    ±10%. Callers that pass neither get byte-identical behaviour to before.
    Guards against divide-by-zero and nonsense inputs; defaults NEUTRAL.
    """
    try:
        if not (current_price and current_price > 0):
            return "NEUTRAL"
        pct = (float(expected_price) - float(current_price)) / float(current_price)
    except (TypeError, ValueError):
        return "NEUTRAL"
    band, _basis = view_band(daily_vol, horizon_days)
    if pct >= band:
        return "POSITIVE"
    if pct <= -band:
        return "NEGATIVE"
    return "NEUTRAL"


# ---------------------------------------------------------------------------
# valuation_rank derivation (Phase 7.27 — never-NULL, view-consistent rank)
# ---------------------------------------------------------------------------
#
# `valuation_rank` is a 1–100 relative valuation-attractiveness percentile
# ("rank 80 = more attractively valued than ~80% of the universe"). The
# finalize_report schema asks the agent to set it consistent with the view
# (POSITIVE → >70, NEUTRAL → 30–70, NEGATIVE → <30), but on the Phase 7.5+
# scenario pipeline the agent almost never supplies it — and `view` is now
# server-derived, so the schema hint no longer binds. The result was NULL
# ranks on nearly every lead_analyst:v1 row. We resolve the rank
# deterministically at finalize so every persisted verdict carries one that
# agrees with its view.
#
# Bands match the schema doc + the scorecard's suggested_rank_range. They are
# disjoint (no overlap at the edges) so `view` ⇒ band is unambiguous.
_RANK_BANDS: dict[str, tuple[int, int]] = {
    "POSITIVE": (71, 100),
    "NEUTRAL": (30, 70),
    "NEGATIVE": (1, 29),
}


def _rank_consistent_with_view(rank, view) -> bool:
    """True when `rank` falls inside the band implied by `view`.

    The reconciler consistency check: a POSITIVE verdict must not ship a rank
    of 20, etc. Non-numeric / None ranks are treated as inconsistent so the
    caller derives a replacement.
    """
    try:
        r = int(rank)
    except (TypeError, ValueError):
        return False
    lo, hi = _RANK_BANDS.get((view or "NEUTRAL").upper(), (30, 70))
    return lo <= r <= hi


def _derive_valuation_rank(view, expected_price, current_price) -> int:
    """Deterministic valuation_rank in [1, 100], always consistent with `view`.

    Maps the probability-weighted expected upside onto the view's band so the
    rank carries magnitude (a +45% POSITIVE ranks higher than a +12% POSITIVE)
    while never contradicting the headline view. When upside can't be computed
    (missing prices) it returns the band midpoint-ish default.
    """
    v = (view or "NEUTRAL").upper()
    lo, hi = _RANK_BANDS.get(v, (30, 70))
    pct = None
    try:
        cp = float(current_price)
        ep = float(expected_price)
        if cp > 0:
            pct = (ep - cp) / cp
    except (TypeError, ValueError):
        pct = None

    if v == "NEUTRAL":
        if pct is None:
            return 50
        # ±10% band maps linearly onto 30..70 (0% → 50).
        frac = max(-1.0, min(1.0, pct / _VIEW_BAND_PCT))
        return int(round(50 + frac * 20))
    if v == "POSITIVE":
        if pct is None:
            return 80
        # Upside beyond the +10% threshold scales 71..100 (saturates at +50%).
        extra = max(0.0, min(1.0, (pct - _VIEW_BAND_PCT) / 0.40))
        return int(round(lo + extra * (hi - lo)))
    # NEGATIVE — downside beyond -10% scales 29..1 (saturates at -50%).
    if pct is None:
        return 20
    extra = max(0.0, min(1.0, (-pct - _VIEW_BAND_PCT) / 0.40))
    return int(round(hi - extra * (hi - lo)))


def _resolve_valuation_rank(
    params: dict, view: str, expected_price, current_price, run_overrides,
) -> tuple[int, str]:
    """Pick a final valuation_rank that is ALWAYS populated and consistent with
    the (server-derived) view. Resolution order:
      1. Agent-submitted `valuation_rank`, if consistent with the view band.
      2. The scorecard's suggested rank-range midpoint, when the scorecard's
         suggested_view matches the derived view (stashed in run_overrides by
         `_handle_submit_valuation_scorecard`).
      3. Deterministic derivation from view + probability-weighted upside.
    The result is clamped into the view band so it can never contradict view.
    Returns (rank, source).
    """
    v = (view or "NEUTRAL").upper()
    lo, hi = _RANK_BANDS.get(v, (30, 70))

    agent_rank = params.get("valuation_rank") if isinstance(params, dict) else None
    if agent_rank is not None and _rank_consistent_with_view(agent_rank, v):
        return int(agent_rank), "agent"

    ro = run_overrides if isinstance(run_overrides, dict) else {}
    sc_lo = ro.get("_scorecard_rank_low")
    sc_hi = ro.get("_scorecard_rank_high")
    sc_view = ro.get("_scorecard_suggested_view")
    if (
        sc_view and str(sc_view).upper() == v
        and isinstance(sc_lo, (int, float)) and isinstance(sc_hi, (int, float))
    ):
        mid = max(lo, min(hi, int(round((sc_lo + sc_hi) / 2))))
        return mid, "scorecard"

    return _derive_valuation_rank(v, expected_price, current_price), "derived_upside"


def _reconcile_verdict(params: dict, current_price: float | None) -> dict:
    """Validate scenario_probabilities + target prices. Compute expected_price
    + derived view server-side.

    The agent used to be required to submit its own `expected_price`. Claude
    fumbles the arithmetic (observed: reported 82, computed 86.5 — the agent
    then burned retries trying to reconcile). Removing the agent-side
    computation eliminates that failure mode — the agent provides the inputs,
    the server computes the output.

    Returns:
      - ok: bool
      - errors: list[str]   (human-readable rule violations)
      - expected_price_computed: float | None  (the authoritative ep)
      - derived_view: str | None
    """
    errors: list[str] = []
    probs = params.get("scenario_probabilities") or {}
    tl = params.get("target_low")
    tb = params.get("target_base")
    th = params.get("target_high")

    pb = probs.get("bull")
    pbase = probs.get("base")
    pbear = probs.get("bear")

    # Require probabilities + the three scenario prices. `expected_price` is
    # no longer required from the agent — we compute it.
    missing = [
        name for name, val in (
            ("scenario_probabilities.bull",  pb),
            ("scenario_probabilities.base",  pbase),
            ("scenario_probabilities.bear",  pbear),
            ("target_low",                   tl),
            ("target_base",                  tb),
            ("target_high",                  th),
        )
        if val is None
    ]
    if missing:
        errors.append(
            "Missing required fields: " + ", ".join(missing)
            + ". When LA_RECONCILE_VERDICT is on, the agent MUST submit target_low/base/high "
            "and scenario_probabilities{bull,base,bear}. expected_price is computed server-side."
        )
        return {
            "ok": False, "errors": errors,
            "expected_price_computed": None, "derived_view": None,
        }

    # Type-coerce (Claude sometimes returns numerics as strings).
    try:
        pb = float(pb); pbase = float(pbase); pbear = float(pbear)
        tl = float(tl); tb = float(tb); th = float(th)
    except (TypeError, ValueError) as e:
        errors.append(f"Numeric coercion failed: {e}")
        return {
            "ok": False, "errors": errors,
            "expected_price_computed": None, "derived_view": None,
        }

    # R1: probabilities sum to 1.0 (±2%)
    prob_sum = pb + pbase + pbear
    if abs(prob_sum - 1.0) > 0.02:
        errors.append(
            f"scenario_probabilities must sum to 1.0 (got {prob_sum:.3f} = "
            f"{pb:.2f} bull + {pbase:.2f} base + {pbear:.2f} bear). "
            f"Adjust the weights so they sum to 1.0 and re-submit — keep the same prices."
        )

    # R2: target price ordering (bear <= base <= bull)
    if not (tl <= tb <= th):
        errors.append(
            f"Require target_low <= target_base <= target_high "
            f"(got low={tl:.2f}, base={tb:.2f}, high={th:.2f}). "
            f"Swap the mislabelled price and re-submit."
        )

    # Expected price is computed server-side from the agent's probs + prices.
    # No agent arithmetic needed; no R3 mismatch rule.
    ep_computed = pb * th + pbase * tb + pbear * tl

    derived = _derive_view(ep_computed, current_price) if current_price else None

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "expected_price_computed": ep_computed,
        "derived_view": derived,
    }


# WS3 (Phase 7.8d) — scenario-triad coherence tunables.
#   _RECONCILE_METHOD_MONOTONIC: gate the per-method monotonicity check.
#   _METHOD_MONOTONIC_TOL: multiplicative slack so 1% rounding noise doesn't
#       trip the bear<=base<=bull ordering (1.01 = allow base to be up to 1%
#       below bear before flagging).
#   _MIN_TRIAD_SPREAD: minimum (bull-bear)/base spread; below this the triad
#       has collapsed to a single number and carries no scenario information.
_RECONCILE_METHOD_MONOTONIC = os.getenv(
    "LA_RECONCILE_METHOD_MONOTONIC", "1"
).lower() in ("1", "true", "yes", "on")
_METHOD_MONOTONIC_TOL = float(os.getenv("LA_METHOD_MONOTONIC_TOL", "1.01"))
_MIN_TRIAD_SPREAD = float(os.getenv("LA_MIN_TRIAD_SPREAD", "0.08"))

# F12 — the reconciler's missing EXTERNAL check.
#
# Every scenario check above validates `per_scenario_method_prices` and
# `per_scenario_blended_prices`, which are the AGENT'S OWN ECHO of what it says
# the tools returned. `run_scenario_valuation` separately records the authoritative
# deterministic result at `run_overrides["scenario_valuation_<name>"]` — and
# nothing ever read it. So monotonicity, separation and ordering were all being
# checked against numbers the agent supplied, and an internally consistent
# fabrication passed every gate.
#
# This compares the echo to the recording. Tolerance is relative and generous: the
# agent retypes rounded figures, so small drift is transcription, not invention.
_RECONCILE_ECHO_VS_RECORDED = os.getenv(
    "LA_RECONCILE_ECHO_VS_RECORDED", "1"
).lower() in ("1", "true", "yes", "on")

# When the numbers are BACKFILLED from the recording (the default), there is no
# echo left to reconcile — F12's job is done by construction rather than by
# detection, which is the stronger version of the same guarantee: an internally
# consistent fabrication cannot pass a gate it never reaches. Turn the backfill
# off and F12 re-arms exactly as before.
LA_BACKFILL_NUMERICS = os.getenv(
    "LA_BACKFILL_NUMERICS", "1"
).lower() in ("1", "true", "yes", "on")
_ECHO_DRIFT_TOL = float(os.getenv("LA_ECHO_DRIFT_TOL", "0.02"))  # 2%

_ECHO_METHOD_KEYS = {
    "dcf": "dcf_price",
    "forward_pe": "forward_pe_price",
    "peer": "peer_price",
    "consensus_pt": "consensus_pt_price",
}


def _echo_vs_recorded_errors(params: dict, run_overrides: dict) -> list[str]:
    """Reconcile the agent's echoed scenario prices against the recorded tool output.

    Returns a list of reconciliation errors. Silent (empty) when a scenario has no
    recording, and this check only fires when both sides exist and disagree.

    THE SECOND HALF OF THAT SENTENCE USED TO CLAIM a missing recording "is
    already caught by the pipeline-stage checks". It is not. Verified
    2026-08-29: `_reconcile_scenario_pipeline_checks` never reads
    `scenario_valuation_*`, so a run that skips run_scenario_valuation entirely
    passes both this check and the stage gates. Nothing catches it.
    """
    if not _RECONCILE_ECHO_VS_RECORDED or LA_BACKFILL_NUMERICS:
        # Backfilled params ARE the recording; comparing them to it would be
        # comparing a value to itself. The agent's original echo, where it gave
        # one, is preserved as `_agent_echo_drift` telemetry instead.
        return []
    errors: list[str] = []
    psmp = params.get("per_scenario_method_prices") or {}
    psbp = params.get("per_scenario_blended_prices") or {}

    def _num(v):
        try:
            f = float(v)
            return f if math.isfinite(f) and f > 0 else None
        except (TypeError, ValueError):
            return None

    for scen in ("bear", "base", "bull"):
        rec = run_overrides.get(f"scenario_valuation_{scen}")
        if not isinstance(rec, dict):
            continue

        rec_blend = _num(rec.get("blended_price"))
        echo_blend = _num(psbp.get(scen)) if isinstance(psbp, dict) else None
        if rec_blend is not None and echo_blend is not None:
            drift = abs(echo_blend - rec_blend) / rec_blend
            if drift > _ECHO_DRIFT_TOL:
                errors.append(
                    f"per_scenario_blended_prices.{scen}={echo_blend:.2f} does not "
                    f"match the recorded run_scenario_valuation output "
                    f"{rec_blend:.2f} ({drift:.1%} drift). Report the prices the "
                    f"tool actually returned; do not retype or adjust them."
                )

        echo_methods = psmp.get(scen) if isinstance(psmp, dict) else None
        if not isinstance(echo_methods, dict):
            continue
        for method, rec_key in _ECHO_METHOD_KEYS.items():
            rec_p = _num(rec.get(rec_key))
            echo_p = _num(echo_methods.get(method))
            if rec_p is None or echo_p is None:
                continue
            drift = abs(echo_p - rec_p) / rec_p
            if drift > _ECHO_DRIFT_TOL:
                errors.append(
                    f"per_scenario_method_prices.{scen}.{method}={echo_p:.2f} does "
                    f"not match the recorded {rec_key} {rec_p:.2f} ({drift:.1%} "
                    f"drift) for the {scen} scenario."
                )
    return errors

# Phase 2 (evidence independence) — variant_perception must rest on an
# INDEPENDENT / MARKET-DERIVED signal, not a re-reading of company disclosures.
# Gate checks the text mentions >=1 of these independent-evidence terms.
# Permissive by design (broad vocabulary) to avoid false rejects; env-gated so
# it can be relaxed if it over-fires.
_RECONCILE_VARIANT_INDEPENDENCE = os.getenv(
    "LA_RECONCILE_VARIANT_INDEPENDENCE", "1"
).lower() in ("1", "true", "yes", "on")
# Word-boundary (prefix) matched to avoid substring collisions like
# "comp" in "compression"/"company" or "peer" in "appears". Curated to terms
# that only appear when an independent / market-derived signal is actually
# being cited.
_INDEPENDENT_EVIDENCE_TERMS = (
    "consensus", "sell-side", "sell side", "analyst", "price target",
    "options flow", "option flow", "put/call", "put-call", "short interest",
    "insider", "institutional", "13f", "positioning", "smart money", "news",
    "peer", "comparable", "comps", "technical", "momentum", "rsi",
    "moving average", "price action", "market-implied", "market implied",
    "skew", "implied vol", "options market",
)
_INDEPENDENT_EVIDENCE_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(t) for t in _INDEPENDENT_EVIDENCE_TERMS) + r")",
    re.IGNORECASE,
)

# Phase 2.1 (mosaic grounding) — when the briefing actually carries the
# net-new INDEPENDENT mosaic layer (regulatory/government, alt-demand nowcast,
# independent media, peer cross-read), a variant view that leans only on
# sell-side consensus is no longer enough: consensus is itself the narrative
# we're trying to disprove. This HARD tier requires the variant to name a
# mosaic source when one is available. Falls back to the permissive soft gate
# above when no mosaic data is present (so names without it aren't penalised).
_RECONCILE_HARD_INDEPENDENCE = os.getenv(
    "LA_RECONCILE_HARD_INDEPENDENCE", "1"
).lower() in ("1", "true", "yes", "on")
# Curated stems that only appear when a mosaic source is genuinely cited.
# Deliberately EXCLUDES consensus/sell-side/analyst/price-target (those satisfy
# the soft gate but not this one) and bare "approval" (collides with a
# company's own drug-pipeline language).
_HARD_INDEPENDENT_TERMS = (
    # regulatory / government
    "regulat", "fda", "recall", "federal award", "federal contract",
    "government contract", "usaspending", "patent grant", "defense contract",
    # alt-demand nowcast
    "alt-demand", "alt demand", "nowcast", "wikipedia", "pageview", "page view",
    "web traffic", "app-store", "app store", "app download", "github",
    "search interest", "search trend", "google trends",
    # independent media
    "news", "headline",
    # peer cross-read (independent triangulation)
    "cross-read", "cross read", "guidance divergence", "peer guidance",
)
_HARD_INDEPENDENT_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(t) for t in _HARD_INDEPENDENT_TERMS) + r")",
    re.IGNORECASE,
)


def _hard_independent_present(symbol: str | None) -> bool:
    """True when the symbol has at least one cached mosaic signal (regulatory /
    alt-demand / peer cross-read / recent news) that the briefing would have
    surfaced. Cheap single-row reads; never raises."""
    if not symbol:
        return False
    sym = symbol.strip().upper()
    try:
        from .regulatory_engine import fetch_regulatory_signal
        r = fetch_regulatory_signal(sym)
        if r and r.get("note") and r.get("note") != "no material regulatory signal":
            return True
    except Exception:
        pass
    try:
        from .alt_demand_engine import fetch_alt_demand_signal
        a = fetch_alt_demand_signal(sym)
        if a and a.get("note"):
            return True
    except Exception:
        pass
    try:
        from .peer_crossread import fetch_peer_crossread
        if fetch_peer_crossread(sym):
            return True
    except Exception:
        pass
    try:
        from .news_summarizer import render_news_block
        if render_news_block(sym):
            return True
    except Exception:
        pass
    return False


def _cases_from_coverage_block(block: Any, *, side: str) -> list[Any]:
    """Return usable authored/evidence cases for the Stage 4 content gate."""
    if not isinstance(block, dict):
        return []
    keys = (
        ("reinforcements", "items", "secular_tailwinds")
        if side == "bull"
        else ("rebuttals", "items", "secular_shifts")
    )
    usable: list[Any] = []
    seen: set[str] = set()
    for key in keys:
        values = block.get(key) or []
        if not isinstance(values, list):
            continue
        for value in values:
            body = ""
            if isinstance(value, str):
                body = value.strip()
            elif isinstance(value, dict):
                body = next((
                    str(value.get(field) or "").strip()
                    for field in ("body", "description", "rebuttal", "reinforcement", "text")
                    if str(value.get(field) or "").strip()
                ), "")
            fingerprint = body.lower()
            if body and fingerprint not in seen:
                seen.add(fingerprint)
                usable.append(value)
    return usable


def _reconcile_scenario_pipeline_checks(
    params: dict,
    run_overrides: dict,
    current_price: float | None = None,
    hard_independent_present: bool = False,
) -> list[str]:
    """Phase 7.5 Stage 7 checks.

    WHAT THIS ACTUALLY ENFORCES, which is not what the prompt claims and was not
    what this docstring said. Verified 2026-08-29 by enumerating every
    `run_overrides.get(...)` in the body:

      - understand_symbol was called          (modeling_frame present)
      - understand_symbol content             (>=2 key_opportunities_to_model)
      - segment_model, CONDITIONALLY          (only when _segment_required)
      - propose_scenarios                     (all 3 bundles present)
      - run_scenario_stress                   (_stress_called)
      - bull_champion OR >=2 bull_cases       (explicit echo escape hatch)
      - adversarial_challenge OR >=2 bear_cases
      - target_low/base/high match per_scenario_blended_prices, IF submitted
      - variant_perception references >=2 scenarios by catalyst name

    WHAT IT DOES NOT ENFORCE, despite the system prompt calling all three
    mandatory:

      - run_scenario_valuation  — this docstring claimed the opposite; the
        string `scenario_valuation_` appears ZERO times in this function
      - reconcile_scenario_methods
      - submit_valuation_scorecard

    `submit_narrative_sensitivity` is mandatory but enforced elsewhere, in
    _handle_finalize_report.

    The per_scenario_* checks are conditional on presence, so submitting neither
    field skips the target-match, monotonicity and degenerate-triad gates
    entirely.

    Returns list of error messages; empty = all checks pass.
    """
    errors: list[str] = []

    if not run_overrides.get("modeling_frame"):
        errors.append(
            "Stage 1 incomplete: call `understand_symbol` first to declare "
            "business_model + method_weights + method_limits."
        )

    # Stage 1 detail — modeling_frame.key_opportunities_to_model[] must
    # have >=2 items. The agent declares them in understand_symbol; the
    # RisksTab "Opportunities to watch" panel reads from this. Audit
    # showed 41% of rows had empty/missing list because the prompt didn't
    # have a reconciler gate.
    mf = run_overrides.get("modeling_frame") or {}
    if isinstance(mf, dict):
        key_opps = mf.get("key_opportunities_to_model") or []
        if not isinstance(key_opps, list) or len(key_opps) < 2:
            errors.append(
                f"Stage 1 incomplete: declare >=2 `key_opportunities_to_model` "
                f"(have {len(key_opps) if isinstance(key_opps, list) else 0}). "
                f"These are upside drivers anchoring your base/bull case. "
                f"FIRST CHECK the briefing for a `### KEY OPPORTUNITIES TO MODEL` "
                f"block — when present it lists pre-extracted opportunities "
                f"already shaped as {{name, mechanism, magnitude_hint}} that "
                f"you can copy verbatim. If that block is absent for this "
                f"symbol, derive items from optionality.evidence or scenario "
                f"growth/margin deltas. Each item: "
                f"{{name, mechanism, magnitude_hint?}}."
            )

    # Stage 1b — segment_model required for multi-segment companies.
    # `_segment_required` is set by `_handle_understand_symbol` when
    # `company_segments` has >=2 distinct segments for this symbol.
    # `_segment_model_called` is set by `_handle_segment_model` on
    # successful invocation. Audit showed 0/111 LA-v2 rows had
    # ck.segment_model populated because there was no gate.
    if (run_overrides.get("_segment_required")
            and not run_overrides.get("_segment_model_called")):
        n_seg = run_overrides.get("_segment_count") or "multiple"
        errors.append(
            f"Stage 1b incomplete: this symbol has {n_seg} business segments "
            f"in company_segments — `segment_model` is REQUIRED. Call "
            f"segment_model with auto_seed=True (default) before finalize_report. "
            f"The Valuation tab's Sum-of-parts panel needs its implied_price."
        )

    missing_bundles = [
        s for s in ("bear", "base", "bull")
        if not run_overrides.get(f"scenario_{s}")
    ]
    if missing_bundles:
        errors.append(
            f"Stage 2 incomplete: call `propose_scenarios` with all of bear/base/bull. "
            f"Missing: {missing_bundles}."
        )

    # Stage 3.5 — mandatory stress test. The Valuation tab's "Scenario Stress"
    # panel reads `checklist_json.stress_summary` populated from the tool's
    # return. Without this call, the panel renders a data-gap on every row
    # (was 0/168 in the audit before the gate landed).
    if not run_overrides.get("_stress_called"):
        errors.append(
            "Stage 3.5 incomplete: call `run_scenario_stress` with your "
            "bear/base/bull bundles before finalize_report. The Scenario Stress "
            "panel needs its summary."
        )

    # Stage 4 — symmetric bull/bear evidence (Phase Q3, 2026-05-12).
    # The system prompt declares `bull_champion` + `adversarial_challenge`
    # REQUIRED before finalize, but it was prompt-only — agents could
    # skip both and still pass reconciliation. Audit: 6 of last-14-days
    # rows (NVDA / AMZN / COST / JNJ / KO / XOM) shipped with empty
    # bull_champion/adversarial_challenge AND empty bull_cases/bear_cases,
    # which causes the Thesis tab to render "Limited coverage — no bull
    # or bear cases authored." Enforce here: the agent can satisfy each
    # side either by calling the tool OR by echoing >=1 case in
    # finalize_report (flexibility for sparse-filing names where the
    # tool result is thin but the agent has narrative arguments).
    bull_cases_param = params.get("bull_cases") if isinstance(params, dict) else None
    bear_cases_param = params.get("bear_cases") if isinstance(params, dict) else None
    bull_cases_n = (
        len(bull_cases_param) if isinstance(bull_cases_param, list) else 0
    )
    bear_cases_n = (
        len(bear_cases_param) if isinstance(bear_cases_param, list) else 0
    )
    bull_result = (
        run_overrides.get("_bull_champion_result")
        or run_overrides.get("_precomputed_bull_champion")
    )
    bear_result = (
        run_overrides.get("_adversarial_result")
        or run_overrides.get("_precomputed_adversarial_challenge")
    )
    bull_tool_n = len(_cases_from_coverage_block(bull_result, side="bull"))
    bear_tool_n = len(_cases_from_coverage_block(bear_result, side="bear"))
    if bull_cases_n < 2 and bull_tool_n < 2:
        errors.append(
            "Stage 4 incomplete: call `bull_champion` to stress-test your "
            "thesis from the bull side, OR submit >=2 `bull_cases` entries "
            "([{title, body}, …]) on finalize_report. Symmetric coverage "
            "with adversarial_challenge / bear_cases is required — without "
            "it the Thesis tab renders \"Limited coverage\"."
        )
    if bear_cases_n < 2 and bear_tool_n < 2:
        errors.append(
            "Stage 4 incomplete: call `adversarial_challenge` to stress-test "
            "your thesis from the bear side, OR submit >=2 `bear_cases` "
            "entries ([{title, body}, …]) on finalize_report. Symmetric "
            "coverage with bull_champion / bull_cases is required — without "
            "it the Thesis tab renders \"Limited coverage\"."
        )

    # Per-scenario assumptions should match what the agent submitted in params.
    # Assumptions are backfilled from the recorded bundles, so an absence here
    # now means the bundles themselves were never produced — a genuine pipeline
    # gap rather than a transcription slip the agent should retype its way out of.
    psa = params.get("per_scenario_assumptions") or {}
    if not psa and not run_overrides.get("scenario_bear"):
        errors.append(
            "No scenario bundles recorded: call `propose_scenarios` before "
            "finalize_report."
        )

    # per_scenario_blended_prices should match target_low/base/high (tolerance 1%)
    psbp = params.get("per_scenario_blended_prices") or {}
    tl = params.get("target_low")
    tb = params.get("target_base")
    th = params.get("target_high")
    if psbp:
        for scen, submitted, label in (
            (psbp.get("bear"), tl, "target_low"),
            (psbp.get("base"), tb, "target_base"),
            (psbp.get("bull"), th, "target_high"),
        ):
            if scen is None or submitted is None:
                continue
            try:
                if abs(float(scen) - float(submitted)) / max(float(scen), 1e-6) > 0.01:
                    errors.append(
                        f"{label} ({submitted}) differs >1% from "
                        f"per_scenario_blended_prices ({scen}). Use the "
                        f"per-scenario blended prices verbatim."
                    )
            except (TypeError, ValueError, ZeroDivisionError):
                pass

    # WS3 (Phase 7.8d) — per-method monotonicity across scenarios.
    # The R2 blended-price ordering check (in _reconcile_verdict) catches
    # bear_blended > base_blended, but a *per-method* inversion can hide
    # inside a blend that still happens to order correctly. MSFT shipped a
    # degenerate triad where the bear forward_pe ($391) priced ABOVE the
    # base forward_pe ($301) — the bear blend ($348) still landed just under
    # the base blend ($350), so blended-ordering passed while the underlying
    # bear case was incoherent (a "bearish" scenario that's bullish on a
    # method means the inputs weren't actually bearish). Enforce monotonicity
    # at the method level. Methods that are zeroed via method_limits or absent
    # in any scenario are skipped (they're a deliberate exclusion, not an
    # inversion).
    psmp = params.get("per_scenario_method_prices") or {}
    if (
        _RECONCILE_METHOD_MONOTONIC
        and isinstance(psmp, dict)
        and run_overrides.get("scenario_bear")
    ):
        bear_m = psmp.get("bear") if isinstance(psmp.get("bear"), dict) else {}
        base_m = psmp.get("base") if isinstance(psmp.get("base"), dict) else {}
        bull_m = psmp.get("bull") if isinstance(psmp.get("bull"), dict) else {}
        for method in ("dcf", "forward_pe", "peer", "consensus_pt"):
            prices: list[float] = []
            usable = True
            for scen_methods in (bear_m, base_m, bull_m):
                raw = scen_methods.get(method)
                try:
                    fv = float(raw)
                except (TypeError, ValueError):
                    usable = False
                    break
                if not math.isfinite(fv) or fv <= 0:
                    usable = False
                    break
                prices.append(fv)
            if not usable or len(prices) != 3:
                continue  # method zeroed / absent in >=1 scenario — skip
            b_p, base_p, bull_p = prices
            if b_p > base_p * _METHOD_MONOTONIC_TOL or base_p > bull_p * _METHOD_MONOTONIC_TOL:
                errors.append(
                    f"per_scenario_method_prices.{method} is non-monotonic: "
                    f"bear={b_p:.2f}, base={base_p:.2f}, bull={bull_p:.2f}. Each "
                    f"valuation method MUST satisfy bear <= base <= bull. A bear "
                    f"scenario pricing a method ABOVE the base case means the bear "
                    f"assumptions aren't actually bearish for that method — re-run "
                    f"run_scenario_valuation with monotonic growth/margin/multiple "
                    f"inputs, or zero the method via method_limits if it's "
                    f"structurally broken for this name."
                )

    # WS3 — minimum scenario separation. Guard the degenerate triad where
    # bear/base/bull blended prices collapse to ~one number (no information).
    if psbp:
        try:
            _bb = float(psbp.get("bear")) if psbp.get("bear") is not None else None
            _bs = float(psbp.get("base")) if psbp.get("base") is not None else None
            _bu = float(psbp.get("bull")) if psbp.get("bull") is not None else None
        except (TypeError, ValueError):
            _bb = _bs = _bu = None
        if (
            _bb is not None and _bs is not None and _bu is not None
            and _bs > 0 and all(math.isfinite(x) for x in (_bb, _bs, _bu))
        ):
            total_spread = (_bu - _bb) / _bs
            if total_spread < _MIN_TRIAD_SPREAD:
                errors.append(
                    f"Scenario triad is degenerate: bull ({_bu:.2f}) and bear "
                    f"({_bb:.2f}) span only {total_spread * 100:.1f}% of base "
                    f"({_bs:.2f}), below the {_MIN_TRIAD_SPREAD * 100:.0f}% floor. "
                    f"Bear and bull must reflect genuinely different outcomes — "
                    f"widen the growth/margin/multiple gap between scenarios so the "
                    f"triad carries information. Even low-volatility names need "
                    f">= {_MIN_TRIAD_SPREAD * 100:.0f}% bull-vs-bear spread."
                )

    # variant_perception must reference at least 2 scenario catalysts by name.
    vp = (params.get("variant_perception") or "").lower()
    if vp and run_overrides.get("scenario_bear"):
        catalyst_refs = 0
        for scen_name in ("bear", "base", "bull"):
            bundle = run_overrides.get(f"scenario_{scen_name}") or {}
            catalyst = (bundle.get("catalyst") or "").lower()
            if not catalyst:
                continue
            # Take the 3 most substantive words from the catalyst and require
            # at least one to appear in variant_perception.
            keywords = [
                w for w in catalyst.split()
                if len(w) >= 5 and w.isalnum()
            ][:3]
            if keywords and any(k in vp for k in keywords):
                catalyst_refs += 1
        if catalyst_refs < 2:
            errors.append(
                "variant_perception must reference at least 2 scenarios by catalyst name. "
                "Mention the specific events you proposed in Stage 2."
            )

    # Phase 2 — evidence-independence gate. The variant view must rest on an
    # INDEPENDENT / MARKET-DERIVED signal, not just the company's own
    # disclosures. Require the text to name at least one independent-evidence
    # term. Keeps the LA from manufacturing a "differentiated" call purely out
    # of management's guidance/MD&A/transcripts.
    if _RECONCILE_VARIANT_INDEPENDENCE and vp and run_overrides.get("scenario_bear"):
        if not _INDEPENDENT_EVIDENCE_RE.search(vp):
            errors.append(
                "variant_perception must be grounded in at least one INDEPENDENT "
                "or MARKET-DERIVED signal — name it explicitly (sell-side consensus / "
                "price target, options flow, short interest, insider or 13F positioning, "
                "the positioning_vs_narrative divergence, news, peer cross-read, or "
                "price/technical action). A variant view built only on management's "
                "guidance / MD&A / transcripts is rejected."
            )
        # Phase 2.1 — HARD mosaic-grounding tier. When the briefing carries the
        # net-new independent layer (regulatory / alt-demand / peer cross-read /
        # news), a variant that rests ONLY on sell-side consensus is rejected:
        # consensus is the narrative we're testing, not independent corroboration.
        # Require the variant to name a mosaic source it actually has.
        elif (
            _RECONCILE_HARD_INDEPENDENCE
            and hard_independent_present
            and not _HARD_INDEPENDENT_RE.search(vp)
        ):
            errors.append(
                "variant_perception leans only on sell-side consensus, but this "
                "name HAS independent mosaic evidence in the briefing (regulatory / "
                "government data, alt-demand nowcast, recent news, and/or peer "
                "cross-read). Ground the differentiated call in at least one of "
                "those mosaic sources — cite the specific regulatory/FDA/federal-"
                "award figure, the alt-demand (Wikipedia/GitHub/search) trend, a "
                "recent news item, or the peer-cohort divergence — not consensus "
                "positioning alone. Consensus is the view being disproven, not "
                "independent corroboration of it."
            )

    # Caveats are always-required (>=2) to populate the "Risks to watch"
    # surface on every research card. Previous Phase 7.6d gate only
    # enforced when |target - spot| > 25%, which let low-variance NEUTRAL
    # calls (e.g. AMD with target ~ spot) ship with zero caveats - the
    # Thesis tab's risk panel rendered empty. Even on flat calls there
    # are real risks worth flagging (consensus revision direction,
    # momentum, governance, regulatory). The agent has the source
    # material from adversarial_challenge.items, top-down briefing
    # macro context, and primary_risk drafts - surface them as caveats.
    caveats = params.get("caveats") or []
    if not isinstance(caveats, list) or len(caveats) < 2:
        n = len(caveats) if isinstance(caveats, list) else 0
        errors.append(
            f"caveats list has {n} items, need >=2. Author at least 2 "
            f"caveats describing unquantifiable risks OUTSIDE the "
            f"per-scenario frame (momentum, consensus revision direction, "
            f"governance, binary regulatory). Pull from "
            f"adversarial_challenge.items or the top-down macro/sector "
            f"briefing. Each caveat needs severity (HIGH/MEDIUM/LOW), "
            f"category, description, signal_source. Description must be "
            f"TESTABLE - numeric threshold + directional verb + time horizon."
        )

    # High-variance bonus check - when target_base diverges materially
    # from spot, demand additional explanatory caveats beyond the >=2 floor.
    # TSLA at $307 vs $417 spot (-26%) needs at least one caveat naming
    # the methodology gap; this gate is now additive on top of the
    # always-required floor.
    if current_price and current_price > 0:
        tb = params.get("target_base")
        try:
            tb_f = float(tb) if tb is not None else None
        except (TypeError, ValueError):
            tb_f = None
        if tb_f is not None:
            variance = abs(tb_f - current_price) / current_price
            if variance > 0.25 and (not isinstance(caveats, list) or len(caveats) < 3):
                n = len(caveats) if isinstance(caveats, list) else 0
                errors.append(
                    f"target_base ({tb_f:.2f}) diverges {variance*100:.1f}% "
                    f"from current_price ({current_price:.2f}); "
                    f"high-variance calls require >=3 caveats (have {n}). "
                    f"Add at least one more caveat articulating the "
                    f"unquantifiable risk or optionality driving the gap."
                )

    # Phase 7.6 Commit C \u2014 when ANY scenario declared optionality.value_per_share > 0,
    # the variant_perception MUST mention the optionality mechanism. This
    # prevents "silent optionality" inflating the target without narrative
    # accountability.
    any_optionality = False
    optionality_mechanisms: list[str] = []
    for scen_name in ("bear", "base", "bull"):
        bundle = run_overrides.get(f"scenario_{scen_name}") or {}
        opt = bundle.get("optionality") or {}
        try:
            vps = float(opt.get("value_per_share") or 0.0)
        except (TypeError, ValueError):
            vps = 0.0
        if vps > 0:
            any_optionality = True
            for ev in (opt.get("evidence") or []):
                if isinstance(ev, dict):
                    m = (ev.get("mechanism") or "").lower()
                    if m:
                        optionality_mechanisms.append(m)
    if any_optionality and vp:
        # Require at least one optionality mechanism keyword to appear in
        # variant_perception. Extract 3-word stems from each mechanism
        # description and require overlap with vp text.
        vp_mentioned = False
        for mech in optionality_mechanisms:
            stems = [
                w for w in mech.split()
                if len(w) >= 6 and w.isalpha()
            ][:3]
            if stems and any(s in vp for s in stems):
                vp_mentioned = True
                break
        if not vp_mentioned:
            errors.append(
                "Any scenario with optionality.value_per_share > 0 requires "
                "variant_perception to mention the optionality mechanism. "
                "You cannot claim $/share of optionality without articulating "
                "what the market is missing."
            )

    # F12 — the one external check. Everything above validates the agent's echo
    # against itself; this is the only gate that compares it to what the tools
    # actually returned, so it must run last and unconditionally.
    errors.extend(_echo_vs_recorded_errors(params, run_overrides))

    return errors


# Module-level so the regex compiles once. Looks for $-figure within 20
# characters of a consensus keyword (either direction). The window was
# shrunk from 40→20 chars after the AAPL force-accept post-mortem: the
# wider window caught DCF / Forward-P/E figures that happened to sit in
# the same parenthetical clause as a (correct) sell-side citation. 20 is
# still permissive enough for natural phrasings ("sell-side analyst target
# of $324.21" gap = 18 chars). A second negating-trigger filter in
# `_validate_consensus_citations` drops false positives where the gap text
# names another valuation method or scenario term (so the agent is clearly
# attributing the figure to a non-consensus source).
_CONSENSUS_CITATION_RE = re.compile(
    r"(?i)"
    r"(?:sell-?side|consensus|analyst\s+(?:target|estimate|mean|consensus)|street)"
    r"[^.;\n]{0,20}\$\s?(\d{1,4}(?:\.\d+)?)"
    r"|"
    r"\$\s?(\d{1,4}(?:\.\d+)?)[^.;\n]{0,20}"
    r"(?:sell-?side|consensus|analyst\s+(?:target|estimate|mean|consensus)|street)"
)


# Negating triggers — case-insensitive substrings that, when present in the
# gap between the dollar figure and the consensus keyword, prove the figure
# is being attributed to a NON-consensus source (a Dawo model, a scenario
# print, a sibling method in a method-breakdown parenthetical). Drops the
# AAPL force-accept regression where the agent wrote
# "$225 (DCF $186, Forward P/E 27x NTM EPS = $231, sell-side PT $324.21)"
# — $186 was a DCF figure that the regex was mis-attributing to sell-side.
# Order doesn't matter; ANY hit drops the candidate.
_CONSENSUS_CITATION_NEGATING_TRIGGERS = (
    # Other valuation methods — figure is OURS, not consensus's
    "dcf", "forward p", "peer regression", "peer multiples", "peer comp",
    "blended", "intrinsic", "internal model", "reverse dcf",
    "rule of 40", "rule-of-40",
    # Scenario / posture labels — figure is a per-scenario output. Note:
    # bare "our base" / "our bear" / "our bull" are deliberately NOT
    # triggers; they fire on contrastive prose like "Consensus mean is
    # $586 versus our base" where $586 IS a consensus citation. The more
    # specific {base,bear,bull} case / scenario forms below cover the
    # actual attribution patterns.
    "scenario", "print", "floor", "ceiling",
    "base case", "bear case", "bull case",
    # Authorship cues — figure is Dawo's, not the street's
    "our model", "dawo",
)


def _gate_mode() -> str:
    """Resolve the consensus-delta gate operating mode from env.

    LA_CONSENSUS_DELTA_GATE values:
      "0" / unset → off (gate is a no-op, no telemetry)
      "1" / "true" / "yes" → enforced (gate rejects + writes telemetry)
      "2" / "dry_run" → dry-run (gate evaluates + writes telemetry but
                       does NOT reject — used for empirical fire-rate
                       measurement before universe flip)

    Also respects LA_CONSENSUS_DELTA_GATE_SYMBOLS — when set to a
    comma-separated symbol list, the gate fires ONLY for those symbols
    (smoke / phased rollout). Empty / unset means universe-scope.
    """
    raw = os.getenv("LA_CONSENSUS_DELTA_GATE", "0").strip().lower()
    if raw in {"2", "dry_run", "dryrun"}:
        return "dry_run"
    if raw in {"1", "true", "yes", "on"}:
        return "enforced"
    return "off"


def _gate_in_scope(symbol: str | None) -> bool:
    """Symbol-scope check. When LA_CONSENSUS_DELTA_GATE_SYMBOLS is set
    (comma-separated), gate fires only for matching symbols. Empty /
    unset means universe-scope."""
    raw = (os.getenv("LA_CONSENSUS_DELTA_GATE_SYMBOLS") or "").strip()
    if not raw:
        return True
    if not symbol:
        return False
    allowed = {s.strip().upper() for s in raw.split(",") if s.strip()}
    return symbol.strip().upper() in allowed


def _write_gate_telemetry(
    *,
    symbol: str,
    gate_name: str,
    delta_pct: float | None,
    consensus_mean: float | None,
    target_base: float | None,
    conviction: int | None,
    quant_anchor_count: int | None,
    required_anchor_count: int | None,
    mode: str,
    retry_attempt: int = 0,
    run_id: str | None = None,
) -> None:
    """Persist a row to analyst_gate_telemetry. Best-effort — failure
    must NEVER block the gate's primary path. The retry_attempt and
    resolution fields are populated on first fire; downstream finalize
    flow updates them on retry success/failure (out of scope for this
    write-only call).
    """
    try:
        from sqlalchemy import text as _text
        from ..db import get_engine as _ge
        eng = _ge()
        with eng.connect() as conn:
            conn.execute(_text("""
                INSERT INTO analyst_gate_telemetry
                  (symbol, run_id, gate_name, delta_pct, consensus_mean,
                   target_base, conviction, quant_anchor_count,
                   required_anchor_count, retry_attempt, mode)
                VALUES
                  (:symbol, :run_id, :gate_name, :delta_pct, :consensus_mean,
                   :target_base, :conviction, :quant_anchor_count,
                   :required_anchor_count, :retry_attempt, :mode)
            """), {
                "symbol": symbol, "run_id": run_id, "gate_name": gate_name,
                "delta_pct": delta_pct, "consensus_mean": consensus_mean,
                "target_base": target_base, "conviction": conviction,
                "quant_anchor_count": quant_anchor_count,
                "required_anchor_count": required_anchor_count,
                "retry_attempt": retry_attempt, "mode": mode,
            })
            conn.commit()
    except Exception as e:
        log.debug("gate telemetry write failed: %s", e)


def _consensus_delta_gate(
    params: dict, symbol: str | None = None,
) -> list[str]:
    """D4 (2026-05-21) — Reject finalize_report submissions where the
    agent's target_base diverges materially from consensus mean without
    a calibrated, quantified justification in variant_perception.

    Gates:
      |delta| > 25%: require >=3 quantified disagreement points
        (numeric anchors: %, $, bps, basis points) in variant_perception
      |delta| > 15% AND conviction_score < 75: require >=2 quantified
        disagreement points
      |delta| <= 15%: no gate (the call is within normal analyst range)

    Returns a list of error strings (empty when passing). When stored
    consensus is missing or invalid, the gate is skipped (best-effort —
    can't gate against data we don't have).

    Modes (LA_CONSENSUS_DELTA_GATE env):
      "0" / unset    → off
      "1" / "true"   → enforced (return errors)
      "2" / "dry_run"→ evaluate + write telemetry, do NOT return errors

    Symbol scoping (LA_CONSENSUS_DELTA_GATE_SYMBOLS env):
      Comma-separated list → fires only for those symbols
      Empty / unset        → universe-scope
    """
    mode = _gate_mode()
    if mode == "off":
        return []
    if not _gate_in_scope(symbol):
        return []

    target_base = params.get("target_base")
    if target_base is None or not symbol:
        return []
    try:
        target_base_f = float(target_base)
        if target_base_f <= 0:
            return []
    except (TypeError, ValueError):
        return []

    # Fetch stored consensus mean
    consensus_mean: float | None = None
    try:
        from .consensus_engine import fetch_consensus_signals
        sig = fetch_consensus_signals(symbol) or {}
        pt = sig.get("sell_side_pt_mean")
        if pt is not None:
            consensus_mean = float(pt)
    except Exception as e:
        log.debug("_consensus_delta_gate fetch_consensus_signals(%s): %s", symbol, e)
        return []

    if consensus_mean is None or consensus_mean <= 0:
        return []

    delta = target_base_f - consensus_mean
    delta_pct = abs(delta) / consensus_mean
    if delta_pct <= 0.15:
        return []  # within ±15%, no gate

    # Count quantified disagreement points in variant_perception
    # (numeric anchors: integers/decimals followed by %, $, bps, or
    # "basis points"; OR dollar figures like "$1.5B")
    vp = params.get("variant_perception") or ""
    if not isinstance(vp, str):
        vp = str(vp or "")
    # Patterns:
    #   "12%" / "+12%" / "-3.5%"
    #   "$45" / "$1.5B" / "$200M"
    #   "200bps" / "200 bps" / "200 basis points"
    quant_re = re.compile(
        r"(?:[+-]?\d+(?:\.\d+)?\s*%)"
        r"|(?:\$\s?\d+(?:\.\d+)?\s?[BMK]?)"
        r"|(?:\d+(?:\.\d+)?\s*(?:bps|basis\s+points))",
        re.IGNORECASE,
    )
    quant_count = len(quant_re.findall(vp))

    # Determine required count
    conviction = params.get("conviction_score") or params.get("conviction") or 0
    try:
        conviction = int(conviction)
    except (TypeError, ValueError):
        conviction = 0

    delta_pct_signed_value = (delta / consensus_mean) * 100

    if delta_pct > 0.25:
        required_count = 3
        tier_label = ">25% off consensus"
    elif delta_pct > 0.15 and conviction < 75:
        required_count = 2
        tier_label = ">15% off consensus AND conviction <75"
    else:
        # delta_pct > 0.15 but conviction >= 75 → conviction signals
        # confidence; let it through with just the existing variant_perception
        # requirement (Phase 5.5). Still record telemetry — high-conviction
        # divergences are exactly what we want to track empirically.
        _write_gate_telemetry(
            symbol=symbol,
            gate_name="consensus_delta_gate",
            delta_pct=delta_pct_signed_value,
            consensus_mean=consensus_mean,
            target_base=target_base_f,
            conviction=conviction,
            quant_anchor_count=quant_count,
            required_anchor_count=0,  # high-conviction escape — no anchors required
            mode=mode,
        )
        return []

    # Gate fires (whether passing or failing). Record telemetry before
    # branching on the outcome so we capture every evaluation.
    _write_gate_telemetry(
        symbol=symbol,
        gate_name="consensus_delta_gate",
        delta_pct=delta_pct_signed_value,
        consensus_mean=consensus_mean,
        target_base=target_base_f,
        conviction=conviction,
        quant_anchor_count=quant_count,
        required_anchor_count=required_count,
        mode=mode,
    )

    if quant_count < required_count:
        sign = "above" if delta > 0 else "below"
        error_msg = (
            f"D4 consensus-delta gate FAILED: your target_base "
            f"${target_base_f:.2f} is {delta_pct_signed_value:+.1f}% {sign} "
            f"consensus mean ${consensus_mean:.2f} ({tier_label}); "
            f"variant_perception contains only {quant_count} quantified "
            f"disagreement point(s) but {required_count} are required. "
            f"You MUST name specific consensus assumptions you differ "
            f"from with NUMBERS (percentages, $-figures, or bps) in "
            f"variant_perception. Example: 'Street is modeling 12% "
            f"FY27 EPS growth; our base case implies 4% reflecting "
            f"$200M tariff drag + 150bps margin compression.' "
            f"Alternatively, recalibrate target_base closer to consensus "
            f"OR raise conviction_score above 75 (only if the analytical "
            f"evidence genuinely supports a high-conviction divergence)."
        )
        # In dry_run mode, we capture telemetry but never reject — lets us
        # measure empirical fire rate before universe flip.
        if mode == "dry_run":
            log.info(
                "consensus_delta_gate DRY_RUN fire: %s target=$%.2f cons=$%.2f "
                "delta=%+.1f%% conv=%d anchors=%d req=%d (would_reject)",
                symbol, target_base_f, consensus_mean, delta_pct_signed_value,
                conviction, quant_count, required_count,
            )
            return []
        log.info(
            "consensus_delta_gate ENFORCED fire: %s target=$%.2f cons=$%.2f "
            "delta=%+.1f%% conv=%d anchors=%d req=%d → REJECT",
            symbol, target_base_f, consensus_mean, delta_pct_signed_value,
            conviction, quant_count, required_count,
        )
        return [error_msg]
    return []


# ── Verdict-coherence gate (Layer 3, 2026-06-28) ────────────────────────────
# The NVDA incoherence class: the LLM-authored variant_perception cites a
# scenario WEIGHT its own structured scenario_probabilities does not have
# (e.g. "78.1% bull leg" while scenario_probabilities.bull = 0.454). A
# probability the prose invents is a hard analytical-rigor failure. This gate
# parses scenario-tied probability claims and rejects when they contradict the
# structured weights. Independently flag-gated (LA_VARIANT_COHERENCE_GATE:
# off / 1=enforce / 2=dry_run) + symbol-scoped via the existing gate infra so
# it ships dark + dry-run-validated before universe enforcement.
def _coherence_gate_mode() -> str:
    raw = os.getenv("LA_VARIANT_COHERENCE_GATE", "0").strip().lower()
    if raw in {"2", "dry_run", "dryrun"}:
        return "dry_run"
    if raw in {"1", "true", "yes", "on"}:
        return "enforced"
    return "off"


# A scenario probability/weight claim where the % IMMEDIATELY precedes the
# scenario word — the unambiguous form ("78.1% bull", "23%-probability bear",
# "45% base case"). We deliberately do NOT match the reverse order
# ("bull leg ... 23%"): a scenario word followed within N chars by ANY % cross-
# associates with a % that belongs to a DIFFERENT scenario (e.g. "45% bull leg
# dominates the 23% bear" would wrongly read "23% bull"). For a gate that
# REJECTS verdicts, precision > recall; the Layer-4 verifier catches the
# reverse-order / semantic cases this misses.
_SCEN_PROB_PAT_A = re.compile(
    r"(\d{1,3}(?:\.\d+)?)\s*%[\s\-]*"
    r"(?:probability\s+|prob\.?\s+|weighted?\s+|weight\s+|chance\s+(?:of\s+)?)?"
    r"(bull|base|bear)\b",
    re.IGNORECASE,
)
_COHERENCE_PROB_TOL = 0.10  # 10 percentage-point tolerance (rounding-safe)


def _variant_scenario_prob_grounding_gate(
    params: dict, symbol: str | None = None,
) -> list[str]:
    """Reject finalize_report when variant_perception cites a scenario WEIGHT
    that contradicts the structured `scenario_probabilities` beyond tolerance.
    Returns error strings (empty when passing / off / dry_run). Never raises."""
    mode = _coherence_gate_mode()
    if mode == "off" or not _gate_in_scope(symbol):
        return []
    try:
        vp = params.get("variant_perception")
        sp = params.get("scenario_probabilities")
        if not isinstance(vp, str) or not vp.strip() or not isinstance(sp, dict):
            return []
        probs: dict[str, float] = {}
        for k in ("bull", "base", "bear"):
            v = sp.get(k)
            if isinstance(v, (int, float)) and 0.0 <= float(v) <= 1.0:
                probs[k] = float(v)
        if not probs:
            return []
        errs: list[str] = []
        seen: set = set()
        for m in _SCEN_PROB_PAT_A.finditer(vp):
            try:
                claimed = float(m.group(1)) / 100.0
            except (TypeError, ValueError):
                continue
            if not (0.0 <= claimed <= 1.0):
                continue
            scen = m.group(2).lower()
            actual = probs.get(scen)
            if actual is None:
                continue
            key = (scen, round(claimed, 3))
            if key in seen:
                continue
            seen.add(key)
            if abs(claimed - actual) > _COHERENCE_PROB_TOL:
                errs.append(
                    f"variant_perception cites '{m.group(1)}% {scen}' as the "
                    f"{scen} scenario weight, but scenario_probabilities.{scen} = "
                    f"{actual:.0%} ({abs(claimed - actual) * 100:.0f}pp off, tol "
                    f"{_COHERENCE_PROB_TOL * 100:.0f}pp). Cite the ACTUAL weight or "
                    f"drop the figure — never invent a scenario probability."
                )
        if errs:
            log.info(
                "variant_coherence_gate %s fire: %s %d mismatch(es): %s",
                mode.upper(), symbol, len(errs), "; ".join(errs)[:300],
            )
        return errs if mode == "enforced" else []
    except Exception as e:
        log.debug("_variant_scenario_prob_grounding_gate(%s) failed: %s", symbol, e)
        return []


# ── Coherence verifier (Layer 4, 2026-06-28) — LLM critic backstop ──────────
# A cheap Haiku pass that reads the verdict's STRUCTURED numbers + the analyst
# NARRATIVE and flags semantic contradictions the deterministic gate can't:
# net-direction (prose leaves the reader pointing opposite to sign(fair value −
# consensus) without reconciliation), cited prices that don't match the weighted
# expected price (the NVDA "$241 vs $272" residual), reverse-order probability
# citations, internal logic. Runs ONLY on otherwise-valid submissions (≤1 LLM
# call per accepted verdict). Fail-open: any error → no rejection. Gated by
# LA_COHERENCE_VERIFIER (off / 1=enforce / 2=dry_run); symbol-scoped.
def _verifier_mode() -> str:
    raw = os.getenv("LA_COHERENCE_VERIFIER", "0").strip().lower()
    if raw in {"2", "dry_run", "dryrun"}:
        return "dry_run"
    if raw in {"1", "true", "yes", "on"}:
        return "enforced"
    return "off"


_COHERENCE_VERIFIER_MODEL = os.getenv("LA_COHERENCE_VERIFIER_MODEL", "claude-haiku-4-5-20251001")

_COHERENCE_VERIFIER_SCHEMA = {
    "coherent": "boolean — true ONLY if the narrative has NO contradiction with the structured numbers",
    "primary_issue": "string — the single worst contradiction in one sentence, or '' if coherent",
    "issues": "list of strings — each a specific narrative-vs-number contradiction (empty if coherent)",
}

_COHERENCE_VERIFIER_SYSTEM = (
    "You are a strict internal-coherence auditor for an equity analyst's verdict. "
    "You are given the verdict's STRUCTURED numbers and the analyst's NARRATIVE "
    "(variant_perception + thesis). Your ONLY job is to flag where the narrative "
    "CONTRADICTS its own numbers — NOT to judge the analysis quality. Check:\n"
    "1. NET DIRECTION: compare the probability-weighted fair value to the consensus "
    "target. If fair value is BELOW consensus, the verdict is NET more cautious than "
    "the Street — the narrative must NOT leave the reader believing the Street is "
    "'too cautious' / 'underprices' the upside UNLESS it explicitly reconciles (e.g. "
    "'our bull exceeds consensus but our weighted value sits below it due to the "
    "bear tail'). If fair value is ABOVE consensus, the reverse. Within ~5% = broadly "
    "agree.\n"
    "2. CITED FIGURES: every probability or price stated in the narrative must match "
    "the structured values — scenario probabilities within 10 percentage points, "
    "prices (incl. any stated 'fair value') within 8%. A fabricated figure is a hard "
    "fail.\n"
    "3. INTERNAL LOGIC: the narrative must not assert two things that cannot both be "
    "true.\n"
    "Set coherent=true ONLY if NONE fail. Be literal and specific."
)


def _run_coherence_verifier(params: dict, *, symbol: str | None = None) -> list[str]:
    """L4 critic. Returns error strings (enforce + incoherent) or [] (coherent /
    off / dry_run / missing-data / any error — fail-open). Never raises."""
    mode = _verifier_mode()
    if mode == "off" or not _gate_in_scope(symbol):
        return []
    try:
        vp = params.get("variant_perception")
        if not isinstance(vp, str) or not vp.strip():
            return []
        sp = params.get("scenario_probabilities")
        if not isinstance(sp, dict):
            return []
        # scenario targets: bull→target_high, base→target_base, bear→target_low
        def _f(x):
            try:
                return float(x)
            except (TypeError, ValueError):
                return None
        t_bull, t_base, t_bear = _f(params.get("target_high")), _f(params.get("target_base")), _f(params.get("target_low"))
        p_bull, p_base, p_bear = _f(sp.get("bull")), _f(sp.get("base")), _f(sp.get("bear"))
        if None in (t_bull, t_base, t_bear, p_bull, p_base, p_bear):
            return []
        expected = p_bull * t_bull + p_base * t_base + p_bear * t_bear
        # consensus
        consensus = None
        try:
            from .consensus_engine import fetch_consensus_signals
            sig = fetch_consensus_signals(symbol) or {}
            consensus = _f(sig.get("sell_side_pt_mean"))
        except Exception:
            consensus = None
        if not consensus or consensus <= 0:
            return []  # can't check direction without consensus
        import json as _json
        facts = {
            "probability_weighted_fair_value": round(expected, 2),
            "consensus_target_mean": round(consensus, 2),
            "fair_value_vs_consensus_pct": round((expected / consensus - 1) * 100, 1),
            "scenario_probabilities": {"bull": p_bull, "base": p_base, "bear": p_bear},
            "scenario_targets": {"bull": t_bull, "base": t_base, "bear": t_bear},
            "view": params.get("view"),
        }
        user = (
            "STRUCTURED NUMBERS:\n" + _json.dumps(facts, default=str)
            + "\n\nNARRATIVE — variant_perception:\n" + vp.strip()[:2000]
            + "\n\nNARRATIVE — thesis:\n" + str(params.get("thesis") or "")[:1500]
        )
        from ..integrations.openai_llm import complete_json
        raw = complete_json(
            "lead_analyst_coherence",
            system=_COHERENCE_VERIFIER_SYSTEM, user=user,
            schema_hint=_COHERENCE_VERIFIER_SCHEMA, model=_COHERENCE_VERIFIER_MODEL,
        )
        if not isinstance(raw, dict):
            return []
        coherent = bool(raw.get("coherent", True))
        issues = raw.get("issues") if isinstance(raw.get("issues"), list) else []
        issues = [str(i).strip() for i in issues if str(i).strip()][:5]
        if coherent or not issues:
            return []
        primary = str(raw.get("primary_issue") or issues[0])
        log.info(
            "coherence_verifier %s fire: %s fv=$%.2f cons=$%.2f (%+.1f%%) issue=%s",
            mode.upper(), symbol, expected, consensus,
            (expected / consensus - 1) * 100, primary[:200],
        )
        if mode != "enforced":
            return []
        return [
            "Coherence verifier REJECT — the narrative contradicts the numbers. "
            "Your probability-weighted fair value is "
            f"${expected:.2f} vs consensus ${consensus:.2f} "
            f"({(expected / consensus - 1) * 100:+.1f}%). Fix: " + "; ".join(issues)
            + ". Rewrite variant_perception so the net direction the reader is left "
            "with matches the sign of (fair value − consensus), reconcile the "
            "scenario spread explicitly, and cite only figures that match the "
            "structured probabilities/targets."
        ]
    except Exception as e:
        log.debug("_run_coherence_verifier(%s) failed (fail-open): %s", symbol, e)
        return []


def _validate_consensus_citations(
    params: dict, symbol: str | None = None,
) -> list[str]:
    """Detect prose citations of consensus $-values that don't match stored.

    Reads `params.{thesis, why_now, variant_perception, primary_risk}` and
    searches for the `_CONSENSUS_CITATION_RE` pattern. For each cited
    dollar figure, verifies it matches `sell_side_pt_mean`,
    `sell_side_pt_low`, or `sell_side_pt_high` within ±10%. Stored
    consensus is fetched via `consensus_engine.fetch_consensus_signals`
    when symbol is provided; falls back to params-echoed values.

    Per-share-ratio carve-out: cited values <$20 are ignored (likely EPS,
    FCF/share, dividend — not target prices the agent could fabricate).

    Returns list of error strings; empty when all citations check out or
    when there's no stored consensus to compare against.
    """
    errors: list[str] = []

    # Collect stored consensus values. Try fetch_consensus_signals first
    # (canonical source), fall back to params-echoed values when symbol
    # is missing or the fetch fails.
    stored_refs: list[tuple[float, str]] = []
    if symbol:
        try:
            from .consensus_engine import fetch_consensus_signals
            sig = fetch_consensus_signals(symbol) or {}
            for key in ("sell_side_pt_mean", "sell_side_pt_low", "sell_side_pt_high"):
                v = sig.get(key)
                try:
                    fv = float(v) if v is not None else None
                except (TypeError, ValueError):
                    fv = None
                if fv is not None and fv > 0:
                    stored_refs.append((fv, key))
        except Exception:
            pass
    if not stored_refs:
        # Fall back to params-echoed values (rare).
        for key in ("sell_side_pt", "sell_side_pt_mean",
                    "sell_side_pt_low", "sell_side_pt_high"):
            v = params.get(key)
            try:
                fv = float(v) if v is not None else None
            except (TypeError, ValueError):
                fv = None
            if fv is not None and fv > 0:
                stored_refs.append((fv, key))

    if not stored_refs:
        # No stored consensus to compare against; agent is free to cite.
        return errors

    # Scan each prose field for consensus-paired $-figures. Two-stage filter
    # eliminates the AAPL false-positive class:
    #   1. Per-match: drop if the surrounding sentence context names another
    #      valuation method or a scenario term — the $-figure is the agent's
    #      OWN number being contrasted with consensus, not a mis-citation.
    #   2. Per-field: if ANY surviving match falls within ±5% of stored
    #      consensus, treat the field as "validated" — the agent demonstrably
    #      cited the correct value somewhere, so sibling out-of-tolerance
    #      figures are ambient text, not parallel mis-citations. This kills
    #      the regression where the AAPL agent wrote
    #      "Blended base target $225, well below sell-side consensus $324.21"
    #      — both $225 and $324.21 get captured by the regex, but $324.21
    #      passing tolerance proves the agent cited consensus correctly.
    for fname in ("thesis", "why_now", "variant_perception", "primary_risk"):
        text_val = params.get(fname)
        if not isinstance(text_val, str) or not text_val:
            continue
        pending_errors: list[str] = []
        field_validated = False
        for m in _CONSENSUS_CITATION_RE.finditer(text_val):
            raw = m.group(1) or m.group(2)
            if not raw:
                continue
            try:
                cited = float(raw)
            except (TypeError, ValueError):
                continue
            # Per-share-ratio carve-out — small figures are EPS / FCF / div.
            if cited < 20.0:
                continue
            # Stage 1 — sentence-context negating-trigger filter. Expand to
            # a ±40-char window around the match in the original text to
            # catch triggers sitting BEFORE the $-figure or AFTER the
            # keyword (e.g. "Blended-method base target $225 (... sell-side"
            # — "blended" sits before the matched $225). Window is bounded
            # so distant triggers in a different clause don't silence
            # legitimate citation errors.
            ms, me = m.span()
            ctx_start = max(0, ms - 40)
            ctx_end = min(len(text_val), me + 40)
            ctx_lower = text_val[ctx_start:ctx_end].lower()
            if any(t in ctx_lower for t in _CONSENSUS_CITATION_NEGATING_TRIGGERS):
                continue
            # Stage 2 — tolerance check. ±5% of any stored consensus value
            # (mean/low/high). Tight enough to catch fabrications, loose
            # enough for rounded prose ("~$550 consensus mean" for stored
            # $551.75). The MSFT case ($584 vs stored $551.75 = 5.8% drift)
            # lies just outside this band.
            ok = any(
                abs(cited - ref) / ref <= 0.05
                for ref, _label in stored_refs
            )
            if ok:
                # The agent cited a correct consensus value SOMEWHERE in
                # this field. Mark the whole field validated so any other
                # out-of-tolerance siblings caught by the regex are
                # suppressed (they're contextually different figures, not
                # parallel mis-citations).
                field_validated = True
                continue
            stored_summary = ", ".join(
                f"{lbl}=${ref:.2f}" for ref, lbl in stored_refs
            )
            pending_errors.append(
                f"{fname} cites ${cited:.2f} as a consensus/sell-side/analyst "
                f"target, but stored sell-side targets are: {stored_summary}. "
                f"The briefing's PT line is the canonical current consensus. "
                f"Cite those values verbatim (or omit the citation if you "
                f"disagree qualitatively)."
            )
        if not field_validated:
            errors.extend(pending_errors)
    return errors


def _prob_weighted_expected_price(verdict: dict) -> float | None:
    """Best-effort probability-weighted expected price for a verdict.

    Source preference:
      1. explicit numeric `expected_price`
      2. probability-weighted target_{low,base,high} using
         scenario_probabilities {bull→high, base→base, bear→low}
      3. `target_base`
    Returns None when nothing usable. Never raises (garbage → None)."""
    if not isinstance(verdict, dict):
        return None

    def _num(v):
        try:
            f = float(v)
            return f if f == f else None  # reject NaN
        except (TypeError, ValueError):
            return None

    ep = _num(verdict.get("expected_price"))
    if ep is not None:
        return ep

    probs = verdict.get("scenario_probabilities")
    lo = _num(verdict.get("target_low"))
    base = _num(verdict.get("target_base"))
    hi = _num(verdict.get("target_high"))
    if isinstance(probs, dict) and None not in (lo, base, hi):
        pb = _num(probs.get("bull")) or 0.0
        pm = _num(probs.get("base")) or 0.0
        pr = _num(probs.get("bear")) or 0.0
        if (pb + pm + pr) > 0:
            return pb * hi + pm * base + pr * lo

    if base is not None:
        return base
    return None


def _compute_view_target_divergence(verdict: dict, current_price: float | None) -> dict | None:
    """Additive guard: flag a verdict whose headline `view` contradicts its
    probability-weighted expected return. NEVER flips the view — only surfaces
    the tension so the UI can show it (the RDDT/CDE "fair value with +60%
    upside" problem). Returns a flag dict or None.

    Rules (threshold T = LA_VIEW_DIVERGENCE_PCT, default 0.20):
      - NEUTRAL: |expected_return| > T  → divergent (direction by sign)
      - POSITIVE: expected_return < -T  → divergent (downside sign mismatch)
      - NEGATIVE: expected_return > +T  → divergent (upside sign mismatch)
    Env-gated by LA_VIEW_DIVERGENCE_GUARD (default on). Never raises."""
    try:
        if os.getenv("LA_VIEW_DIVERGENCE_GUARD", "1").lower() not in ("1", "true", "yes"):
            return None
        if not isinstance(current_price, (int, float)) or current_price <= 0:
            return None
        exp = _prob_weighted_expected_price(verdict)
        if exp is None:
            return None
        ret = (exp - float(current_price)) / float(current_price)
        threshold = float(os.getenv("LA_VIEW_DIVERGENCE_PCT", "0.20"))
        view = str(verdict.get("view") or "").strip().upper()

        divergent = False
        if view == "NEUTRAL":
            divergent = abs(ret) > threshold
        elif view == "POSITIVE":
            divergent = ret < -threshold
        elif view == "NEGATIVE":
            divergent = ret > threshold
        if not divergent:
            return None

        direction = "upside" if ret > 0 else "downside"
        return {
            "view": view,
            "direction": direction,
            "expected_price": round(exp, 4),
            "current_price": float(current_price),
            "expected_return_pct": ret,
            "threshold_pct": threshold,
            "reason": (
                f"{view} view but probability-weighted expected price implies "
                f"{ret:+.0%} vs current price — material {direction} divergence. "
                f"Shown for transparency; the view is not changed."
            ),
        }
    except Exception:
        return None


# ── Reliability seeds for finalize (deterministic, from loop data) ──────────
# opus-class agents sometimes under-supply required finalize fields, causing
# either retry churn (→ timeout_fallback) or a hard-fail (→ dropped row).
# These build VALID fields from the modeling_frame's structured risk/
# opportunity set (always present after understand_symbol) + the agent's own
# bear/bull echoes, so finalize converges instead of failing.
_FINALIZE_SPOT_MULT = float(os.getenv("LA_FINALIZE_SPOT_MULT", "8.0"))
_LA_SPOT_GUARD_ENABLED = os.getenv("LA_FINALIZE_SPOT_GUARD", "1").lower() in ("1", "true", "yes")
# bare $-figure NOT followed by a unit/scale/percent char (so "$50B", "$70/bbl",
# "$2,800/oz", "$3.2T", "20%" are excluded; bare per-share-looking "$499" hits)
_FINALIZE_DOLLAR_RE = re.compile(r"\$\s?([0-9][0-9,]*(?:\.[0-9]+)?)(?![\w%/.])")


def _synthesize_drivers_from_frame(run_overrides, current_price):
    """Build valid narrative_sensitivity_drivers from loop data — the
    modeling_frame's key_risks / key_opportunities / primary_value_drivers AND
    the bull/bear scenario bundles (always present after propose_scenarios).

    This is the deterministic finalize safety net for when the agent submits 0
    drivers and the filing seed is thin. The scenario-bundle sources matter
    because some symbols declare risks but ZERO key_opportunities (the ENVX/
    PRCT class), so a frame-only synth couldn't build the required upside
    driver. Returns cleaned drivers (>=4, mixed direction) validated by the
    shared helper, or None only when even this can't build a valid set."""
    if not isinstance(run_overrides, dict):
        return None
    frame = run_overrides.get("modeling_frame") or {}
    if not isinstance(frame, dict):
        frame = {}
    try:
        px = float(current_price) if current_price else 0.0
    except (TypeError, ValueError):
        px = 0.0
    mag = max(round(px * 0.08, 2), 1.0) if px > 0 else 2.0
    drivers: list[dict] = []
    seen: set = set()

    def _push(item, direction, source):
        if not isinstance(item, dict):
            return
        name = (item.get("name") or item.get("driver")
                or item.get("catalyst") or "").strip()
        if len(name.split()) < 2:
            name = (name + (" downside risk" if direction == "down"
                            else " upside driver")).strip()
        key = name.lower()
        if not name or key in seen:
            return
        mech = (item.get("mechanism") or item.get("magnitude_hint")
                or item.get("rationale") or item.get("description") or "").strip()
        if len(mech) < 20:
            mech = (mech + " — sensitivity driver derived from this symbol's "
                    "scenario / risk-opportunity set.").strip()
        seen.add(key)
        drivers.append({
            "name": name[:80],
            "mechanism": mech[:400],
            "magnitude_dollar": (-mag if direction == "down" else mag),
            "direction": direction,
            "source": source,
        })

    def _ndir(d):
        return sum(1 for x in drivers if x["direction"] == d)

    _bull = run_overrides.get("scenario_bull")
    _bear = run_overrides.get("scenario_bear")

    # Downside: frame risks → bear scenario bundle as fallback.
    for it in (frame.get("key_risks_to_model") or [])[:4]:
        _push(it, "down", "risk_factor")
    if _ndir("down") == 0:
        _push(_bear, "down", "scenario_delta")

    # Upside: frame opportunities → primary value drivers → bull scenario.
    for it in (frame.get("key_opportunities_to_model") or [])[:3]:
        _push(it, "up", "opportunity")
    if _ndir("up") == 0:
        for it in (frame.get("primary_value_drivers") or [])[:3]:
            _push(it, "up", "opportunity")
    if _ndir("up") == 0:
        _push(_bull, "up", "scenario_delta")

    # Pad toward the >=4 floor with the scenario bundles (dedupe-safe).
    if len(drivers) < 4:
        _push(_bull, "up", "scenario_delta")
        _push(_bear, "down", "scenario_delta")

    drivers = drivers[:8]
    # Deterministic synthesis cannot state a `maps_to` — it is assembling text
    # from the modeling frame, not forming a judgement about which lever moves.
    # Infer one so these stay measurable; without it this last-resort fallback
    # fails validation and a paid-for verdict gets dropped.
    cleaned, err = _validate_narrative_drivers(
        _attach_inferred_maps_to(drivers), allow_unmapped=True)
    if cleaned and not err and len(cleaned) >= 4:
        return cleaned
    return None


def _synthesize_caveats_from_frame(params, run_overrides):
    """Build caveat objects from modeling_frame risks + the agent's
    primary_risk / bear_cases so the reconciler's caveats floor passes
    deterministically instead of churning retries. Each carries severity/
    category/description/signal_source (the schema the UI reads)."""
    out: list[dict] = []
    seen: set = set()

    def _add(desc, severity, category, source):
        d = (desc or "").strip()
        if len(d) < 12:
            return
        k = d.lower()[:60]
        if k in seen:
            return
        seen.add(k)
        out.append({
            "severity": severity, "category": category,
            "description": d, "signal_source": source,
        })

    frame = (run_overrides or {}).get("modeling_frame") or {}
    if isinstance(frame, dict):
        for it in (frame.get("key_risks_to_model") or [])[:3]:
            if isinstance(it, dict):
                nm = (it.get("name") or "").strip()
                mech = (it.get("mechanism") or it.get("magnitude_hint") or "").strip()
                _add(f"{nm}: {mech}" if (nm and mech) else (nm or mech),
                     "HIGH", "risk_factor", "modeling_frame.key_risks_to_model")
    pr = params.get("primary_risk")
    if isinstance(pr, str):
        _add(pr, "HIGH", "primary_risk", "primary_risk")
    for bc in (params.get("bear_cases") or [])[:3]:
        if isinstance(bc, str):
            _add(bc, "MEDIUM", "bear_case", "bear_cases")
        elif isinstance(bc, dict):
            _add(bc.get("description") or bc.get("text") or bc.get("case"),
                 "MEDIUM", "bear_case", "bear_cases")
    return out[:6]


def _synthesize_falsifier(params: dict) -> str | None:
    """Best-effort thesis-breaker for the Opportunities card's "Test" slot when
    the agent omits `falsifier` (it's soft-required, not in finalize_report's
    `required` list). Prefer the strongest bear case — the single mechanism
    that, if it materializes, invalidates the thesis — then fall back to a
    risk bullet. Kept DISTINCT from `primary_risk` so the card's Risk and Test
    slots never duplicate. Returns None when there's nothing to synthesize
    from (the read-path fallback in analyst._build_idea_payload then applies)."""
    pr = (params.get("primary_risk") or "").strip()

    def _txt(item, *keys) -> str:
        if isinstance(item, str):
            return item.strip()
        if isinstance(item, dict):
            for k in keys:
                v = item.get(k)
                if isinstance(v, str) and v.strip():
                    return v.strip()
        return ""

    candidates: list[str] = []
    for bc in (params.get("bear_cases") or []):
        t = _txt(bc, "body", "title", "text", "case", "description")
        if t:
            candidates.append(t)
    for r in (params.get("risks") or []):
        t = _txt(r, "title", "risk", "text", "body")
        if t:
            candidates.append(t)

    # Prefer a candidate that isn't the same text as primary_risk. If every
    # candidate equals primary_risk, return None so "Test" never duplicates
    # "Risk" — the read-path fallback (analyst._build_idea_payload) then sources
    # the Test slot from a distinct field (monitoring trigger / 2nd risk bullet).
    for c in candidates:
        if c and c != pr:
            return c
    return None


def _variant_commodity_spot_errors(params, current_price):
    """Catch commodity-spot leakage ($/bbl, $/oz) in variant_perception /
    thesis at finalize — a bare $-figure many× the current price is almost
    never a per-share target. Mirrors the narrative_composer Phase HH1 guard
    one stage earlier, so the agent corrects it before the prose layer rejects
    it (reducing narrative fallbacks). Flag-gated via LA_FINALIZE_SPOT_GUARD."""
    errs: list[str] = []
    if not _LA_SPOT_GUARD_ENABLED:
        return errs
    try:
        px = float(current_price) if current_price else 0.0
    except (TypeError, ValueError):
        px = 0.0
    if px <= 0:
        return errs
    ceiling = px * _FINALIZE_SPOT_MULT
    for fld in ("variant_perception", "thesis"):
        txt = params.get(fld)
        if not isinstance(txt, str):
            continue
        for m in _FINALIZE_DOLLAR_RE.finditer(txt):
            try:
                val = float(m.group(1).replace(",", ""))
            except ValueError:
                continue
            if val > ceiling:
                errs.append(
                    f"{fld} cites ${val:,.2f} = {val/px:.0f}x the current price "
                    f"${px:,.2f} — implausible as a per-share value (likely a "
                    f"commodity spot price, e.g. $/bbl or $/oz). Attach the unit "
                    f"(e.g. '$70/bbl') or remove it; never cite a spot price as a "
                    f"per-share target."
                )
                break
    return errs


# Order of preference when nothing is declared. DCF first: it is the only
# method with a measured forecast record behind it, and it states a present
# value rather than a dated price. `consensus_pt` is deliberately absent — the
# street's target is a comparison, never our valuation.
# `segment_sotp` is deliberately absent: it produces a single valuation with
# no bear/bull of its own, so it cannot supply a triad. It still appears in the
# matrix and widens the published range.
_PRIMARY_METHOD_PREFERENCE = ("dcf", "forward_pe", "peer")


def _pick_primary_method(recorded_methods: dict, declared: str | None = None) -> str | None:
    """Which single method the published triad is anchored to.

    The triad used to be a weighted average of DCF + Forward P/E + consensus +
    peer. Nothing justified the weights: they were constants (0.35/0.25/0.25/
    0.15) with no stated basis, and `methodology_accuracy` measured the blend
    at MAPE 1.260 against 0.464-0.544 for the very components it averaged, so
    combining them roughly tripled the error. It also buried the disagreement
    between methods, which is the part a reader cannot get anywhere else.

    A base case has to come from one consistent method to mean anything. The
    spread across methods is published separately as the range — the headline
    is the range, not this number.
    """
    have = set()
    for scen in ("bear", "base", "bull"):
        for fam in (recorded_methods.get(scen) or {}):
            have.add(str(fam).lower())
    if declared and str(declared).lower() in have:
        return str(declared).lower()
    for fam in _PRIMARY_METHOD_PREFERENCE:
        if fam in have:
            return fam
    return None


def _valuation_range(recorded_methods: dict) -> dict | None:
    """The spread across methods on the base case — the honest headline.

    Two methods that disagree by 43% are not one number with error bars; they
    are two readings that rest on different assumptions, and which one is right
    is the question worth putting in front of a reader.
    """
    base = {str(k).lower(): v for k, v in (recorded_methods.get("base") or {}).items()
            if isinstance(v, (int, float)) and v > 0}
    ours = {k: v for k, v in base.items() if k != "consensus_pt"}
    if len(ours) < 2:
        return None
    lo_f, lo = min(ours.items(), key=lambda kv: kv[1])
    hi_f, hi = max(ours.items(), key=lambda kv: kv[1])
    return {
        "low": round(float(lo), 2),
        "low_method": lo_f,
        "high": round(float(hi), 2),
        "high_method": hi_f,
        "spread_pct": round(float(hi) / float(lo) - 1.0, 4),
        "note": "the range our methods actually produced; not averaged",
    }


def _backfill_numerics_from_run(params: dict, run_overrides: dict) -> dict:
    """Take the numbers from what the TOOLS recorded, not from the agent's echo.

    finalize_report was asking the agent to re-type figures the pipeline had
    already computed and stored — the scenario bundles from `propose_scenarios`
    and every method price from `run_scenario_valuation`. Transcription is the
    one thing a language model is worst at, and three consecutive MSFT runs
    failed reconciliation on it:

        run 1  quality_narrative missing, 3.9% price drift
        run 2  quality_narrative missing x2, 5.3% / 2.0% drift
        run 3  16.4% / 16.0% / 10.8% drift, then per_scenario_assumptions
               missing entirely — the run persisted with no assumptions at all,
               so the forecast ledger got nothing

    Removing one required field only moved the failure to the next one, because
    the constraint is the size of the object being transcribed, not any field
    in it. So stop asking. The engine reads its own record; the agent supplies
    only what the engine cannot — the prose and the judgement.

    Where the agent DID echo a value we keep its version aside as
    `_agent_echo_drift` telemetry: a large drift says something about how well
    the agent tracked its own tool output, which is worth measuring even though
    it no longer decides anything.
    """
    if not LA_BACKFILL_NUMERICS or not isinstance(run_overrides, dict):
        return params
    out = dict(params)
    drift: dict[str, Any] = {}

    # Scenario assumption bundles.
    recorded_psa = {}
    for scen in ("bear", "base", "bull"):
        b = run_overrides.get(f"scenario_{scen}")
        if isinstance(b, dict) and b:
            recorded_psa[scen] = b
    if recorded_psa:
        echoed = out.get("per_scenario_assumptions") or {}
        if echoed and echoed != recorded_psa:
            drift["per_scenario_assumptions"] = "agent echo differed from recorded bundles"
        out["per_scenario_assumptions"] = recorded_psa

    # Per-scenario prices, per method and blended.
    recorded_blended, recorded_methods = {}, {}
    for scen in ("bear", "base", "bull"):
        sv = run_overrides.get(f"scenario_valuation_{scen}")
        if not isinstance(sv, dict):
            continue
        if sv.get("blended_price") is not None:
            recorded_blended[scen] = sv["blended_price"]
        per = {k: sv.get(v) for k, v in (
            ("dcf", "dcf_price"), ("forward_pe", "forward_pe_price"),
            ("peer", "peer_price"), ("consensus_pt", "consensus_pt_price"),
        ) if sv.get(v) is not None}
        if per:
            recorded_methods[scen] = per

    if recorded_blended:
        echoed = out.get("per_scenario_blended_prices") or {}
        for scen, rec in recorded_blended.items():
            try:
                e = float(echoed.get(scen))
                if abs(e - float(rec)) / max(abs(float(rec)), 1e-6) > 0.01:
                    drift[f"blended_{scen}"] = round(e / float(rec) - 1.0, 4)
            except (TypeError, ValueError):
                pass
        out["per_scenario_blended_prices"] = recorded_blended
    # Sum-of-parts produces ONE valuation, not a scenario triad — it belongs
    # in the base column only. `_valuation_range` and the matrix both read
    # from here, so adding it in one place keeps them from disagreeing.
    seg_price = run_overrides.get("segment_implied_price")
    if isinstance(seg_price, (int, float)) and seg_price > 0:
        recorded_methods.setdefault("base", {})["segment_sotp"] = float(seg_price)

    if recorded_methods:
        out["per_scenario_method_prices"] = recorded_methods

    # The published triad comes from ONE method, not the weighted average of
    # several. See `_pick_primary_method` for why the average was worse than
    # its own components and hid the thing worth reading.
    if recorded_methods:
        primary = _pick_primary_method(recorded_methods, params.get("primary_method"))
        if primary:
            picked = {scen: (recorded_methods.get(scen) or {}).get(primary)
                      for scen in ("bear", "base", "bull")}
            if isinstance(picked.get("base"), (int, float)):
                # Targets follow recorded prices, so they cannot disagree with them.
                for key, scen in (("target_low", "bear"), ("target_base", "base"),
                                  ("target_high", "bull")):
                    v = picked.get(scen)
                    if isinstance(v, (int, float)) and v > 0:
                        out[key] = round(float(v), 2)
                out["primary_method"] = primary
                out["triad_source"] = f"single_method:{primary}"
        rng = _valuation_range(recorded_methods)
        if rng:
            out["valuation_range"] = rng

    if drift:
        out["_agent_echo_drift"] = drift
    return out


def _handle_finalize_report(params: dict, **kwargs) -> dict:
    """Terminal tool — captures the Lead's final verdict.

    When LA_RECONCILE_VERDICT is off (default): returns the params verbatim
    for the loop to use as the final verdict. Legacy behavior.

    When the flag is on: runs `_reconcile_verdict`. On success, derives `view`
    from `expected_price` and returns a structured result containing the
    enriched verdict. On failure, returns {reconciliation_ok: False, errors:
    [...]} so the loop can feed the error back to the agent and request a
    retry. Phase 7.5 adds Stage 7 pipeline checks when LA_SCENARIO_PIPELINE
    is on.
    """
    # Phase L2 — narrative_sensitivity_drivers is a REQUIRED param. The LA
    # cannot finalize without supplying 4-8 business-specific drivers with
    # both upside + downside. Validated via the same helper as the
    # standalone submit_narrative_sensitivity tool so rules stay in sync.
    # Persisted into run_overrides["narrative_sensitivity"] for the
    # downstream lead_analyst.persist_verdict path (lead_analyst.py:1124).
    run_overrides = kwargs.get("run_overrides")

    # Numbers come from what the tools recorded, not from the agent's echo.
    # Three consecutive runs failed reconciliation on transcription — and the
    # third persisted with no assumptions at all. See _backfill_numerics_from_run.
    params = _backfill_numerics_from_run(params, run_overrides or {})

    # Prefer what `submit_narrative_sensitivity` recorded. The agent is asked
    # to author drivers in their own tool call rather than re-type them onto
    # this payload: the terminal object was already large enough to fail JSON
    # parsing at 8-9KB, and the field that got dropped was `quality_narrative`.
    # Same principle as the numerics backfill — the engine reads its own record.
    _recorded_nsd = (
        run_overrides.get("narrative_sensitivity")
        if isinstance(run_overrides, dict) else None
    )
    if isinstance(_recorded_nsd, list) and len(_recorded_nsd) >= 4:
        nsd_cleaned, nsd_err = _recorded_nsd, None
        params = dict(params)
        params["narrative_sensitivity_drivers"] = _recorded_nsd
        params.setdefault("_driver_source", "agent_tool")
    else:
        nsd_raw = params.get("narrative_sensitivity_drivers")
        nsd_cleaned, nsd_err = _validate_narrative_drivers(nsd_raw or [])

    # Phase GG4 — agent-stubbornness auto-fallback. Some symbols (MSFT,
    # AMD historically) hit a recurring pattern where the agent submits
    # an empty narrative_sensitivity_drivers list on every retry despite
    # rich seed_candidates being present in the briefing + retry-error
    # response. Rather than always rejecting → 3 retries → hard-fail,
    # auto-fill from seed_candidates when:
    #   1. Agent submitted an empty/missing list.
    #   2. Seed candidates are valid (validate_narrative_drivers passes).
    # Same pattern as the caveats synthesis fallback (commit 37e40e05).
    # Quality is real — seed candidates are pre-extracted from THIS
    # symbol's filing_risk_factors / filing_opportunities / optionality
    # data and conform to the schema.
    # Bug-fix #1 (2026-06-01) — fire on ANY nsd error (empty OR non-empty-
    # invalid), and fall back to a deterministic synthesis from the
    # modeling_frame when filing-derived seed candidates are thin. This is the
    # ENVX/TOST class: the agent finalized but never produced valid drivers, and
    # the pre-loop seed was empty → hard-fail → dropped row. The frame's
    # key_risks/opportunities are always present at finalize, so we can always
    # construct a valid set rather than dropping the paid-for verdict.
    if nsd_err:
        _adopted = None
        _adopted_src = None
        seed = (
            run_overrides.get("_narrative_seed_candidates")
            if isinstance(run_overrides, dict) else None
        )
        if isinstance(seed, list) and len(seed) >= 4:
            seed_cleaned, seed_err = _validate_narrative_drivers(
                _attach_inferred_maps_to(seed), allow_unmapped=True)
            if seed_cleaned and not seed_err:
                _adopted, _adopted_src = seed_cleaned, "filing_seed"
        if _adopted is None:
            # Already validated (and mapped) inside the synthesizer.
            _adopted = _synthesize_drivers_from_frame(
                run_overrides if isinstance(run_overrides, dict) else None,
                kwargs.get("current_price"),
            )
            if _adopted:
                _adopted_src = "frame_synth"
        if _adopted:
            if isinstance(run_overrides, dict):
                run_overrides["narrative_sensitivity"] = _adopted
                run_overrides["_narrative_seed_used_as_fallback"] = True
            params = dict(params)
            params["narrative_sensitivity_drivers"] = _adopted
            # F11 — carry the substitution onto the VERDICT, not just into this
            # log line. `_adopted_src` was previously a local read only by the
            # log call, so `summarize_authorship`'s `_driver_source` lookup could
            # never fire and frame-synthesized drivers reported as agent-authored.
            params["_driver_source"] = _adopted_src
            nsd_cleaned = _adopted
            nsd_err = None
            log.info(
                "narrative_sensitivity_drivers auto-fallback fired: %d valid "
                "drivers from %s (agent submission was empty/invalid).",
                len(_adopted), _adopted_src,
            )

    if nsd_err:
        # Inject the pre-extracted seed candidates into the retry response so
        # the agent has them in its current turn's context — without forcing
        # it to re-read the briefing's NARRATIVE DRIVER CANDIDATES section
        # from earlier in the conversation. Empty seed list is fine; the
        # retry just gets the validation rule without seed assistance.
        seed_candidates = (
            run_overrides.get("_narrative_seed_candidates")
            if isinstance(run_overrides, dict) else None
        )
        instruction = (
            "finalize_report rejected: narrative drivers are REQUIRED and "
            "none were recorded. Call `submit_narrative_sensitivity` with "
            "4-8 BUSINESS-SPECIFIC drivers (>=2-word names like 'Datacenter "
            "rev growth FY27', NOT 'Growth'), each with mechanism (>=20 "
            "chars), `maps_to` (base_growth | margin_y5 | terminal_growth | "
            "exit_multiple | wacc), direction ('up' or 'down' meaning "
            "favourable or adverse TO VALUE), and source. Do NOT estimate a "
            "dollar impact — the engine measures each driver through its "
            "input. Required: at least one upside AND one downside driver. "
            "Then call finalize_report again."
        )
        response: dict = {
            "ok": False,
            "finalized": False,
            "reconciliation_ok": False,
            "errors": [
                f"narrative_sensitivity_drivers invalid: {nsd_err}"
            ],
            "instruction": instruction,
            "last_attempt": params,
        }
        if isinstance(seed_candidates, list) and seed_candidates:
            response["seed_candidates"] = seed_candidates
            response["instruction"] = (
                instruction
                + " Use the `seed_candidates` field below as your starting "
                "submission — they are already pre-validated against THIS "
                "symbol's risk/opportunity/optionality data. Assign each a "
                "`maps_to` and submit them via submit_narrative_sensitivity, "
                "then refine."
            )
        return response
    # Persist for downstream — same path the standalone tool uses.
    if isinstance(run_overrides, dict):
        run_overrides["narrative_sensitivity"] = nsd_cleaned

    # 2026-05-16 (Phase I1) — validate quality_narrative. The schema
    # marks it REQUIRED and gives prose guidelines, but Anthropic's
    # schema enforcement is just "string present, non-empty" — no
    # length / tone-word / number-density check. Soft-validate here.
    # On fail: same retry pattern as narrative_drivers. Capped at the
    # existing reconciler retry limit (2 retries).
    qn_text = params.get("quality_narrative")
    qn_err = _validate_quality_narrative(qn_text)
    if qn_err:
        return {
            "ok": False,
            "finalized": False,
            "reconciliation_ok": False,
            "errors": [f"quality_narrative invalid: {qn_err}"],
            "instruction": (
                "finalize_report rejected: quality_narrative must be a 4-6 "
                "sentence FACTUAL synthesis with concrete numbers, no tone "
                "words. Read the ## QUALITY TRAJECTORY + ## SEGMENT ECONOMICS "
                "blocks of the briefing; cite specific deltas, margins, "
                "dollar amounts. Avoid 'compelling/concerning/strong/weak/"
                "attractive/robust/remarkable' — opinion lives in `thesis` "
                "and `variant_perception`. Fix and resubmit."
            ),
            "last_attempt": params,
        }

    # Bug-fix #2 (2026-06-01) — caveat auto-synthesis. The reconciler requires
    # >=2 caveats (>=3 for high-variance calls); when the agent under-supplies
    # them it churns retries → timeout/force-accept (the EOG/AZN class). Build
    # them deterministically from the modeling_frame's risks + the agent's
    # primary_risk / bear_cases so the floor passes on the first finalize.
    _cv = params.get("caveats")
    if not isinstance(_cv, list) or len(_cv) < 3:
        _synth_cv = _synthesize_caveats_from_frame(
            params, kwargs.get("run_overrides") or {}
        )
        if _synth_cv:
            _existing = _cv if isinstance(_cv, list) else []
            _seen_cv = {
                (c.get("description") or "").strip().lower()[:60]
                for c in _existing if isinstance(c, dict)
            }
            _merged = list(_existing) + [
                c for c in _synth_cv
                if (c.get("description") or "").strip().lower()[:60] not in _seen_cv
            ]
            if len(_merged) > len(_existing):
                params = dict(params)
                params["caveats"] = _merged[:6]

    # Make the card's "Test" slot honest. `falsifier` is the single condition
    # that would invalidate the thesis. It's soft-required (NOT in the schema's
    # `required` list), so the agent often omits it; synthesize from the
    # strongest bear case / first risk when missing so the persisted verdict —
    # and thus checklist.falsifier (lead_analyst.py persist_verdict) — is
    # reliably populated. The read-path fallback in analyst._build_idea_payload
    # stays as a final safety net. Applies to BOTH the legacy and reconcile
    # paths below (both return these params as the verdict).
    if not (params.get("falsifier") or "").strip():
        _fals = _synthesize_falsifier(params)
        if _fals:
            params = dict(params)
            params["falsifier"] = _fals
            # F11 — record that this falsifier was machine-synthesized from the
            # bear case rather than authored by the agent. Drivers already track
            # `_adopted_src` and caveats carry `signal_source`; the falsifier was
            # the one synthesized field that left no trace, so an artifact could
            # present a generated falsifier as deliberate reasoning with nothing
            # anywhere recording the difference.
            params["_falsifier_source"] = "synthesized_from_bear_case"

    if not _reconcile_enabled():
        # Legacy path. Loop short-circuits and uses params verbatim.
        # Additive: annotate view↔target divergence (never flips the view).
        _div = _compute_view_target_divergence(params, kwargs.get("current_price"))
        if _div:
            params["_view_target_divergence"] = _div
        # Ensure valuation_rank is populated + view-consistent even on the
        # legacy (non-reconcile) path. View is agent-chosen here; derive from
        # it + target_base (the legacy expected-price proxy) when the agent's
        # rank is missing or out-of-band.
        _legacy_view = params.get("view") or "NEUTRAL"
        if not _rank_consistent_with_view(params.get("valuation_rank"), _legacy_view):
            params["valuation_rank"] = _derive_valuation_rank(
                _legacy_view, params.get("target_base"), kwargs.get("current_price"),
            )
        return {
            "ok": True, "finalized": True,
            "reconciliation_ok": True,  # always ok in legacy mode
            "verdict": params,
        }

    current_price = kwargs.get("current_price")
    result = _reconcile_verdict(params, current_price)

    # Phase 7.5 — when scenario pipeline is on, add Stage 7 checks on top
    # of the Phase 7.2 reconciler.
    pipeline_errors: list[str] = []
    if _scenario_pipeline_enabled():
        run_overrides = kwargs.get("run_overrides") or {}
        _hard_present = _hard_independent_present(kwargs.get("symbol"))
        pipeline_errors = _reconcile_scenario_pipeline_checks(
            params, run_overrides, current_price=current_price,
            hard_independent_present=_hard_present,
        )

    # Phase GG2 — sell-side citation reconciler. Detects the MSFT-class
    # drift where the agent's prose cites a $-figure paired with a
    # consensus keyword (sell-side / consensus / analyst target / street)
    # but the cited value doesn't match the row's stored sell_side_pt
    # values. Most likely cause: the agent's training-data prior leaks
    # past the briefing's actual stored value. The 2-retry budget gives
    # the agent one chance to fix the citation before persisting.
    symbol = kwargs.get("symbol")
    citation_errors: list[str] = []
    if symbol:
        citation_errors = _validate_consensus_citations(params, symbol)

    # D4 (2026-05-21) — consensus-delta gate. Rejects target_base
    # submissions that diverge >15% from consensus without quantified
    # disagreement points in variant_perception. Flag-gated by
    # LA_CONSENSUS_DELTA_GATE so universe rollout can be staged.
    delta_gate_errors: list[str] = []
    if symbol:
        delta_gate_errors = _consensus_delta_gate(params, symbol)

    # Verdict-coherence gate (Layer 3, 2026-06-28) — reject when the prose cites
    # a scenario WEIGHT that contradicts the structured scenario_probabilities
    # (the NVDA "78% bull leg" vs actual 45% class). Flag-gated by
    # LA_VARIANT_COHERENCE_GATE (off/dry_run/enforce); symbol-scoped.
    coherence_errors: list[str] = _variant_scenario_prob_grounding_gate(params, symbol)

    # Bug-fix #3 (2026-06-01) — commodity-spot leak guard at finalize. Catches
    # the EOG ($65 oil) / TOST ($499) class where the agent's prose cites a
    # commodity spot price as a per-share figure, one stage before the
    # narrative composer would reject it (so the agent fixes it with full
    # context instead of falling back to a templated narrative).
    spot_errors: list[str] = _variant_commodity_spot_errors(params, current_price)

    # Coherence verifier (Layer 4) — the LLM critic backstop. Runs ONLY when the
    # submission is otherwise valid (≤1 Haiku call per accepted verdict). Catches
    # semantic narrative↔number contradictions the deterministic gate misses
    # (net-direction, cited fair-value price mismatch, reverse-order weights).
    # Flag-gated LA_COHERENCE_VERIFIER (off/dry_run/enforce); fail-open.
    verifier_errors: list[str] = []
    _otherwise_ok = result["ok"] and not (
        pipeline_errors or citation_errors or delta_gate_errors
        or coherence_errors or spot_errors
    )
    if _otherwise_ok and symbol:
        verifier_errors = _run_coherence_verifier(params, symbol=symbol)

    if (not result["ok"]) or pipeline_errors or citation_errors or delta_gate_errors or coherence_errors or spot_errors or verifier_errors:
        combined = (
            list(result["errors"])
            + list(pipeline_errors)
            + list(citation_errors)
            + list(delta_gate_errors)
            + list(coherence_errors)
            + list(spot_errors)
            + list(verifier_errors)
        )
        return {
            "ok": False,
            "finalized": False,
            "reconciliation_ok": False,
            "errors": combined,
            "expected_price_computed": result["expected_price_computed"],
            "instruction": (
                "Your finalize_report submission failed reconciliation. Fix the specific "
                "errors listed above and call finalize_report AGAIN with corrected fields. "
                "Do NOT change your thesis — only correct the probabilities, prices, or "
                "expected_price so they are internally consistent. View is derived from "
                "expected_price and cannot be passed in directly."
            ),
            "last_attempt": params,
        }

    # Success — enrich the verdict with the derived view + computed expected_price.
    derived_view = result["derived_view"] or "NEUTRAL"
    enriched = dict(params)
    enriched["view"] = derived_view
    enriched["expected_price"] = result["expected_price_computed"]

    # Phase 7.27 — guarantee valuation_rank is populated + consistent with the
    # server-derived view. Historically the scenario-pipeline finalize left
    # this NULL (the agent rarely set it, and `view` is now server-derived so
    # the schema's "POSITIVE → rank>70" hint no longer binds the agent), making
    # the field vestigial. Resolve it deterministically so every lead_analyst:v1
    # row carries a rank that agrees with its view.
    _vr, _vr_src = _resolve_valuation_rank(
        params, derived_view, result["expected_price_computed"],
        current_price, run_overrides,
    )
    # Defensive: the resolver already clamps into the band, but assert the
    # invariant so a future change can't silently ship an inconsistent rank.
    if not _rank_consistent_with_view(_vr, derived_view):
        _lo, _hi = _RANK_BANDS.get(derived_view, (30, 70))
        log.warning(
            "LA_RECONCILE: valuation_rank %s inconsistent with view %s — clamped",
            _vr, derived_view,
        )
        _vr = max(_lo, min(_hi, int(_vr)))
    enriched["valuation_rank"] = _vr
    enriched["_valuation_rank_source"] = _vr_src

    # Persist the scorecard NEXT TO the view that was independently derived.
    #
    # The view is server-derived from the probability-weighted expected price, so
    # the interesting comparison is not "did the agent override" — the agent cannot
    # — but whether the 6-dimension vote gate AGREES with that derivation. If the
    # two systematically diverge, the gate is decorative; if they always agree, it
    # is redundant. Neither could be measured before, because the suggestion lived
    # only in an in-memory dict and the dimension votes were never written at all.
    _ro_sc = run_overrides if isinstance(run_overrides, dict) else {}
    _sc_view = _ro_sc.get("_scorecard_suggested_view")
    if _sc_view:
        enriched["_scorecard"] = {
            "suggested_view": _sc_view,
            "suggested_rank_range": [
                _ro_sc.get("_scorecard_rank_low"), _ro_sc.get("_scorecard_rank_high"),
            ],
            "dimensions": _ro_sc.get("_scorecard_scores") or {},
            "counts": _ro_sc.get("_scorecard_counts") or {},
            "derived_view": derived_view,
            # True when the vote gate and the probability-weighted derivation
            # disagree. This is the rate that was previously unmeasurable.
            "diverges_from_derived": str(_sc_view).upper() != str(derived_view).upper(),
            "valuation_rank_source": _vr_src,
        }

    # Log if the agent tried to pass a view (observability — how often does
    # the agent try to override the derivation?).
    agent_view = params.get("view")
    view_overridden = bool(agent_view and agent_view != derived_view)
    if view_overridden:
        log.info(
            "LA_RECONCILE: view override — agent tried %s, derived %s for symbol=%s "
            "(expected_price=%.2f, current=%.2f)",
            agent_view, derived_view, kwargs.get("symbol", "?"),
            result["expected_price_computed"], current_price or 0.0,
        )
        enriched["_forced_view_override"] = True
        enriched["_agent_submitted_view"] = agent_view

    # Phase 7.10c — deterministic reverse_dcf fallback. The `run_reverse_dcf`
    # tool is optional in the 7-stage pipeline; Opus sometimes skips it
    # under iteration pressure, leaving the UI's ReverseDcfCard empty and
    # `variant_perception` unable to cite market-implied growth. Since the
    # bisection is deterministic (no LLM reasoning needed), just compute
    # it at finalize time when the tool-derived block is missing it.
    # Never let this break the finalize path. (Matches the pattern in
    # blend_analyst_verdict but runs here so the direct persist_verdict
    # path used by the LA agent also benefits — that path bypasses
    # blend_analyst_verdict per lead_analyst.py:867.)
    try:
        sym = kwargs.get("symbol") or ""
        if sym and current_price:
            rdcf_result = _handle_run_reverse_dcf(
                {"current_price": float(current_price)},
                **{k: v for k, v in kwargs.items() if k != "symbol"},
                symbol=sym,
            )
            if rdcf_result and not rdcf_result.get("error"):
                enriched["reverse_dcf"] = rdcf_result
                enriched["_reverse_dcf_source"] = "finalize_fallback"
    except Exception as e:
        log.warning("LA_RECONCILE: reverse_dcf fallback failed: %s", e)

    # Phase 7.10d — deterministic sensitivity tornado fallback. Same
    # rationale as reverse_dcf: the `run_tornado_analysis` tool is
    # optional and the agent usually skips it, but the handler is pure
    # Python (shocks through `_project_scenario`). The LA-direct persist
    # path bypasses blend_analyst_verdict's existing fallback, so run it
    # here too.
    try:
        sym = kwargs.get("symbol") or ""
        if sym:
            from_scratch = _handle_run_tornado_analysis({}, symbol=sym)
            if isinstance(from_scratch, dict) and not from_scratch.get("error"):
                enriched["sensitivity_analysis"] = {
                    "top_sensitivity": from_scratch.get("top_sensitivity"),
                    "confidence_band_pct": from_scratch.get("confidence_band_pct"),
                    "ranked": from_scratch.get("sensitivities_ranked"),
                    "interpretation": from_scratch.get("interpretation"),
                    "shock_pct": from_scratch.get("shock_pct"),
                    "baseline_price": from_scratch.get("baseline_price"),
                    "source": "finalize_fallback",
                }
    except Exception as e:
        log.warning("LA_RECONCILE: tornado fallback failed: %s", e)

    # Phase 7.10a + 7.23 — build a canonical (deterministic template) thesis
    # sentence that's consistent by construction with derived view + scenario
    # math. Attached as `thesis_canonical` so the Phase 7.23 narrative
    # composer can fall back to it if the post-reconciliation LLM regeneration
    # fails validation.
    #
    # Note: this handler NO LONGER replaces `thesis` itself. Phase 7.23's
    # `narrative_composer.generate_final_narrative()` (called from
    # `run_lead_analyst` after reconciliation returns) owns the `thesis`
    # replacement. The agent's draft is preserved verbatim here as
    # `_thesis_finalize_draft`; the composer sees it as context.
    run_overrides = kwargs.get("run_overrides") or {}
    # F8 — merge the full Stage 2 bundle (forward_pe, peer_multiples,
    # optionality, exit_multiple) into per_scenario_assumptions before
    # persistence. The agent's finalize_report echo typically drops the
    # multiple fields (the bundles get reduced to 5 narrative keys —
    # catalyst, growth_cagr, margin_y5, rationale, wacc_risk_premium_bps).
    # Without this merge, persisted per_scenario_assumptions has no
    # multiples — which means numeric_consistency has no candidates to
    # match prose like "45x NTM multiple" against, even though the LA
    # cited valid scenario-level multiples in the prose. Bundle from
    # run_overrides is authoritative; agent's echo only OVERRIDES fields
    # it explicitly resends, never strips a Stage 2 field.
    agent_psa = params.get("per_scenario_assumptions") or {}
    bundle_psa = (
        {
            k: run_overrides.get(f"scenario_{k}")
            for k in ("bear", "base", "bull")
            if run_overrides.get(f"scenario_{k}")
        }
        if isinstance(run_overrides, dict) else {}
    )
    per_scenario: dict = {}
    for scen in ("bear", "base", "bull"):
        merged = dict(bundle_psa.get(scen) or {})
        echoed = agent_psa.get(scen) if isinstance(agent_psa, dict) else None
        if isinstance(echoed, dict):
            merged.update(echoed)
        if merged:
            per_scenario[scen] = merged
    # Source attribution + per-scenario independence. Resolve each scenario's
    # free-text evidence_citations (assumption-level + forward_pe/peer blocks)
    # into classified, source-linked citations and a per-scenario independence
    # ratio so the UI can show WHERE the valuation assumptions come from and
    # whether the scenario rests on independent (not solely company-authored)
    # evidence. Deterministic; never breaks the finalize path.
    if per_scenario:
        try:
            from .scenario_provenance import attach_scenario_provenance
            from ..db import get_engine
            _sym = kwargs.get("symbol")
            _ro = kwargs.get("run_overrides") or {}
            _ledger = _ro.get("evidence_ledger") if isinstance(_ro, dict) else None
            with get_engine().connect() as _conn:
                for _scen in per_scenario.values():
                    attach_scenario_provenance(_sym, _scen, _conn, _ledger)
        except Exception as _pe:
            log.warning("LA_RECONCILE: scenario provenance attach failed: %s", _pe)

    # Phase 4 — probability trail: deterministic prior → analyst tilt → cited
    # evidence. Advisory-only (never clamps/blocks). tilt_evidence_present =
    # does any scenario cite independent corroboration that could justify
    # deviating from the base rate? Persisted for the UI trail.
    try:
        from .scenario_prior import build_probability_trail
        _ro2 = kwargs.get("run_overrides") or {}
        _prior_entry = _ro2.get("_scenario_prior") if isinstance(_ro2, dict) else None
        _prior_val = (_prior_entry or {}).get("value") if isinstance(_prior_entry, dict) else None
        # Fallback: if the prior wasn't stashed in run_overrides (entry paths
        # that don't seed it), recompute it deterministically now — same run, so
        # same verdict-time features. Guarantees the trail populates.
        if not (isinstance(_prior_val, dict) and all(
            isinstance(_prior_val.get(k), (int, float)) for k in ("bull", "base", "bear")
        )):
            try:
                from .scenario_prior import compute_per_symbol_prior
                from ..db import get_engine as _ge
                _sym2 = kwargs.get("symbol")
                if _sym2:
                    with _ge().connect() as _pc:
                        _base = compute_per_symbol_prior(_sym2, conn=_pc)
                    if _base and all(isinstance(_base.get(k), (int, float)) for k in ("bull", "base", "bear")):
                        _prior_val = {"bull": _base["bull"], "base": _base["base"], "bear": _base["bear"]}
                        _prior_entry = {"value": _prior_val, "rationale": _base.get("rationale_plain") or _base.get("rationale"), "source": _base.get("source")}
            except Exception:
                pass
        _final_probs = params.get("scenario_probabilities")
        _has_indep = any(
            isinstance(s, dict) and (s.get("independence") or {}).get("has_independent")
            for s in (per_scenario or {}).values()
        )
        _trail = build_probability_trail(_prior_val, _final_probs, tilt_evidence_present=_has_indep)
        if _trail:
            if isinstance(_prior_entry, dict) and _prior_entry.get("rationale"):
                _trail["prior_rationale"] = _prior_entry.get("rationale")
            enriched["_probability_trail"] = _trail
    except Exception as _pte:
        log.warning("LA_RECONCILE: probability trail build failed: %s", _pte)
    # Write the merged version back into the persisted verdict so downstream
    # consumers (numeric_consistency eval, frontend ScenarioAnalysisPanel,
    # narrative_composer anchors) see the full Phase 7.6 contract — not the
    # narrative-only echo.
    if per_scenario:
        enriched["per_scenario_assumptions"] = per_scenario
    try:
        canonical = _build_canonical_thesis(
            view=derived_view,
            expected_price=result["expected_price_computed"],
            current_price=current_price,
            target_low=params.get("target_low"),
            target_base=params.get("target_base"),
            target_high=params.get("target_high"),
            probs=params.get("scenario_probabilities") or {},
            per_scenario_assumptions=per_scenario or None,
            primary_method=params.get("primary_method"),
            valuation_range=params.get("valuation_range"),
        )
        enriched["thesis_canonical"] = canonical
        # Phase 7.23: snapshot the agent's draft ahead of any downstream
        # replacement. Never resurfaced to UI — kept for ops / audit only.
        enriched["_thesis_finalize_draft"] = enriched.get("thesis")
        # Observability: flag when the agent's asserted view disagreed with
        # the server-derived view. (We no longer rewrite `thesis` here;
        # the Phase 7.23 composer does that using the reconciled numbers.)
        if view_overridden:
            enriched["_forced_view_override"] = True
    except Exception as e:
        # Never let the canonical-thesis builder break the finalize path.
        log.warning("LA_RECONCILE: canonical thesis build failed: %s", e)

    # Additive: annotate view↔target divergence on the reconciled verdict
    # (never flips the view; surfaces "fair value with large upside" tension).
    _div = _compute_view_target_divergence(enriched, current_price)
    if _div:
        enriched["_view_target_divergence"] = _div

    return {
        "ok": True,
        "finalized": True,
        "reconciliation_ok": True,
        "verdict": enriched,
    }


_register(
    name="finalize_report",
    description=(
        "REQUIRED: Call this to submit your final valuation assessment. You MUST call this tool "
        "to complete the analysis. Include your conviction, target prices (low/base/high), scenario "
        "probabilities, thesis, methodology, caveats, and risk assessment. The view "
        "(POSITIVE/NEUTRAL/NEGATIVE) is DERIVED from expected_price vs current price — do not "
        "attempt to pass it. Note: `thesis`, `why_now`, `explanation_short`, and `primary_risk` "
        "are DRAFTS — a downstream narrative composer will regenerate them using the final "
        "reconciled numbers. Submit best-effort prose; prioritize accurate structured numeric "
        "fields over prose polish. If reconciliation fails you will receive the errors back; "
        "correct the specific fields and call finalize_report again."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "view": {
                "type": "string",
                "enum": ["POSITIVE", "NEUTRAL", "NEGATIVE"],
                "description": (
                    "DEPRECATED — ignored when LA_RECONCILE_VERDICT is on. The handler derives "
                    "view from expected_price. Kept for backward compatibility during flag "
                    "rollout; will be removed after default-on."
                ),
            },
            "conviction_score": {"type": "integer", "description": "0-100"},
            "target_base": {"type": "number", "description": "Base case target price"},
            "target_low": {"type": "number", "description": "Bear case target price"},
            "target_high": {"type": "number", "description": "Bull case target price"},
            "thesis": {"type": "string", "description": "4-6 sentence investment thesis"},
            "methodology_used": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Valuation methods used (e.g., ['revenue_dcf', 'ev_revenue_regression'])",
            },
            "bull_cases": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "body": {"type": "string"},
                    },
                },
            },
            "bear_cases": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "body": {"type": "string"},
                    },
                },
            },
            "base_cases": {
                "type": "array",
                "description": (
                    "REQUIRED: 2-4 structural arguments for why the CENTRAL (base) "
                    "case holds — the durable supports that anchor the expected "
                    "outcome (e.g. installed-base recurring revenue, durable "
                    "demand, margin structure, balance-sheet strength, contracted "
                    "backlog). Distinct from bull upside drivers and bear risks; "
                    "these explain why the most-likely path is the most likely. "
                    "Each `body` MUST be a full-sentence prose explanation (≥20 "
                    "words, matching the depth of bull/bear case bodies — NOT a "
                    "bare label), and MUST cite supporting base-scenario evidence "
                    "inline with [^E0xx] markers drawn from the EVIDENCE LEDGER / "
                    "your base scenario's evidence_citations (e.g. the sell-side "
                    "rating distribution, beat-rate track record, segment mix, "
                    "consensus trajectory). The base column must not be thinner "
                    "or less-cited than bull/bear. Each: {title, body}."
                ),
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "body": {"type": "string"},
                    },
                },
            },
            "risks": {"type": "array", "items": {"type": "string"}},
            "catalysts": {"type": "array", "items": {"type": "string"}},
            "quality_adjustment": {
                "type": "integer",
                "description": "-15 to +15: qualitative adjustment to quant quality score",
            },
            "confidence_rationale": {"type": "string"},
            "explanation_short": {"type": "string", "description": "One-line summary (10-15 words)"},
            "primary_risk": {"type": "string"},
            "falsifier": {
                "type": "string",
                "description": (
                    "The single specific, ideally machine-checkable condition that "
                    "would invalidate the ENTIRE thesis (not merely dent it) — the "
                    "one number that, if it prints, means you were wrong. State a "
                    "concrete metric + threshold a reader could later check, e.g. "
                    "'gross margin below 38% for two consecutive quarters' or "
                    "'datacenter revenue growth decelerates below 15% YoY for two "
                    "quarters'. Must be distinct from `primary_risk` (a risk dents "
                    "the thesis; the falsifier breaks it). This renders as the "
                    "Opportunities card's 'Test' slot."
                ),
            },
            "why_now": {"type": "string", "description": "Why is this actionable now?"},
            "valuation_rank": {
                "type": "integer",
                "description": (
                    "1-100: Where this stock falls on the benchmark scale. "
                    "A rank of 80 means more attractively valued than ~80% of the universe. "
                    "Must be consistent with your view: POSITIVE → rank >70, NEUTRAL → 30-70, NEGATIVE → <30."
                ),
            },
            "variant_perception": {
                "type": "string",
                "description": (
                    "REQUIRED: What does CONSENSUS miss here? Articulate specifically "
                    "where your thesis differs from the street — e.g. 'Street models "
                    "15% revenue growth extrapolated from history; we model 12% "
                    "because they haven't priced in driver reclassification impact "
                    "(CA Prop 22 analog: +3.5% cost base)'. If you agree with consensus, "
                    "say so explicitly — do not invent disagreement. 2-3 sentences."
                ),
            },
            "quality_narrative": {
                "type": "string",
                "description": (
                    "REQUIRED: 4-6 sentence factual synthesis of the business-quality "
                    "picture, anchored in concrete numbers from the ## QUALITY TRAJECTORY "
                    "and ## SEGMENT ECONOMICS blocks of the briefing. Cross-cut at least "
                    "TWO of: financial trajectory (revenue/margins/FCF), segment economics, "
                    "capital allocation (capex/dividends/buybacks), management execution "
                    "(guidance credibility). DESCRIBE what's happening — do NOT use tone "
                    "words like 'compelling', 'concerning', 'strong', 'weak', 'attractive'. "
                    "Opinion lives in `thesis` and `variant_perception`; this field is the "
                    "data-anchored story. Example: 'FCF compressed from $73B to $7.7B over "
                    "three years as capex doubled to absorb AWS infrastructure spend. AWS "
                    "operating margin expanded 27% → 35% over the same window. Buybacks "
                    "halted in FY25 vs $6B+ in prior years; cash redirected to capex. "
                    "Guidance credibility HIGH with 8 of 8 quarters met or beat. North "
                    "America segment recovered to 6.5% margin from a -0.9% trough in FY22.'"
                ),
            },
            "risk_reward_ratio": {
                "type": "number",
                "description": (
                    "Upside to bull target / downside to bear target at current price. "
                    "Computed as (target_high − price) / (price − target_low). "
                    "Values > 2.0 are attractive; < 1.0 suggests skewed-downside asymmetry. "
                    "Use together with probability_weights to assess whether the "
                    "probability-weighted expected return justifies position sizing."
                ),
            },
            "time_to_catalyst_days": {
                "type": "integer",
                "description": (
                    "Days until the next material catalyst (earnings, regulatory "
                    "decision, product launch, trial readout). Null if no dated "
                    "catalyst on the horizon. Surface the catalyst itself in the "
                    "`catalysts` array."
                ),
            },
            # ------------------------------------------------------------------
            # Phase 7.2 — view derivation + reconciliation fields
            # (enforced at runtime by _reconcile_verdict when
            # LA_RECONCILE_VERDICT=1; always accepted in the schema so
            # flag-off flows are unaffected).
            # ------------------------------------------------------------------
            "scenario_probabilities": {
                "type": "object",
                "properties": {
                    "bull": {"type": "number", "minimum": 0, "maximum": 1,
                             "description": "P(bull scenario). target_high is realized at this probability."},
                    "base": {"type": "number", "minimum": 0, "maximum": 1,
                             "description": "P(base scenario)."},
                    "bear": {"type": "number", "minimum": 0, "maximum": 1,
                             "description": "P(bear scenario)."},
                    "rationale": {
                        "type": "string",
                        "description": (
                            "Why these weights, not 25/50/25. E.g. 'Guidance raised 3 of 4 "
                            "quarters + estimate revisions +5% 90d → bull 0.40. Regulatory "
                            "overhang caps base probability.'"
                        ),
                    },
                },
                "required": ["bull", "base", "bear", "rationale"],
                "description": (
                    "Probability weights on bull/base/bear scenarios. MUST sum to 1.0. "
                    "Default prior is 25/50/25; deviate only when disclosed signals + "
                    "guidance + consensus revisions align one direction. The "
                    "AssumptionsPacket's scenario_probabilities is the starting point — "
                    "reuse unless your analysis supersedes it. These weights drive "
                    "expected_price, which drives the view."
                ),
            },
            "expected_price": {
                "type": "number",
                "description": (
                    "DEPRECATED — ignored. The server computes expected_price from your "
                    "scenario_probabilities and target_low/base/high. You don't need to "
                    "submit this field. Kept in the schema for backward compatibility."
                ),
            },
            "caveats": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "severity": {"type": "string", "enum": ["HIGH", "MEDIUM", "LOW"]},
                        "category": {
                            "type": "string",
                            "description": "e.g. 'momentum', 'consensus_revision', 'regulatory', 'governance', 'technology_risk'",
                        },
                        "description": {"type": "string", "description": "1 sentence, plain English."},
                        "signal_source": {
                            "type": "string",
                            "description": "Where the signal came from: 'price_momentum', 'estimate_revisions_90d', 'scorecard_momentum', 'filing_risk_factors', etc.",
                        },
                    },
                    "required": ["severity", "category", "description"],
                },
                "description": (
                    "Risks to watch that you COULDN'T fully express through DCF "
                    "assumptions, WACC premium, or scenario probabilities. Examples: "
                    "price momentum is deteriorating, consensus estimate revisions are "
                    "negative, governance concerns, pending regulatory decisions. These "
                    "are surfaced in the UI as 'Risks to watch' — they do NOT flip the "
                    "view. If a headwind can be priced in (growth cut, WACC premium, bear "
                    "probability skew) — do that; it's NOT a caveat, it's an input."
                ),
            },
            # ------------------------------------------------------------------
            # Phase 7.5 — per-scenario audit fields (optional, populated when
            # LA_SCENARIO_PIPELINE is on). Let the frontend + post-deploy
            # quality eval inspect the agent's authored scenarios alongside
            # the final numbers. All optional for backward compat.
            # ------------------------------------------------------------------
            "per_scenario_assumptions": {
                "type": "object",
                "description": (
                    "Phase 7.5 — the agent's authored bear/base/bull bundles "
                    "from propose_scenarios, echoed back for audit. Each value "
                    "contains {catalyst, growth_cagr, margin_y5, "
                    "wacc_risk_premium_bps, rationale, evidence_citations}."
                ),
                "properties": {
                    "bear": {"type": "object"},
                    "base": {"type": "object"},
                    "bull": {"type": "object"},
                },
            },
            "per_scenario_method_prices": {
                "type": "object",
                "description": (
                    "Phase 7.5 — per-scenario per-method prices from "
                    "run_scenario_valuation. E.g. {bear: {dcf: 45, forward_pe: "
                    "60, peer: 55}, base: {...}, bull: {...}}."
                ),
            },
            "per_scenario_blended_prices": {
                "type": "object",
                "description": (
                    "Phase 7.5 — per-scenario final blended price. These become "
                    "target_low/target_base/target_high in the canonical triad."
                ),
                "properties": {
                    "bear": {"type": "number"},
                    "base": {"type": "number"},
                    "bull": {"type": "number"},
                },
            },
            "reconciliation_insights": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Phase 7.5 — optional — disagreement hypotheses from "
                    "reconcile_scenario_methods that informed the final blend."
                ),
            },
            # ------------------------------------------------------------------
            # Phase L2 — narrative_sensitivity_drivers (REQUIRED).
            # Mirrors the `drivers` schema in submit_narrative_sensitivity.
            # The handler validates via the shared `_validate_narrative_drivers`
            # helper and writes the cleaned list to
            # run_overrides["narrative_sensitivity"], same path the standalone
            # tool uses, so persistence at lead_analyst.py:1124 picks it up
            # without changes. The standalone tool is kept for chat agents
            # that need to query drivers independently of finalize.
            # ------------------------------------------------------------------
            "narrative_sensitivity_drivers": {
                "type": "array",
                "minItems": 0,
                "maxItems": 8,
                "description": (
                    "OPTIONAL. Name the business meaning behind the model's "
                    "sensitivity — do NOT supply dollar impacts. The tornado "
                    "already measures how much each input moves the valuation; "
                    "what it cannot say is what that input IS for this company. "
                    "Give each driver a business-specific `name` (>=2 words, "
                    "reading like a sell-side note: 'Azure AI capacity "
                    "constraints', not 'Growth'), a `mechanism` saying what "
                    "changes and why it moves value, and `maps_to` naming the "
                    "model input it acts through, so the engine can attach the "
                    "measured impact. Magnitudes are COMPUTED, never typed — a "
                    "figure written here is discarded. Drivers that do not act "
                    "through a model input (a regulatory outcome, a launch, "
                    "litigation) belong in the on-demand business-sensitivity "
                    "pass, which reprices them through the same DCF."
                ),
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": (
                                "Business-specific, >=2 words. 'Azure AI capacity "
                                "constraints', 'Copilot seat attach rate'."
                            ),
                        },
                        "mechanism": {
                            "type": "string",
                            "description": (
                                "1-2 sentences: WHAT changes if this moves and WHY "
                                "that drives value. >=20 chars."
                            ),
                        },
                        "maps_to": {
                            "type": "string",
                            "enum": ["base_growth", "margin_y5", "terminal_growth",
                                     "exit_multiple", "wacc"],
                            "description": (
                                "The model input this driver acts through. The engine "
                                "attaches the tornado's measured impact for it, so the "
                                "number a reader sees is one the model produced."
                            ),
                        },
                        "direction": {"type": "string", "enum": ["up", "down"]},
                        "evidence": {
                            "type": "string",
                            "description": (
                                "Where this comes from — a filing risk factor or "
                                "opportunity, a transcript line, a segment figure. "
                                "Cite the ledger id where one exists."
                            ),
                        },
                    },
                    "required": ["name", "mechanism", "maps_to", "direction"],
                },
            },
        },
        # `narrative_sensitivity_drivers` was REQUIRED and the largest property
        # in this schema. Two reasons it comes out.
        #
        # The terminal payload was too large to survive: both audited runs
        # logged a JSON parse failure at 8-9KB, and `quality_narrative` — a
        # long prose field with a >=200-char, 3-citation rule — was what got
        # dropped, forcing a reconciliation accept with unresolved errors.
        #
        # And its numbers were not analysis. Five of eight drivers carried the
        # SAME magnitude in both runs because all came from one LARGE x HIGH
        # bucket: price x 0.10 x 0.7 — $34.75 at 496.37, $34.42 at 491.71. The
        # figures tracked price, not the business.
        "required": ["conviction_score", "target_base", "thesis",
                      "methodology_used", "explanation_short",
                      "variant_perception",
                      "quality_narrative"],
    },
    handler=_handle_finalize_report,
)


# ===========================================================================
# Tool: query_news_events
# ===========================================================================
# Lets the agent pull the latest material news/event headlines that touched
# this symbol (direct hits + adjacent fanout) so it can reconcile its thesis
# against tariff/policy/litigation/M&A shocks within the last N days.
#
# Anti-overreaction guardrail #4 (time-decay) is applied: events past 80% of
# their declared horizon_impact_days are suppressed even if they fall inside
# the lookback window.

def _handle_query_news_events(params: dict, **kwargs) -> dict:
    """Return recent material events touching this symbol."""
    symbol = kwargs.get("symbol", "UNKNOWN")
    severity_min = (params.get("severity_min") or "medium").lower()
    if severity_min not in ("low", "medium", "high", "severe"):
        severity_min = "medium"
    lookback_days = int(params.get("lookback_days") or 14)
    lookback_days = max(1, min(90, lookback_days))
    max_events = int(params.get("max_events") or 8)
    max_events = max(1, min(20, max_events))

    from datetime import datetime, timedelta, timezone
    from sqlalchemy import text
    from ..db import get_engine

    severity_rank = {"low": 1, "medium": 2, "high": 3, "severe": 4}
    allowed = [s for s, r in severity_rank.items() if r >= severity_rank[severity_min]]
    severity_in = "(" + ",".join(f"'{s}'" for s in allowed) + ")"
    since = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()

    conn = kwargs.get("conn")
    eng = kwargs.get("db_engine") or get_engine()
    owns_conn = False
    if conn is None:
        conn = eng.connect()
        owns_conn = True

    try:
        rows = conn.execute(
            text(f"""
                SELECT e.article_id, e.event_type, e.severity, e.rationale,
                       e.horizon_impact_days, e.classified_at,
                       a.headline, a.url, a.source, a.published_at,
                       l.relevance
                  FROM news_event_symbol_link l
                  JOIN news_events e ON e.article_id = l.article_id
                  JOIN news_articles_raw a ON a.id = e.article_id
                 WHERE l.symbol = :sym
                   AND e.is_material = 1
                   AND e.severity IN {severity_in}
                   AND e.classified_at >= :since
                 ORDER BY
                   CASE e.severity
                     WHEN 'severe' THEN 4
                     WHEN 'high'   THEN 3
                     WHEN 'medium' THEN 2
                     ELSE 1
                   END DESC,
                   e.classified_at DESC
                 LIMIT :lim
            """),
            {"sym": symbol.upper(), "since": since, "lim": max_events * 3},
        ).fetchall()

        # Apply time-decay (guardrail #4).
        from .macro_context_block import _event_decay_multiplier, _DECAY_FLOOR
        from .news_sources._textutil import strip_html

        now = datetime.now(timezone.utc)
        events: list[dict] = []
        for r in rows:
            d = dict(r._mapping) if hasattr(r, "_mapping") else dict(r)
            try:
                ts = datetime.fromisoformat(str(d.get("classified_at")).replace("Z", "+00:00"))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
            except Exception:
                continue
            age_days = (now - ts).total_seconds() / 86400.0
            decay = _event_decay_multiplier(age_days, d.get("horizon_impact_days"))
            if decay <= _DECAY_FLOOR:
                continue
            events.append({
                "article_id": d.get("article_id"),
                "event_type": d.get("event_type"),
                "severity": d.get("severity"),
                "decay_multiplier": round(decay, 2),
                "rationale": d.get("rationale"),
                "headline": strip_html(d.get("headline")),
                "url": d.get("url"),
                "source": d.get("source"),
                "horizon_impact_days": d.get("horizon_impact_days"),
                "classified_at": str(d.get("classified_at") or ""),
                "relevance": d.get("relevance"),
            })
            if len(events) >= max_events:
                break

        return {
            "ok": True,
            "result": {
                "symbol": symbol.upper(),
                "lookback_days": lookback_days,
                "severity_min": severity_min,
                "events": events,
                "n_events": len(events),
                "guidance": (
                    "Time-decayed material events touching this symbol. "
                    "Anti-overreaction guardrails apply: the LA verdict's "
                    "target_base should only move if an event materially "
                    "shifts an underlying assumption (margin, growth, WACC). "
                    "Otherwise reflect impact in caveats + scenario weights "
                    "(<=15pp shift) and cite the event in variant_perception."
                ),
            },
        }
    finally:
        if owns_conn:
            try:
                conn.close()
            except Exception:
                pass


# ===========================================================================
# Tool: get_regional_rotation
# ===========================================================================
# Surfaces the latest regional_flow_proxy snapshot (5 regions × RS vs SPY)
# so the agent can sanity-check geographic exposure assumptions. For a
# non-US holding (e.g. SAP.DE, TSCO.L, 7203.T) the LA can see whether the
# region is in net-inflow or net-outflow mode vs the US benchmark.

def _handle_get_regional_rotation(params: dict, **kwargs) -> dict:
    """Return the latest cross-region relative-strength snapshot."""
    region_filter = (params.get("region") or "").upper().strip()
    try:
        from .regional_flow import get_latest_flow
        rows = get_latest_flow(conn=kwargs.get("conn"))
    except Exception as e:
        return {"ok": False, "error": f"regional_flow read failed: {e}"}

    if region_filter:
        rows = [r for r in rows if r.get("region") == region_filter]

    if not rows:
        return {
            "ok": True,
            "result": {
                "rows": [],
                "guidance": (
                    "No regional_flow_proxy data available. The daily refresh "
                    "may still be warming up. Treat regional rotation as null "
                    "context for this verdict."
                ),
            },
        }

    return {
        "ok": True,
        "result": {
            "asof": rows[0].get("asof_date"),
            "rows": rows,
            "guidance": (
                "Regional ETF relative strength vs SPY (in percentage points). "
                "Positive rs_vs_spx_* = region outperforming US over that window. "
                "ETFs used: US=SPY, EU=EZU, GB=EWU, JP=EWJ, CN=FXI. "
                "Use this to confirm or challenge cross-region exposure "
                "assumptions; it is a coincident signal — capital has already "
                "moved. Do not treat as a leading indicator."
            ),
        },
    }


# ===========================================================================
# Tool: get_policy_stance
# ===========================================================================
# Surfaces the latest hawkish/dovish classification of central-bank
# speeches for a region. Lets the LA reconcile its WACC and growth
# assumptions against the actual policy backdrop — e.g. "we're using
# a 4.5% RFR but Lagarde just shifted dovish three speeches in a row,
# so the EU base case probably overstates cost of capital."

def _handle_get_policy_stance(params: dict, **kwargs) -> dict:
    """Return recent central-bank statements + aggregate stance."""
    region = (params.get("region") or "").upper().strip() or None
    if region and region not in ("US", "EU", "GB", "JP", "CN"):
        region = None
    lookback_days = int(params.get("lookback_days") or 30)
    lookback_days = max(1, min(180, lookback_days))

    try:
        from .policy_extraction import get_policy_stance
        rows = get_policy_stance(region=region, lookback_days=lookback_days, limit=10)
    except Exception as e:
        return {"ok": False, "error": f"policy_stance read failed: {e}"}

    if not rows:
        return {
            "ok": True,
            "result": {
                "rows": [],
                "guidance": (
                    "No recent classified central-bank statements for "
                    f"{region or 'any region'} in the last {lookback_days} "
                    "days. Treat the policy backdrop as null context for "
                    "this verdict."
                ),
            },
        }

    # Recency-weighted aggregate stance per region.
    from collections import defaultdict
    from datetime import datetime, timezone
    agg: dict[str, dict] = defaultdict(lambda: {"score_sum": 0.0, "weight_sum": 0.0, "n": 0})
    now = datetime.now(timezone.utc)
    for r in rows:
        try:
            reg = (r.get("region") or "").upper()
            score = r.get("hawkish_dovish_score")
            if not reg or score is None:
                continue
            ts_str = r.get("statement_date") or r.get("classified_at")
            ts = datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            age_days = max(1.0, (now - ts).total_seconds() / 86400.0)
            w = 1.0 / age_days
            agg[reg]["score_sum"] += float(score) * w
            agg[reg]["weight_sum"] += w
            agg[reg]["n"] += 1
        except Exception:
            continue

    aggregate = {
        reg: {
            "score": round(vals["score_sum"] / vals["weight_sum"], 3) if vals["weight_sum"] > 0 else None,
            "n_statements": vals["n"],
        }
        for reg, vals in agg.items()
    }

    return {
        "ok": True,
        "result": {
            "region": region,
            "lookback_days": lookback_days,
            "rows": rows[:5],  # surface top 5 most recent; full list in /policy-stance route
            "aggregate_by_region": aggregate,
            "guidance": (
                "Hawkish/dovish scores from BIS-aggregated central-bank "
                "speeches. Score in [-1, +1]: negative = dovish (rate "
                "cuts, accommodation); positive = hawkish (rate hikes, "
                "restrictive). LEADING signal — central-bank language "
                "typically shifts 1-3 weeks before rate decisions price "
                "in fully. Use to validate or challenge your WACC + "
                "growth assumptions, not as a standalone view-setter."
            ),
        },
    }


_register(
    name="get_policy_stance",
    description=(
        "Retrieve recent central-bank speeches with hawkish/dovish "
        "scoring for a region (US Fed / EU ECB / GB BoE / JP BoJ / "
        "CN PBoC). Use to validate WACC + growth assumptions against "
        "the current policy backdrop. Leading signal: 1-3 weeks ahead "
        "of rate-path repricing."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "region": {
                "type": "string",
                "enum": ["US", "EU", "GB", "JP", "CN"],
                "description": "Optional. Filter to one region. Omit to receive all 5.",
            },
            "lookback_days": {
                "type": "integer",
                "minimum": 1,
                "maximum": 180,
                "description": "How far back to look. Default 30.",
            },
        },
        "required": [],
    },
    handler=_handle_get_policy_stance,
)


_register(
    name="get_regional_rotation",
    description=(
        "Retrieve cross-region equity relative-strength snapshot "
        "(SPY baseline; EU/GB/JP/CN ETFs vs SPY at 30d/90d/YTD horizons "
        "plus volume z-score). Use when valuing a non-US symbol or when "
        "scenario authoring needs to reconcile against regional rotation."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "region": {
                "type": "string",
                "enum": ["US", "EU", "GB", "JP", "CN"],
                "description": "Optional. Filter to one region. Omit to receive all 5.",
            },
        },
        "required": [],
    },
    handler=_handle_get_regional_rotation,
)


_register(
    name="query_news_events",
    description=(
        "Retrieve recent material news/events touching this symbol "
        "(direct + adjacent fanout). Returns time-decayed events with "
        "severity, event_type, horizon, and a decay multiplier. Use after "
        "scenario authoring to confirm or challenge the bull/base/bear "
        "frames against real-world news. IMPORTANT: events shift "
        "scenario weights (capped at +/-15pp) and caveats; they should "
        "only move target_base when they alter a fundamental assumption."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "severity_min": {
                "type": "string",
                "enum": ["low", "medium", "high", "severe"],
                "description": "Minimum severity to include. Default 'medium'.",
            },
            "lookback_days": {
                "type": "integer",
                "minimum": 1,
                "maximum": 90,
                "description": "How far back to look. Default 14.",
            },
            "max_events": {
                "type": "integer",
                "minimum": 1,
                "maximum": 20,
                "description": "Cap on returned events. Default 8.",
            },
        },
        "required": [],
    },
    handler=_handle_query_news_events,
)


# ---------------------------------------------------------------------------
# Phase 4a (real-economy depth program) — get_forward_demand
# ---------------------------------------------------------------------------

def _handle_get_forward_demand(params: dict, **kwargs) -> dict:
    """Independent forward real-demand read for the symbol's industry + its
    value-chain position. Reads (1) the live real-economy substrate
    (`real_economy_map`), (2) Dawo's industry demand/supply model
    (`industry_outlook` Phase-2 fields), and (3) the cross-sector value chain
    (`theme_cascade_graph`) — NONE of which is sell-side consensus. This is the
    read the agent forms a variant view against the Street with. Never raises."""
    from sqlalchemy import text

    symbol = (kwargs.get("symbol") or "").upper()
    conn = kwargs.get("conn")
    include_vc = bool(params.get("include_value_chain", True))
    out: dict[str, Any] = {"ok": True, "symbol": symbol}

    own_conn = False
    if conn is None:
        try:
            from ..db import get_engine
            conn = get_engine().connect()
            own_conn = True
        except Exception:
            return {"ok": False, "reason": "no_conn"}

    try:
        # Resolve sector + industry for the symbol.
        sector = industry = None
        try:
            row = conn.execute(text(
                "SELECT sector, industry FROM company_profiles WHERE symbol = :s LIMIT 1"
            ), {"s": symbol}).fetchone()
            if row:
                sector, industry = row[0], row[1]
        except Exception:
            pass
        if not industry:
            try:
                row = conn.execute(text(
                    "SELECT industry FROM analyst_research WHERE symbol = :s "
                    "AND industry IS NOT NULL AND industry != '' "
                    "ORDER BY run_ts DESC LIMIT 1"
                ), {"s": symbol}).fetchone()
                if row:
                    industry = row[0]
            except Exception:
                pass
        out["industry"] = industry
        out["sector"] = sector

        # 1. Live real-economy forward-demand substrate driving this industry.
        try:
            from . import real_economy_map
            out["forward_demand_drivers"] = real_economy_map.drivers_with_values(industry, conn=conn)
            # Phase 7: the live input-cost drivers pressuring this industry's margin.
            out["forward_cost_drivers"] = real_economy_map.cost_drivers_with_values(industry, conn=conn)
        except Exception:
            out["forward_demand_drivers"] = []
            out["forward_cost_drivers"] = []

        # 2. Dawo's industry demand/supply model (Phase 2).
        try:
            irow = conn.execute(text("""
                SELECT cycle_position, demand_growth_12m, demand_supply_balance,
                       supply_response, pricing_power, margin_direction,
                       variant_vs_consensus_json, demand_composition_json,
                       margin_composition_json
                FROM industry_outlook WHERE industry = :ind
                ORDER BY as_of_date DESC LIMIT 1
            """), {"ind": industry}).fetchone()
            if irow:
                try:
                    vc = json.loads(irow[6]) if isinstance(irow[6], str) else (irow[6] or None)
                except Exception:
                    vc = None
                try:
                    dcomp = json.loads(irow[7]) if isinstance(irow[7], str) else (irow[7] or None)
                except Exception:
                    dcomp = None
                try:
                    mcomp = json.loads(irow[8]) if isinstance(irow[8], str) else (irow[8] or None)
                except Exception:
                    mcomp = None
                out["industry_demand_supply"] = {
                    "cycle_position": irow[0],
                    "demand_growth_12m": irow[1],
                    "demand_supply_balance": irow[2],
                    "supply_response": irow[3],
                    "pricing_power": irow[4],
                    "margin_direction": irow[5],
                    "variant_vs_consensus": vc,
                    # Phase 6: the headline demand decomposed into named end-markets
                    "demand_composition": dcomp,
                    # Phase 7: the margin move decomposed into a price/cost/mix bridge
                    "margin_composition": mcomp,
                }
        except Exception:
            pass

        # 3. Cross-sector value-chain themes touching this industry.
        if include_vc and industry:
            try:
                from . import theme_cascade_graph
                vcwl = theme_cascade_graph.value_chain_winners_losers(conn=conn)
                il = industry.lower()
                hits = []
                for t in (vcwl.get("themes") or []):
                    def _match(edges):
                        return [e for e in edges if e.get("industry")
                                and (e["industry"].lower() in il or il in e["industry"].lower())]
                    ben = _match(t.get("beneficiaries", []))
                    vic = _match(t.get("victims", []))
                    if ben or vic:
                        edge = (ben or vic)[0]
                        hits.append({
                            "theme_name": t.get("theme_name"),
                            "position": "beneficiary" if ben else "victim",
                            "mechanism": edge.get("mechanism"),
                            "magnitude": edge.get("magnitude"),
                        })
                out["value_chain_themes"] = hits
            except Exception:
                out["value_chain_themes"] = []

        if not industry:
            out["note"] = "no industry mapped for this symbol; forward-demand substrate unavailable"
        return out
    finally:
        if own_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


_register(
    name="get_forward_demand",
    description=(
        "Independent forward real-demand read for this symbol's industry and "
        "its value-chain position — grounded in real-economy indicators "
        "(capacity utilization, orders/backlog, inventory-to-sales, freight, "
        "vehicle SAAR, housing starts) and Dawo's industry demand/supply model, "
        "NOT sell-side consensus. Returns the live demand drivers, the "
        "industry's demand/supply balance, pricing power, margin direction, its "
        "variant-vs-consensus claim, the demand COMPOSITION (the headline demand "
        "decomposed into named end-markets, each with share/growth/trend), the "
        "MARGIN COMPOSITION (the margin move decomposed into a named price/cost/mix "
        "bridge with the competitive basis for pricing), the live input-cost "
        "drivers, and the cross-sector themes the industry sits on. Use this to "
        "form forward demand + margin views you can DEFEND against the Street — "
        "attribute the headline numbers to their named drivers and name where they diverge."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "include_value_chain": {
                "type": "boolean",
                "description": "Include cross-sector value-chain themes. Default true.",
            },
        },
        "required": [],
    },
    handler=_handle_get_forward_demand,
)
