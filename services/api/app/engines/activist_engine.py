from __future__ import annotations

"""
Schedule 13D / 13D-A activist filings engine (Tier B2.a — INDEPENDENT,
EVENT-DRIVEN).

Pulls recent 13D / 13D-A filings via EDGAR's free full-text search, matches
each subject CIK to a coverage symbol via SEC's company_tickers.json
mapping, and persists rows into `activist_filings`. The Lead Analyst reads
the cached rows for the briefing block; no per-analysis external call.

Activist campaigns are catalysts AND activists pick targets with asymmetric
hit rates — knowing an Elliott / Starboard / ValueAct letter dropped TODAY
is alpha versus reading about it in tomorrow's WSJ.

v1 scope: catch the FILING + filer + subject. Exhibit-letter parsing
(extracting the actual letter text from the 13D's filed exhibits) is a v2
enhancement; the v1 briefing block surfaces the filing existence + URL so
the LA can pull the letter text via the existing docloader if it chooses.

Default OFF (`ACTIVIST_ENGINE_ENABLED`) until quality is validated. All
entry points return {"ok": bool} / dict | None and never raise.
"""

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

ACTIVIST_ENGINE_ENABLED = os.getenv("ACTIVIST_ENGINE_ENABLED", "0").lower() in (
    "1", "true", "yes"
)


# Curated list of known activist investors. EDGAR's Schedule 13D is filed by
# BOTH real activists (who write campaign letters and push for change) AND
# administrative fund filings (closed-end funds, BDCs, bank-trust departments).
# Without this list the briefing surfaces routine admin filings with the same
# weight as Elliott or Starboard letters — that's the noise the v1 backfill
# revealed (Franklin BSP Real Estate Debt BDC and 30 municipal-income funds).
#
# Lowercase substring matches against filer_name. Generous patterns so
# corporate-form variations (LP / LLC / Inc / Management / Capital) all hit.
# Add/remove via env var `ACTIVIST_EXTRA_FIRMS` (comma-separated) without
# code change.
_RECOGNIZED_ACTIVIST_FIRMS: tuple[str, ...] = (
    "elliott investment management",
    "elliott associates",
    "starboard value",
    "starboard ",                      # trailing space prevents "starboardx" false-positives
    "valueact capital",
    "valueact ",
    "trian fund management",
    "trian partners",
    "pershing square",
    "engaged capital",
    "land & buildings",
    "land and buildings",
    "saba capital",
    "ancora holdings",
    "ancora advisors",
    "jana partners",
    "icahn",                           # Carl Icahn Enterprises, Icahn Associates, etc.
    "third point",                     # Dan Loeb
    "blue harbour",
    "marcato capital",
    "carlson capital",
    "carlyle ",                        # Carlyle Group activist arm
    "tpg ",                            # TPG activist deals
    "voce capital",
    "soros fund management",
    "browning west",
    "irenic capital",
    "scopia capital",
    "atairos group",
    "praesidium investment",
    "macellum",
    "h partners",
    "sachem head",
    "barington capital",
)


def _resolve_activist_firms() -> tuple[str, ...]:
    """Default whitelist + optional env-var extensions."""
    out = list(_RECOGNIZED_ACTIVIST_FIRMS)
    extra = os.getenv("ACTIVIST_EXTRA_FIRMS") or ""
    for token in extra.split(","):
        t = token.strip().lower()
        if t and t not in out:
            out.append(t)
    return tuple(out)


def _is_recognized_activist(filer_name: str | None) -> bool:
    """Lowercase-substring match against the curated activist list. Returns
    False on empty/unknown filer names (preserves the v1 behavior of
    persisting all filings; we just rank them lower in the briefing)."""
    if not filer_name:
        return False
    s = filer_name.lower()
    for needle in _resolve_activist_firms():
        if needle in s:
            return True
    return False

# Look-back window for the LA briefing. 180 days catches the campaign window
# in which most activist proposals + interim 13D/A updates are publicly active.
ACTIVIST_BRIEFING_LOOKBACK_DAYS = int(
    os.getenv("ACTIVIST_BRIEFING_LOOKBACK_DAYS", "180")
)

# How many days back the daily refresh queries EDGAR for. 14 days gives a
# small overlap window so jobs that occasionally miss a day still catch up
# without needing a heavyweight backfill mode.
ACTIVIST_REFRESH_LOOKBACK_DAYS = int(
    os.getenv("ACTIVIST_REFRESH_LOOKBACK_DAYS", "14")
)

# Override `ACTIVIST_REFRESH_LOOKBACK_DAYS=730` (or anything >=365) to skip
# the EDGAR-side date filter — useful for the initial backfill on
# environments where the system clock isn't aligned with real-world today.


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _filing_url(accession_no: str, filer_cik: str | None) -> str | None:
    """Build the canonical EDGAR filing-index URL. Requires the filer CIK
    (which is encoded in the URL path) — we fall back to a search URL when
    CIK is missing."""
    if not accession_no:
        return None
    no_dashes = accession_no.replace("-", "")
    cik_int = None
    if filer_cik:
        try:
            cik_int = int(str(filer_cik).lstrip("0") or "0")
        except ValueError:
            cik_int = None
    if cik_int is not None and no_dashes:
        return (
            f"https://www.sec.gov/Archives/edgar/data/{cik_int}/"
            f"{no_dashes}/{accession_no}-index.htm"
        )
    return f"https://efts.sec.gov/LATEST/search-index?q={accession_no}"


