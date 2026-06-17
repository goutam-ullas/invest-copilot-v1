"""Supply-chain / customer-concentration extraction engine.

Reads Item 1 (Business) and Item 7 (MD&A) from 10-K/10-Q filings in
`company_docs`, sends to Haiku for structured extraction of per-counterparty
relationships (customers and suppliers), and persists to `supply_chain_edges`.

Ships behind SUPPLY_CHAIN_ENABLED=0 — validate accuracy on ~20 names before UI exposure.

Mirrors the extraction pattern from risk_factors_engine.py.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

SUPPLY_CHAIN_ENABLED = os.getenv("SUPPLY_CHAIN_ENABLED", "0").lower() in ("1", "true", "yes")
SUPPLY_CHAIN_MODEL = os.getenv("SUPPLY_CHAIN_MODEL", "claude-haiku-4-5")
SUPPLY_CHAIN_MAX_INPUT_CHARS = int(os.getenv("SUPPLY_CHAIN_MAX_INPUT_CHARS", "80000"))
SUPPLY_CHAIN_MIN_CONFIDENCE = float(os.getenv("SUPPLY_CHAIN_MIN_CONFIDENCE", "0.6"))

MODEL_VERSION = "supply_v1"

_SYSTEM_PROMPT = """\
You are a financial analyst extracting customer and supplier relationships from SEC filings.

For each counterparty mentioned, extract:
- counterparty_name: the company or entity name
- relation_type: "customer" or "supplier"
- concentration_pct: percentage of revenue (for customers) or COGS/inputs (for suppliers) if disclosed
- revenue_pct: percentage of total revenue attributable to this customer (if different from concentration_pct)
- peer_analog: a comparable precedent if the filing mentions one
- confidence: your confidence in this extraction (0.0 to 1.0)

Rules:
- Only extract counterparties explicitly named or clearly identifiable in the filing text
- Do NOT invent or guess counterparties not mentioned in the text
- If a percentage is stated as "approximately" or "roughly", still include it
- Government entities (US government, DoD, etc.) count as customers
- For suppliers, focus on single-source or critical dependencies
- Omit boilerplate risk-factor language that names hypothetical counterparties
- Do NOT include the company's OWN subsidiaries, acquired or former entities,
  its COMPETITORS, or its investors / shareholders / lenders (e.g. private-equity
  firms) — none of these are customers or suppliers
- Skip generic category labels ("hyperscalers", "OEMs", "cloud service providers",
  "distributors") UNLESS a specific concentration or revenue percentage is
  disclosed for that group — in that case keep it and record the percentage

Return JSON: {"counterparties": [...]}
"""

_SCHEMA_HINT = {
    "type": "object",
    "properties": {
        "counterparties": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "counterparty_name": {"type": "string"},
                    "relation_type": {"type": "string", "enum": ["customer", "supplier"]},
                    "concentration_pct": {"type": ["number", "null"]},
                    "revenue_pct": {"type": ["number", "null"]},
                    "peer_analog": {"type": ["string", "null"]},
                    "confidence": {"type": "number"},
                },
                "required": ["counterparty_name", "relation_type", "confidence"],
            },
        },
    },
    "required": ["counterparties"],
}


def run_supply_chain_refresh(
    symbols: list[str] | None = None,
    limit: int = 50,
    region: str = "us",
) -> dict:
    """Batch entry point. Extract supply-chain edges for given symbols."""
    if not SUPPLY_CHAIN_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        eng = get_engine()
        if symbols is None:
            from .coverage_manager import get_all_active_coverage_symbols
            symbols = get_all_active_coverage_symbols(region=region)[:limit]

        extracted = 0
        errors = 0
        for sym in symbols[:limit]:
            try:
                result = extract_supply_chain(sym, region=region)
                if result.get("ok"):
                    extracted += 1
                else:
                    errors += 1
            except Exception as e:
                log.warning("supply_chain_refresh(%s) failed: %s", sym, e)
                errors += 1

        return {"ok": True, "count": extracted, "errors": errors}
    except Exception as e:
        log.exception("run_supply_chain_refresh failed: %s", e)
        return {"ok": False, "error": str(e)}


def extract_supply_chain(symbol: str, region: str = "us") -> dict[str, Any]:
    """Extract supply-chain edges from a symbol's latest 10-K filings."""
    sym = symbol.strip().upper()
    if not SUPPLY_CHAIN_ENABLED:
        return {"ok": False, "symbol": sym, "reason": "flag_off"}

    eng = get_engine()
    with eng.connect() as conn:
        content, accession, filed_at = _get_filing_text(conn, sym)

    if not content:
        return {"ok": False, "symbol": sym, "reason": "no_filing_text"}

    input_text = content[:SUPPLY_CHAIN_MAX_INPUT_CHARS]

    prompt = (
        f"Extract customer and supplier relationships from this SEC filing for {sym}.\n"
        f"Filing date: {filed_at.isoformat() if filed_at else 'unknown'}\n"
        f"Accession: {accession or 'unknown'}\n\n"
        "BEGIN FILING TEXT:\n"
        f"{input_text}\n"
        "END FILING TEXT."
    )

    try:
        from ..integrations.openai_llm import _call_claude
        raw = _call_claude(
            system=_SYSTEM_PROMPT,
            user=prompt,
            schema_hint=_SCHEMA_HINT,
            model=SUPPLY_CHAIN_MODEL,
        )
    except Exception as e:
        log.warning("supply_chain_engine(%s) LLM error: %s", sym, e)
        return {"ok": False, "symbol": sym, "reason": f"llm_error:{e}"}

    counterparties = _normalize_response(raw)

    # Filter by confidence threshold
    counterparties = [c for c in counterparties if c.get("confidence", 0) >= SUPPLY_CHAIN_MIN_CONFIDENCE]

    # Resolve counterparty symbols against coverage universe
    _resolve_symbols(eng, counterparties)

    as_of = filed_at if filed_at else datetime.now(timezone.utc)
    try:
        with eng.begin() as conn:
            _persist_edges(conn, sym, as_of, accession, counterparties)
        persisted = True
    except Exception as e:
        log.warning("supply_chain_engine(%s) persist failed: %s", sym, e)
        persisted = False

    return {
        "ok": True,
        "symbol": sym,
        "persisted": persisted,
        "counterparty_count": len(counterparties),
        "accession": accession,
    }


