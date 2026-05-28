from __future__ import annotations

"""
Evidence provenance ledger (WS0).

Classifies every evidence block the Lead Analyst sees by where the
information ORIGINATES, so we can (a) show the model which of its inputs are
the company's own disclosures vs independent, and (b) measure an
"independence ratio" per run and track it as the program's success metric.

Provenance classes:
  SELF_REPORTED  — the company's own filings/transcripts/guidance/XBRL.
                   Includes forensic scores (Beneish/Piotroski/accruals) and
                   filing sentiment: even the "skeptical" layer consumes
                   company-reported numbers, so its TRUTH depends on the
                   company. Tagged self-reported deliberately.
  INDEPENDENT    — third parties with no company-narrative incentive:
                   sell-side analysts, news media, regulators, macro bodies,
                   peer cross-read.
  MARKET_DERIVED — revealed by market behaviour: prices/technicals, options
                   positioning, short interest, insider transactions (real
                   money, regulatory-filed), peer-relative multiples.
  DERIVED        — our own model transformations (DCF, dispersion, scorecard).
                   Not external evidence; excluded from the independence
                   numerator.

The independence ratio = (INDEPENDENT + MARKET_DERIVED) / total present
blocks. DERIVED and SELF_REPORTED sit in the denominator only.
"""

from typing import Any

SELF_REPORTED = "self_reported"
INDEPENDENT = "independent"
MARKET_DERIVED = "market_derived"
DERIVED = "derived"

_INDEPENDENT_CLASSES = (INDEPENDENT, MARKET_DERIVED)

# Static QuantBriefing dataclass fields → (human label, provenance).
# A block counts as "present" when its attribute is truthy.
_FIELD_PROVENANCE: list[tuple[str, str, str]] = [
    ("valuation_methods", "Internal model valuation", DERIVED),
    ("dispersion", "Valuation dispersion", DERIVED),
    ("forensic", "Forensic quality (on company XBRL)", SELF_REPORTED),
    ("fundamentals", "Fundamentals (XBRL)", SELF_REPORTED),
    ("consensus", "Consensus estimates (sell-side)", INDEPENDENT),
    ("sell_side", "Sell-side analyst PT / ratings", INDEPENDENT),
    ("technicals", "Technical signals", MARKET_DERIVED),
    ("filing_sentiment", "Filing sentiment (management tone)", SELF_REPORTED),
    ("insider", "Insider activity + short interest", MARKET_DERIVED),
    ("forward_model", "Forward DCF model", DERIVED),
    ("comps", "Comparable companies (peer-relative)", MARKET_DERIVED),
    ("quant_baseline", "Quant scorer baseline", DERIVED),
]

# Dynamic blocks appended by to_llm_context (not dataclass fields).
# Keyed by a short token the caller passes presence flags for.
_DYNAMIC_PROVENANCE: dict[str, tuple[str, str]] = {
    "top_down": ("Top-down macro / industry / sector", INDEPENDENT),
    "news": ("Recent news (independent media)", INDEPENDENT),
    "recent_quarter": ("Recent-quarter reported actuals", SELF_REPORTED),
    "peer_crossread": ("Peer cross-read (independent triangulation)", INDEPENDENT),
    "regulatory": ("Regulatory / government data", INDEPENDENT),
    "regulatory_news": ("Regulatory & policy (news-derived)", INDEPENDENT),
    "alt_demand": ("Alt-demand nowcast", INDEPENDENT),
    "institutional": ("13F institutional flow", MARKET_DERIVED),
    "short_interest": ("Short interest", MARKET_DERIVED),
    "clinical_trials": ("Clinical trial pipeline (ClinicalTrials.gov)", INDEPENDENT),
    "short_seller": ("Short-seller reports (Hindenburg / Muddy Waters / etc.)", INDEPENDENT),
    "pdufa": ("PDUFA upcoming decisions (BioPharmCatalyst)", INDEPENDENT),
    "activist": ("Activist filings (Schedule 13D / 13D-A, EDGAR)", INDEPENDENT),
    "proxy_governance": ("Governance (DEF 14A proxy statement)", SELF_REPORTED),
    "energy_macro": ("Energy macro panel (Baker Hughes / EIA / OPEC)", INDEPENDENT),
    "guidance_consistency": ("Guidance consistency (track record of guide vs outturn)", SELF_REPORTED),
}

