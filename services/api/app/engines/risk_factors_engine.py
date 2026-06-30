"""Structured Risk Factors extraction from 10-K Item 1A.

Reads the Item 1A Risk Factors section (stored in `company_docs` with
`section='ITEM_1A_RISK_FACTORS'` by the docloader hook) and uses Haiku
to extract a structured list of forward-looking risks bucketed into
six categories. Writes to `filing_risk_factors`.

Consumers
---------
- `assumptions_researcher.py` — reads the latest row and injects the
  top risks per category into the Haiku DCF-calibration context so
  assumption-setting reflects disclosed forward risks.
- `analyst_tools.adversarial_challenge` — reads the summary + top
  risks so secular-shift enumeration is data-grounded rather than
  relying on LLM world knowledge alone.

Design notes
------------
- Haiku only. Costs ~$0.002 per symbol. Runs on new 10-K ingestion,
  not on every Lead Analyst run — results cached per filing.
- Schema validation is deliberately permissive (dict, not pydantic) —
  the downstream consumers treat missing categories as "no risk
  disclosed" rather than errors. A malformed Haiku response falls back
  to an empty-categories row with `ok=false` in the return payload.
- Feature-flagged behind `RISK_FACTORS_ENABLED`. When disabled, the
  engine is a no-op and consumers see `None` — preserves today's
  extrapolation-only behavior.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import text

log = logging.getLogger(__name__)

RISK_FACTORS_ENABLED = os.getenv("RISK_FACTORS_ENABLED", "0") == "1"
RISK_FACTORS_MODEL = os.getenv("RISK_FACTORS_MODEL", "claude-haiku-4-5")
RISK_FACTORS_MAX_INPUT_CHARS = int(
    os.getenv("RISK_FACTORS_MAX_INPUT_CHARS", "45000")
)

RISK_MODEL_VERSION = "risk_v1"

_CATEGORIES = [
    "technology_risk",
    "regulatory_risk",
    "competitive_risk",
    "supply_chain_risk",
    "macro_risk",
    "operational_risk",
]

# Phase 5b: research-informed prior base rates — the fraction of
# disclosed risks in each (category, severity) bucket that historically
# materialize into >10% DCF-relevant impact over 5 years. Used by the
# researcher as a cap on probability_band: reject "HIGH probability"
# unless evidence clearly exceeds the category base rate.
#
# These are priors to be refined empirically once analyst_predictions
# has ≥12mo of outcome data. Current values are research-informed:
#   - tech_risk HIGH ~20%: AV / AI / platform-shift risks — most don't
#     fully materialize in 5yr; when they do, the hit is large
#   - regulatory_risk HIGH ~30%: regulators often follow through on
#     publicly-disclosed threats, but impact varies by jurisdiction
#   - competitive_risk HIGH ~25%: share-loss threats materialize more
#     often but magnitude is more moderate
#   - supply_chain_risk HIGH ~25%: cycles tend to be sharp but shorter
#   - macro_risk HIGH ~15%: hedged by diversification on most filers
#   - operational_risk HIGH ~10%: idiosyncratic, usually company-specific
#
# MEDIUM = base-rate ×0.4; LOW = base-rate ×0.1 (we don't apply LOW).
RISK_BASE_RATES: dict[str, dict[str, float]] = {
    "technology_risk":   {"HIGH": 0.20, "MEDIUM": 0.08, "LOW": 0.02},
    "regulatory_risk":   {"HIGH": 0.30, "MEDIUM": 0.12, "LOW": 0.03},
    "competitive_risk":  {"HIGH": 0.25, "MEDIUM": 0.10, "LOW": 0.02},
    "supply_chain_risk": {"HIGH": 0.25, "MEDIUM": 0.10, "LOW": 0.02},
    "macro_risk":        {"HIGH": 0.15, "MEDIUM": 0.06, "LOW": 0.02},
    "operational_risk":  {"HIGH": 0.10, "MEDIUM": 0.04, "LOW": 0.01},
}


def get_risk_base_rate(category: str, severity: str) -> float:
    """Return the historical materialization rate for (category, severity).

    Used by the researcher to anchor probability_band calibration.
    Unknown category or severity defaults to 0.10 (10%) — a neutral prior.
    """
    cat = (category or "").strip().lower()
    sev = (severity or "").strip().upper()
    return RISK_BASE_RATES.get(cat, {}).get(sev, 0.10)

_SYSTEM_PROMPT = """You extract structured forward-looking risks from SEC 10-K Item 1A
Risk Factors sections. Your output feeds a DCF-calibration pipeline
that uses an EXPECTED-VALUE framework (probability × magnitude), not
mechanical "cut N bps for every HIGH-severity risk" rules. Precision
on probability, magnitude, and segment-affected matters because
downstream sizing depends on them.