def get_latest_supply_chain(symbol: str) -> list[dict] | None:
    """Read the most recent supply-chain edges for a symbol."""
    sym = symbol.strip().upper()
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT counterparty_name, counterparty_symbol, relation_type,
                       concentration_pct, revenue_pct, peer_analog, confidence, as_of
                FROM supply_chain_edges
                WHERE symbol = :sym
                  AND as_of = (SELECT MAX(as_of) FROM supply_chain_edges WHERE symbol = :sym)
                ORDER BY concentration_pct DESC NULLS LAST
            """), {"sym": sym}).fetchall()

        if not rows:
            return None

        return [
            {
                "counterparty_name": r[0],
                "counterparty_symbol": r[1],
                "relation_type": r[2],
                "concentration_pct": r[3],
                "revenue_pct": r[4],
                "peer_analog": r[5],
                "confidence": r[6],
                "as_of": r[7],
            }
            for r in rows
        ]
    except Exception as e:
        log.warning("get_latest_supply_chain(%s) failed: %s", symbol, e)
        return None


def get_concentration_summary(symbol: str) -> dict | None:
    """Aggregate supply-chain edges into a concentration risk summary."""
    edges = get_latest_supply_chain(symbol)
    if not edges:
        return None

    customers = [e for e in edges if e["relation_type"] == "customer"]
    suppliers = [e for e in edges if e["relation_type"] == "supplier"]

    customer_pcts = sorted(
        [c.get("concentration_pct") or c.get("revenue_pct") or 0 for c in customers],
        reverse=True,
    )
    top3_pct = sum(customer_pcts[:3])

    if top3_pct >= 50:
        concentration_risk = "HIGH"
    elif top3_pct >= 25:
        concentration_risk = "MEDIUM"
    else:
        concentration_risk = "LOW"

    single_source = [s for s in suppliers if (s.get("concentration_pct") or 0) >= 50]

    return {
        "top3_customer_pct": round(top3_pct, 1),
        "concentration_risk": concentration_risk,
        "top_customer_name": customers[0]["counterparty_name"] if customers else None,
        "customer_count": len(customers),
        "supplier_count": len(suppliers),
        "single_source_count": len(single_source),
    }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

# Counterparty-naming filing sections, in priority order. Item 1 Business names
# customers/suppliers/partners/bottlers/foundries outright; Item 1A Risk Factors
# carries concentration risk; Item 7 / 10-Q Item 2 MD&A back them up. The order
# also decides what survives the input-char cap (Item 1 must lead — it holds the
# names). Reading only Item 1 + Item 7 (the prior set) missed Item 1A entirely.
_FILING_SECTIONS = ("ITEM_1_BUSINESS", "ITEM_1A_RISK_FACTORS", "ITEM_7_MDA", "ITEM_2_MDA_10Q")


def _get_filing_text(conn, symbol: str) -> tuple[str | None, str | None, datetime | None]:
    """Read the counterparty-naming sections from company_docs, keeping the
    most-recent row per section (so one filing's sections aren't crowded out by
    the LIMIT) and concatenating them names-first."""
    rows = conn.execute(text("""
        SELECT content, metadata_json, published_at, section
        FROM company_docs
        WHERE symbol = :sym
          AND section IN ('ITEM_1_BUSINESS', 'ITEM_1A_RISK_FACTORS',
                          'ITEM_7_MDA', 'ITEM_2_MDA_10Q')
        ORDER BY published_at DESC
        LIMIT 12
    """), {"sym": symbol}).fetchall()

    if not rows:
        return None, None, None

    by_section: dict[str, str] = {}
    accession = None
    filed_at = None
    for r in rows:
        sec = r[3]
        if sec not in by_section and r[0]:
            by_section[sec] = r[0]
        if r[1] and not accession:
            try:
                meta = json.loads(r[1]) if isinstance(r[1], str) else r[1]
                accession = meta.get("accession_no")
            except Exception:
                pass
        if r[2] and not filed_at:
            if isinstance(r[2], str):
                try:
                    filed_at = datetime.fromisoformat(r[2].replace("Z", "+00:00"))
                except Exception:
                    pass
            elif isinstance(r[2], datetime):
                filed_at = r[2]

    parts = [by_section[s] for s in _FILING_SECTIONS if s in by_section]
    combined = "\n\n".join(parts)
    return (combined if combined.strip() else None), accession, filed_at


def _normalize_response(raw: Any) -> list[dict]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            return []
    if isinstance(raw, dict):
        if isinstance(raw.get("counterparties"), list):
            return raw["counterparties"]
        # `_call_claude` can echo the JSON-schema envelope with the data filled
        # in under properties.counterparties, i.e.
        # {"type":"object","properties":{"counterparties":[...]}} — unwrap it.
        # (This silently zeroed every extraction before the fix.)
        props = raw.get("properties")
        if isinstance(props, dict) and isinstance(props.get("counterparties"), list):
            return props["counterparties"]
    return []


def _resolve_symbols(eng, counterparties: list[dict]) -> None:
    """Try to match counterparty names to symbols in company_profiles."""
    if not counterparties:
        return
    try:
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT symbol, company_name FROM company_profiles"
            )).fetchall()
        name_to_sym = {r[1].lower(): r[0] for r in rows if r[1]}
        for cp in counterparties:
            name_lower = (cp.get("counterparty_name") or "").lower()
            if name_lower in name_to_sym:
                cp["counterparty_symbol"] = name_to_sym[name_lower]
    except Exception:
        pass


def _persist_edges(conn, symbol: str, as_of: datetime, accession: str | None, counterparties: list[dict]) -> None:
    as_of_str = as_of.isoformat() if isinstance(as_of, datetime) else str(as_of)
    for cp in counterparties:
        params = {
            "sym": symbol,
            "as_of": as_of_str,
            "acc": accession,
            "cp_name": cp.get("counterparty_name"),
            "cp_sym": cp.get("counterparty_symbol"),
            "rel": cp.get("relation_type"),
            "conc_pct": cp.get("concentration_pct"),
            "rev_pct": cp.get("revenue_pct"),
            "peer": cp.get("peer_analog"),
            "conf": cp.get("confidence"),
            "json": json.dumps(cp),
            "model": MODEL_VERSION,
        }

        if conn.engine.dialect.name == "sqlite":
            conn.execute(text("""
                INSERT OR REPLACE INTO supply_chain_edges
                  (symbol, as_of, accession_no, counterparty_name, counterparty_symbol,
                   relation_type, concentration_pct, revenue_pct, peer_analog,
                   confidence, extracted_json, model_version)
                VALUES (:sym, :as_of, :acc, :cp_name, :cp_sym, :rel, :conc_pct,
                        :rev_pct, :peer, :conf, :json, :model)
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO supply_chain_edges
                  (symbol, as_of, accession_no, counterparty_name, counterparty_symbol,
                   relation_type, concentration_pct, revenue_pct, peer_analog,
                   confidence, extracted_json, model_version)
                VALUES (:sym, :as_of, :acc, :cp_name, :cp_sym, :rel, :conc_pct,
                        :rev_pct, :peer, :conf, :json, :model)
                ON CONFLICT (symbol, as_of, counterparty_name, relation_type) DO UPDATE
                SET counterparty_symbol = :cp_sym, concentration_pct = :conc_pct,
                    revenue_pct = :rev_pct, peer_analog = :peer, confidence = :conf,
                    extracted_json = :json, model_version = :model
            """), params)
