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

_SYSTEM_PROMPT = """You extract structured forward-looking risks from SEC 10-K Item 1A
Risk Factors sections. Your output calibrates DCF assumptions and
prompts a Bear Challenger, so precision matters.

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

For each risk, assess severity:
- HIGH: named as a principal risk, or the risk could materially alter
  revenue / margins / growth over 3-5 years
- MEDIUM: plausible but indirect impact
- LOW: boilerplate or remote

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
    "technology_risk": "list of {title, description, severity (HIGH|MEDIUM|LOW)}",
    "regulatory_risk": "list of {title, description, severity}",
    "competitive_risk": "list of {title, description, severity}",
    "supply_chain_risk": "list of {title, description, severity}",
    "macro_risk": "list of {title, description, severity}",
    "operational_risk": "list of {title, description, severity}",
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


def _normalize_response(raw: dict[str, Any]) -> dict[str, Any]:
    """Coerce Haiku output into a dict with all 6 categories + flags.
    Tolerates (a) string-encoded JSON lists, (b) missing categories,
    (c) severity casing variants."""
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
        # Normalize each item: require title + description + severity.
        clean: list[dict[str, Any]] = []
        for item in val[:5]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            desc = str(item.get("description") or "").strip()
            sev = str(item.get("severity") or "MEDIUM").strip().upper()
            if sev not in {"HIGH", "MEDIUM", "LOW"}:
                sev = "MEDIUM"
            if title and desc:
                clean.append({"title": title[:200], "description": desc[:800], "severity": sev})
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
        from ..integrations.openai_llm import _call_claude
        raw = _call_claude(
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