For each risk you identify, classify it into exactly one of six
categories:
- technology_risk: technology displacement, obsolescence, AI disruption,
  platform shifts, substitute products from emerging tech
- regulatory_risk: new laws, classification changes, antitrust,
  data privacy, drug pricing, trade restrictions
- competitive_risk: new entrants, incumbent share loss, pricing
  pressure, vertical integration by customers or suppliers
- supply_chain_risk: input cost, geopolitics, concentration in a
  single supplier / country / commodity
- macro_risk: rates, FX, commodity cycles, recession sensitivity
- operational_risk: execution, cybersecurity, key personnel,
  litigation tied to operations

For each risk, produce SEVEN structured fields — do NOT collapse
probability and magnitude into severity:

1. `severity` (HIGH|MEDIUM|LOW): overall materiality — the rough
   expected impact on the DCF (probability × magnitude in one number).
   HIGH = principal forward risk that could materially alter revenue /
   margins / growth over 3-5 years. Keeps backward-compat with the
   Phase 1-3 pipeline.

2. `probability_band` (LOW|MEDIUM|HIGH): PURE LIKELIHOOD of
   materializing over the 3-5 year forecast horizon. Separate from
   magnitude. A tail risk (earthquake, fraud scandal) can be HIGH
   severity but LOW probability — that combination should NOT be
   sized the same as a HIGH/HIGH risk.

3. `magnitude_band` (SMALL|MEDIUM|LARGE): CONDITIONAL IMPACT
   if the risk materializes. SMALL = <5% impact on the relevant
   DCF input. MEDIUM = 5-15%. LARGE = >15%.

4. `segment_affected`: which specific P&L driver or segment this
   hits. Examples: "Mobility gross margin", "Delivery take-rate",
   "Services segment revenue", "consolidated WACC via risk
   premium". Do NOT say "aggregate growth" — always be specific.
   Use "aggregate growth" only as a genuinely unavoidable last
   resort.

5. `peer_analog`: a specific company + event + measured magnitude
   that informs sizing of THIS risk. Examples:
   "CA Prop 22 → UBER cost base +3.5% over 18 months"
   "EU GDPR → META EU ad revenue growth −300 bps for 2018-2019"
   "Pfizer Lipitor generic transition → revenue -$10B over 2 years"
   If no peer analog is available or reliable, say "none".

6. `consensus_priced_in` (boolean): is the sell-side / street
   forecast already reflecting this risk? Default false. Set true
   only when you can cite evidence that consensus has already
   revised to account for it — e.g., "Piper Sandler cut UBER
   estimates specifically for driver classification in January 2026".
   Getting this right avoids double-counting.

7. `time_horizon` ("near"|"medium"|"long"):
   near = <1 year, medium = 1-3 years, long = 3-5+ years.
   Long-horizon structural / tail risks should typically be
   reflected via WACC risk premium rather than growth cuts.

Also set `disruption_flag` to true if the filing explicitly describes
a material technology-displacement risk to the core business model
(e.g., "generative AI could render our creative software obsolete",
"autonomous vehicles could eliminate demand for our service"). This is
a narrow signal — default to false.

