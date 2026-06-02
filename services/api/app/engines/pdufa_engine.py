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

# S3 — alternative source: news-event Haiku enrichment.
# When BioPharmCatalyst is unreachable (Cloudflare), we extract PDUFA
# dates from existing news_events ingestion via a small Haiku call. The
# news_classifier marks PDUFA-mention articles with event_type=
# `pdufa_target_date_assigned`, and historical / pre-S3 articles can
# also be caught via keyword filter on regulatory_action events.
PDUFA_NEWS_EXTRACTION_ENABLED = os.getenv(
    "PDUFA_NEWS_EXTRACTION_ENABLED", "0"
).lower() in ("1", "true", "yes")
PDUFA_NEWS_LOOKBACK_DAYS = int(os.getenv("PDUFA_NEWS_LOOKBACK_DAYS", "180"))
PDUFA_NEWS_MAX_PER_RUN = int(os.getenv("PDUFA_NEWS_MAX_PER_RUN", "50"))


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


# ────────────────────────────────────────────────────────────────────────
# S3 — alternative source: extract PDUFA dates from news_events via Haiku
# ────────────────────────────────────────────────────────────────────────

_PDUFA_EXTRACT_PROMPT = """You are a pharma-news triage analyst. Read this news article and decide whether it announces a NEW FDA-assigned PDUFA (Prescription Drug User Fee Act) target action date. Only return a structured payload when ALL THREE fields can be identified with confidence:

- drug_name: the brand name OR generic name of the drug + indication (concise; <=120 chars)
- sponsor_name: the lead sponsor / NDA-holder company (the company the FDA will rule on; <=120 chars)
- pdufa_date: the FDA's target action date in ISO YYYY-MM-DD format

If the article is NOT about a newly-assigned PDUFA target date (e.g., it's about an approval that already happened, an advisory committee vote, label expansion that's already approved, or general clinical-trial news), return is_pdufa=false with confidence=null and no other fields.

Phrases to TRIGGER on:
- "FDA accepted ... with PDUFA target action date of <date>"
- "FDA assigned a PDUFA goal date of <date>"
- "Priority Review with PDUFA date of <date>"
- "FDA accepted for filing ... PDUFA date <date>"

Phrases that DO NOT trigger (return is_pdufa=false):
- "FDA approved" (the decision already happened)
- "AdCom voted" (advisory committee, not the PDUFA decision)
- "Phase 3 readout" (trial data, not regulatory filing acceptance)
"""

_PDUFA_EXTRACT_TOOL = {
    "name": "submit_pdufa_extraction",
    "description": "Submit the extracted PDUFA target action date payload (or is_pdufa=false when the article doesn't announce one).",
    "input_schema": {
        "type": "object",
        "properties": {
            "is_pdufa": {"type": "boolean"},
            "drug_name": {"type": ["string", "null"]},
            "sponsor_name": {"type": ["string", "null"]},
            "pdufa_date": {
                "type": ["string", "null"],
                "description": "ISO YYYY-MM-DD",
            },
            "indication": {"type": ["string", "null"]},
            "confidence": {
                "type": ["string", "null"],
                "enum": ["low", "medium", "high", None],
            },
        },
        "required": ["is_pdufa"],
    },
}


