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
import os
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


def resolve_citation(symbol: str | None, citation, conn=None, ledger: list[dict] | None = None) -> dict:
    """Classify a citation and attach a label + verifiable SEC link when the
    citation is filing-derived and an accession is on file.

    Dual-read: `citation` may be a legacy free-text string or a
    `{evidence_id, claim}` object. When it carries an `evidence_id` that resolves
    against `ledger`, the ledger item is AUTHORITATIVE for class/label/tier (no
    keyword guessing). Returns
    {citation, provenance, provenance_label, source_line, source_url?,
     evidence_id?, source_tier?, trust_score?}. Never raises.
    """
    eid, text = normalize_citation(citation)
    idx = _ledger_index(ledger)
    if eid and eid in idx:
        item = idx[eid]
        prov = item.get("provenance", UNCLASSIFIED)
        label = item.get("block") or _CLASS_LABEL.get(prov, "source")
        out: dict[str, Any] = {
            "citation": text or eid,
            "evidence_id": eid,
            "provenance": prov,
            "provenance_label": _CLASS_LABEL.get(prov, "unclassified"),
            "source_line": label,
            "source_url": None,
            "source_tier": item.get("source_tier"),
            "trust_score": item.get("trust_score"),
        }
        # Even ledger-resolved SEC filings get a verifiable EDGAR link.
        _, _, sec_table = classify_citation(label)
        if sec_table and conn is not None and symbol:
            try:
                accession, as_of = _latest_accession(symbol, sec_table, conn)
                from .analyst_tools import _sec_search_url
                out["source_url"] = _sec_search_url(accession, symbol)
                if accession:
                    out["source_line"] = f"{label} · Accession {accession}" + (f" · filed {as_of}" if as_of else "")
            except Exception:
                pass
        return out

    # Legacy free-text path (keyword classification).
    prov, label, sec_table = classify_citation(text)
    out = {
        "citation": text,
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
            log.debug("scenario_provenance: resolve failed for %s/%s: %s", symbol, text, e)
    return out


def resolve_scenario_evidence(symbol: str | None, citations: list | None, conn=None, ledger: list[dict] | None = None) -> list[dict]:
    """Resolve a scenario's full citation list (deduped, order-preserved).
    Dual-read: each citation may be a string or `{evidence_id, claim}`."""
    if not citations:
        return []
    seen: set[str] = set()
    resolved: list[dict] = []
    for c in citations:
        eid, txt = normalize_citation(c)
        key = (eid or txt or "").strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        resolved.append(resolve_citation(symbol, c, conn, ledger))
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


def has_independent_citation(citations: list | None, ledger: list[dict] | None = None) -> bool:
    """Does this citation list include at least one independent / market-derived
    source? Dual-read: citations may be free-text strings (keyword-classified)
    or `{evidence_id, claim}` objects (resolved against `ledger` when given)."""
    idx = _ledger_index(ledger)
    for c in citations or []:
        prov = _citation_provenance(c, idx)
        if prov in _INDEPENDENT_CLASSES:
            return True
    return False


# ── Phase 2: structured, fact-checked evidence references (cite by id) ──────

def _ledger_index(ledger: list[dict] | None) -> dict[str, dict]:
    """Map evidence_id -> ledger item. Empty when no ledger."""
    out: dict[str, dict] = {}
    for it in ledger or []:
        if isinstance(it, dict) and it.get("evidence_id"):
            out[str(it["evidence_id"]).strip().upper()] = it
    return out


# Matches a leading evidence id, optionally followed by ": claim" / " - claim"
# / " claim". The model emits e.g. 'E001: consensus FY31 rev implies 22% CAGR'.
# `E\d` requires a digit after E so "EBITDA margin" never matches.
_EVIDENCE_ID_PREFIX_RE = re.compile(r"^(E\d{1,4})\b[:\s\-]*(.*)$", re.IGNORECASE | re.DOTALL)


def normalize_citation(c) -> tuple[str | None, str]:
    """Dual-read a citation → (evidence_id|None, text). Accepts a
    `{evidence_id, claim}` object, or a STRING that leads with an evidence id —
    bare ("E016") or prefixed ("E016: sell-side BUY consensus"), the forms the
    model actually emits — or legacy free text."""
    if isinstance(c, dict):
        eid = c.get("evidence_id")
        eid = str(eid).strip().upper() if eid else None
        text = str(c.get("claim") or c.get("text") or eid or "").strip()
        return eid, text
    s = str(c or "").strip()
    m = _EVIDENCE_ID_PREFIX_RE.match(s)
    if m:
        eid = m.group(1).upper()
        return eid, (m.group(2).strip() or eid)
    return None, s


def _citation_provenance(c, idx: dict[str, dict]) -> str:
    """Provenance class for one citation: from the ledger when it carries a
    resolvable evidence_id, else keyword classification of its text."""
    eid, text = normalize_citation(c)
    if eid and eid in idx:
        return idx[eid].get("provenance", UNCLASSIFIED)
    prov, _, _ = classify_citation(text)
    return prov


def validate_evidence_citations(citations: list | None, ledger: list[dict] | None) -> list[str]:
    """Phase-2 fact-check. Returns a list of error strings (empty = valid).
    Every object-form citation's `evidence_id` must resolve against the run's
    ledger; legacy free-text strings are allowed through (dual-read). Echoes the
    available ids on failure so the agent can self-correct."""
    idx = _ledger_index(ledger)
    errors: list[str] = []
    avail = ", ".join(sorted(idx.keys())) or "(none)"
    for c in citations or []:
        eid, _ = normalize_citation(c)
        if eid and eid not in idx:
            errors.append(
                f"evidence_id {eid!r} does not resolve to a briefing evidence "
                f"item. Cite one of: {avail}."
            )
    return errors


def attach_scenario_provenance(symbol: str | None, scenario: dict, conn=None, ledger: list[dict] | None = None) -> dict:
    """Enrich one scenario bundle in place with `evidence_resolved` +
    `independence`, pulling citations from the assumption level AND the
    forward_pe / peer_multiples blocks. `ledger` (the per-analysis evidence
    ledger) makes evidence_id-based citations authoritative. Returns the same
    dict for chaining."""
    if not isinstance(scenario, dict):
        return scenario
    cites: list = []
    cites += list(scenario.get("evidence_citations") or [])
    for blk in ("forward_pe", "peer_multiples"):
        b = scenario.get(blk)
        if isinstance(b, dict):
            cites += list(b.get("evidence_citations") or [])
    resolved = resolve_scenario_evidence(symbol, cites, conn, ledger)
    scenario["evidence_resolved"] = resolved
    scenario["independence"] = compute_scenario_independence(resolved)
    return scenario


# ── Phase 1: unified evidence ledger (the page-level "Sources & independence"
# panel reads this). Unions the evidence the analysis ACTUALLY cited across all
# three scenarios (per_scenario_assumptions[*].evidence_resolved) with the
# briefing-level ledger blocks, dedups, attaches a credibility tier, and emits
# the standard ledger shape. This replaces the stale briefing-only ledger that
# undercounted (e.g. AAPL showed 3). Backfill-free: reads already-persisted
# checklist fields. Never raises. ──────────────────────────────────────────

# Representative source_id per provenance class for a credibility tier when a
# resolved citation has no SEC link. SEC-linked items map to sec_edgar_archives.
_CLASS_REPRESENTATIVE_SOURCE = {
    INDEPENDENT: "finnhub",
    MARKET_DERIVED: "polygon",
}


def _credibility_for(provenance: str, source_url: str | None) -> dict:
    """Best-effort {source_tier, trust_score} for a ledger block. SEC-linked →
    EDGAR (primary). Otherwise a representative source per class. Company-reported
    filings without a link still map to EDGAR-tier (they ARE SEC filings)."""
    try:
        from .source_registry import get_source_meta
        sid = None
        if source_url and "sec.gov" in str(source_url):
            sid = "sec_edgar_archives"
        elif provenance == SELF_REPORTED:
            sid = "sec_edgar_archives"  # filings/fundamentals originate in SEC disclosures
        else:
            sid = _CLASS_REPRESENTATIVE_SOURCE.get(provenance)
        meta = get_source_meta(sid) if sid else None
        if meta:
            return {"source_tier": meta.get("source_tier"), "trust_score": meta.get("trust_score")}
    except Exception:
        pass
    return {"source_tier": None, "trust_score": None}


def build_unified_ledger(checklist: dict | None) -> dict | None:
    """Union of per-scenario cited evidence + the briefing ledger → one source
    set for the page panel. Returns the standard ledger shape
    {blocks:[{block, provenance, source_url?, source_tier?, trust_score?}],
     counts, total_blocks, independent_blocks, independence_ratio} or None when
    there's nothing to show (caller falls back to the legacy ledger)."""
    if not isinstance(checklist, dict):
        return None
    by_label: dict[str, dict] = {}

    def _add(label: str, provenance: str, source_url: str | None = None):
        label = (label or "").strip()
        if not label or provenance == UNCLASSIFIED:
            return
        key = label.lower()
        if key in by_label:
            # Prefer the entry that carries a verifiable link.
            if source_url and not by_label[key].get("source_url"):
                by_label[key]["source_url"] = source_url
            return
        cred = _credibility_for(provenance, source_url)
        by_label[key] = {
            "block": label,
            "provenance": provenance,
            "source_url": source_url or None,
            "source_tier": cred["source_tier"],
            "trust_score": cred["trust_score"],
        }

    # 1) Evidence the scenarios actually cited (richest, SEC-linked).
    psa = checklist.get("per_scenario_assumptions")
    if isinstance(psa, dict):
        for scen in psa.values():
            if not isinstance(scen, dict):
                continue
            for ev in scen.get("evidence_resolved") or []:
                if not isinstance(ev, dict):
                    continue
                # Use the DESCRIPTIVE source name (source_line), not the generic
                # class label, so distinct sources stay distinct. Strip the
                # verbose "· Accession … · filed …" suffix for a clean chip; the
                # accession stays reachable via source_url.
                label = str(ev.get("source_line") or ev.get("provenance_label") or "")
                label = label.split(" · ")[0].strip()
                _add(label, ev.get("provenance") or UNCLASSIFIED, ev.get("source_url"))

    # 2) Briefing-level ledger blocks (broader signal set the analysis saw).
    legacy = checklist.get("evidence_provenance")
    if isinstance(legacy, dict):
        for b in legacy.get("blocks") or []:
            if isinstance(b, dict):
                _add(b.get("block") or "", b.get("provenance") or UNCLASSIFIED, b.get("source_url"))

    blocks = list(by_label.values())
    if not blocks:
        return None
    counts = {SELF_REPORTED: 0, INDEPENDENT: 0, MARKET_DERIVED: 0, DERIVED: 0}
    for b in blocks:
        counts[b["provenance"]] = counts.get(b["provenance"], 0) + 1
    total = len(blocks)
    independent_n = counts[INDEPENDENT] + counts[MARKET_DERIVED]
    return {
        "blocks": blocks,
        "counts": counts,
        "total_blocks": total,
        "independent_blocks": independent_n,
        "independence_ratio": round(independent_n / total, 3) if total else 0.0,
        "unified": True,
    }


# ── Verifiable-identifier enrichment (read-time) ─────────────────────────────
# The trust problem: independent/market citations carried no source_url, so the
# only clickable links on the page were SEC filings — contradicting the "% of
# evidence is independent" claim. We can't fabricate per-analyst URLs (FMP /
# Finnhub don't expose them), so we attach the HONEST verifiable identifier per
# type: a real URL where one exists (news article, SEC filing), otherwise the
# data PROVIDER + the AS-OF date the figure was pulled. Read-time + deterministic
# so it lights up historical rows with no re-analysis. Gated by LA_EVIDENCE_LINKS
# (default on — purely additive display metadata). Never raises.

def _links_enabled() -> bool:
    return (os.getenv("LA_EVIDENCE_LINKS", "1") or "1").strip().lower() in ("1", "true", "yes", "on")


# Lay-friendly display names for raw provider source strings (the DB stores
# "stooq_delayed", "fmp+finnhub", etc.). Avoids the naive .title() that
# produced "Fmp+Finnhub" / "Stooq_Delayed".
# We deliberately do NOT expose raw market-data vendor brands (Stooq, Polygon,
# Finnhub, FMP, Alpha Vantage, Yahoo, …) in user-facing text — they are data
# plumbing, not analytical sources. Any price/quote/estimate aggregator collapses
# to a generic "Market data" label. Genuine citable sources (SEC EDGAR, news
# outlets, analyst consensus, transcripts) are labeled by what they ARE elsewhere.
_PROVIDER_NAMES = {
    "fmp+finnhub": "Market data",
    "finnhub": "Market data",
    "fmp": "Market data",
    "polygon": "Market data",
    "massive": "Market data",
    "stooq": "Market data",
    "stooq_delayed": "Market data",
    "alphavantage": "Market data",
    "yahoo": "Market data",
}


def _friendly_provider(raw) -> str:
    s = str(raw or "").strip().lower()
    if not s:
        return ""
    if s in _PROVIDER_NAMES:
        return _PROVIDER_NAMES[s]
    # Unknown vendor string: default to the generic label rather than leak a
    # raw provider brand into user-facing copy.
    return "Market data"


def _q1(conn, sql: str, params: dict):
    try:
        from sqlalchemy import text
        return conn.execute(text(sql), params).fetchone()
    except Exception as e:
        log.debug("evidence-link lookup failed: %s", e)
        return None


def _evidence_link_meta(provenance: str, label: str, symbol: str, conn, cache: dict) -> dict:
    """Best-effort {source_url?, provider?, as_of?} for one classified citation.
    Keyed by (provenance, label) and cached within a single enrich pass."""
    key = (provenance, label)
    if key in cache:
        return cache[key]
    meta: dict[str, Any] = {}
    lab = (label or "").lower()
    sym = (symbol or "").upper()
    try:
        if provenance == INDEPENDENT:
            # Check "consensus" before "sell-side": the consensus label is
            # "Consensus estimates (sell-side)" and would otherwise match the
            # ratings branch on the "sell-side" substring.
            if "consensus" in lab:
                row = _q1(conn, "SELECT fetched_at, num_analysts FROM consensus_estimates "
                          "WHERE symbol = :s ORDER BY fetched_at DESC NULLS LAST LIMIT 1", {"s": sym})
                if row:
                    prov = "Sell-side consensus"
                    if row[1]:
                        prov = f"Consensus of {int(row[1])} analysts"
                    meta = {"provider": prov, "as_of": str(row[0])[:10] if row[0] else None}
            elif any(k in lab for k in ("sell-side", "price target", "rating")):
                row = _q1(conn, "SELECT source, fetched_at FROM sell_side_ratings "
                          "WHERE symbol = :s ORDER BY fetched_at DESC NULLS LAST LIMIT 1", {"s": sym})
                if row:
                    meta = {"provider": (_friendly_provider(row[0]) or "Finnhub"),
                            "as_of": str(row[1])[:10] if row[1] else None}
            elif "news" in lab:
                # Token-exact + primary-pinned: the LIKE is a coarse prefilter;
                # the authoritative match is symbol_in_hint / is_primary_symbol
                # so an AAPL claim never links to an Intel-primary article
                # (the cross-symbol-bleed bug). Prefer the most-recent article
                # where `sym` is the PRIMARY subject; fall back to any article
                # that lists it as a whole token.
                row = None
                try:
                    from sqlalchemy import text
                    from .news_summarizer import symbol_in_hint, is_primary_symbol
                    cand = conn.execute(text(
                        "SELECT url, source, published_at, related_symbols_hint "
                        "FROM news_articles_raw WHERE related_symbols_hint LIKE :p "
                        "AND url IS NOT NULL ORDER BY published_at DESC LIMIT 40"
                    ), {"p": f"%{sym}%"}).fetchall()
                    primary = next((c for c in cand if is_primary_symbol(c[3], sym)), None)
                    fallback = next((c for c in cand if symbol_in_hint(c[3], sym)), None)
                    row = primary or fallback
                except Exception:
                    row = None
                if row and row[0]:
                    meta = {"source_url": str(row[0]), "provider": str(row[1] or "News"),
                            "as_of": str(row[2])[:10] if row[2] else None}
        elif provenance == MARKET_DERIVED:
            row = _q1(conn, "SELECT source, MAX(ts) FROM market_price_daily "
                      "WHERE symbol = :s GROUP BY source ORDER BY MAX(ts) DESC LIMIT 1", {"s": sym})
            if row:
                meta = {"provider": (_friendly_provider(row[0]) or "Market data"),
                        "as_of": str(row[1])[:10] if row[1] else None}
    except Exception as e:
        log.debug("evidence-link meta failed (%s/%s): %s", provenance, symbol, e)
    # NOTE: we deliberately do NOT attach a provider-homepage URL. A link to
    # finnhub.io / polygon.io adds no value and (worse) mismatched the named
    # provider. Only real item-level URLs (news article, SEC filing) are links;
    # everything else is an honest "via {provider} · as of {date}" text stamp.
    cache[key] = meta
    return meta


def enrich_evidence_links(symbol: str | None, items: list | None, conn, cache: dict | None = None) -> list:
    """Attach source_url/provider/as_of/provider_url to a list of resolved
    citations OR ledger blocks (both carry `provenance` + a label field). Only
    fills gaps — never overwrites an existing source_url. Mutates in place +
    returns the list. No-op when disabled or items empty. Never raises."""
    if not _links_enabled() or not items or conn is None:
        return items or []
    c = cache if cache is not None else {}
    for it in items:
        if not isinstance(it, dict):
            continue
        prov = it.get("provenance") or UNCLASSIFIED
        label = str(it.get("source_line") or it.get("block") or it.get("provenance_label") or "")
        label = label.split(" · ")[0].strip()
        m = _evidence_link_meta(prov, label, symbol or "", conn, c)
        if not m:
            continue
        if m.get("source_url") and not it.get("source_url"):
            it["source_url"] = m["source_url"]
        if m.get("provider") and not it.get("provider"):
            it["provider"] = m["provider"]
        if m.get("as_of") and not it.get("as_of"):
            it["as_of"] = m["as_of"]
    return items