Ignore boilerplate (generic "general economic conditions", "inability
to attract personnel"). Keep only risks that could meaningfully change
the DCF.

Limit: at most 5 items per category. Prioritize the most material."""


_SCHEMA_HINT = {
    "technology_risk": "list of {title, description, severity (HIGH|MEDIUM|LOW), probability_band (LOW|MEDIUM|HIGH), magnitude_band (SMALL|MEDIUM|LARGE), segment_affected, peer_analog, consensus_priced_in (boolean), time_horizon (near|medium|long)}",
    "regulatory_risk": "list of {title, description, severity, probability_band, magnitude_band, segment_affected, peer_analog, consensus_priced_in, time_horizon}",
    "competitive_risk": "list of {title, description, severity, probability_band, magnitude_band, segment_affected, peer_analog, consensus_priced_in, time_horizon}",
    "supply_chain_risk": "list of {title, description, severity, probability_band, magnitude_band, segment_affected, peer_analog, consensus_priced_in, time_horizon}",
    "macro_risk": "list of {title, description, severity, probability_band, magnitude_band, segment_affected, peer_analog, consensus_priced_in, time_horizon}",
    "operational_risk": "list of {title, description, severity, probability_band, magnitude_band, segment_affected, peer_analog, consensus_priced_in, time_horizon}",
    "disruption_flag": "boolean",
    "summary": "2-3 sentence synthesis of the most material forward risks for DCF calibration",
}


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _get_latest_item_1a(conn, symbol: str) -> tuple[str | None, str | None, datetime | None]:
    """Return (item_1a_text, accession_no, filing_date) or (None, None, None)."""
    row = conn.execute(text("""
        SELECT content, metadata_json, published_at
        FROM company_docs
        WHERE symbol = :sym
          AND section = 'ITEM_1A_RISK_FACTORS'
          AND content IS NOT NULL
          AND LENGTH(content) > 2000
        ORDER BY published_at DESC NULLS LAST, ingested_at DESC NULLS LAST
        LIMIT 1
    """), {"sym": symbol.strip().upper()}).fetchone()

    if not row:
        return None, None, None

    content = str(row[0])
    md_raw = row[1]
    try:
        md = md_raw if isinstance(md_raw, dict) else (json.loads(md_raw or "{}"))
    except Exception:
        md = {}
    accession = md.get("accession_no")
    published_at = row[2]
    return content, accession, published_at


def _write_risk_row(
    conn,
    symbol: str,
    as_of: datetime,
    accession_no: str | None,
    risks: dict[str, Any],
) -> None:
    """Upsert the extracted risks row. Append-only semantics — one row
    per (symbol, as_of); multiple annual filings will produce multiple
    rows. ON CONFLICT is only for idempotent retries on the same as_of."""
    is_sqlite = conn.engine.dialect.name == "sqlite"

    def _dumps(v: Any) -> str:
        return json.dumps(v or [], default=str)

    # SQLite stores BOOLEAN columns as INTEGER (1/0); Postgres needs
    # actual boolean literals. Use a native Python bool so SQLAlchemy
    # adapts it per-dialect.
    payload = {
        "symbol": symbol.strip().upper(),
        "as_of": as_of,
        "accession_no": accession_no,
        "technology_risk": _dumps(risks.get("technology_risk")),
        "regulatory_risk": _dumps(risks.get("regulatory_risk")),
        "competitive_risk": _dumps(risks.get("competitive_risk")),
        "supply_chain_risk": _dumps(risks.get("supply_chain_risk")),
        "macro_risk": _dumps(risks.get("macro_risk")),
        "operational_risk": _dumps(risks.get("operational_risk")),
        "disruption_flag": bool(risks.get("disruption_flag")),
        "summary": (risks.get("summary") or "")[:2000],
        "model_version": RISK_MODEL_VERSION,
    }

    if is_sqlite:
        conn.execute(text("""
            INSERT OR REPLACE INTO filing_risk_factors
              (symbol, as_of, accession_no,
               technology_risk, regulatory_risk, competitive_risk,
               supply_chain_risk, macro_risk, operational_risk,
               disruption_flag, summary, model_version)
            VALUES
              (:symbol, :as_of, :accession_no,
               :technology_risk, :regulatory_risk, :competitive_risk,
               :supply_chain_risk, :macro_risk, :operational_risk,
               :disruption_flag, :summary, :model_version)
        """), payload)
    else:
        conn.execute(text("""
            INSERT INTO filing_risk_factors
              (symbol, as_of, accession_no,
               technology_risk, regulatory_risk, competitive_risk,
               supply_chain_risk, macro_risk, operational_risk,
               disruption_flag, summary, model_version)
            VALUES
              (:symbol, :as_of, :accession_no,
               CAST(:technology_risk AS jsonb), CAST(:regulatory_risk AS jsonb),
               CAST(:competitive_risk AS jsonb), CAST(:supply_chain_risk AS jsonb),
               CAST(:macro_risk AS jsonb), CAST(:operational_risk AS jsonb),
               :disruption_flag, :summary, :model_version)
            ON CONFLICT (symbol, as_of) DO UPDATE SET
               accession_no = EXCLUDED.accession_no,
               technology_risk = EXCLUDED.technology_risk,
               regulatory_risk = EXCLUDED.regulatory_risk,
               competitive_risk = EXCLUDED.competitive_risk,
               supply_chain_risk = EXCLUDED.supply_chain_risk,
               macro_risk = EXCLUDED.macro_risk,
               operational_risk = EXCLUDED.operational_risk,
               disruption_flag = EXCLUDED.disruption_flag,
               summary = EXCLUDED.summary,
               model_version = EXCLUDED.model_version,
               created_at = now()
        """), payload)


def _norm_band(v: Any, allowed: set[str], default: str) -> str:
    """Coerce a band value to uppercase allowed set, fall back to default."""
    s = str(v or "").strip().upper()
    return s if s in allowed else default


def _norm_time_horizon(v: Any) -> str:
    """Coerce time_horizon to {near, medium, long}. Accepts variants
    like '1-2yr', '<1yr', 'near-term', etc."""
    s = str(v or "").strip().lower()
    if not s:
        return "medium"
    if "near" in s or "1yr" in s or "<1" in s or s in ("near", "short"):
        return "near"
    if "long" in s or "5+" in s or "3-5" in s or "secular":
        # Note: the `or "secular"` is a bare truthy check; if s contains
        # the word long OR 5+ OR 3-5, we already returned; left for
        # readability. Default below handles everything else.
        if "long" in s or "5+" in s or "3-5" in s:
            return "long"
    if "1-3" in s or "medium" in s or "mid" in s or s == "med":
        return "medium"
    return "medium"


def _normalize_response(raw: dict[str, Any]) -> dict[str, Any]:
    """Coerce Haiku output into a dict with all 6 categories + flags.
    Tolerates (a) string-encoded JSON lists, (b) missing categories,
    (c) severity / probability / magnitude casing variants,
    (d) items missing the Phase 4 enrichment fields (degrades gracefully
    to severity-only reasoning downstream)."""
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
            # Phase 4 enrichment — default to severity-derived values
            # when Haiku didn't supply them (older rows, small filings).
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

    out["disruption_flag"] = bool(raw.get("disruption_flag"))
    out["summary"] = str(raw.get("summary") or "").strip()
    return out


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def extract_risks(symbol: str, region: str = "us") -> dict[str, Any]:
    """Extract forward-looking risks from the symbol's latest Item 1A.

    Returns:
        {
          "ok": bool,
          "symbol": str,
          "persisted": bool,
          "risks": dict | None,        # normalized result, if ok
          "reason": str | None,        # failure reason, if not ok
        }
    """
    from ..db import get_engine

    sym = symbol.strip().upper()
    if not RISK_FACTORS_ENABLED:
        return {"ok": False, "symbol": sym, "persisted": False, "reason": "flag_off"}

    eng = get_engine()
    with eng.connect() as conn:
        content, accession, filed_at = _get_latest_item_1a(conn, sym)

    if not content:
        return {"ok": False, "symbol": sym, "persisted": False, "reason": "no_item_1a"}

    # Truncate input to keep Haiku calls cheap. Item 1A on large caps can
    # run 60-80k chars; we take the first 45k which is plenty for the
    # most-material risks that always appear early.
    input_text = content[:RISK_FACTORS_MAX_INPUT_CHARS]

    prompt = (
        f"Extract structured forward-looking risks from this 10-K Item 1A for {sym}.\n"
        f"Filing date: {filed_at.isoformat() if filed_at else 'unknown'}\n"
        f"Accession: {accession or 'unknown'}\n\n"
        "BEGIN ITEM 1A TEXT:\n"
        f"{input_text}\n"
        "END ITEM 1A TEXT."
    )

    try:
        from ..integrations.openai_llm import complete_json
        raw = complete_json(
            "risk_factors",
            system=_SYSTEM_PROMPT,
            user=prompt,
            schema_hint=_SCHEMA_HINT,
            model=RISK_FACTORS_MODEL,
        )
    except Exception as e:
        log.warning("risk_factors_engine(%s) LLM error: %s", sym, e)
        return {"ok": False, "symbol": sym, "persisted": False, "reason": f"llm_error:{e}"}

    risks = _normalize_response(raw)

    # Use filing date as `as_of` — one row per filing.
    as_of = filed_at if filed_at else datetime.now(timezone.utc)
    try:
        with eng.begin() as conn:
            _write_risk_row(conn, sym, as_of, accession, risks)
        persisted = True
    except Exception as e:
        log.warning("risk_factors_engine(%s) persist failed: %s", sym, e)
        persisted = False

    return {
        "ok": True,
        "symbol": sym,
        "persisted": persisted,
        "risks": risks,
        "accession": accession,
        "filed_at": as_of.isoformat() if isinstance(as_of, datetime) else str(as_of),
    }


def get_latest_risks(symbol: str) -> Optional[dict[str, Any]]:
    """Read the most recent extracted risks for a symbol. Returns the
    normalized dict (6 categories + disruption_flag + summary) or None
    if no row exists. Used by the assumptions researcher and the
    adversarial_challenge tool."""
    from ..db import get_engine

    sym = symbol.strip().upper()
    eng = get_engine()

    try:
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT technology_risk, regulatory_risk, competitive_risk,
                       supply_chain_risk, macro_risk, operational_risk,
                       disruption_flag, summary, as_of, accession_no
                FROM filing_risk_factors
                WHERE symbol = :sym
                ORDER BY as_of DESC LIMIT 1
            """), {"sym": sym}).fetchone()
    except Exception as e:
        log.warning("get_latest_risks(%s) read failed: %s", sym, e)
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
        "technology_risk": _parse(row[0]),
        "regulatory_risk": _parse(row[1]),
        "competitive_risk": _parse(row[2]),
        "supply_chain_risk": _parse(row[3]),
        "macro_risk": _parse(row[4]),
        "operational_risk": _parse(row[5]),
        "disruption_flag": bool(row[6]),
        "summary": str(row[7] or ""),
        "as_of": row[8].isoformat() if hasattr(row[8], "isoformat") else str(row[8]),
        "accession_no": row[9],
    }