_CLASS_LABEL = {
    SELF_REPORTED: "company-reported",
    INDEPENDENT: "independent",
    MARKET_DERIVED: "market-derived",
    DERIVED: "model-derived",
}


def compute_ledger(briefing: Any, *, dynamic_present: dict[str, bool] | None = None) -> dict:
    """Build the provenance ledger from a QuantBriefing-like object.

    `briefing` is duck-typed (any object with the dataclass attributes) to
    avoid a circular import with quant_briefing. `dynamic_present` flags
    which env-gated dynamic blocks (top_down/news/recent_quarter) were
    actually rendered.
    """
    dynamic_present = dynamic_present or {}
    blocks: list[dict] = []

    for attr, label, prov in _FIELD_PROVENANCE:
        if _is_present(getattr(briefing, attr, None)):
            blocks.append({"block": label, "provenance": prov})

    for token, present in dynamic_present.items():
        if present and token in _DYNAMIC_PROVENANCE:
            label, prov = _DYNAMIC_PROVENANCE[token]
            blocks.append({"block": label, "provenance": prov})

    return _finalize_ledger(blocks)


# Keyword → (label, provenance) rules for detecting blocks from the rendered
# briefing TEXT. Works across briefing builders that use slightly different
# `### HEADER` wording (e.g. "SELL-SIDE RATINGS" vs "SELL-SIDE ANALYST
# CONSENSUS", "TECHNICALS" vs "TECHNICAL SIGNALS", "PEER COMPS" vs
# "COMPARABLE COMPANIES"). First matching rule wins per header line.
_HEADER_RULES: list[tuple[str, str, str]] = [
    ("INTERNAL MODEL VALUATION", "Internal model valuation", DERIVED),
    ("VALUATION DISPERSION", "Valuation dispersion", DERIVED),
    ("FORWARD MODEL", "Forward DCF model", DERIVED),
    ("QUANT SCORER", "Quant scorer baseline", DERIVED),
    ("FORENSIC", "Forensic quality (on company XBRL)", SELF_REPORTED),
    ("FUNDAMENTALS", "Fundamentals (XBRL)", SELF_REPORTED),
    ("FILING SENTIMENT", "Filing sentiment (management tone)", SELF_REPORTED),
    ("RECENT QUARTER", "Recent-quarter reported actuals", SELF_REPORTED),
    ("REPORTED ACTUALS", "Recent-quarter reported actuals", SELF_REPORTED),
    ("SELL-SIDE", "Sell-side analyst PT / ratings", INDEPENDENT),
    ("CONSENSUS ESTIMATES", "Consensus estimates (sell-side)", INDEPENDENT),
    ("CROSS-READ", "Peer cross-read (independent triangulation)", INDEPENDENT),
    ("REGULATORY", "Regulatory / government data", INDEPENDENT),
    ("GOVERNMENT", "Regulatory / government data", INDEPENDENT),
    ("ALT-DEMAND", "Alt-demand nowcast", INDEPENDENT),
    ("NOWCAST", "Alt-demand nowcast", INDEPENDENT),
    ("NEWS", "Recent news (independent media)", INDEPENDENT),
    ("MACRO", "Top-down macro", INDEPENDENT),
    ("INDUSTRY", "Top-down industry", INDEPENDENT),
    ("SECTOR STRATEGY", "Top-down sector strategy", INDEPENDENT),
    ("TOP-DOWN", "Top-down macro / industry / sector", INDEPENDENT),
    ("TECHNICAL", "Technical signals", MARKET_DERIVED),
    ("INSIDER", "Insider activity + short interest", MARKET_DERIVED),
    ("COMP", "Comparable companies (peer-relative)", MARKET_DERIVED),
    ("OPTIONS", "Options positioning", MARKET_DERIVED),
    ("SHORT INTEREST", "Short interest", MARKET_DERIVED),
    # Forward-looking pipeline blocks (Phase 2 — discrete, not collapsed into
    # generic "filings"). Placed after the generic rules; their headers don't
    # contain earlier keywords so first-match ordering is safe.
    ("ITEM 1A", "10-K Item 1A risk factors", SELF_REPORTED),
    ("RISK FACTOR", "10-K Item 1A risk factors", SELF_REPORTED),
    ("ITEM 7", "10-K Item 7 (MD&A)", SELF_REPORTED),
    ("MD&A", "10-K Item 7 (MD&A)", SELF_REPORTED),
    ("OPPORTUNIT", "10-K Item 7 (MD&A) opportunities", SELF_REPORTED),
    ("SEGMENT", "Segment disclosure", SELF_REPORTED),
    ("TRANSCRIPT", "Earnings-call transcript", SELF_REPORTED),
    # Order matters — "GUIDANCE CONSISTENCY" must come before the generic
    # "GUIDANCE" rule so first-match-wins selects the more specific block.
    ("GUIDANCE CONSISTENCY", "Guidance consistency (track record of guide vs outturn)", SELF_REPORTED),
    ("GUIDANCE", "Company guidance trajectory", SELF_REPORTED),
    ("13F", "13F institutional flow", MARKET_DERIVED),
    ("INSTITUTIONAL", "13F institutional flow", MARKET_DERIVED),
    ("CLINICAL TRIAL", "Clinical trial pipeline (ClinicalTrials.gov)", INDEPENDENT),
    ("CLINICAL PIPELINE", "Clinical trial pipeline (ClinicalTrials.gov)", INDEPENDENT),
    ("SHORT-SELLER", "Short-seller reports (Hindenburg / Muddy Waters / etc.)", INDEPENDENT),
    ("SHORT SELLER", "Short-seller reports (Hindenburg / Muddy Waters / etc.)", INDEPENDENT),
    ("PDUFA", "PDUFA upcoming decisions (BioPharmCatalyst)", INDEPENDENT),
    ("ACTIVIST", "Activist filings (Schedule 13D / 13D-A, EDGAR)", INDEPENDENT),
    ("13D", "Activist filings (Schedule 13D / 13D-A, EDGAR)", INDEPENDENT),
    ("GOVERNANCE", "Governance (DEF 14A proxy statement)", SELF_REPORTED),
    ("DEF 14A", "Governance (DEF 14A proxy statement)", SELF_REPORTED),
    ("ENERGY MARKET CONDITIONS", "Energy macro panel (Baker Hughes / EIA / OPEC)", INDEPENDENT),
    ("BAKER HUGHES", "Energy macro panel (Baker Hughes / EIA / OPEC)", INDEPENDENT),
]

