from __future__ import annotations

"""EDGAR DEF 14A (proxy statement) fetcher integration (Tier B2.b).

Pulls each issuer's MOST RECENT DEF 14A filing from SEC EDGAR's free public
API. Two endpoints, no auth:

  - https://data.sec.gov/submissions/CIK{padded}.json     (filing index)
  - https://www.sec.gov/Archives/edgar/data/{cik_int}/{accession_clean}/{primary_doc}

Every function returns dict / str / None and never raises. Called by the
weekly proxy_governance refresh job (sector-agnostic — every public company
files a DEF 14A annually), NOT per analysis.
"""

import datetime as _dt
import logging
import os
import re
from typing import Any

import requests

log = logging.getLogger(__name__)

_TIMEOUT = float(os.getenv("EDGAR_DEF14A_TIMEOUT_SECONDS", "15"))
_UA = {
    "User-Agent": os.getenv("EDGAR_USER_AGENT") or "dawo-research/1.0 contact@example.com",
    "Accept-Encoding": "gzip, deflate",
}

_SUBMISSIONS_URL_TMPL = "https://data.sec.gov/submissions/CIK{cik_padded}.json"
_FILING_BASE = "https://www.sec.gov/Archives/edgar/data"
_BODY_MAX_CHARS = int(os.getenv("EDGAR_DEF14A_BODY_MAX_CHARS", "120000"))


def _padded_cik(cik: str | int) -> str:
    s = str(cik).strip().lstrip("0") or "0"
    return s.zfill(10)


def _strip_html(s: str) -> str:
    """Crude HTML → text. DEF 14A documents are large; we just need clean
    paragraph text for the Haiku prompt, not perfect formatting."""
    if not s:
        return ""
    # Replace common block tags with newlines BEFORE stripping
    s = re.sub(r"<(br|/p|/div|/h\d|/li|/tr|/table)[^>]*>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"<[^>]+>", " ", s)
    # Collapse extra whitespace
    s = re.sub(r"\r", "", s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n[ \t]+", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    # Decode the few HTML entities that matter for governance prose
    for entity, char in (
        ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"),
        ("&nbsp;", " "), ("&quot;", '"'), ("&#39;", "'"),
        ("&mdash;", "—"), ("&ndash;", "–"), ("&rsquo;", "'"),
        ("&lsquo;", "'"), ("&rdquo;", '"'), ("&ldquo;", '"'),
    ):
        s = s.replace(entity, char)
    return s.strip()


def find_latest_def14a(cik: str | int) -> dict | None:
    """Query the EDGAR submissions API for `cik` and return the most recent
    DEF 14A filing. Returns:

        {
          "accession_no": "0001045969-25-000012",
          "filing_date":  "2025-04-15",
          "primary_doc":  "definitiveproxy2025.htm",
          "filing_url":   "https://www.sec.gov/Archives/edgar/data/.../..-index.htm",
        }

    or None on transport / parse / no-match. Never raises.
    """
    cik_padded = _padded_cik(cik)
    try:
        r = requests.get(
            _SUBMISSIONS_URL_TMPL.format(cik_padded=cik_padded),
            headers=_UA, timeout=_TIMEOUT,
        )
    except requests.RequestException as e:
        log.debug("edgar_def14a submissions fetch failed (cik=%s): %s", cik_padded, e)
        return None
    if r.status_code != 200:
        log.debug("edgar_def14a submissions non-200 (cik=%s): %s", cik_padded, r.status_code)
        return None
    try:
        data = r.json()
    except ValueError:
        return None

    recent = (data.get("filings") or {}).get("recent") or {}
    forms = recent.get("form") or []
    accs = recent.get("accessionNumber") or []
    dates = recent.get("filingDate") or []
    primary = recent.get("primaryDocument") or []

    # Walk filings most-recent-first looking for the first DEF 14A. The
    # arrays are aligned by index.
    n = min(len(forms), len(accs), len(dates), len(primary))
    for i in range(n):
        f = (forms[i] or "").strip().upper()
        if f != "DEF 14A":
            continue
        accession_no = accs[i]
        accession_clean = accession_no.replace("-", "")
        cik_int = int(str(cik_padded).lstrip("0") or "0")
        return {
            "accession_no": accession_no,
            "filing_date": dates[i],
            "primary_doc": primary[i],
            "primary_url": f"{_FILING_BASE}/{cik_int}/{accession_clean}/{primary[i]}",
            "filing_url": f"{_FILING_BASE}/{cik_int}/{accession_clean}/{accession_no}-index.htm",
        }
    return None


def fetch_def14a_text(primary_url: str) -> str | None:
    """Fetch the proxy statement document and return cleaned text. Returns
    None on transport error. Body is capped at EDGAR_DEF14A_BODY_MAX_CHARS
    to keep Haiku cost bounded — proxy statements run 80-200k chars; we
    truncate from the start which preserves the governance-summary section
    typically presented up-front."""
    try:
        r = requests.get(primary_url, headers=_UA, timeout=_TIMEOUT)
    except requests.RequestException as e:
        log.debug("edgar_def14a doc fetch failed: %s", e)
        return None
    if r.status_code != 200:
        log.debug("edgar_def14a doc non-200: %s", r.status_code)
        return None
    try:
        # Most DEF 14A primary docs are HTML; a few older ones are plain text.
        text = _strip_html(r.text)
    except Exception as e:
        log.debug("edgar_def14a strip failed: %s", e)
        return None
    if not text:
        return None
    return text[:_BODY_MAX_CHARS]
