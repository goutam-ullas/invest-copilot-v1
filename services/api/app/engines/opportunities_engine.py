"""Structured forward-looking OPPORTUNITIES extraction from 10-K Item 7 MD&A.

Counterpart to `risk_factors_engine.py`. Reads the Item 7 Management's
Discussion and Analysis section (and Item 1 Business when available)
— stored in `company_docs` with `section='ITEM_7_MDA'` /
`section='ITEM_1_BUSINESS'` by the docloader hook — and uses Haiku to
extract a structured list of forward-looking opportunities bucketed
into five categories. Writes to `filing_opportunities`.

Why this matters
----------------
Phase 1 of the symmetry fix gave the pipeline matching bull/bear
rules but the underlying data was still asymmetric: 58 symbols with
disclosed risks (Item 1A), zero with disclosed opportunities. In
ambiguous cases the Haiku researcher and Lead Analyst defaulted to
NEUTRAL because they could see one side's disclosed case but not the
other's. Phase 2 closes the data gap.

Consumers
---------
- `assumptions_researcher.py` — injects HIGH-severity opportunities
  into the Haiku DCF-calibration context. The symmetric mandatory
  rules from Phase 1 (e.g., HIGH technology_opportunity → +200 bps
  bull growth) were stubs until this engine shipped; now they fire.
- `analyst_tools.bull_champion` — surfaces HIGH-severity items to
  the Bull Champion so its secular-tailwind enumeration is grounded
  in what management itself disclosed (not just LLM world knowledge).

Design notes
------------
- Haiku only. ~$0.002 per symbol. Runs on new 10-K ingestion, not
  on every Lead Analyst run — results cached per filing.
- Boilerplate rejection is critical: MD&A is often written in
  marketing language ("we see significant opportunities in..."). The
  prompt explicitly demands concrete, data-grounded claims.
- Feature-flagged behind `OPPORTUNITIES_ENABLED`. When disabled,
  engine is a no-op and consumers see `None` — preserves the
  Phase-1-only behavior.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import text

log = logging.getLogger(__name__)

OPPORTUNITIES_ENABLED = os.getenv("OPPORTUNITIES_ENABLED", "0") == "1"
OPPORTUNITIES_MODEL = os.getenv("OPPORTUNITIES_MODEL", "claude-haiku-4-5")
OPPORTUNITIES_MAX_INPUT_CHARS = int(
    os.getenv("OPPORTUNITIES_MAX_INPUT_CHARS", "60000")
)

OPPORTUNITY_MODEL_VERSION = "opp_v1"

_CATEGORIES_DOCSTRING = """Per-category base rates — fraction of disclosed
opportunities that materialize into >10% DCF-relevant impact over 5yr.

Research-informed priors; opportunity materialization rates are broadly
LOWER than risk rates because management overstates tailwinds in MD&A
marketing language:
  - demand_tailwind HIGH ~25%: when a company is genuinely positioned
    as primary beneficiary of a secular shift (AI compute, GLP-1 class),
    adoption curves often deliver. Still lower than management implies.
  - market_expansion HIGH ~15%: TAM expansion claims materialize less
    often than disclosed — typical miss is execution, not opportunity.
  - competitive_advantage HIGH ~20%: moat-widening claims are real when
    concrete, aspirational often.
  - technology_opportunity HIGH ~15%: new products + platform plays
    have high failure rates at the HIGH bar.
  - regulatory_tailwind HIGH ~30%: favorable legislation tends to
    follow through; subsidies and tax benefits hit the P&L predictably.
