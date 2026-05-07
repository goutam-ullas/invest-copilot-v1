"""
numeric_consistency.py — Phase BB Tier 1.1 / Phase CC Week 2.

Complementary to `eval_narrative_grounding`:

  - `eval_narrative_grounding` checks prose anchors against the *historical
    fact base* (company_facts, market_price_daily). It deliberately filters
    out percentages, multiples, and bare price targets because those don't
    live in `company_facts.value`.

  - `eval_numeric_consistency` (this module) checks prose anchors against
    the *same row's computed numbers*. The Lead Analyst's prose says
    "$420 base case, +59% upside, 32x P/E"; the row's persisted columns say
    `target_range.target_base=420.20`, `upside_pct=0.594`, `valuation_metrics.
    forward_pe=31.8`. These should be consistent within rounding tolerance.
    When they aren't, the user reads inconsistent claims.

Together they form a complete narrative-accuracy check:
  fact-grounding (external truth) + numeric-consistency (internal truth).

Today (2026-04-30 baseline): G4 narrative grounding fails at 62%. We expect
this complementary eval to surface ADDITIONAL drift on top — symbols where
the prose number doesn't match the row's own computed number. Tier-1 fix
target (Phase CC Week 2): ≥95% consistency rate per-symbol on the curated
sample; identify systematic prompt issues for fix.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from .curated_sample import equity_symbols as curated_equity_symbols

log = logging.getLogger(__name__)

__all__ = ["eval_numeric_consistency"]


# ── Regex: anchors we extract from prose ────────────────────────────────────
#
# Three anchor types:
#   $NNN / $N,NNN(.NN) → dollar amount (price target, scenario price)
#   +NN% / -NN% / NN.N% → percentage (upside, growth rate, margin)
#   NN.Nx / NNNx → multiple (P/E, EV/EBITDA)

# Dollar anchor — captures $NNN / $N,NNN(.NN) but EXCLUDES:
#   - Aggregate $ ($6B, $25M, $1.2 billion, $300 million) — TAM / revenue
#     / market size, not per-share targets
#   - Commodity per-unit ($70/bbl, $85/oz, $1500/oz, $5/MWh) — oil /
#     metals / energy unit prices, not per-share targets
_DOLLAR_RE = re.compile(
    r"\$\s?(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)\b"
    r"(?!\s*(?:B|M|m|k|K|bn|billion|million|trillion|thousand|[Bb]illion|[Mm]illion)\b)"
    r"(?!\s*/\s*(?:bbl|oz|MWh|kg|ton|sqft|share|sh|kWh|barrel|gallon))"
)
# Percent anchor — captures NN% but EXCLUDES contextual-noise patterns:
#   - "20% of {users,revenue,customers,..}" — figure of speech, not a target
#   - "20%-of" / "20% of" / "20% off" — same
# Lookahead `(?! \s*(?:of|off)\s)` is the key filter.
_PERCENT_RE = re.compile(
    r"(?<![\w/-])([+−-]?\d+(?:\.\d+)?)\s*%(?!\s*(?:of|off)\b)"
)

# Phase DD1 T2(c) — scope tightening to UPSIDE-context percentages only.
#
# Mirrors `_extract_upside_percent_figures` in narrative_composer.py
# (the validator's scope). Rationale: prose legitimately cites many
# percent figures the eval cannot anchor to scenario refs:
#   - segment-specific growth (biosimilar erosion %, comp growth %)
#   - operational metrics (executive penetration, beat rate)
#   - method weights, dispersion bands, etc.
# The eval should only flag UPSIDE / DOWNSIDE / RETURN percentages —
# the same scope the composer validator enforces. Other percent
# anchors are left untouched (not counted as anchors at all).
_UPSIDE_CONTEXT_PCT_RE = re.compile(
    r"(?:"
    # Pattern 1: upside-language-then-percent (within 50 chars of the
    # framing word: imply/reach/case/path/return/target/fair value/vs $)
    r"(?:imply(?:ing|ies)?|implies|implying|reach(?:ing|es)?|"
    r"to\s+the\s+(?:bull|bear|base)|"
    r"(?:bull|bear|base)\s+case\s+(?:of|at|to)?|"
    r"(?:bull|bear|base)\s+path\s+(?:of|at|to)?|"
    r"return(?:ing)?\s+(?:of)?|"
    r"to\s+target|fair\s+value|targets?\s+|"
    r"versus\s+(?:the\s+)?\$|vs\s+(?:the\s+)?\$|vs\.\s*\$)"
    r"\s*[^.;%]{0,50}?"   # NON-greedy so an embedded minus isn't consumed
    r"(?<![\w/])([+−-]?\d+(?:\.\d+)?)\s*%"
    r"|"
    # Pattern 2: percent-then-upside-language (within ~10 chars)
    r"([+−-]?\d+(?:\.\d+)?)\s*%\s+"
    r"(?:upside|downside|return|gain|loss|delta|premium|discount|"
    r"versus|against|vs\s)"
    r"|"
    # Pattern 3: standalone "+N%" / "-N%" with explicit sign — almost
    # always upside.
    r"(?<![/\w])([+−](?:\d+(?:\.\d+)?))\s*%"
    r"|"
    # Pattern 4: method-weight / probability framings.
    # "DCF 30%", "Forward P/E 25%", "peer 20%", "consensus_pt 23%",
    # "30% probability", "weighted at 25%", etc.
    r"(?:DCF|Fwd\s*P/?E|Forward\s*P/?E|peer|peer_multiples|consensus_pt|consensus|PEG)\s*"
    r"(?:weight(?:ing)?|@|at)?\s*"
    r"(\d+(?:\.\d+)?)\s*%"
    r"|"
    r"(\d+(?:\.\d+)?)\s*%\s*-?\s*weighted"
    r"|"
    r"(\d+(?:\.\d+)?)\s*%\s+probability\b"
    r")",
    re.IGNORECASE,
)
_MULTIPLE_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*[xX]\b")

# Phase CC W2 fix (a) — context words signaling a percent is non-anchored
# noise rather than a quantitative claim. We strip these regions from the
# scanned prose before regex extraction. The token list is conservative
# (not exhaustive); matches are case-insensitive.
#
# Patterns covered:
#   "100% of users" / "30% off" / "10% chance" / "20% probability of"
#   "60-70% revenue concentration" / "60-70 % of customers"
#   "10% share" / "20% market share"
#   "100% last 4Q" / "60% beat rate" — historical performance citations
#   "12% YoY" / "5% CAGR" — but only when followed by segment / business
#                            context words
_PERCENT_NOISE_PATTERNS = re.compile(
    r"(?:\d+(?:\.\d+)?)(?:\s*[-–—]\s*\d+(?:\.\d+)?)?"
    r"\s*%\s+"
    r"(?:of\s+\w+|off|chance|probability\s+of|"
    r"(?:revenue|customers?|users?|market|share|concentration|"
    r"beat|beats|miss|hit|hits|"  # historical performance
    r"last\s+\d+|previous\s+\d+|"  # "100% last 4Q"
    r"YoY|YOY|CAGR|annually)\b)",
    re.IGNORECASE,
)

# Phase DD1 T2(a) — segment / product / business-context percentages.
# Skip percentages preceded by a CapitalizedSegmentName or business-segment
# noun. These are factual segment / product growth claims (Services 12%,
# iPhone 4%, China -15%) that the LA legitimately cites but which don't
# need to match scenario_assumptions (which are top-level only).
#
# Pattern shapes:
#   "{Word} compounds at NN%" / "growing at NN%" / "stepping to NN%" /
#   "{Word} growth NN%" / "{Word} margin NN%" / "{Word} at NN%" /
#   "Greater China revenue down NN%" / "iPhone units NN%" / "Services 12%"
_SEGMENT_CONTEXT_PATTERNS = re.compile(
    r"\b(?:[A-Z][a-zA-Z]{2,}\s+){1,3}"  # 1-3 capitalized words
    r"(?:revenue|sales|growth|margin|units?|cycle|adoption|penetration|attach|share|"
    r"compounds?|compounding|growing|grew|growth|growing|"
    r"declined?|down|up|reached|stepping)\s+"
    r"(?:to|at|by|of|stepping\s+to)?\s*"
    r"[+−-]?\d+(?:\.\d+)?\s*%",
    re.IGNORECASE,
)

# Aggregate-$ range patterns ("$25-30B", "$1.2-1.5 billion", "$6-12M").
# Stripped before extraction so the dollar regex doesn't pick up the
# left-side number as a per-share anchor. Phase DD1 T2(d) — also strips
# consumer-price / ASP / unit-price contexts ("sub-$600 phones", "$200
# MSRP", "$1500 ASP") that are clearly NOT per-share targets but pass
# the per-share floor for high-priced consumer goods. Observed AAPL
# false positive (2026-05-07): "India ASP compression from sub-$600
# competitive entries" was extracted as a $600 anchor and flagged
# inconsistent vs target_high=$308.85.
_DOLLAR_NOISE_PATTERNS = re.compile(
    r"\$\s?\d+(?:\.\d+)?\s*[-–—]\s*\d+(?:\.\d+)?\s*"
    r"(?:B|M|m|k|K|bn|billion|million|trillion|thousand)\b"
    r"|"
    # ASP / consumer-price contexts — $NN within 30 chars of a unit/retail keyword.
    r"\$\s?\d+(?:\.\d+)?[^.;\n]{0,30}"
    r"(?:ASP|MSRP|retail|wholesale|sticker|"
    r"phone|smartphone|tablet|laptop|handset|device|"
    r"competitive\s+entries|consumer\s+entries|premium\s+(?:phone|tier))"
    r"|"
    # Inverse — keyword precedes the $NN.
    r"(?:ASP|MSRP|sub-|under\s+|below\s+|priced\s+at\s+)"
    r"\$\s?\d+(?:\.\d+)?",
    re.IGNORECASE,
)

# Phase DD1 T2(b) — commodity-context dollar patterns. Strip dollar
# amounts that read as commodity-spot prices (Brent / WTI / crude / oil
# / gas / LNG / natural gas / per-barrel implicit). Common in canonical_
# template prose for energy / commodity stocks (XOM, CVX, OXY, BP, ...)
# where the LA cites underlying commodity prices to anchor scenarios.
# Applies to:
#   "Brent firms $85-95" / "$70 oil" / "$55 crude" / "$85-95 supply"
#   "WTI at $80" / "$70-78 mid-cycle"
_COMMODITY_CONTEXT_PATTERNS = re.compile(
    r"(?:"
    # Pattern 1: commodity word followed within 20 chars by $NN
    r"(?:Brent|WTI|crude|oil|gas|natural\s+gas|LNG|barrel|bbl|copper|nickel|"
    r"gold|silver|coal)[^.;\n]{0,30}\$\s?\d+(?:\.\d+)?(?:\s*[-–—]\s*\d+(?:\.\d+)?)?"
    r"|"
    # Pattern 2: $NN-NN range followed within 30 chars by commodity / supply
    # / demand / cycle word (signals the range is a market price band, not
    # a per-share target)
    r"\$\s?\d+(?:\.\d+)?\s*[-–—]\s*\d+(?:\.\d+)?[^.;\n]{0,30}"
    r"(?:Brent|WTI|crude|oil|gas|LNG|barrel|bbl|supply|demand|mid-cycle|"
    r"cycle|OPEC|copper|nickel|gold|silver|spot|spread)"
    r")",
    re.IGNORECASE,
)


def _safe_float(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _parse_dollar(s: str) -> float | None:
    return _safe_float(s.replace(",", ""))


def _parse_signed_pct(s: str) -> float | None:
    # Handle Unicode minus and ASCII minus
    return _safe_float(s.replace("−", "-"))


def _json_loads_safe(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return None


def _within(claim: float, ref: float, tol: float) -> bool:
    """Relative-tolerance match. Handles signed comparison cleanly for percentages."""
    if ref == 0:
        return abs(claim) <= tol
    return abs(claim - ref) / abs(ref) <= tol


def _has_column(conn, table: str, column: str) -> bool:
    """Check whether `column` exists on `table`.

    Postgres: query information_schema.
    SQLite: PRAGMA table_info(...).
    """
    try:
        dialect = conn.engine.dialect.name
    except Exception:
        dialect = ""
    try:
        if dialect == "sqlite":
            rs = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            return any((r[1] if len(r) > 1 else None) == column for r in rs)
        else:
            r = conn.execute(text("""
                SELECT 1 FROM information_schema.columns
                WHERE table_name = :t AND column_name = :c
                LIMIT 1
            """), {"t": table, "c": column}).first()
            return r is not None
    except Exception:
        return False


def _build_select_columns(conn) -> str:
    """Pick the column-name variant that exists on this DB's analyst_research.

    Production has a slim column set (symbol, thesis, why_now, risks,
    checklist_json, target_range, price_snapshot, upside_pct, run_ts).
    The SQLite test fixture has a wider set with `primary_risk`,
    `summary`, `target_range_json`, etc. Each column gets an existence
    check so the SELECT only references what's present.
    """
    cols = ["symbol", "thesis", "checklist_json", "run_ts", "upside_pct"]
    # narrative columns that exist on both prod and test fixture
    for col in ("why_now", "risks"):
        if _has_column(conn, "analyst_research", col):
            cols.append(col)
    # narrative columns only on test fixture
    for col in ("primary_risk", "summary"):
        if _has_column(conn, "analyst_research", col):
            cols.append(col)
    # JSON columns: prod (no _json) preferred over fixture (_json)
    if _has_column(conn, "analyst_research", "target_range"):
        cols.append("target_range")
    elif _has_column(conn, "analyst_research", "target_range_json"):
        cols.append("target_range_json")
    if _has_column(conn, "analyst_research", "price_snapshot"):
        cols.append("price_snapshot")
    elif _has_column(conn, "analyst_research", "price_snapshot_json"):
        cols.append("price_snapshot_json")
    if _has_column(conn, "analyst_research", "consensus_comparison"):
        cols.append("consensus_comparison")
    elif _has_column(conn, "analyst_research", "consensus_comparison_json"):
        cols.append("consensus_comparison_json")
    return ", ".join(cols)


def _fetch_latest_row(conn, sym: str) -> dict | None:
    sel = _build_select_columns(conn)
    r = conn.execute(text(f"""
        SELECT {sel} FROM analyst_research
        WHERE symbol = :sym AND thesis IS NOT NULL AND thesis != ''
        ORDER BY run_ts DESC LIMIT 1
    """), {"sym": sym}).mappings().first()
    return dict(r) if r else None


def _fetch_recent_rows(conn, n: int) -> list[dict]:
    sel = _build_select_columns(conn)
    rs = conn.execute(text(f"""
        SELECT {sel} FROM analyst_research
        WHERE thesis IS NOT NULL AND thesis != ''
        ORDER BY run_ts DESC LIMIT :n
    """), {"n": n}).mappings().all()
    return [dict(r) for r in rs]


def _row_get_json(row: dict, *keys: str) -> dict:
    """Return the first non-None JSON-like field across `keys`.

    Production analyst_research uses JSONB columns named without the `_json`
    suffix (e.g. `target_range`, `price_snapshot`); the SQLite test fixture
    uses TEXT columns with the suffix (`target_range_json`,
    `price_snapshot_json`). This helper accepts both, so the same eval
    body runs on both schemas.
    """
    for k in keys:
        v = row.get(k)
        if v is None:
            continue
        parsed = _json_loads_safe(v)
        if isinstance(parsed, dict):
            return parsed
    return {}


def _gather_dollar_refs(row: dict) -> list[tuple[float, str]]:
    """Numeric values the prose's $NN anchors should match.

    Phase CC W2 — analysis-time refs only.
    All values used here are immutable from analysis time:
      - target_range.{base,low,high,bull,bear} (LA-computed targets)
      - price_snapshot.price (the "current price" the LA used at
        write time — this is what prose like "$282" is meant to
        reflect when the prose says it's "the current price")
      - price_snapshot.fifty_two_week_low/high (52w bands at analysis time)

    `previous_close` is intentionally excluded — it's a market-data
    artefact, not a number the LA prose should be citing.

    Returns a list of (value, source_label) pairs so we can attribute
    misses to specific source fields.
    """
    refs: list[tuple[float, str]] = []

    # target_range (prod jsonb) or target_range_json (sqlite test fixture)
    tr = _row_get_json(row, "target_range", "target_range_json")
    for key in (
        "target_base", "target_low", "target_high",
        "target_bull", "target_bear",
        "expected",  # probability-weighted; commonly cited in thesis prose
    ):
        v = _safe_float(tr.get(key))
        if v is not None and v > 0:
            refs.append((v, f"target_range.{key}"))

    # Analysis-time price snapshot — what the LA had as "current".
    ps = _row_get_json(row, "price_snapshot", "price_snapshot_json")
    for key in ("price", "fifty_two_week_low", "fifty_two_week_high"):
        v = _safe_float(ps.get(key))
        if v is not None and v > 0:
            refs.append((v, f"price_snapshot.{key}"))

    # checklist_json carries the rich Phase 7.5+ scenario detail
    ck = _row_get_json(row, "checklist_json")
    blended = ck.get("per_scenario_blended_prices") or {}
    for scenario in ("bear", "base", "bull"):
        v = _safe_float(blended.get(scenario))
        if v is not None and v > 0:
            refs.append((v, f"per_scenario_blended_prices.{scenario}"))

    # consensus / street — may live as separate column (test fixture) or
    # under checklist_json.consensus_comparison (prod).
    cc = _row_get_json(row, "consensus_comparison", "consensus_comparison_json")
    if not cc:
        cc = ck.get("consensus_comparison") or {}
    for key in ("consensus_target", "street_hi", "street_lo"):
        v = _safe_float(cc.get(key))
        if v is not None and v > 0:
            refs.append((v, f"consensus.{key}"))

    # Phase 7.10b — sell-side consensus targets persisted directly on the
    # checklist (`sell_side_pt`, `sell_side_pt_low`, `sell_side_pt_high`).
    # The agent legitimately cites these in why_now / variant_perception
    # ("sell-side targets ($584, +45%) imply analysts see..."). Without
    # including them as dollar refs the eval flags every consensus-target
    # citation as inconsistent with the agent's own target_range.
    # Observed MSFT false positive (2026-05-07): $584 sell_side_pt cited
    # in why_now matched against target_high=$653.59.
    for key in ("sell_side_pt", "sell_side_pt_low", "sell_side_pt_high"):
        v = _safe_float(ck.get(key))
        if v is not None and v > 0:
            refs.append((v, f"sell_side.{key}"))

    return refs


def _gather_percent_refs(row: dict) -> list[tuple[float, str]]:
    """Percentage values the prose's +N% / -N% anchors should match.

    Phase CC W2 — analysis-time canonical refs only.

    Why not the persisted `upside_pct` column?
      The column may have been refreshed downstream against the latest
      market price (Phase 7.47-followup-3), but the LA prose was written
      at analysis time against `price_snapshot.price`. Using the
      potentially-refreshed column as the ref would penalise the LA for
      a downstream UI behaviour rather than for what it actually wrote.

    Why not the latest market price?
      Same reason — it's a UI concern. The eval scores what the LA
      WROTE, against the inputs it had at write time.

    Canonical refs used:
      - `(target - price_snapshot.price) / price_snapshot.price` for each
        scenario target — the upside the LA was looking at when composing
        the prose. Immutable from analysis time.
      - `scenario_probabilities.{bear,base,bull}` (fractions, *100)
      - `per_scenario_assumptions.*` (growth_cagr, terminal_growth, wacc,
        margin_y5) — immutable
      - `modeling_frame.valuation_method_weights.*` (DCF/Fwd P/E/peer/
        consensus_pt percentages)
      - `risk_reward_ratio_pct`, `downside_pct`, `probability_bull`

    The persisted `upside_pct` column is INTENTIONALLY NOT a ref.
    """
    refs: list[tuple[float, str]] = []

    # Analysis-time implied upside per scenario target. This is the
    # SINGLE canonical upside ref — what the LA had at write time.
    tr = _row_get_json(row, "target_range", "target_range_json")
    ps = _row_get_json(row, "price_snapshot", "price_snapshot_json")
    snapshot_price = _safe_float(ps.get("price")) if ps else None
    if snapshot_price and snapshot_price > 0:
        for key in ("target_base", "target_low", "target_high", "expected"):
            tgt = _safe_float(tr.get(key))
            if tgt is not None and tgt > 0:
                implied = (tgt - snapshot_price) / snapshot_price * 100.0
                refs.append((implied, f"upside.{key}_at_snapshot"))

    ck = _row_get_json(row, "checklist_json")

    # Phase DD1 T2(d) — upside implied by sell-side consensus targets.
    # When the agent prose says "sell-side targets ($584, +45%) imply
    # analysts see..." the +45% is the upside of $584 vs the snapshot
    # price. Without this ref, the eval matches +45% against
    # scenario_probabilities (irrelevant) and flags inconsistent.
    if snapshot_price and snapshot_price > 0:
        for key in ("sell_side_pt", "sell_side_pt_low", "sell_side_pt_high"):
            tgt = _safe_float(ck.get(key))
            if tgt is not None and tgt > 0:
                implied = (tgt - snapshot_price) / snapshot_price * 100.0
                refs.append((implied, f"upside.{key}_at_snapshot"))

    # Scenario probabilities (fractions → percentages)
    probs = ck.get("scenario_probabilities") or {}
    for scenario in ("bear", "base", "bull"):
        v = _safe_float(probs.get(scenario))
        if v is not None:
            refs.append((v * 100.0, f"scenario_probabilities.{scenario}"))

    # Per-scenario assumptions: growth_cagr, margin_y5, terminal_growth, wacc.
    # These are typically fractions; multiply by 100.
    psa = ck.get("per_scenario_assumptions") or {}
    for scenario, blob in psa.items():
        if not isinstance(blob, dict):
            continue
        for key in ("growth_cagr", "terminal_growth", "wacc", "margin_y5", "margin_expansion_bps"):
            v = _safe_float(blob.get(key))
            if v is None:
                continue
            # margin_expansion_bps is in basis points; convert to %
            if key == "margin_expansion_bps":
                refs.append((v / 100.0, f"per_scenario.{scenario}.{key}"))
            else:
                refs.append((v * 100.0, f"per_scenario.{scenario}.{key}"))

    # Risk reward / probability fields surfaced at top level of checklist
    for key in ("risk_reward_ratio_pct", "downside_pct", "probability_bull"):
        v = _safe_float(ck.get(key))
        if v is None:
            continue
        # probability_bull stored as fraction; downside_pct/risk_reward in %
        if key == "probability_bull":
            refs.append((v * 100.0, f"checklist.{key}"))
        else:
            refs.append((v, f"checklist.{key}"))

    # Phase CC W2 fix (b) — method weights are stored as fractions
    # (DCF 0.30, Forward P/E 0.30, etc.) but prose says "DCF 30%".
    # Multiply by 100 so the prose anchor matches.
    mf = ck.get("modeling_frame") or {}
    weights = mf.get("valuation_method_weights") or {}
    if isinstance(weights, dict):
        for k, v in weights.items():
            vf = _safe_float(v)
            if vf is None:
                continue
            # Methods are emitted as fractions ≤ 1.0 by the LA. Convert to %.
            refs.append((vf * 100.0, f"method_weights.{k}_pct"))

    return refs


# F9 — sector median P/E for auto_approved scenario fallback. Mirrors
# `analyst_tools._SECTOR_MEDIAN_PE` (kept duplicated here to avoid pulling
# the heavy analyst_tools module into eval imports). When the LA picks
# `forward_pe.mode='auto_approved'` for a scenario, no `multiple` is
# persisted — the agent is accepting the sector default. Prose may then
# legitimately cite "sector median 28x" / "applies sector P/E ~22x". We
# surface the sector median as a candidate so those references match.
_SECTOR_MEDIAN_PE_FALLBACK: dict[str, float] = {
    "Technology": 28.0,
    "Communication Services": 22.0,
    "Healthcare": 22.0,
    "Consumer Cyclical": 20.0,
    "Consumer Defensive": 20.0,
    "Industrials": 19.0,
    "Basic Materials": 15.0,
    "Energy": 12.0,
    "Utilities": 17.0,
    "Real Estate": 35.0,
    "Financial Services": 12.0,
    "Financial": 12.0,
}


def _sector_median_pe_for(sector: str | None) -> float | None:
    """Return approximate sector median P/E, or None if sector is unknown.

    Returns None (not a fallback default) so callers can distinguish "no
    sector → no candidate" from "sector matched → emit candidate". The
    answer is intentionally the same as the LA's runtime default for
    auto_approved P/E (analyst_tools._get_sector_median_pe).
    """
    if not sector:
        return None
    if sector in _SECTOR_MEDIAN_PE_FALLBACK:
        return _SECTOR_MEDIAN_PE_FALLBACK[sector]
    s_lower = sector.lower()
    for key, val in _SECTOR_MEDIAN_PE_FALLBACK.items():
        if key.lower() in s_lower or s_lower in key.lower():
            return val
    return None


def _resolve_sector_for_row(row: dict, ck: dict | None) -> str | None:
    """Best-effort sector lookup. Cascade:
      1. `modeling_frame.sector` from persisted checklist (cheapest, no DB)
      2. `screen_results.sector` (canonical source — populated by screener)
      3. `symbol_enrichment.sector` (legacy — table may not exist in prod)

    All paths are best-effort — if none find a sector, return None and the
    caller suppresses the auto_approved candidate (better to miss than to
    fabricate).
    """
    if isinstance(ck, dict):
        mf = ck.get("modeling_frame") or {}
        if isinstance(mf, dict):
            sec = mf.get("sector")
            if sec:
                return str(sec)
    sym = row.get("symbol")
    if not sym:
        return None
    eng = get_engine()
    # Try screen_results first — it's the canonical source. Used a fresh
    # connection per query so a missing-table failure on one path doesn't
    # poison the other.
    try:
        with eng.connect() as conn:
            r = conn.execute(text(
                "SELECT sector FROM screen_results "
                "WHERE symbol = :s AND sector IS NOT NULL "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"s": sym}).fetchone()
        if r and r[0]:
            return str(r[0])
    except Exception:
        pass
    try:
        with eng.connect() as conn:
            r = conn.execute(text(
                "SELECT sector FROM symbol_enrichment "
                "WHERE symbol = :s AND sector IS NOT NULL "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"s": sym}).fetchone()
        if r and r[0]:
            return str(r[0])
    except Exception:
        pass
    return None


def _gather_multiple_refs(row: dict) -> list[tuple[float, str]]:
    """Multiple values (P/E, EV/EBITDA, PEG) the prose's NNx anchors should match.

    F5 — categorical scoping. Prose multiples ("5x EBITDA", "50× P/E",
    "12x exit") may match ONLY against semantically-multiple references:
      - valuation_metrics.{pe_fwd, ev_ebitda, peg_ratio, ...}
      - per_scenario_assumptions.{scenario}.forward_pe.multiple
      - per_scenario_assumptions.{scenario}.peer_multiples.ev_ebitda_multiple
      - per_scenario_assumptions.{scenario}.exit_multiple
      - risk_reward_ratio (dimensionless, prose cites "R/R 7.5x")
      - F9: sector median P/E when scenario.forward_pe.mode='auto_approved'

    Explicitly EXCLUDED:
      - method_weights.* — these are 0-1 blend weights, not multiples.
        They previously leaked into the candidate set and produced false
        matches against prose like "5x EBITDA" → method_weights.peer=0.37
        when the matcher's relative-distance fallback fired (AAPL/JPM/XOM/
        COST/KO failed G4b for this reason).
      - target_range.* — dollar prices, never multiples.
      - scenario_probabilities.* — probabilities, never multiples.
    """
    refs: list[tuple[float, str]] = []

    rr = _safe_float(row.get("risk_reward_ratio"))
    if rr is not None and rr > 0:
        refs.append((rr, "risk_reward_ratio"))

    ck = _row_get_json(row, "checklist_json")
    rr_ck = _safe_float(ck.get("risk_reward_ratio")) if isinstance(ck, dict) else None
    if rr_ck is not None and rr_ck > 0:
        refs.append((rr_ck, "checklist.risk_reward_ratio"))
    vm = ck.get("valuation_metrics") or {}
    for key in (
        "pe_fwd", "pe_ttm", "pe_trailing", "ev_ebitda", "peg_ratio",
        "ev_sales", "ps_ratio", "pb_ratio",
    ):
        v = _safe_float(vm.get(key))
        if v is not None and v > 0:
            refs.append((v, f"valuation_metrics.{key}"))

    # Per-scenario method assumptions (Phase 7.6)
    psa = ck.get("per_scenario_assumptions") or {}
    # F9: resolve sector once per row so we can fall back to the sector
    # median P/E whenever a scenario picks `forward_pe.mode='auto_approved'`.
    # Lazy-evaluated so rows that don't need it don't pay the lookup cost.
    _sector_cache: list[str | None] = []  # acts as a memoized Optional

    def _sector_median_for_auto_approved() -> float | None:
        if not _sector_cache:
            _sector_cache.append(_resolve_sector_for_row(row, ck))
        return _sector_median_pe_for(_sector_cache[0])

    for scenario, blob in psa.items():
        if not isinstance(blob, dict):
            continue
        fpe = blob.get("forward_pe") or {}
        if isinstance(fpe, dict):
            v = _safe_float(fpe.get("multiple"))
            if v is not None and v > 0:
                refs.append((v, f"per_scenario.{scenario}.forward_pe.multiple"))
            elif fpe.get("mode") == "auto_approved":
                # F9: surface the sector median P/E as a candidate so prose
                # like "base case applies sector median 28x" anchors here
                # instead of being a structural miss.
                sm = _sector_median_for_auto_approved()
                if sm is not None and sm > 0:
                    refs.append((sm, f"per_scenario.{scenario}.forward_pe.sector_median_auto_approved"))
        pm = blob.get("peer_multiples") or {}
        if isinstance(pm, dict):
            v = _safe_float(pm.get("ev_ebitda_multiple"))
            if v is not None and v > 0:
                refs.append((v, f"per_scenario.{scenario}.peer.ev_ebitda"))
        # F5: terminal-value exit multiple (when LA chose method=exit_multiple).
        # Prose like "12x exit" / "8x terminal" should anchor here, not on
        # method_weights.
        v = _safe_float(blob.get("exit_multiple"))
        if v is not None and v > 0:
            refs.append((v, f"per_scenario.{scenario}.exit_multiple"))

    # F5: method_weights deliberately omitted. They are 0-1 blend weights,
    # categorically not multiples, and produced false matches against prose
    # multiples whenever the relative-tolerance bound was loose.

    return refs


def _gather_prose(row: dict) -> str:
    """Concatenate every narrative field that could contain prose anchors.

    Phase CC W2 fix (a): strip contextual-noise percent patterns ("20% of
    users", "10% off", "30% chance") before regex extraction. These are
    figures of speech, not quantitative claims to match against the row.
    """
    parts: list[str] = []
    for col in ("thesis", "why_now", "risks", "primary_risk", "summary"):
        val = row.get(col)
        if val and isinstance(val, str):
            parts.append(val)
    ck = _row_get_json(row, "checklist_json")
    for field in ("variant_perception", "narrative", "thesis_statement",
                  "modeling_rationale", "primary_risk"):
        val = ck.get(field)
        if val and isinstance(val, str):
            parts.append(val)
    raw = " ".join(parts)
    # Strip contextual-noise patterns so the downstream regex doesn't
    # extract them as anchors.
    cleaned = _PERCENT_NOISE_PATTERNS.sub(" ", raw)
    cleaned = _DOLLAR_NOISE_PATTERNS.sub(" ", cleaned)
    cleaned = _SEGMENT_CONTEXT_PATTERNS.sub(" ", cleaned)
    cleaned = _COMMODITY_CONTEXT_PATTERNS.sub(" ", cleaned)
    return cleaned


def _check_symbol(row: dict, dollar_tol: float = 0.02, pct_tol: float = 0.05,
                  mult_tol: float = 0.05) -> dict:
    """Per-symbol consistency analysis.

    Tolerances:
      - dollar: 2% (rounding allowance for $440 vs $440.85)
      - percent: 5 percentage points OR 5% relative — looser because prose
        often rounds aggressively (+67% upside for upside_pct=0.674)
      - multiple: 5% relative

    Returns:
      {
        symbol, total, matched, rate, anchors: [...],
        misses: [...]   # for debugging top failures
      }
    """
    prose = _gather_prose(row)
    if not prose:
        return {
            "symbol": row.get("symbol"),
            "total": 0, "matched": 0, "rate": None,
            "anchors": [], "misses": [],
            "skipped": "no_prose",
        }

    dollar_refs = _gather_dollar_refs(row)
    pct_refs = _gather_percent_refs(row)
    mult_refs = _gather_multiple_refs(row)

    anchors: list[dict] = []
    matched = 0
    total = 0
    misses: list[dict] = []

    # Per-share floor: a stock with target_low=$172 won't have meaningful
    # per-share targets cited at $36 — those are segment or commodity or
    # fundamentals references (ROIC %, oil per bbl, segment revenue).
    # Skip dollar anchors well below 50% of the smallest persisted target.
    target_dollars = [r for r, lbl in dollar_refs if lbl.startswith("target_range.")]
    per_share_floor = max(5.0, 0.5 * min(target_dollars)) if target_dollars else 5.0

    # Dollar anchors
    for m in _DOLLAR_RE.finditer(prose):
        raw = m.group(1)
        val = _parse_dollar(raw)
        if val is None:
            continue
        # Skip below the per-share floor (commodity / segment / fundamentals).
        if val < per_share_floor:
            continue
        total += 1
        match_src = None
        for ref, label in dollar_refs:
            if _within(val, ref, dollar_tol):
                match_src = label
                break
        anchor = {"kind": "dollar", "value": val, "matched": match_src is not None}
        if match_src:
            anchor["matched_to"] = match_src
            matched += 1
        else:
            anchor["closest"] = _closest(val, dollar_refs)
            misses.append(anchor)
        anchors.append(anchor)

    # Percent anchors — Phase DD1 T2(c): only UPSIDE-context percentages
    # are scored. Segment-level / operational / method-weight percentages
    # pass through unchecked, matching the composer validator's scope.
    seen_pct_positions: set[int] = set()
    for m in _UPSIDE_CONTEXT_PCT_RE.finditer(prose):
        # Six capture groups across patterns 1-4; pick the first non-None.
        raw = (
            m.group(1) or m.group(2) or m.group(3)
            or m.group(4) or m.group(5) or m.group(6)
        )
        if raw is None:
            continue
        # De-dupe overlapping matches at the same position.
        if m.start() in seen_pct_positions:
            continue
        seen_pct_positions.add(m.start())
        val = _parse_signed_pct(raw)
        if val is None:
            continue
        # Skip the absurdly small ones that are likely sentence noise
        if abs(val) < 0.5 and val != 0:
            # 0.1%, 0.2% are usually meaningful — but 0.0001% is not.
            pass  # keep them; they're rare
        total += 1
        match_src = None
        # For percentages, use absolute-pp-or-relative dual check.
        for ref, label in pct_refs:
            # Absolute pp: within 1 percentage point
            # Phase DD1 T5 — 2pp absolute tolerance absorbs display-
            # rounding (e.g., 38% scenario probability cited as "40%"
            # in prose) without relaxing the relative-drift bound.
            if abs(val - ref) <= 2.0:
                match_src = label
                break
            # Relative: within pct_tol
            if ref != 0 and abs(val - ref) / abs(ref) <= pct_tol:
                match_src = label
                break
        anchor = {"kind": "percent", "value": val, "matched": match_src is not None}
        if match_src:
            anchor["matched_to"] = match_src
            matched += 1
        else:
            anchor["closest"] = _closest(val, pct_refs)
            misses.append(anchor)
        anchors.append(anchor)

    # Multiple anchors
    for m in _MULTIPLE_RE.finditer(prose):
        raw = m.group(1)
        val = _safe_float(raw)
        if val is None or val <= 0:
            continue
        # Skip unrealistically small multiples that are likely typos
        if val < 0.5:
            continue
        total += 1
        match_src = None
        for ref, label in mult_refs:
            if _within(val, ref, mult_tol):
                match_src = label
                break
        anchor = {"kind": "multiple", "value": val, "matched": match_src is not None}
        if match_src:
            anchor["matched_to"] = match_src
            matched += 1
        else:
            anchor["closest"] = _closest(val, mult_refs)
            misses.append(anchor)
        anchors.append(anchor)

    rate = (matched / total) if total > 0 else None

    return {
        "symbol": row.get("symbol"),
        "total": total,
        "matched": matched,
        "rate": rate,
        "anchors": anchors,
        "misses": misses[:5],  # cap for log readability
        "ref_counts": {
            "dollar": len(dollar_refs),
            "percent": len(pct_refs),
            "multiple": len(mult_refs),
        },
    }


def _closest(val: float, refs: list[tuple[float, str]]) -> dict | None:
    """Return the nearest reference for debugging miss rows."""
    if not refs:
        return None
    best = min(refs, key=lambda r: abs(r[0] - val))
    return {"value": best[0], "source": best[1], "delta": val - best[0]}


def _is_full_pipeline_row(row: dict) -> tuple[bool, str | None]:
    """Has this row gone through the full Phase 7.5+ Lead Analyst pipeline?

    The eval can only meaningfully score consistency on rows where the
    persisted contract is rich enough to provide reference numbers — i.e.,
    the LA finalize_report ran with the scenario pipeline (Phase 7.5+),
    the narrative was composed by Phase 7.23g (llm_post_reconcile or
    canonical_template), and per-scenario assumptions are present.

    Returns (eligible: bool, skip_reason: str | None).
    """
    ck = _row_get_json(row, "checklist_json")
    if not ck:
        return False, "checklist_json_invalid_or_missing"

    narrative_source = ck.get("_narrative_source")
    if narrative_source not in ("llm_post_reconcile", "canonical_template"):
        return False, f"narrative_source={narrative_source!r} (expected llm_post_reconcile or canonical_template)"

    if ck.get("per_scenario_assumptions") is None:
        return False, "per_scenario_assumptions missing (not Phase 7.5+ pipeline)"

    # target_range with at least target_base; without it, dollar refs are
    # too sparse to score.
    tr = _row_get_json(row, "target_range", "target_range_json")
    if _safe_float(tr.get("target_base")) is None:
        return False, "target_range.target_base missing"

    if not row.get("thesis"):
        return False, "thesis missing"

    return True, None


def eval_numeric_consistency(
    sample_symbols: list[str] | None = None,
    sample_n: int = 50,
    per_symbol_threshold: float = 0.95,
    require_full_pipeline: bool = True,
) -> dict:
    """Cross-check prose anchors ($, %, x) against the same row's computed numbers.

    Args:
      sample_symbols: explicit symbol list to run against. When None, falls
        back to the curated sample (10 equity + 3 ETF) if available, else
        most-recent N analyst_research rows.
      sample_n: cap when no explicit symbols (production-universe sweep).
      per_symbol_threshold: per-symbol pass rate required to count as a pass.
      require_full_pipeline: when True (default), filter to rows that went
        through the full Phase 7.5+ LA pipeline. Rows missing the contract
        (no per_scenario_assumptions, wrong _narrative_source, no target)
        are skipped and listed under `metrics.pipeline_incomplete`. This
        ensures the consistency score reflects what users actually see —
        not partial / cold-start rows where the eval has too few reference
        numbers to score against.

    Returns the standard eval result shape:
      { ok, passed, metrics: {...}, failures: [...] }

    Sample mode is the default for accuracy_rigor iteration: 10 equity
    symbols (the curated panel; ETFs excluded because they use a different
    verdict path and do not produce per_scenario_assumptions). Cheap and
    fast — runnable on every prompt change.
    """
    try:
        eng = get_engine()

        # Pick which symbols to evaluate. Default = equity panel only.
        # ETFs are intentionally excluded — they don't go through the
        # Phase 7.5+ scenario pipeline, so they fail the pipeline-
        # completeness gate by design rather than by drift.
        if sample_symbols is None:
            sample_symbols = curated_equity_symbols()

        with eng.connect() as conn:
            if sample_symbols:
                # Per-symbol most-recent row.
                rows = []
                for sym in sample_symbols:
                    try:
                        r = _fetch_latest_row(conn, sym)
                        if r:
                            rows.append(dict(r))
                    except Exception as e:
                        log.warning("eval_numeric_consistency: row fetch failed for %s: %s", sym, e)
            else:
                rows = _fetch_recent_rows(conn, sample_n)

        if not rows:
            return {
                "ok": True, "passed": False,
                "metrics": {"reason": "no_rows", "sample_requested": sample_symbols},
                "failures": ["no analyst_research rows with thesis content for the requested sample"],
            }

        # Pipeline-completeness gate. Each row must have gone through the
        # full Phase 7.5+ LA pipeline before we score it; otherwise the
        # reference number set is too sparse to meaningfully measure
        # consistency against.
        eligible_rows: list[dict] = []
        pipeline_incomplete: list[dict] = []
        for row in rows:
            if require_full_pipeline:
                ok, reason = _is_full_pipeline_row(row)
                if not ok:
                    pipeline_incomplete.append({
                        "symbol": row.get("symbol"),
                        "reason": reason,
                    })
                    continue
            eligible_rows.append(row)

        per_symbol: list[dict] = []
        total_anchors = 0
        total_matched = 0
        symbols_passed = 0
        symbols_evaluated = 0
        symbols_skipped: list[str] = []

        for row in eligible_rows:
            result = _check_symbol(row)
            per_symbol.append(result)
            if result.get("skipped"):
                symbols_skipped.append(result.get("symbol") or "")
                continue
            if result["total"] == 0:
                symbols_skipped.append(result.get("symbol") or "")
                continue
            symbols_evaluated += 1
            total_anchors += result["total"]
            total_matched += result["matched"]
            if (result["rate"] or 0) >= per_symbol_threshold:
                symbols_passed += 1

        sample_pass_rate = (
            symbols_passed / symbols_evaluated if symbols_evaluated > 0 else None
        )
        overall_consistency_rate = (
            total_matched / total_anchors if total_anchors > 0 else None
        )

        # Worst offenders for fail-message readability.
        worst = sorted(
            [r for r in per_symbol if not r.get("skipped") and r["total"] > 0],
            key=lambda r: r["rate"] or 0,
        )[:3]
        worst_summary = [
            {
                "symbol": w["symbol"],
                "rate": w["rate"],
                "matched": w["matched"],
                "total": w["total"],
                "top_misses": w["misses"],
            }
            for w in worst
        ]

        metrics = {
            "rows_sampled": len(rows),
            "rows_eligible": len(eligible_rows),
            "pipeline_incomplete": pipeline_incomplete,
            "pipeline_incomplete_count": len(pipeline_incomplete),
            "symbols_evaluated": symbols_evaluated,
            "symbols_skipped": symbols_skipped,
            "total_anchors": total_anchors,
            "total_matched": total_matched,
            "overall_consistency_rate": (
                round(overall_consistency_rate, 4)
                if overall_consistency_rate is not None
                else None
            ),
            "symbols_passed": symbols_passed,
            "sample_pass_rate": (
                round(sample_pass_rate, 4) if sample_pass_rate is not None else None
            ),
            "per_symbol_threshold": per_symbol_threshold,
            "per_symbol": [
                {
                    "symbol": r["symbol"],
                    "rate": r["rate"],
                    "matched": r["matched"],
                    "total": r["total"],
                }
                for r in per_symbol
            ],
            "worst_offenders": worst_summary,
        }

        failures: list[str] = []
        # Hard fail if any sample symbol is missing its full LA pipeline
        # row. The eval cannot meaningfully score consistency on cold-start
        # rows; the operator must re-trigger the LA before scoring.
        if pipeline_incomplete:
            incomplete_syms = ", ".join(
                f"{p['symbol']} ({p['reason']})" for p in pipeline_incomplete[:5]
            )
            extra = "" if len(pipeline_incomplete) <= 5 else f" (+ {len(pipeline_incomplete) - 5} more)"
            failures.append(
                f"{len(pipeline_incomplete)} of {len(rows)} sample symbols lack "
                f"a full Phase 7.5+ LA pipeline row: {incomplete_syms}{extra}"
            )

        if symbols_evaluated == 0:
            failures.append(
                f"no eligible symbols had extractable prose anchors "
                f"(rows_sampled={len(rows)}, eligible={len(eligible_rows)}, "
                f"skipped={len(symbols_skipped)})"
            )
        elif (sample_pass_rate or 0) < 0.90:
            failures.append(
                f"sample_pass_rate {sample_pass_rate:.3f} < 0.90 "
                f"({symbols_passed}/{symbols_evaluated} symbols ≥ "
                f"{per_symbol_threshold:.0%} per-symbol consistency)"
            )

        passed = len(failures) == 0
        return {"ok": True, "passed": passed, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_numeric_consistency failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}
