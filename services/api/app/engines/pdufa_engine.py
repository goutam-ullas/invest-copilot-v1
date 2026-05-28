from __future__ import annotations

"""
PDUFA calendar engine (Tier B1.c — INDEPENDENT pharma catalyst).

Pulls the PDUFA decision calendar from BioPharmCatalyst (free, scrapeable),
matches each row to the active+watching pharma cohort via sponsor-name
fuzzy match, persists rows into `pdufa_calendar` table. The Lead Analyst
reads the cached rows for the pharma briefing block; no per-analysis
external call.

Pairs with B2's `clinical_trials_engine`:
  - clinical_trials_engine = ACTIVE studies (Phase 1/2/3 in-progress)
  - pdufa_engine          = PENDING FDA decisions on already-filed NDAs/BLAs
Together they cover the binary catalyst calendar for pharma.

Default OFF (`PDUFA_ENGINE_ENABLED`) until quality is validated. All entry
points return {"ok": bool} / list / None and never raise.
"""

import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

PDUFA_ENGINE_ENABLED = os.getenv("PDUFA_ENGINE_ENABLED", "0").lower() in ("1", "true", "yes")

# Briefing look-ahead window. PDUFA dates more than 1 year out are
# usually not actionable for the LA — the agent's scenario horizon is
# typically 1-2 years.
PDUFA_BRIEFING_LOOKAHEAD_DAYS = int(os.getenv("PDUFA_BRIEFING_LOOKAHEAD_DAYS", "365"))


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_sponsor(name: str) -> str:
    """Strip common corporate suffixes + lowercase for fuzzy matching.
    PDUFA calendars use 'Pfizer' / 'Eli Lilly' / 'Bristol-Myers Squibb' —
    we strip 'Inc'/'Corp'/'Ltd'/'A/S' so the match against
    entity_resolution's `fda_sponsor_names` is robust."""
    n = (name or "").strip()
    if not n:
        return ""
    # Remove parenthetical groupings (often (NASDAQ: TICK))
    n = re.sub(r"\([^)]*\)", " ", n)
    n = re.sub(
        r"\b(Inc|Incorporated|Corp|Corporation|Ltd|Limited|Co|Company|"
        r"A/S|N\.?V\.?|S\.?A\.?|plc|Holdings?|Group|Therapeutics|"
        r"Pharmaceuticals?|Pharma|Biopharma|Sciences?|Biotech)\.?\b",
        "",
        n,
        flags=re.IGNORECASE,
    )
    n = re.sub(r"[,\.\-]+", " ", n)
    n = re.sub(r"\s+", " ", n).strip().lower()
    return n


def run_pdufa_refresh(region: str = "us") -> dict:
    """Scrape the PDUFA calendar, dedupe vs persisted rows, write new ones.
    Returns counters so the scheduler log is actionable."""
    if not PDUFA_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    from ..integrations.biopharmcatalyst import fetch_pdufa_calendar
    try:
        rows = fetch_pdufa_calendar()
    except Exception as e:
        log.exception("run_pdufa_refresh fetch failed: %s", e)
        return {"ok": False, "error": str(e)}
    if rows is None:
        log.warning("pdufa: scraper returned None (transport/parse failure)")
        return {"ok": False, "reason": "scrape_failed"}

    written = 0
    skipped_no_date = 0
    skipped_dupe = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for r in rows:
                if not isinstance(r, dict):
                    continue
                drug = (r.get("drug_name") or "").strip()
                pdufa_date = r.get("pdufa_date")
                if not drug or not pdufa_date:
                    skipped_no_date += 1
                    continue
                try:
                    conn.execute(text("""
                        INSERT INTO pdufa_calendar
                          (region, drug_name, sponsor_name, indication,
                           drug_type, pdufa_date, source_url,
                           source_site, run_ts)
                        VALUES (:region, :drug, :sponsor, :indic,
                                :type, :pdate, :url,
                                :site, :ts)
                        ON CONFLICT (drug_name, pdufa_date) DO NOTHING
                    """), {
                        "region": region,
                        "drug": drug[:240],
                        "sponsor": (r.get("sponsor_name") or None),
                        "indic": (r.get("indication") or None),
                        "type": (r.get("drug_type") or None),
                        "pdate": pdufa_date,
                        "url": r.get("source_url"),
                        "site": "BioPharmCatalyst",
                        "ts": _now_iso(),
                    })
                    written += 1
                except Exception as e:
                    log.debug("pdufa insert race (%s, %s): %s", drug, pdufa_date, e)
                    skipped_dupe += 1
            conn.commit()
        return {
            "ok": True,
            "fetched": len(rows),
            "written_attempts": written,
            "skipped_no_date": skipped_no_date,
            "skipped_dupe": skipped_dupe,
        }
    except Exception as e:
        log.exception("run_pdufa_refresh persistence failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_pdufa_for_symbol(symbol: str, company_name: str | None = None,
                           region: str = "us") -> list[dict]:
    """Read upcoming PDUFA rows for `symbol` within the lookahead window.

    Sponsor matching uses entity_resolution's FDA sponsor name list as the
    candidate set + a normalized fuzzy match against persisted
    `sponsor_name`. Returns [] when no upcoming PDUFA rows match (sector-
    gating is implicit — non-pharma names won't have any sponsor mapping
    that matches PDUFA rows). Never raises."""
    if not symbol:
        return []
    try:
        from .entity_resolution import resolve as _resolve
        ent = _resolve(symbol, company_name=company_name) or {}
        candidates: set[str] = set()
        for n in ent.get("fda_sponsor_names") or []:
            if isinstance(n, str) and n.strip():
                candidates.add(_normalize_sponsor(n))
        if company_name:
            candidates.add(_normalize_sponsor(company_name))
        if not candidates:
            return []
        eng = get_engine()
        horizon = datetime.now(timezone.utc).date() + timedelta(
            days=PDUFA_BRIEFING_LOOKAHEAD_DAYS
        )
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT drug_name, sponsor_name, indication, drug_type,
                       pdufa_date, source_url, source_site
                FROM pdufa_calendar
                WHERE region = :region
                  AND pdufa_date IS NOT NULL
                  AND pdufa_date <= :horizon
                ORDER BY pdufa_date ASC
                LIMIT 200
            """), {"region": region, "horizon": horizon}).fetchall()
    except Exception as e:
        log.warning("fetch_pdufa_for_symbol(%s) failed: %s", symbol, e)
        return []

    out: list[dict] = []
    for r in rows:
        m = dict(r._mapping)
        sponsor_norm = _normalize_sponsor(m.get("sponsor_name") or "")
        if not sponsor_norm:
            continue
        # Substring match either direction so "Pfizer" matches both
        # "Pfizer, Inc." and "Pfizer/BioNTech Collaboration".
        if not any(c and (c in sponsor_norm or sponsor_norm in c)
                   for c in candidates):
            continue
        pdate = m.get("pdufa_date")
        out.append({
            "drug_name": m.get("drug_name"),
            "sponsor_name": m.get("sponsor_name"),
            "indication": m.get("indication"),
            "drug_type": m.get("drug_type"),
            "pdufa_date": pdate.isoformat() if hasattr(pdate, "isoformat") else str(pdate),
            "source_url": m.get("source_url"),
            "source_site": m.get("source_site"),
        })
    return out[:10]