"""

OPPORTUNITY_BASE_RATES: dict[str, dict[str, float]] = {
    "technology_opportunity": {"HIGH": 0.15, "MEDIUM": 0.06, "LOW": 0.02},
    "regulatory_tailwind":    {"HIGH": 0.30, "MEDIUM": 0.12, "LOW": 0.03},
    "market_expansion":       {"HIGH": 0.15, "MEDIUM": 0.06, "LOW": 0.02},
    "demand_tailwind":        {"HIGH": 0.25, "MEDIUM": 0.10, "LOW": 0.02},
    "competitive_advantage":  {"HIGH": 0.20, "MEDIUM": 0.08, "LOW": 0.02},
}


def get_opportunity_base_rate(category: str, severity: str) -> float:
    """Fraction of (category, severity) opportunities that historically
    materialize into >10% DCF-relevant impact over 5 years."""
    cat = (category or "").strip().lower()
    sev = (severity or "").strip().upper()
    return OPPORTUNITY_BASE_RATES.get(cat, {}).get(sev, 0.08)


_CATEGORIES = [
    "technology_opportunity",
    "regulatory_tailwind",
    "market_expansion",
    "demand_tailwind",
    "competitive_advantage",
]

_SYSTEM_PROMPT = """You extract structured forward-looking OPPORTUNITIES from SEC 10-K
Item 7 MD&A (Management's Discussion and Analysis) and Item 1
Business sections. Your output calibrates DCF assumptions on the
bull side and grounds a Bull Champion analyst, so precision and
skepticism toward marketing language matter.

For each opportunity you identify, classify it into exactly one of
five categories:

- technology_opportunity: new markets, platform effects, AI or
  automation leverage, vertical integration, new product lines
  that materially expand the addressable opportunity set
- regulatory_tailwind: favorable legislation, subsidies, tax
  benefits, deregulation, tariff advantage, import restrictions
  that benefit the company's positioning
- market_expansion: TAM growth in existing categories, geographic
  expansion into new regions, adjacent market entry, share gain
  against incumbents with specific named competitive dynamics
- demand_tailwind: secular demand shifts the company is a primary
  beneficiary of (AI compute demand, GLP-1 adoption, EV penetration,
  onshoring, aging demographics, data-center capex cycle)
- competitive_advantage: moat widening, pricing power expansion,
  consolidation benefits, switching-cost improvements, scale
  economics becoming structurally harder to replicate

For each opportunity, produce SEVEN structured fields — the downstream
pipeline uses an EXPECTED-VALUE framework (probability × magnitude),
not mechanical "add N bps for every HIGH-severity opportunity" rules.
Your precision on each field directly sizes the DCF adjustment:

1. `severity` (HIGH|MEDIUM|LOW): overall materiality — the rough
   expected impact (probability × magnitude collapsed into one).
   HIGH = principal forward tailwind with concrete numbers / named
   markets / specific dates.
   MEDIUM = plausible, concrete, indirect impact ("we expect benefits"
   with some data but not quantified).
   LOW = boilerplate, aspirational, remote. Reject LOW items — do NOT
   include them in the output.

2. `probability_band` (LOW|MEDIUM|HIGH): PURE LIKELIHOOD of the
   tailwind materializing over 3-5 years. Separate from magnitude —
   a tail opportunity (regulatory change, blockbuster drug approval)
   may be LOW probability but LARGE magnitude, which is NOT the same
   as a HIGH/HIGH opportunity.

3. `magnitude_band` (SMALL|MEDIUM|LARGE): CONDITIONAL IMPACT if the
   tailwind materializes. SMALL = <5% lift on the relevant DCF input.
   MEDIUM = 5-15%. LARGE = >15%.

4. `segment_affected`: the specific P&L driver this lifts. Examples:
   "Mobility take-rate", "AWS segment growth", "consolidated gross
   margin via cost leverage", "terminal growth premium above GDP".
   Avoid "aggregate growth" — always be specific.

5. `peer_analog`: a specific company + event + measured magnitude
   that informs sizing. Examples:
   "Amazon AWS 2017-2020: 45% CAGR as cloud migration matured"
   "Eli Lilly Mounjaro launch: $1B -> $4B revenue in 24 months"
   "Apple Services transition: 15% → 25% of revenue over 5 years"
   Say "none" if no defensible analog.

6. `consensus_priced_in` (boolean): is sell-side already modeling
   this tailwind? Default false. Set true only with evidence
   (e.g., "Raymond James consensus embeds 12% AI cloud growth").
   Avoids double-counting.

7. `time_horizon` ("near"|"medium"|"long"):
   near = <1 year, medium = 1-3 years, long = 3-5+ years.
   Long-horizon tailwinds with supporting evidence MAY justify
   terminal_growth above the sector GDP anchor (when combined
   with disruption_winner=true).

Also set `disruption_winner` to true if the filing explicitly
describes a material technology-displacement benefit accruing TO
this company (narrow, high-bar signal; default false).

CRITICAL: Reject boilerplate marketing language. "We see significant
opportunities in..." with no data is NOT an opportunity in this
output. Management routinely overstates their forward narrative in
MD&A; your job is to filter aggressively for concrete, data-backed
claims. If the section is mostly marketing fluff, return empty
categories rather than inventing substance.

Limit: at most 5 items per category. Prioritize the most material,
best-supported claims. Err toward fewer HIGH-severity items if the
filing doesn't support many."""


_SCHEMA_HINT = {
    "technology_opportunity": "list of {title, description, severity (HIGH|MEDIUM|LOW), probability_band (LOW|MEDIUM|HIGH), magnitude_band (SMALL|MEDIUM|LARGE), segment_affected, peer_analog, consensus_priced_in (boolean), time_horizon (near|medium|long)}",
    "regulatory_tailwind": "list of {title, description, severity, probability_band, magnitude_band, segment_affected, peer_analog, consensus_priced_in, time_horizon}",
    "market_expansion": "list of {title, description, severity, probability_band, magnitude_band, segment_affected, peer_analog, consensus_priced_in, time_horizon}",
    "demand_tailwind": "list of {title, description, severity, probability_band, magnitude_band, segment_affected, peer_analog, consensus_priced_in, time_horizon}",
    "competitive_advantage": "list of {title, description, severity, probability_band, magnitude_band, segment_affected, peer_analog, consensus_priced_in, time_horizon}",
    "disruption_winner": "boolean",
    "summary": "2-3 sentence synthesis of the most material forward opportunities for DCF calibration",
}


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _get_latest_item_7_plus_item_1(conn, symbol: str) -> tuple[str | None, str | None, datetime | None]:
    """Return (combined_text, accession_no, filing_date) or (None, None, None).

    A9 (2026-05-20) — now reads BOTH 10-K Item 7 MD&A AND 10-Q Item 2
    MD&A from company_docs, picking whichever is more recent. This
    closes the structural staleness gap where opportunities_engine was
    bound to annual cadence even when the company had filed 1-3 10-Qs
    since the last 10-K.

    Selection logic:
    - Pull the most recent row from `section IN ('ITEM_7_MDA', 'ITEM_2_MDA_10Q')`
    - When the latest is a 10-Q Item 2, concatenate the most recent
      Item 1 Business (which only exists on 10-Ks) for stable business
      context that doesn't change quarter-to-quarter.

    Returns Item 7+1 OR Item 2 (+ optional Item 1); None when neither
    is stored. The downstream Haiku prompt + as_of stamping work
    identically for both forms — the only behavioral difference is
    that `accession_no` may now reference a 10-Q filing."""
    sym = symbol.strip().upper()

    # Latest MD&A — 10-K Item 7 OR 10-Q Item 2, whichever is more recent
    row_mda = conn.execute(text("""
        SELECT content, metadata_json, published_at, section
        FROM company_docs
        WHERE symbol = :sym
          AND section IN ('ITEM_7_MDA', 'ITEM_2_MDA_10Q')
          AND content IS NOT NULL
          AND LENGTH(content) > 2000
        ORDER BY published_at DESC NULLS LAST, ingested_at DESC NULLS LAST
        LIMIT 1
    """), {"sym": sym}).fetchone()
    # Keep variable name `row_7` for back-compat with downstream code
    # below that references it.
    row_7 = row_mda
    mda_form_section = row_mda[3] if row_mda else None  # 'ITEM_7_MDA' or 'ITEM_2_MDA_10Q'

    # Item 1 (secondary, concatenate for richer context) — 10-K only,
    # but useful even when the primary MD&A is a 10-Q since Item 1
    # describes the business model which is stable quarter-to-quarter.
    row_1 = conn.execute(text("""
        SELECT content
        FROM company_docs
        WHERE symbol = :sym
          AND section = 'ITEM_1_BUSINESS'
          AND content IS NOT NULL
          AND LENGTH(content) > 2000
        ORDER BY published_at DESC NULLS LAST, ingested_at DESC NULLS LAST
        LIMIT 1
    """), {"sym": sym}).fetchone()

    if not row_7 and not row_1:
        return None, None, None

    pieces: list[str] = []
    if row_7:
        # A9: render the correct header for 10-Q vs 10-K so the Haiku
        # extractor sees the right context. Both contain the same kind
        # of MD&A prose; the label disambiguates filing form.
        if mda_form_section == "ITEM_2_MDA_10Q":
            pieces.append(
                "## ITEM 2 (10-Q) — MANAGEMENT'S DISCUSSION AND ANALYSIS "
                "(QUARTERLY)\n\n" + str(row_7[0])
            )
        else:
            pieces.append(
                "## ITEM 7 — MANAGEMENT'S DISCUSSION AND ANALYSIS\n\n"
                + str(row_7[0])
            )
    if row_1:
        pieces.append("## ITEM 1 — BUSINESS\n\n" + str(row_1[0]))
    combined = "\n\n".join(pieces)

    # Accession / filed date from the Item 7 row (preferred) or Item 1
    if row_7:
        md_raw = row_7[1]
        published = row_7[2]
    else:
        # Pull accession/published from Item 1 metadata
        md_row = conn.execute(text("""
            SELECT metadata_json, published_at FROM company_docs
            WHERE symbol = :sym AND section = 'ITEM_1_BUSINESS'
            ORDER BY published_at DESC NULLS LAST, ingested_at DESC NULLS LAST
            LIMIT 1
        """), {"sym": sym}).fetchone()
        md_raw = md_row[0] if md_row else None
        published = md_row[1] if md_row else None

    try:
        md = md_raw if isinstance(md_raw, dict) else (json.loads(md_raw or "{}"))
    except Exception:
        md = {}
    accession = md.get("accession_no") if isinstance(md, dict) else None
    return combined, accession, published


def _write_opp_row(
    conn,
    symbol: str,
    as_of: datetime,
    accession_no: str | None,
    opps: dict[str, Any],
) -> None:
    """Upsert the extracted opportunities row. Same append-only
    semantics + idempotent retry behavior as filing_risk_factors."""
    is_sqlite = conn.engine.dialect.name == "sqlite"

    def _dumps(v: Any) -> str:
        return json.dumps(v or [], default=str)

    payload = {
        "symbol": symbol.strip().upper(),
        "as_of": as_of,
        "accession_no": accession_no,
        "technology_opportunity": _dumps(opps.get("technology_opportunity")),
        "regulatory_tailwind": _dumps(opps.get("regulatory_tailwind")),
        "market_expansion": _dumps(opps.get("market_expansion")),
        "demand_tailwind": _dumps(opps.get("demand_tailwind")),
        "competitive_advantage": _dumps(opps.get("competitive_advantage")),
        "disruption_winner": bool(opps.get("disruption_winner")),
        "summary": (opps.get("summary") or "")[:2000],
        "model_version": OPPORTUNITY_MODEL_VERSION,
    }

    if is_sqlite:
        conn.execute(text("""
            INSERT OR REPLACE INTO filing_opportunities
              (symbol, as_of, accession_no,
               technology_opportunity, regulatory_tailwind, market_expansion,
               demand_tailwind, competitive_advantage,
               disruption_winner, summary, model_version)
            VALUES
              (:symbol, :as_of, :accession_no,
               :technology_opportunity, :regulatory_tailwind, :market_expansion,
               :demand_tailwind, :competitive_advantage,
               :disruption_winner, :summary, :model_version)
        """), payload)
    else:
        conn.execute(text("""
            INSERT INTO filing_opportunities
              (symbol, as_of, accession_no,
               technology_opportunity, regulatory_tailwind, market_expansion,
               demand_tailwind, competitive_advantage,
               disruption_winner, summary, model_version)
            VALUES
              (:symbol, :as_of, :accession_no,
               CAST(:technology_opportunity AS jsonb),
               CAST(:regulatory_tailwind AS jsonb),
               CAST(:market_expansion AS jsonb),
               CAST(:demand_tailwind AS jsonb),
               CAST(:competitive_advantage AS jsonb),
               :disruption_winner, :summary, :model_version)
            ON CONFLICT (symbol, as_of) DO UPDATE SET
               accession_no = EXCLUDED.accession_no,
               technology_opportunity = EXCLUDED.technology_opportunity,
               regulatory_tailwind = EXCLUDED.regulatory_tailwind,
               market_expansion = EXCLUDED.market_expansion,
               demand_tailwind = EXCLUDED.demand_tailwind,
               competitive_advantage = EXCLUDED.competitive_advantage,
               disruption_winner = EXCLUDED.disruption_winner,
               summary = EXCLUDED.summary,
               model_version = EXCLUDED.model_version,
               created_at = now()
        """), payload)


def _normalize_response(raw: dict[str, Any]) -> dict[str, Any]:
    """Coerce Haiku output into a dict with all 5 categories + flags.

    Shares the Phase 4 enrichment logic with risk_factors_engine —
    probability_band, magnitude_band, segment_affected, peer_analog,
    consensus_priced_in, time_horizon are all extracted per-item.
    Missing fields degrade gracefully (severity-only reasoning)."""
    # Import shared band normalizers from risk_factors_engine — keeps
    # the probability / magnitude / time_horizon parsing identical
    # across both engines.
    from .risk_factors_engine import _norm_band, _norm_time_horizon

    allowed_sev = {"HIGH", "MEDIUM", "LOW"}
    allowed_prob = {"LOW", "MEDIUM", "HIGH"}
    allowed_mag = {"SMALL", "MEDIUM", "LARGE"}

    out: dict[str, Any] = {}
    for cat in _CATEGORIES:
        val = raw.get(cat)
        if isinstance(val, str):
            try:
                val = json.loads(val)
            except json.JSONDecodeError:
                val = []
        if not isinstance(val, list):
            val = []
        clean: list[dict[str, Any]] = []
        for item in val[:5]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            desc = str(item.get("description") or "").strip()
            if not (title and desc):
                continue
            sev = _norm_band(item.get("severity"), allowed_sev, "MEDIUM")
            prob = _norm_band(item.get("probability_band"), allowed_prob, sev)
            mag = _norm_band(item.get("magnitude_band"), allowed_mag, "MEDIUM")
            segment = str(item.get("segment_affected") or "aggregate growth").strip()[:200]
            peer = str(item.get("peer_analog") or "none").strip()[:300]
            priced_in = bool(item.get("consensus_priced_in"))
            horizon = _norm_time_horizon(item.get("time_horizon"))
            clean.append({
                "title": title[:200],
                "description": desc[:800],
                "severity": sev,
                "probability_band": prob,
                "magnitude_band": mag,
                "segment_affected": segment,
                "peer_analog": peer,
                "consensus_priced_in": priced_in,
                "time_horizon": horizon,
            })
        out[cat] = clean

    out["disruption_winner"] = bool(raw.get("disruption_winner"))
    out["summary"] = str(raw.get("summary") or "").strip()
    return out


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def extract_opportunities(symbol: str, region: str = "us") -> dict[str, Any]:
    """Extract forward-looking opportunities from the symbol's latest
    Item 7 MD&A + Item 1 Business."""
    from ..db import get_engine

    sym = symbol.strip().upper()
    if not OPPORTUNITIES_ENABLED:
        return {"ok": False, "symbol": sym, "persisted": False, "reason": "flag_off"}

    eng = get_engine()
    with eng.connect() as conn:
        content, accession, filed_at = _get_latest_item_7_plus_item_1(conn, sym)

    if not content:
        return {"ok": False, "symbol": sym, "persisted": False, "reason": "no_item_7_or_1"}

    input_text = content[:OPPORTUNITIES_MAX_INPUT_CHARS]

    prompt = (
        f"Extract structured forward-looking OPPORTUNITIES from this 10-K "
        f"for {sym}.\n"
        f"Filing date: {filed_at.isoformat() if filed_at else 'unknown'}\n"
        f"Accession: {accession or 'unknown'}\n\n"
        "BEGIN FILING SECTIONS:\n"
        f"{input_text}\n"
        "END FILING SECTIONS."
    )

    try:
        from ..integrations.openai_llm import complete_json
        raw = complete_json(
            "opportunities",
            system=_SYSTEM_PROMPT,
            user=prompt,
            schema_hint=_SCHEMA_HINT,
            model=OPPORTUNITIES_MODEL,
        )
    except Exception as e:
        log.warning("opportunities_engine(%s) LLM error: %s", sym, e)
        return {"ok": False, "symbol": sym, "persisted": False, "reason": f"llm_error:{e}"}

    opps = _normalize_response(raw)

    as_of = filed_at if filed_at else datetime.now(timezone.utc)
    try:
        with eng.begin() as conn:
            _write_opp_row(conn, sym, as_of, accession, opps)
        persisted = True
    except Exception as e:
        log.warning("opportunities_engine(%s) persist failed: %s", sym, e)
        persisted = False

    return {
        "ok": True,
        "symbol": sym,
        "persisted": persisted,
        "opportunities": opps,
        "accession": accession,
        "filed_at": as_of.isoformat() if isinstance(as_of, datetime) else str(as_of),
    }


def get_latest_opportunities(symbol: str) -> Optional[dict[str, Any]]:
    """Read the most recent extracted opportunities for a symbol.
    Used by `assumptions_researcher._gather_context` and
    `analyst_tools.bull_champion`."""
    from ..db import get_engine

    sym = symbol.strip().upper()
    eng = get_engine()

    try:
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT technology_opportunity, regulatory_tailwind, market_expansion,
                       demand_tailwind, competitive_advantage,
                       disruption_winner, summary, as_of, accession_no
                FROM filing_opportunities
                WHERE symbol = :sym
                ORDER BY as_of DESC LIMIT 1
            """), {"sym": sym}).fetchone()
    except Exception as e:
        log.warning("get_latest_opportunities(%s) read failed: %s", sym, e)
        return None

    if not row:
        return None

    def _parse(v: Any) -> list[dict[str, Any]]:
        if isinstance(v, list):
            return v
        if not v:
            return []
        try:
            parsed = json.loads(v) if isinstance(v, str) else v
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []

    return {
        "technology_opportunity": _parse(row[0]),
        "regulatory_tailwind": _parse(row[1]),
        "market_expansion": _parse(row[2]),
        "demand_tailwind": _parse(row[3]),
        "competitive_advantage": _parse(row[4]),
        "disruption_winner": bool(row[5]),
        "summary": str(row[6] or ""),
        "as_of": row[7].isoformat() if hasattr(row[7], "isoformat") else str(row[7]),
        "accession_no": row[8],
    }


def run_opportunities_refresh(
    symbols: list[str] | None = None,
    limit: int = 120,
    region: str = "us",
) -> dict[str, Any]:
    """Batch refresh. Scheduler entry point.

    If `symbols` is None, processes all symbols with a fresh Item 7 MD&A
    row in `company_docs` that don't yet have a matching
    `filing_opportunities` row at the same `as_of`.

    Returns summary dict with counts.
    """
    from ..db import get_engine

    if not OPPORTUNITIES_ENABLED:
        return {"ok": True, "skipped": True, "reason": "flag_off"}

    eng = get_engine()
    with eng.connect() as conn:
        if symbols:
            targets = [s.strip().upper() for s in symbols if s.strip()][:limit]
        else:
            rows = conn.execute(text("""
                SELECT DISTINCT cd.symbol
                FROM company_docs cd
                LEFT JOIN filing_opportunities fo
                  ON fo.symbol = cd.symbol
                  AND fo.as_of = cd.published_at
                WHERE cd.section = 'ITEM_7_MDA'
                  AND cd.content IS NOT NULL
                  AND LENGTH(cd.content) > 3000
                  AND fo.symbol IS NULL
                ORDER BY cd.symbol
                LIMIT :lim
            """), {"lim": limit}).fetchall()
            targets = [str(r[0]) for r in rows]

    counts = {"ok": 0, "no_item_7_or_1": 0, "llm_error": 0, "persist_error": 0}
    for sym in targets:
        try:
            result = extract_opportunities(sym, region=region)
        except Exception as e:
            log.warning("run_opportunities_refresh(%s) crashed: %s", sym, e)
            counts["llm_error"] += 1
            continue
        if result.get("ok") and result.get("persisted"):
            counts["ok"] += 1
        elif result.get("reason") == "no_item_7_or_1":
            counts["no_item_7_or_1"] += 1
        elif result.get("ok") and not result.get("persisted"):
            counts["persist_error"] += 1
        else:
            counts["llm_error"] += 1

    return {"ok": True, "n_targets": len(targets), **counts}