def _extract_pdufa_from_article(headline: str, body: str) -> dict | None:
    """One Haiku call extracting structured PDUFA fields. Returns None on
    any failure (network, validation, low confidence). Never raises."""
    try:
        from ..integrations.anthropic_client import get_anthropic_client
    except Exception as e:
        log.debug("pdufa Anthropic client import failed: %s", e)
        return None
    body_clipped = (body or "")[:3000]  # cap input cost
    user = f"# Headline\n{headline}\n\n# Body\n{body_clipped}"
    try:
        client = get_anthropic_client()
        resp = client.messages.create(
            model=os.getenv("PDUFA_EXTRACT_MODEL", "claude-haiku-4-5"),
            max_tokens=400,
            system=_PDUFA_EXTRACT_PROMPT,
            tools=[_PDUFA_EXTRACT_TOOL],
            tool_choice={"type": "tool", "name": "submit_pdufa_extraction"},
            messages=[{"role": "user", "content": user}],
        )
    except Exception as e:
        log.debug("pdufa Haiku extract failed: %s", e)
        return None
    # Pull the tool_use block.
    payload: dict | None = None
    for block in (getattr(resp, "content", None) or []):
        if getattr(block, "type", None) == "tool_use" and getattr(block, "name", "") == "submit_pdufa_extraction":
            payload = getattr(block, "input", None)
            break
    if not isinstance(payload, dict):
        return None
    if not payload.get("is_pdufa"):
        return None
    drug = (payload.get("drug_name") or "").strip()
    sponsor = (payload.get("sponsor_name") or "").strip()
    pdate = (payload.get("pdufa_date") or "").strip()
    conf = payload.get("confidence") or "low"
    if not (drug and sponsor and pdate):
        return None
    # Validate ISO date.
    from datetime import datetime as _dt
    try:
        _dt.strptime(pdate, "%Y-%m-%d")
    except ValueError:
        return None
    # Drop low-confidence extractions to keep precision high; the BioPharm
    # alternative is a curated source so we want similar precision here.
    if conf == "low":
        return None
    return {
        "drug_name": drug[:240],
        "sponsor_name": sponsor[:240],
        "indication": (payload.get("indication") or "")[:400] or None,
        "drug_type": None,  # news doesn't reliably distinguish NDA/BLA/sNDA
        "pdufa_date": pdate,
        "confidence": conf,
    }


def run_pdufa_news_extraction(region: str = "us") -> dict:
    """Scan recent news_events for PDUFA-mention articles + extract dates
    via Haiku, upserting into the pdufa_calendar table.

    Targets two cohorts of news_events:
      1. Those classified as `pdufa_target_date_assigned` (post-S3
         classifier upgrade; high precision)
      2. Those classified as `regulatory_action` whose article body
         contains a 'PDUFA' substring (catches historical events from
         before the classifier upgrade)

    Returns counters so the scheduler log is actionable."""
    if not PDUFA_NEWS_EXTRACTION_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    from datetime import datetime, timedelta, timezone
    cutoff = (datetime.now(timezone.utc) - timedelta(days=PDUFA_NEWS_LOOKBACK_DAYS)).isoformat()

    scanned = 0
    extracted = 0
    upserted = 0
    skipped_no_pdufa = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Pull recent news_events rows joined with the raw article
            # body so we can feed Haiku. Cap to PDUFA_NEWS_MAX_PER_RUN so
            # the run cost stays bounded.
            rows = conn.execute(text("""
                SELECT ne.article_id, ne.event_type, ne.affected_symbols,
                       n.headline, n.body_excerpt, n.published_at,
                       n.url
                FROM news_events ne
                JOIN news_articles_raw n ON ne.article_id = n.id
                WHERE ne.classified_at >= :cutoff
                  AND (ne.event_type = 'pdufa_target_date_assigned'
                       OR (ne.event_type = 'regulatory_action'
                           AND (UPPER(COALESCE(n.body_excerpt, '')) LIKE '%PDUFA%'
                                OR UPPER(n.headline) LIKE '%PDUFA%')))
                ORDER BY ne.classified_at DESC
                LIMIT :lim
            """), {"cutoff": cutoff, "lim": PDUFA_NEWS_MAX_PER_RUN}).fetchall()

            from .news_sources._textutil import strip_html
            for r in rows:
                scanned += 1
                row = dict(r._mapping)
                payload = _extract_pdufa_from_article(
                    headline=strip_html(row.get("headline")),
                    body=strip_html(row.get("body_excerpt")),
                )
                if not payload:
                    skipped_no_pdufa += 1
                    continue
                extracted += 1
                # Upsert into pdufa_calendar using the existing UNIQUE.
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
                        "drug": payload["drug_name"],
                        "sponsor": payload["sponsor_name"],
                        "indic": payload.get("indication"),
                        "type": payload.get("drug_type"),
                        "pdate": payload["pdufa_date"],
                        "url": row.get("url"),
                        "site": "news_classifier+haiku",
                        "ts": _now_iso(),
                    })
                    upserted += 1
                except Exception as e:
                    log.debug("pdufa upsert race: %s", e)
            conn.commit()
        return {
            "ok": True,
            "scanned": scanned,
            "extracted": extracted,
            "upserted": upserted,
            "skipped_no_pdufa": skipped_no_pdufa,
        }
    except Exception as e:
        log.exception("run_pdufa_news_extraction failed: %s", e)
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
