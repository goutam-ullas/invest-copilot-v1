from __future__ import annotations

"""
Per-scenario source attribution + independence.

The Lead Analyst's bull/base/bear scenarios drive the blended valuation. Each
scenario carries LLM-authored `evidence_citations` — free-text tool-output
pointers like "filing_risk_factors.regulatory[0].severity='HIGH'" or
"sell_side.target_mean=210" or "reverse_dcf.implied_growth_5y=0.38".

This module turns those free-text pointers into structured, classified, and
(where possible) source-linked citations so the UI can show WHERE each
scenario's assumptions come from and whether the scenario rests on independent
evidence — not solely the company's own filings.

Design:
  - Reuses the provenance taxonomy from `evidence_provenance.py`
    (SELF_REPORTED / INDEPENDENT / MARKET_DERIVED / DERIVED).
  - `classify_citation` maps a citation token to a provenance class by
    keyword/prefix (deterministic, no LLM).
  - `resolve_citation` classifies + attaches a human label and, for SEC
    filing-derived citations, a verifiable EDGAR link built from the latest
    stored `accession_no` (reuses analyst_tools._sec_search_url).
  - `compute_scenario_independence` gives a per-scenario independence ratio
    (independent + market-derived) / classified, mirroring the briefing-level
    metric in evidence_provenance.

Deterministic ⇒ safe to run in a backfill over already-persisted verdicts; no
model calls. Honest by construction: tokens we can't classify are tagged
`unclassified` (not silently dropped or claimed as sourced), and a scenario
whose citations are all company-reported surfaces a 0% independence ratio
rather than an implied SEC link.

All functions return plain dicts / never raise.
"""

import logging
import re
from typing import Any

from .evidence_provenance import (
    DERIVED,
    INDEPENDENT,
    MARKET_DERIVED,
    SELF_REPORTED,
    _CLASS_LABEL,
)

log = logging.getLogger(__name__)

UNCLASSIFIED = "unclassified"

