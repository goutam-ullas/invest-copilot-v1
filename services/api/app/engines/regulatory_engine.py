from __future__ import annotations

"""
Regulatory / government engine (Phase 3 — INDEPENDENT mosaic data).

Pulls hard, external, non-company evidence — FDA actions, federal contract
awards, patent grants — sector-routed, deterministic (no LLM), cached in
`regulatory_signals` by a weekly job. The Lead Analyst reads the cached row;
no per-analysis external call.

Default OFF (REGULATORY_ENGINE_ENABLED) until coverage/quality is validated.
All entry points return {"ok": bool} / dict | None and never raise.
"""

import json
import logging
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

REGULATORY_ENGINE_ENABLED = os.getenv("REGULATORY_ENGINE_ENABLED", "0").lower() in ("1", "true", "yes")

# GICS-ish sector → relevant sources.
_FDA_SECTORS = ("health", "pharma", "biotech", "medical", "life science", "drug")
_GOV_SECTORS = ("industrial", "defense", "aerospace", "technology", "information technology", "it ", "health")


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def compute_regulatory_signal(symbol: str, company_name: str | None, sector: str | None) -> dict | None:
    """Core: resolve entity, route by sector, query gov sources, build a signal
    dict. No DB write. Returns None when nothing usable resolved/returned."""
    from .entity_resolution import resolve
    ent = resolve(symbol, company_name=company_name)
    if not ent:
        return None
    sec = (sector or "").lower()
    out: dict[str, Any] = {"symbol": symbol, "sources": []}

    if any(k in sec for k in _FDA_SECTORS):
        try:
            from ..integrations.gov_data import fetch_fda_drug_signals
            fda = fetch_fda_drug_signals(ent.get("fda_sponsor_names") or [])
            if fda:
                out["fda_approvals_12mo"] = fda.get("fda_approvals_total")
                out["fda_recall_count"] = fda.get("fda_recall_count_12mo")
                out["sources"].append("openfda")
        except Exception as e:
            log.debug("regulatory FDA(%s) failed: %s", symbol, e)

    if any(k in sec for k in _GOV_SECTORS):
        try:
            from ..integrations.gov_data import fetch_usaspending_awards
            gov = fetch_usaspending_awards(ent.get("usaspending_recipient") or "")
            if gov:
                out["gov_award_usd_12mo"] = gov.get("gov_award_usd_12mo")
                out["sources"].append("usaspending")
        except Exception as e:
            log.debug("regulatory USASpending(%s) failed: %s", symbol, e)

    # USPTO is broad-applicable but best-effort (key-gated).
    try:
        from ..integrations.gov_data import fetch_uspto_patents
        pat = fetch_uspto_patents(ent.get("uspto_assignee") or "")
        if pat:
            out["patent_grants_12mo"] = pat.get("patent_grants_12mo")
            out["sources"].append("uspto")
    except Exception as e:
        log.debug("regulatory USPTO(%s) failed: %s", symbol, e)

    if not out["sources"]:
        return None
    out["note"] = _note(out)
    return out


def _note(s: dict) -> str:
    bits: list[str] = []
    rc = s.get("fda_recall_count")
    if rc:
        bits.append(f"{rc} FDA recall(s) in 12mo")
    ap = s.get("fda_approvals_12mo")
    if ap is not None:
        bits.append(f"{ap} FDA approvals on file")
    gov = s.get("gov_award_usd_12mo")
    if gov:
        bits.append(f"${gov:,.0f} federal awards (12mo)")
    pg = s.get("patent_grants_12mo")
    if pg is not None:
        bits.append(f"{pg} patents granted (12mo)")
    return "; ".join(bits) if bits else "no material regulatory signal"


def run_regulatory_engine(profiles: list[dict], region: str = "us") -> dict:
    """Batch refresh. `profiles`: list of {symbol, company_name, sector}.
    Persists each non-None signal to regulatory_signals."""
    if not REGULATORY_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    written = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for p in profiles or []:
                sym = (p.get("symbol") or "").strip().upper()
                if not sym:
                    continue
                sig = compute_regulatory_signal(sym, p.get("company_name"), p.get("sector"))
                if not sig:
                    continue
                conn.execute(text("""
                    INSERT INTO regulatory_signals
                      (symbol, region, fda_approvals_12mo, fda_recall_count,
                       gov_award_usd_12mo, gov_award_yoy, patent_grants_12mo,
                       patent_yoy, note, sources, run_ts)
                    VALUES (:s, :r, :fa, :fr, :ga, :gy, :pg, :py, :note, :src, :ts)
                """), {
                    "s": sym, "r": region,
                    "fa": sig.get("fda_approvals_12mo"),
                    "fr": sig.get("fda_recall_count"),
                    "ga": sig.get("gov_award_usd_12mo"),
                    "gy": sig.get("gov_award_yoy"),
                    "pg": sig.get("patent_grants_12mo"),
                    "py": sig.get("patent_yoy"),
                    "note": sig.get("note"),
                    "src": json.dumps(sig.get("sources") or []),
                    "ts": _now_iso(),
                })
                written += 1
            conn.commit()
        return {"ok": True, "written": written}
    except Exception as e:
        log.exception("run_regulatory_engine failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_regulatory_signal(symbol: str, region: str = "us") -> dict | None:
    """Read the latest cached regulatory signal for the briefing. None-safe."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT * FROM regulatory_signals WHERE symbol = :s AND region = :r "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol.upper(), "r": region}).fetchone()
        if not row:
            return None
        m = dict(row._mapping)
        return {
            "fda_approvals_12mo": m.get("fda_approvals_12mo"),
            "fda_recall_count": m.get("fda_recall_count"),
            "gov_award_usd_12mo": m.get("gov_award_usd_12mo"),
            "patent_grants_12mo": m.get("patent_grants_12mo"),
            "note": m.get("note"),
        }
    except Exception as e:
        log.warning("fetch_regulatory_signal(%s) failed: %s", symbol, e)
        return None
