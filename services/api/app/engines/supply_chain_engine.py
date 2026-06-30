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
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# ── Post-extraction noise filters ──────────────────────────────────────────
# The Haiku extraction is faithful but noisy: it surfaces the company's own
# acquired subsidiaries, competitors, financial investors, and bare category
# labels alongside real customers/suppliers. These deterministic filters run
# after extraction (prompt rules alone didn't reliably catch them).

# Corporate suffixes / qualifiers stripped when normalizing a counterparty name
# so "Coca-Cola HBC AG (CCHBC)" and "Coca-Cola HBC AG" collapse to one entity.
_CORP_SUFFIXES = frozenset({
    "inc", "incorporated", "corp", "corporation", "co", "company", "plc", "ltd",
    "limited", "llc", "lp", "llp", "holdings", "holding", "group", "ag", "sa",
    "nv", "se", "ab", "as", "oyj", "kk", "pte", "gmbh", "the",
})

# Investors / financial sponsors — never operational customers or suppliers.
_INVESTOR_NAMES = frozenset({
    "kkr", "blackstone", "apollo", "carlyle", "vista equity", "thoma bravo",
    "silver lake", "tpg", "warburg pincus", "bain capital", "advent",
    "general atlantic", "blackrock", "vanguard", "state street", "softbank",
    "sequoia", "andreessen horowitz", "tiger global", "elliott management",
    "icahn", "berkshire hathaway", "hellman friedman", "permira", "cvc capital",
})

# Markers the model itself attaches to non-current / internal entities.
_OWN_ENTITY_MARKERS = (
    "acquired", "former", "formerly", "discontinued", "wholly owned",
    "wholly-owned", "subsidiary", "predecessor", "merged", "spun off", "spun-off",
)

# Bare category labels with no named entity — keep ONLY when a concentration or
# revenue percentage is disclosed for the group (e.g. AVGO "distributors 42%").
_GENERIC_LABELS = frozenset({
    "customers", "suppliers", "vendors", "partners", "distributors", "resellers",
    "channel partners", "end customers", "enterprise customers", "third parties",
    "third party", "hyperscalers", "oems", "original equipment manufacturers",
    "cloud service providers", "csps", "system integrators", "service providers",
    "contract manufacturers", "third-party manufacturers", "manufacturing vendors",
    "foundry partners", "carriers", "cellular network carriers", "ai model makers",
    "government", "government entities", "retailers", "wholesalers",
})

# Vagueness markers the model attaches to non-entities ("All major cloud service
# providers", "Hyperscalers (generic category…)") — descriptive, not a named
# counterparty. Only applied when there's no concentration % and no resolved ticker.
_VAGUE_MARKERS = (
    "generic category", "various ", "all major", "a number of", "a limited number",
    "certain ", "multiple ", "unspecified", "wide range", "range of", "several ",
)


def _norm_cp_name(name: str | None) -> str:
    """Lowercase, drop parentheticals + punctuation + corporate suffixes,
    collapse whitespace — so near-duplicate counterparty names merge."""
    s = (name or "").lower()
    s = re.sub(r"\([^)]*\)", " ", s)           # drop "(CCHBC)", "(acquired 2020)"
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    toks = [t for t in s.split() if t and t not in _CORP_SUFFIXES]
    return " ".join(toks).strip()