# Keyword → (provenance_class, human label, sec_table|None).
# Ordered most-specific first; first containment match on the normalized
# (lowercased) citation token wins. `sec_table` names the filing table whose
# latest accession backs a verifiable EDGAR link (SELF_REPORTED filings only).
_CITATION_RULES: list[tuple[str, str, str, str | None]] = [
    # ── Company-authored (SEC self-reported) — verifiable via accession ──
    ("filing_risk_factor", SELF_REPORTED, "10-K Item 1A risk factors", "filing_risk_factors"),
    ("risk_factor", SELF_REPORTED, "10-K Item 1A risk factors", "filing_risk_factors"),
    ("item_1a", SELF_REPORTED, "10-K Item 1A risk factors", "filing_risk_factors"),
    ("filing_opportunit", SELF_REPORTED, "10-K Item 7 (MD&A) opportunities", "filing_opportunities"),
    ("opportunit", SELF_REPORTED, "10-K Item 7 (MD&A) opportunities", "filing_opportunities"),
    ("item_7", SELF_REPORTED, "10-K Item 7 (MD&A)", "filing_opportunities"),
    ("md&a", SELF_REPORTED, "10-K Item 7 (MD&A)", "filing_opportunities"),
    ("10_k", SELF_REPORTED, "SEC 10-K filing", "filing_risk_factors"),
    ("10_q", SELF_REPORTED, "SEC 10-Q filing", "filing_risk_factors"),
    ("8_k", SELF_REPORTED, "SEC 8-K filing", "filing_risk_factors"),
    ("segment", SELF_REPORTED, "10-K segment disclosure", "company_segments"),
    ("guidance_trajectory", SELF_REPORTED, "Company guidance trajectory", None),
    ("guidance", SELF_REPORTED, "Company guidance", None),
    ("transcript", SELF_REPORTED, "Earnings-call transcript", None),
    ("filing_sentiment", SELF_REPORTED, "Filing sentiment (management tone)", None),
    ("recent_quarter", SELF_REPORTED, "Recent-quarter reported actuals", None),
    ("reported_actuals", SELF_REPORTED, "Recent-quarter reported actuals", None),
    ("fundamentals", SELF_REPORTED, "Fundamentals (XBRL)", None),
    ("forensic", SELF_REPORTED, "Forensic quality (on company XBRL)", None),
    # ── Independent (third parties, no company-narrative incentive) ──
    ("sell_side", INDEPENDENT, "Sell-side analyst PT / ratings", None),
    ("sellside", INDEPENDENT, "Sell-side analyst PT / ratings", None),
    ("consensus", INDEPENDENT, "Consensus estimates (sell-side)", None),
    ("analyst", INDEPENDENT, "Sell-side analyst PT / ratings", None),
    ("price_target", INDEPENDENT, "Sell-side price target", None),
    ("peer_crossread", INDEPENDENT, "Peer cross-read (independent triangulation)", None),
    ("cross_read", INDEPENDENT, "Peer cross-read (independent triangulation)", None),
    ("crossread", INDEPENDENT, "Peer cross-read (independent triangulation)", None),
    ("regulatory", INDEPENDENT, "Regulatory / government data", None),
    ("fda", INDEPENDENT, "Regulatory (FDA)", None),
    ("gov_award", INDEPENDENT, "Government award data", None),
    ("alt_demand", INDEPENDENT, "Alt-demand nowcast", None),
    ("nowcast", INDEPENDENT, "Alt-demand nowcast", None),
    ("news", INDEPENDENT, "Recent news (independent media)", None),
    ("macro", INDEPENDENT, "Top-down macro", None),
    ("industry", INDEPENDENT, "Top-down industry", None),
    ("sector_strategy", INDEPENDENT, "Top-down sector strategy", None),
    ("top_down", INDEPENDENT, "Top-down macro / industry / sector", None),
    # ── Market-derived (revealed by market behaviour) ──
    ("technical", MARKET_DERIVED, "Technical signals", None),
    ("momentum", MARKET_DERIVED, "Price momentum", None),
    ("short_interest", MARKET_DERIVED, "Short interest", None),
    ("insider", MARKET_DERIVED, "Insider activity (Form 4)", None),
    ("options", MARKET_DERIVED, "Options positioning", None),
    ("implied_vol", MARKET_DERIVED, "Options-implied volatility", None),
    ("13f", MARKET_DERIVED, "13F institutional flow", None),
    ("institutional", MARKET_DERIVED, "13F institutional flow", None),
    ("comps", MARKET_DERIVED, "Comparable companies (peer-relative)", None),
    ("peer_multiple", MARKET_DERIVED, "Peer-relative multiples", None),
    ("peer_regression", MARKET_DERIVED, "Peer multiple regression", None),
    # ── Derived (our own model transformations — not external evidence) ──
    ("adversarial", DERIVED, "Adversarial challenge (model-derived)", None),
    ("bull_champion", DERIVED, "Bull-champion challenge (model-derived)", None),
    ("calibrator", DERIVED, "Calibrator baseline (model-derived)", None),
    ("self_relative", DERIVED, "Self-relative valuation (model-derived)", None),
    ("reverse_dcf", DERIVED, "Reverse DCF (model-derived)", None),
    ("dcf", DERIVED, "DCF (model-derived)", None),
    ("tornado", DERIVED, "Tornado sensitivity (model-derived)", None),
    ("scorecard", DERIVED, "Quant scorecard (model-derived)", None),
    ("dispersion", DERIVED, "Valuation dispersion (model-derived)", None),
    ("scenario_stress", DERIVED, "Scenario stress (model-derived)", None),
    ("forward_pe", DERIVED, "Forward P/E (model-derived)", None),
]

_INDEPENDENT_CLASSES = (INDEPENDENT, MARKET_DERIVED)


def classify_citation(citation: str) -> tuple[str, str, str | None]:
    """Map a free-text citation token to (provenance_class, label, sec_table).

    Deterministic keyword match on the normalized token. Returns
    (UNCLASSIFIED, "Unclassified source", None) when nothing matches — we never
    guess a class we can't justify.
    """
    norm = re.sub(r"[\s\-]+", "_", str(citation or "").strip().lower())
    for keyword, prov, label, sec_table in _CITATION_RULES:
        if keyword in norm:
            return prov, label, sec_table
    return UNCLASSIFIED, "Unclassified source", None


def _latest_accession(symbol: str, table: str, conn) -> tuple[str | None, str | None]:
    """Latest (accession_no, as_of) for a filing table + symbol. None on miss.
    Only `filing_risk_factors`, `filing_opportunities`, `company_segments`
    carry accession_no; guard the table name against injection by allow-list."""
    allowed = {
        "filing_risk_factors": "as_of",
        "filing_opportunities": "as_of",
        "company_segments": "updated_at",
    }
    ts_col = allowed.get(table)
    if not ts_col:
        return None, None
    try:
        from sqlalchemy import text
        row = conn.execute(text(
            f"SELECT accession_no, {ts_col} FROM {table} "
            f"WHERE symbol = :s AND accession_no IS NOT NULL "
            f"ORDER BY {ts_col} DESC NULLS LAST LIMIT 1"
        ), {"s": (symbol or "").upper()}).fetchone()
        if row:
            return (str(row[0]) if row[0] else None,
                    str(row[1])[:10] if row[1] else None)
    except Exception as e:
        log.debug("scenario_provenance: accession lookup failed (%s/%s): %s", table, symbol, e)
    return None, None


