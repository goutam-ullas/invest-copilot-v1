from __future__ import annotations

"""friendly_labels — the single source of truth that maps Dawo's INTERNAL
vocabulary to plain-English, user-facing names.

The per-symbol research view is read by non-technical investors. Internal
identifiers (`triad_source`, `modeling_frame`, `scenario_dcf`, `filing_bull`,
`lead_analyst`, `model_version`, raw `E0xx` ids, snake_case source types) must
NEVER leak into any user-facing string. This module centralizes:

  • source_name(...)        — friendly name for an evidence source_type/kind
  • provenance_bucket(...)  — the three reader-facing buckets
  • provenance_label(...)   — short plain label per provenance class
  • JARGON_BLOCKLIST        — internal terms the narrative composer must reject
  • contains_jargon(...)    — detect leaked jargon in generated prose

Deterministic, no I/O, never raises. Frontend mirrors a subset of this in
`apps/web/src/lib/format.ts` (kindLabel / humanizeSourceTier) — keep the two
in rough sync, but the backend copy is authoritative for what gets persisted.
"""

import re
from typing import Any

# ── The three reader-facing buckets (Perplexity-style "sources" grouping) ──
# Independent  — third parties with no company-narrative incentive.
# Market       — revealed by market behaviour (prices, positioning, insiders).
# Company      — the company's own disclosures (filings, transcripts, guidance).
# Model        — Dawo's own model transformations (folded under a 4th group;
#                kept out of the headline three but still labelled honestly).
BUCKET_INDEPENDENT = "independent"
BUCKET_MARKET = "market"
BUCKET_COMPANY = "company"
BUCKET_MODEL = "model"

BUCKET_TITLE = {
    BUCKET_INDEPENDENT: "Independent check",
    BUCKET_MARKET: "What the market says",
    BUCKET_COMPANY: "What the company reports",
    BUCKET_MODEL: "Dawo's own analysis",
}

BUCKET_BLURB = {
    BUCKET_INDEPENDENT: "Third parties with no stake in the company's story — news media, sell-side analysts, regulators and peer comparisons.",
    BUCKET_MARKET: "What real money and prices reveal — trading, positioning, insider transactions and peer multiples.",
    BUCKET_COMPANY: "The company's own filings, earnings calls and guidance — which we test rather than take at face value.",
    BUCKET_MODEL: "Dawo's own valuation models and scenario analysis.",
}

# provenance class (evidence_provenance.py) → reader bucket.
_PROVENANCE_TO_BUCKET = {
    "independent": BUCKET_INDEPENDENT,
    "market_derived": BUCKET_MARKET,
    "self_reported": BUCKET_COMPANY,
    "derived": BUCKET_MODEL,
}

_PROVENANCE_LABEL = {
    "independent": "Independent",
    "market_derived": "Market-derived",
    "self_reported": "Company-reported",
    "derived": "Dawo model",
}


def provenance_bucket(provenance_class: str | None) -> str:
    return _PROVENANCE_TO_BUCKET.get(str(provenance_class or "").lower(), BUCKET_INDEPENDENT)


def provenance_label(provenance_class: str | None) -> str:
    return _PROVENANCE_LABEL.get(str(provenance_class or "").lower(), "Source")


# ── source_type / kind → friendly source name ──────────────────────────────
# Keyed on the internal `source_type` (evidence_ledger) or `kind` (citation
# pool). First substring match wins; falls through to a humanized form rather
# than leaking a raw snake_case enum.
_SOURCE_NAME_RULES: list[tuple[str, str]] = [
    ("news", "News article"),
    ("sec_filing", "SEC filing"),
    ("filing_bull", "SEC filing"),
    ("filing_bear", "SEC filing"),
    ("filing", "SEC filing"),
    ("risk_factor", "10-K risk factors"),
    ("item_1a", "10-K risk factors"),
    ("item_7", "10-K management discussion"),
    ("md&a", "10-K management discussion"),
    ("transcript", "Earnings call"),
    ("earnings_call", "Earnings call"),
    ("consensus", "Analyst consensus"),
    ("sell_side", "Sell-side analysts"),
    ("sellside", "Sell-side analysts"),
    ("price_target", "Sell-side price target"),
    ("segment", "10-K segment data"),
    ("forensic", "Accounting-quality check"),
    ("guidance", "Company guidance"),
    ("insider", "Insider transactions"),
    ("institutional", "Institutional holdings"),
    ("13f", "Institutional holdings"),
    ("short_seller", "Short-seller report"),
    ("short_interest", "Short interest"),
    ("activist", "Activist investor filing"),
    ("alt_demand", "Alternative demand data"),
    ("technical", "Price & technicals"),
    ("momentum", "Price momentum"),
    ("comps", "Peer comparison"),
    ("peer", "Peer comparison"),
    ("proxy", "Proxy statement (governance)"),
    ("governance", "Proxy statement (governance)"),
    ("regulatory", "Regulatory / government data"),
    ("clinical", "Clinical trial data"),
    ("macro", "Macro & industry"),
    ("scenario", "Dawo scenario analysis"),
    ("dcf", "Dawo valuation model"),
    ("reverse_dcf", "Dawo valuation model"),
    ("scorecard", "Dawo scorecard"),
    ("quote", "Live market quote"),
]