SUPPLY_CHAIN_ENABLED = os.getenv("SUPPLY_CHAIN_ENABLED", "0").lower() in ("1", "true", "yes")
# Extraction model. The eval (scripts/supply_chain_eval.py) A/B'd Haiku vs
# Sonnet-4.6: recall tied (86%) and both leaked the same residual noise, so the
# Sonnet extract gave NO quality win at ~12x the cost. Value came from the
# SEPARATE verifier pass below, not the extract tier — so extract stays on cheap
# Haiku (higher recall-volume) and the precision lever is SUPPLY_CHAIN_VERIFY.
SUPPLY_CHAIN_MODEL = os.getenv("SUPPLY_CHAIN_MODEL", "claude-haiku-4-5")
# Phase 2 — semantic verifier pass. The eval showed a model-tier swap alone does
# NOT cut the residual noise (private competitors, descriptive generics leak on
# both Haiku and Sonnet); those need a SEMANTIC adjudication the deterministic
# filter can't do. A second LLM pass judges each surviving candidate. Additive,
# flag-gated, fail-open. Cost-optimal pairing per the eval = cheap extract +
# Sonnet verify.
SUPPLY_CHAIN_VERIFY = os.getenv("SUPPLY_CHAIN_VERIFY", "0").lower() in ("1", "true", "yes")
SUPPLY_CHAIN_VERIFY_MODEL = os.getenv("SUPPLY_CHAIN_VERIFY_MODEL", "claude-sonnet-4-6")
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
        from ..integrations.openai_llm import complete_json
        raw = complete_json(
            "supply_chain",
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

    # Deterministic noise cleanup: drop own/acquired entities, investors,
    # competitors (peer-set), and bare category labels; dedup near-dupes.
    counterparties = _filter_counterparties(eng, sym, counterparties)

    # Phase 2 — semantic verifier pass (flag-gated) for the residual noise the
    # deterministic filter can't judge (private competitors, descriptive generics).
    if SUPPLY_CHAIN_VERIFY:
        counterparties = _verify_counterparties(sym, counterparties)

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
    # Clamp at 100%: the extractor often surfaces overlapping/hierarchical
    # disclosures (e.g. "U.S. Government" AND "Department of Defense"), so a naive
    # sum can exceed 100% — impossible as a share of revenue, and it would render
    # a nonsensical "top customers ≈ 163% of sales" verdict.
    top3_pct = min(100.0, sum(customer_pcts[:3]))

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


def _filter_counterparties(eng, symbol: str, counterparties: list[dict]) -> list[dict]:
    """Deterministic noise cleanup over the LLM extraction. Never raises.

      - drop the issuer's own / acquired / former / discontinued entities
      - drop investors / financial sponsors (never operational counterparties)
      - drop bare category labels UNLESS a concentration/revenue % is disclosed
      - drop likely competitors (resolved to a symbol in the issuer's peer set)
      - dedup near-duplicate names (keep highest confidence, merge percentages)
    """
    if not counterparties:
        return []
    try:
        issuer_norm = ""
        peers: set[str] = set()
        try:
            with eng.connect() as conn:
                row = conn.execute(text(
                    "SELECT company_name FROM company_profiles WHERE symbol = :s LIMIT 1"
                ), {"s": symbol}).fetchone()
            if row and row[0]:
                issuer_norm = _norm_cp_name(row[0])
        except Exception:
            pass
        try:
            from .comps_engine import fetch_comps
            comps = fetch_comps(symbol) or {}
            peers = {str(p).upper() for p in (comps.get("peer_symbols") or [])}
        except Exception:
            peers = set()

        kept: list[dict] = []
        for cp in counterparties:
            name = cp.get("counterparty_name") or ""
            norm = _norm_cp_name(name)
            if not norm:
                continue
            low = name.lower()
            has_pct = cp.get("concentration_pct") is not None or cp.get("revenue_pct") is not None
            if any(m in low for m in _OWN_ENTITY_MARKERS):
                continue
            if issuer_norm and norm == issuer_norm:
                continue
            if any(inv in norm for inv in _INVESTOR_NAMES):
                continue
            sym2 = (cp.get("counterparty_symbol") or "").upper()
            # Bare / vague category label with no concentration % and no resolved
            # ticker: drop. Catches exact labels, multi-word label-as-substring
            # ("all major cloud service providers"), and vagueness markers.
            if not has_pct and not sym2 and (
                norm in _GENERIC_LABELS
                or any(g in norm for g in _GENERIC_LABELS if " " in g)
                or any(v in low for v in _VAGUE_MARKERS)
            ):
                continue
            if sym2 and sym2 != symbol.upper() and sym2 in peers:
                continue  # a peer named as customer/supplier is usually a competitor
            kept.append(cp)

        # Dedup by (normalized name, relation_type): keep the highest-confidence
        # row, merging in any percentage/peer_analog its dropped twin carried.
        merged: dict[tuple, dict] = {}
        for cp in kept:
            key = (_norm_cp_name(cp.get("counterparty_name")), cp.get("relation_type"))
            cur = merged.get(key)
            if cur is None:
                merged[key] = dict(cp)
                continue
            keep, drop = (cp, cur) if (cp.get("confidence") or 0) > (cur.get("confidence") or 0) else (cur, cp)
            keep = dict(keep)
            for f in ("concentration_pct", "revenue_pct", "peer_analog"):
                if keep.get(f) is None and drop.get(f) is not None:
                    keep[f] = drop[f]
            merged[key] = keep
        return list(merged.values())
    except Exception as e:
        log.warning("supply_chain filter(%s) failed: %s", symbol, e)
        return counterparties


_VERIFY_SYSTEM = """\
You are auditing a list of counterparties an extractor pulled from {symbol}'s SEC filing.
For EACH item, decide whether it is a genuine, current, EXTERNAL, specifically-NAMED
customer or supplier of {symbol}.

Set keep=false (reject) if the item is ANY of:
- a competitor or peer of {symbol} (not a customer/supplier)
- {symbol}'s own subsidiary, brand, or an acquired/former/discontinued entity
- an investor, shareholder, lender, or financial sponsor (e.g. a PE/VC firm)
- a generic category or descriptor rather than a specific named company
  ("hyperscalers", "cloud service providers", "OEMs", "enterprise customers",
  "major customers") — UNLESS a specific concentration/revenue percentage is
  disclosed for that group, in which case keep it and record the percentage
- vague / not actually identifiable as a real entity

Set keep=true only for real, named, current external customers/suppliers (or a
category that carries a disclosed concentration %). Return a verdict for every
input item, preserving its exact name.
"""

_VERIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "keep": {"type": "boolean"},
                    "reason": {"type": "string"},
                    "concentration_pct": {"type": ["number", "null"]},
                },
                "required": ["name", "keep"],
            },
        },
    },
    "required": ["verdicts"],
}