def run_activist_refresh(region: str = "us") -> dict:
    """Fetch recent 13D / 13D-A filings, resolve subject CIK → ticker,
    persist new rows into activist_filings. UNIQUE(accession_no, symbol)
    keeps re-runs idempotent."""
    if not ACTIVIST_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    from ..integrations.edgar_13d import (
        fetch_recent_13d_filings,
        cik_to_ticker,
    )

    try:
        filings = fetch_recent_13d_filings(days=ACTIVIST_REFRESH_LOOKBACK_DAYS)
    except Exception as e:
        log.exception("run_activist_refresh fetch failed: %s", e)
        return {"ok": False, "error": str(e)}
    if filings is None:
        log.warning("activist: EDGAR search returned None (transport)")
        return {"ok": False, "reason": "search_failed"}

    written = 0
    skipped_no_ticker = 0
    skipped_dupe = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for f in filings:
                if not isinstance(f, dict):
                    continue
                subj_cik = f.get("subject_cik")
                ticker = cik_to_ticker(subj_cik) if subj_cik else None
                if not ticker:
                    skipped_no_ticker += 1
                    continue
                accession = f.get("accession_no")
                if not accession:
                    continue
                try:
                    conn.execute(text("""
                        INSERT INTO activist_filings
                          (symbol, region, filer_name, filer_cik, form_type,
                           accession_no, filing_date, subject_cik,
                           has_exhibit, source_url, extras, run_ts)
                        VALUES (:s, :r, :filer, :fcik, :form,
                                :acc, :fd, :scik,
                                :hex, :url, :ex, :ts)
                        ON CONFLICT (accession_no, symbol) DO NOTHING
                    """), {
                        "s": ticker,
                        "r": region,
                        "filer": f.get("filer_name") or "Unknown filer",
                        "fcik": f.get("filer_cik"),
                        "form": f.get("form_type"),
                        "acc": accession,
                        "fd": f.get("filing_date"),
                        "scik": subj_cik,
                        # v1: don't try to parse exhibits; the docloader can
                        # do that on demand. Leave has_exhibit NULL for now.
                        "hex": None,
                        "url": _filing_url(accession, f.get("filer_cik")),
                        "ex": json.dumps({"subject_name": f.get("subject_name")}),
                        "ts": _now_iso(),
                    })
                    written += 1
                except Exception as e:
                    log.debug("activist insert race (%s, %s): %s", ticker, accession, e)
                    skipped_dupe += 1
            conn.commit()
        return {
            "ok": True,
            "fetched": len(filings),
            "written_attempts": written,
            "skipped_no_ticker": skipped_no_ticker,
            "skipped_dupe": skipped_dupe,
        }
    except Exception as e:
        log.exception("run_activist_refresh persistence failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_activist_signal(symbol: str, region: str = "us") -> dict | None:
    """Read the most recent activist filings for `symbol` within the
    configured lookback window. Returns None when there are none — the
    briefing block must render nothing in that case."""
    if not symbol:
        return None
    try:
        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=ACTIVIST_BRIEFING_LOOKBACK_DAYS)
        ).date()
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT filer_name, filer_cik, form_type, accession_no,
                       filing_date, source_url
                FROM activist_filings
                WHERE symbol = :s AND region = :r
                  AND (filing_date IS NULL OR filing_date >= :cutoff)
                ORDER BY filing_date DESC NULLS LAST
                LIMIT 10
            """), {"s": symbol.upper(), "r": region, "cutoff": cutoff}).fetchall()
        if not rows:
            return None
        filings = []
        filers_seen: set[str] = set()
        known_filers_seen: set[str] = set()
        most_recent_date = None
        for r in rows:
            m = dict(r._mapping)
            filer = m.get("filer_name")
            is_known = _is_recognized_activist(filer)
            if filer:
                filers_seen.add(filer)
                if is_known:
                    known_filers_seen.add(filer)
            fd = m.get("filing_date")
            if fd and (most_recent_date is None or fd > most_recent_date):
                most_recent_date = fd
            filings.append({
                "filer_name": filer,
                "is_known_activist": is_known,
                "form_type": m.get("form_type"),
                "filing_date": (
                    fd.isoformat() if hasattr(fd, "isoformat") else (str(fd) if fd else None)
                ),
                "url": m.get("source_url"),
                "accession_no": m.get("accession_no"),
            })
        # S1 — sort recognized activists ahead of administrative-fund filings
        # within the same lookback window. Most-recent date is the secondary
        # key so we preserve chronological order within each tier.
        filings.sort(
            key=lambda f: (
                0 if f.get("is_known_activist") else 1,
                # Reverse date sort by negating string (works for ISO YYYY-MM-DD)
                # via a tuple that puts longer/larger dates first.
                "" if f.get("filing_date") is None else f["filing_date"],
            ),
        )
        # Apply most-recent-first within tier by reversing after primary sort.
        # The lambda above keys by date ASCENDING within each tier; we need
        # date DESCENDING so the most recent activist letter is first.
        recognized = [f for f in filings if f.get("is_known_activist")]
        other = [f for f in filings if not f.get("is_known_activist")]
        recognized.sort(key=lambda f: f.get("filing_date") or "", reverse=True)
        other.sort(key=lambda f: f.get("filing_date") or "", reverse=True)
        filings = recognized + other
        return {
            "symbol": symbol.upper(),
            "count": len(filings),
            "known_activist_count": len(recognized),
            "filers": sorted(f for f in filers_seen if f),
            "known_activist_filers": sorted(known_filers_seen),
            "most_recent_at": (
                most_recent_date.isoformat()
                if hasattr(most_recent_date, "isoformat") else None
            ),
            "filings": filings,
        }
    except Exception as e:
        log.warning("fetch_activist_signal(%s) failed: %s", symbol, e)
        return None
