from __future__ import annotations

"""
BioPharmCatalyst PDUFA calendar scraper (Tier B1.c).

Thin, defensive HTML scrape of the FREE PDUFA calendar page at
https://www.biopharmcatalyst.com/calendars/pdufa-calendar. The site has
historically maintained a table with columns roughly:
  Drug Name | Sponsor | Indication | Type (NDA/BLA/sNDA/sBLA) | PDUFA Date

BioPharmCatalyst's HTML can change without notice, so the parser is
defensive: it tries multiple table-shape heuristics, returns [] on any
unexpected structure rather than raising, and the engine treats a small
fetched count (< 5 rows) as a sign that scraping has degraded and worth
logging. Caller must always tolerate None / [] return.

Honors a robots-style User-Agent and respects a conservative timeout.
"""

import datetime as _dt
import logging
import os
import re
from typing import Any

import requests

log = logging.getLogger(__name__)

_TIMEOUT = float(os.getenv("PDUFA_TIMEOUT_SECONDS", "15"))
_UA = {
    "User-Agent": "dawo-research/1.0 (+https://dawo.ai)",
    "Accept": "text/html,application/xhtml+xml",
}
_URL = os.getenv(
    "PDUFA_CALENDAR_URL",
    "https://www.biopharmcatalyst.com/calendars/pdufa-calendar",
)

# PDUFA-date heuristic patterns. The site renders dates in human format
# like "Sep 17, 2026" or "September 17, 2026" or sometimes ISO. We accept
# all three and normalize downstream.
_DATE_PATTERNS = (
    "%b %d, %Y",
    "%B %d, %Y",
    "%Y-%m-%d",
    "%m/%d/%Y",
)

# Drug-type vocabulary used to detect the "Type" column.
_DRUG_TYPE_TOKENS = (
    "NDA", "BLA", "sNDA", "sBLA", "ANDA", "PDUFA",
)


def _parse_pdufa_date(raw: str) -> _dt.date | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    for fmt in _DATE_PATTERNS:
        try:
            return _dt.datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def fetch_pdufa_calendar() -> list[dict] | None:
    """Fetch + parse the BioPharmCatalyst PDUFA calendar. Returns a list of
    normalized row dicts, [] when the page parses but yields nothing, or
    None on transport / parse error.

    Normalized row shape:
        {
          "drug_name": str,
          "sponsor_name": str | None,
          "indication": str | None,
          "drug_type": str | None,   # NDA / BLA / sNDA / sBLA / ...
          "pdufa_date": str | None,  # ISO YYYY-MM-DD
          "source_url": str,         # canonical detail URL when available
        }
    """
    try:
        r = requests.get(_URL, headers=_UA, timeout=_TIMEOUT, allow_redirects=True)
    except requests.RequestException as e:
        log.debug("biopharmcatalyst fetch failed: %s", e)
        return None
    if r.status_code != 200:
        log.debug("biopharmcatalyst non-200: %s", r.status_code)
        return None
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        log.warning("bs4 not installed; PDUFA engine disabled")
        return None
    try:
        soup = BeautifulSoup(r.content, "html.parser")
    except Exception as e:
        log.debug("biopharmcatalyst parse failed: %s", e)
        return None

    rows: list[dict] = []
    # Strategy 1 — every <table> on the page; pick rows with >=4 cells where
    # at least one cell parses as a date and another contains a drug type.
    for table in soup.find_all("table"):
        # Header inspection to map columns. Many BioPharmCatalyst tables
        # have headers like ["Stage", "Drug", "Company", "Catalyst date"]
        # but the column order has shifted historically — so we use
        # content-based heuristics instead.
        for tr in table.find_all("tr"):
            cells = [td.get_text(separator=" ", strip=True) for td in tr.find_all(["td", "th"])]
            if len(cells) < 3:
                continue
            # Date column: first cell that parses as a date.
            date_idx = None
            date_iso = None
            for i, c in enumerate(cells):
                d = _parse_pdufa_date(c)
                if d:
                    date_idx = i
                    date_iso = d.isoformat()
                    break
            if date_idx is None:
                continue
            # Drug type: first cell whose token list intersects _DRUG_TYPE_TOKENS.
            drug_type = None
            for c in cells:
                for tok in _DRUG_TYPE_TOKENS:
                    if re.search(r"\b" + re.escape(tok) + r"\b", c):
                        drug_type = tok
                        break
                if drug_type:
                    break
            # Drug name + sponsor — accept the first non-numeric, non-date,
            # non-drug-type cells as positional inputs. The first such cell
            # is the drug; the second is the sponsor; the third (or
            # remaining) is the indication.
            content_cells = [
                c for i, c in enumerate(cells)
                if i != date_idx and c and c != drug_type and not _parse_pdufa_date(c)
            ]
            if not content_cells:
                continue
            drug = content_cells[0]
            sponsor = content_cells[1] if len(content_cells) >= 2 else None
            indication = content_cells[2] if len(content_cells) >= 3 else None

            # Detail URL — first <a href> on the row.
            link = tr.find("a")
            detail_url = link.get("href") if link else None
            if detail_url and not detail_url.startswith("http"):
                detail_url = "https://www.biopharmcatalyst.com" + detail_url

            rows.append({
                "drug_name": (drug or "")[:240],
                "sponsor_name": (sponsor or "")[:240] or None,
                "indication": (indication or "")[:400] or None,
                "drug_type": drug_type,
                "pdufa_date": date_iso,
                "source_url": detail_url or _URL,
            })
    # Dedup by (drug_name, pdufa_date) since the same trial can appear in
    # multiple sub-tables on the page.
    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    for r in rows:
        key = (r["drug_name"].lower(), r["pdufa_date"] or "")
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out