# Class → representative source_id for a credibility tier on a ledger item.
_CLASS_SOURCE = {
    SELF_REPORTED: "sec_edgar_archives",
    INDEPENDENT: "finnhub",
    MARKET_DERIVED: "polygon",
}


def _trust_for(provenance: str) -> dict:
    try:
        from .source_registry import get_source_meta
        meta = get_source_meta(_CLASS_SOURCE.get(provenance))
        if meta:
            return {"source_tier": meta.get("source_tier"), "trust_score": meta.get("trust_score")}
    except Exception:
        pass
    return {"source_tier": None, "trust_score": None}


def build_briefing_ledger(briefing_text: str) -> list[dict]:
    """Phase 2 — detect the evidence blocks PRESENT in the rendered briefing and
    assign each a stable id (E001, E002, …) in detection order, with provenance
    class + registry credibility tier. This is the canonical per-analysis ledger
    the Lead Analyst cites BY ID (and the validator checks citations against).
    One item per distinct label (no collapse). Never raises."""
    ledger: list[dict] = []
    seen: set[str] = set()
    n = 0
    for raw in (briefing_text or "").splitlines():
        line = raw.strip()
        if not line.startswith("###"):
            continue
        header = line.lstrip("#").strip().upper()
        if header.startswith("EVIDENCE PROVENANCE") or header.startswith("EVIDENCE LEDGER"):
            continue
        for keyword, label, prov in _HEADER_RULES:
            if keyword in header:
                if label in seen:
                    break
                seen.add(label)
                n += 1
                cred = _trust_for(prov)
                ledger.append({
                    "evidence_id": f"E{n:03d}",
                    "block": label,
                    "provenance": prov,
                    "source_tier": cred["source_tier"],
                    "trust_score": cred["trust_score"],
                })
                break
    return ledger