def _verify_counterparties(symbol: str, counterparties: list[dict]) -> list[dict]:
    """Phase-2 semantic verifier: a second LLM pass that drops competitors /
    own-or-acquired entities / investors / generic descriptors the deterministic
    filter can't judge. Fail-open (returns input unchanged on any error) — the
    deterministic filter already ran, so a verifier failure never loses recall.
    """
    if not counterparties:
        return counterparties
    try:
        listing = "\n".join(
            f"{i}. {c.get('counterparty_name')} ({c.get('relation_type')})"
            for i, c in enumerate(counterparties)
        )
        from ..integrations.openai_llm import complete_json
        raw = complete_json(
            "supply_chain_verify",
            system=_VERIFY_SYSTEM.format(symbol=symbol),
            user=f"Counterparties extracted for {symbol}:\n{listing}\n\nReturn a keep/reject verdict for each.",
            schema_hint=_VERIFY_SCHEMA,
            model=SUPPLY_CHAIN_VERIFY_MODEL,
        )
        verdicts = raw.get("verdicts") if isinstance(raw, dict) else None
        if not isinstance(verdicts, list) or not verdicts:
            return counterparties  # fail-open
        # Map verdicts back to candidates by normalized name; default keep=True
        # for any candidate the verifier omitted (don't silently drop on a
        # partial response).
        drop: set[str] = set()
        pct: dict[str, float] = {}
        for v in verdicts:
            if not isinstance(v, dict):
                continue
            nm = _norm_cp_name(v.get("name"))
            if not nm:
                continue
            if v.get("keep") is False:
                drop.add(nm)
            if v.get("concentration_pct") is not None:
                pct[nm] = v["concentration_pct"]
        out = []
        for c in counterparties:
            nm = _norm_cp_name(c.get("counterparty_name"))
            if nm in drop:
                continue
            if c.get("concentration_pct") is None and nm in pct:
                c = {**c, "concentration_pct": pct[nm]}
            out.append(c)
        return out
    except Exception as e:
        log.warning("supply_chain verify(%s) failed: %s", symbol, e)
        return counterparties  # fail-open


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