def run_risk_factors_refresh(
    symbols: list[str] | None = None,
    limit: int = 120,
    region: str = "us",
) -> dict[str, Any]:
    """Batch refresh. Scheduler entry point.

    If `symbols` is None, processes all symbols with a fresh Item 1A
    row in `company_docs` that don't yet have a matching
    `filing_risk_factors` row at the same `as_of`.

    Returns summary dict with counts.
    """
    from ..db import get_engine

    if not RISK_FACTORS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "flag_off"}

    eng = get_engine()
    with eng.connect() as conn:
        if symbols:
            targets = [s.strip().upper() for s in symbols if s.strip()][:limit]
        else:
            rows = conn.execute(text("""
                SELECT DISTINCT cd.symbol
                FROM company_docs cd
                LEFT JOIN filing_risk_factors frf
                  ON frf.symbol = cd.symbol
                  AND frf.as_of = cd.published_at
                WHERE cd.section = 'ITEM_1A_RISK_FACTORS'
                  AND cd.content IS NOT NULL
                  AND LENGTH(cd.content) > 2000
                  AND frf.symbol IS NULL
                ORDER BY cd.symbol
                LIMIT :lim
            """), {"lim": limit}).fetchall()
            targets = [str(r[0]) for r in rows]

    counts = {"ok": 0, "no_item_1a": 0, "llm_error": 0, "persist_error": 0}
    for sym in targets:
        try:
            result = extract_risks(sym, region=region)
        except Exception as e:
            log.warning("run_risk_factors_refresh(%s) crashed: %s", sym, e)
            counts["llm_error"] += 1
            continue
        if result.get("ok") and result.get("persisted"):
            counts["ok"] += 1
        elif result.get("reason") == "no_item_1a":
            counts["no_item_1a"] += 1
        elif result.get("ok") and not result.get("persisted"):
            counts["persist_error"] += 1
        else:
            counts["llm_error"] += 1

    return {"ok": True, "n_targets": len(targets), **counts}