def render_evidence_ledger_block(ledger: list[dict]) -> str:
    """Render the canonical ledger into a briefing block so the LA can cite
    evidence by id. Empty string when no ledger."""
    if not ledger:
        return ""
    lines = ["### EVIDENCE LEDGER",
             "  Cite scenario evidence by these ids (e.g. evidence_id: \"E003\"). "
             "At least one cited id per scenario must be independent/market-derived."]
    for it in ledger:
        ts = it.get("trust_score")
        tstr = f" · trust {ts:.2f}" if isinstance(ts, (int, float)) else ""
        lines.append(f"  [{it['evidence_id']}] {_CLASS_LABEL.get(it['provenance'], it['provenance'])} · {it['block']}{tstr}")
    return "\n".join(lines)


def compute_ledger_from_text(briefing_text: str) -> dict:
    """Build the ledger by detecting `### HEADER` blocks in rendered briefing
    text. Builder-agnostic — used by the batch runner and any text-only path.
    Each header line maps to the first matching keyword rule; deduped by label
    so two phrasings of the same block don't double-count."""
    seen: dict[str, str] = {}  # label -> provenance
    for raw in (briefing_text or "").splitlines():
        line = raw.strip()
        if not line.startswith("###"):
            continue
        header = line.lstrip("#").strip().upper()
        # Skip the ledger's own header so it never counts itself.
        if header.startswith("EVIDENCE PROVENANCE"):
            continue
        for keyword, label, prov in _HEADER_RULES:
            if keyword in header:
                seen.setdefault(label, prov)
                break
    blocks = [{"block": lbl, "provenance": prov} for lbl, prov in seen.items()]
    return _finalize_ledger(blocks)


def _finalize_ledger(blocks: list[dict]) -> dict:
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
    }


def _is_present(v: Any) -> bool:
    if v is None:
        return False
    if isinstance(v, (dict, list, tuple, set, str)):
        return len(v) > 0
    return True


def render_ledger_block(ledger: dict) -> str:
    """Compact text block for the briefing so the LA sees the provenance mix
    of its own evidence and is nudged to ground its differentiated call in
    independent sources."""
    if not ledger or not ledger.get("total_blocks"):
        return ""
    counts = ledger.get("counts", {})
    ratio = ledger.get("independence_ratio", 0.0)
    lines = ["### EVIDENCE PROVENANCE LEDGER"]
    lines.append(
        f"  Independence ratio: {ratio:.0%} "
        f"({ledger.get('independent_blocks', 0)} of {ledger.get('total_blocks', 0)} blocks "
        f"are independent / market-derived)"
    )
    lines.append(
        f"  Mix: {counts.get(INDEPENDENT, 0)} independent · "
        f"{counts.get(MARKET_DERIVED, 0)} market-derived · "
        f"{counts.get(SELF_REPORTED, 0)} company-reported · "
        f"{counts.get(DERIVED, 0)} model-derived"
    )
    # List the company-reported blocks explicitly so the agent knows which
    # inputs are management's own narrative (to be tested, not trusted).
    self_rep = [b["block"] for b in ledger.get("blocks", []) if b["provenance"] == SELF_REPORTED]
    if self_rep:
        lines.append(f"  Company-reported (treat as management's view): {', '.join(self_rep)}")
    return "\n".join(lines)