def resolve_citation(symbol: str | None, citation: str, conn=None) -> dict:
    """Classify a citation and attach a label + verifiable SEC link when the
    citation is filing-derived and an accession is on file.

    Returns: {citation, provenance, provenance_label, source_line, source_url?}.
    `conn` is optional; without it (or for non-SEC classes) source_url is None
    and we fall back to a class label. Never raises.
    """
    prov, label, sec_table = classify_citation(citation)
    out: dict[str, Any] = {
        "citation": str(citation or "").strip(),
        "provenance": prov,
        "provenance_label": _CLASS_LABEL.get(prov, "unclassified"),
        "source_line": label,
        "source_url": None,
    }
    if sec_table and conn is not None and symbol:
        try:
            accession, as_of = _latest_accession(symbol, sec_table, conn)
            if accession:
                from .analyst_tools import _sec_search_url
                out["source_url"] = _sec_search_url(accession, symbol)
                suffix = f" · Accession {accession}" + (f" · filed {as_of}" if as_of else "")
                out["source_line"] = f"{label}{suffix}"
            else:
                # No accession on file — keep the class label, still link to the
                # company's EDGAR listing so the claim is checkable.
                from .analyst_tools import _sec_search_url
                out["source_url"] = _sec_search_url(None, symbol)
        except Exception as e:
            log.debug("scenario_provenance: resolve failed for %s/%s: %s", symbol, citation, e)
    return out


def resolve_scenario_evidence(symbol: str | None, citations: list[str] | None, conn=None) -> list[dict]:
    """Resolve a scenario's full citation list (deduped, order-preserved)."""
    if not citations:
        return []
    seen: set[str] = set()
    resolved: list[dict] = []
    for c in citations:
        key = str(c or "").strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        resolved.append(resolve_citation(symbol, c, conn))
    return resolved


def compute_scenario_independence(resolved: list[dict] | None) -> dict:
    """Per-scenario independence ratio over CLASSIFIED citations.

    ratio = (independent + market_derived) / (classified non-unclassified).
    Unclassified citations sit in neither numerator nor denominator (we don't
    let unknowns inflate or deflate the score). Returns counts + ratio +
    `has_independent` (the forward-validation signal: a scenario must not rest
    solely on company-authored evidence)."""
    counts = {SELF_REPORTED: 0, INDEPENDENT: 0, MARKET_DERIVED: 0, DERIVED: 0, UNCLASSIFIED: 0}
    for r in resolved or []:
        p = r.get("provenance", UNCLASSIFIED)
        counts[p] = counts.get(p, 0) + 1
    classified = counts[SELF_REPORTED] + counts[INDEPENDENT] + counts[MARKET_DERIVED] + counts[DERIVED]
    independent_n = counts[INDEPENDENT] + counts[MARKET_DERIVED]
    return {
        "counts": counts,
        "classified": classified,
        "independent_blocks": independent_n,
        "independence_ratio": round(independent_n / classified, 3) if classified else 0.0,
        "has_independent": independent_n > 0,
    }


def has_independent_citation(citations: list[str] | None) -> bool:
    """Cheap check for the scenario validator: does this citation list include
    at least one independent / market-derived source (not solely company-
    authored / model-derived)? Used to enforce that scenarios don't rest only
    on the company's own filings."""
    for c in citations or []:
        prov, _, _ = classify_citation(c)
        if prov in _INDEPENDENT_CLASSES:
            return True
    return False


def attach_scenario_provenance(symbol: str | None, scenario: dict, conn=None) -> dict:
    """Enrich one scenario bundle in place with `evidence_resolved` +
    `independence`, pulling citations from the assumption level AND the
    forward_pe / peer_multiples blocks. Returns the same dict for chaining."""
    if not isinstance(scenario, dict):
        return scenario
    cites: list[str] = []
    cites += list(scenario.get("evidence_citations") or [])
    for blk in ("forward_pe", "peer_multiples"):
        b = scenario.get(blk)
        if isinstance(b, dict):
            cites += list(b.get("evidence_citations") or [])
    resolved = resolve_scenario_evidence(symbol, cites, conn)
    scenario["evidence_resolved"] = resolved
    scenario["independence"] = compute_scenario_independence(resolved)
    return scenario