def source_name(source_type: str | None, fallback: str | None = None) -> str:
    """Friendly, user-facing name for a source type / citation kind.
    Falls back to a humanized form (or `fallback`) rather than leaking a raw
    enum like `filing_bull`."""
    s = re.sub(r"[\s\-]+", "_", str(source_type or "").strip().lower())
    if not s:
        return fallback or "Source"
    for keyword, name in _SOURCE_NAME_RULES:
        if keyword in s:
            return name
    if fallback:
        return fallback
    # Humanize the unknown enum rather than show snake_case.
    return s.replace("_", " ").strip().capitalize() or "Source"


# ── Provider-name beautifier (raw provider strings → display names) ─────────
# Raw market-data vendor brands (Stooq, Polygon, Finnhub, FMP, Alpha Vantage,
# Yahoo, …) are data plumbing, not analytical sources — collapse them to a
# generic "Market data" label so they never surface in user-facing copy.
# Genuine citable sources (SEC EDGAR, transcripts) keep their real names.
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
    "sec": "SEC EDGAR",
    "edgar": "SEC EDGAR",
    "api ninjas": "Earnings call transcript",
    "apininjas": "Earnings call transcript",
}


def friendly_provider(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    low = s.lower()
    if low in _PROVIDER_NAMES:
        return _PROVIDER_NAMES[low]
    # Polygon stores "polygon:The Motley Fool" — keep the publisher half.
    if ":" in s:
        return s.split(":", 1)[1].strip()
    return s.replace("_", " ").replace("+", " + ").title()


# ── Jargon blocklist — internal terms that must NEVER appear in prose ───────
# Whole-token, case-insensitive. The narrative composer's validator rejects any
# generated narrative containing these and falls back to the canonical
# template. Keep this tight: only genuinely internal vocabulary, not ordinary
# finance words that legitimately appear in a research note.
JARGON_BLOCKLIST: tuple[str, ...] = (
    "triad_source",
    "modeling_frame",
    "scenario_dcf",
    "blended_multi_method",
    "model_version",
    "lead_analyst",
    "lead analyst",
    "evidence_ledger",
    "evidence_provenance",
    "checklist_json",
    "per_scenario_assumptions",
    "scenario_prior",
    "quant_briefing",
    "run_overrides",
    "_tool_derived",
    "adversarial_challenge",
    "bull_champion",
)

# Raw E0xx ids shown to the reader (e.g. "E007" or "[E007]") — the reader sees
# numbered superscripts, never the internal ledger id. A leaked bare id is
# jargon. Matches E + 3-4 digits as a whole token.
_RAW_LEDGER_ID_RE = re.compile(r"\bE\d{3,4}\b")
_JARGON_RE = re.compile(
    r"\b(" + "|".join(re.escape(t).replace(r"\ ", r"\s+") for t in JARGON_BLOCKLIST) + r")\b",
    re.IGNORECASE,
)


def contains_jargon(text: str | None) -> list[str]:
    """Return the list of internal terms / raw ledger ids leaked into `text`.
    Empty list = clean. Used by the composer validator."""
    if not text:
        return []
    hits: list[str] = []
    for m in _JARGON_RE.finditer(text):
        hits.append(m.group(0).lower())
    for m in _RAW_LEDGER_ID_RE.finditer(text):
        hits.append(m.group(0))
    # Dedup, preserve order.
    seen: set[str] = set()
    out: list[str] = []
    for h in hits:
        if h not in seen:
            seen.add(h)
            out.append(h)
    return out
