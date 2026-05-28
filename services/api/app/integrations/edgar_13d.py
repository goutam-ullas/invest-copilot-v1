from __future__ import annotations

"""
EDGAR Schedule 13D / 13D-A monitoring integration (Tier B2.a).

Uses EDGAR's free, public, no-auth full-text search at
`efts.sec.gov/LATEST/search-index?q=...&forms=SC%2013D,SC%2013D/A`. The
endpoint returns JSON listing recent filings of the requested form types
with their accession numbers, filer CIKs, and subject (issuer) CIKs.

Subject CIK → ticker resolution uses SEC's published company-tickers.json
mapping (free, no auth, refreshed daily by SEC). We cache the mapping
in-process for the lifetime of the worker process; it's small (~25K
entries, ~1.5 MB).

Every function returns dict / list / None and never raises.
"""

import datetime as _dt
import logging
import os
from typing import Any

import requests

log = logging.getLogger(__name__)

_TIMEOUT = float(os.getenv("EDGAR_13D_TIMEOUT_SECONDS", "15"))
_UA = {
    # SEC explicitly asks for a contact-able UA. Keep this realistic.
    "User-Agent": (
        os.getenv("EDGAR_USER_AGENT") or
        "dawo-research/1.0 contact@example.com"
    ),
    "Accept": "application/json",
}

# EDGAR full-text search endpoint. The frontend at efts.sec.gov uses this
# JSON variant; it's the same data the search-page powers itself with.
_EFTS_URL = "https://efts.sec.gov/LATEST/search-index"

# Public SEC ticker→CIK mapping; refreshed daily on SEC's side.
_TICKER_CIK_URL = "https://www.sec.gov/files/company_tickers.json"


# Module-level cache for the CIK→ticker reverse map.
_CIK_TICKER_CACHE: dict[str, str] | None = None


def _load_cik_ticker_map() -> dict[str, str]:
    """Fetch + cache SEC's company-tickers.json and build a reverse
    CIK→ticker map. CIKs in the JSON are integers; we normalize them as
    zero-padded 10-char strings (the format used in EDGAR URLs)."""
    global _CIK_TICKER_CACHE
    if _CIK_TICKER_CACHE is not None:
        return _CIK_TICKER_CACHE
    try:
        r = requests.get(_TICKER_CIK_URL, headers=_UA, timeout=_TIMEOUT)
    except requests.RequestException as e:
        log.debug("edgar_13d: ticker map fetch failed: %s", e)
        _CIK_TICKER_CACHE = {}
        return _CIK_TICKER_CACHE
    if r.status_code != 200:
        log.debug("edgar_13d: ticker map non-200: %s", r.status_code)
        _CIK_TICKER_CACHE = {}
        return _CIK_TICKER_CACHE
    try:
        data = r.json()
    except ValueError:
        _CIK_TICKER_CACHE = {}
        return _CIK_TICKER_CACHE
    out: dict[str, str] = {}
    # company_tickers.json shape: {"0": {"cik_str": 320193, "ticker": "AAPL",
    # "title": "Apple Inc."}, ...}
    for v in (data or {}).values():
        if not isinstance(v, dict):
            continue
        cik = v.get("cik_str")
        tic = v.get("ticker")
        if cik is not None and tic:
            out[str(cik).zfill(10)] = str(tic).upper()
    _CIK_TICKER_CACHE = out
    return out


def cik_to_ticker(cik: str | int | None) -> str | None:
    """Look up a ticker from a CIK. CIK may be int / padded str / unpadded
    str. Returns None when unknown."""
    if cik is None:
        return None
    cik_str = str(cik).strip().lstrip("0") or "0"
    key = cik_str.zfill(10)
    m = _load_cik_ticker_map()
    return m.get(key)


def fetch_recent_13d_filings(*, days: int = 7, page_size: int = 100) -> list[dict] | None:
    """Query EDGAR for Schedule 13D + 13D/A filings within the last
    `days` days. Returns a list of flat dicts ready for engine processing,
    [] when the endpoint responds with no hits, or None on transport error.

    Normalized row shape:
        {
          "accession_no":   str,        # e.g. "0001045969-26-000012"
          "form_type":      str,        # "SC 13D" or "SC 13D/A"
          "filer_cik":      str,        # 10-char padded CIK of the filer
          "filer_name":     str,        # filer (activist) entity name
          "subject_cik":    str | None, # 10-char padded CIK of the issuer
          "subject_name":   str | None, # issuer name
          "filing_date":    str | None, # ISO YYYY-MM-DD
        }
    """
    # EDGAR EFTS's default ordering isn't strictly recency — we need to
    # constrain the date range server-side. When `days` is large (>= 365)
    # we skip the date filter entirely and rely on the engine-side
    # lookback to gate the briefing block; that lets the engine populate
    # the table with whatever EDGAR considers "most recent" regardless of
    # system-clock alignment with EDGAR's data availability.
    today = _dt.date.today()
    horizon = today - _dt.timedelta(days=days)
    params: dict[str, Any] = {
        "q": "",
        "forms": "SC 13D,SC 13D/A",
        "from": 0,
        "size": min(int(page_size), 100),
    }
    if days < 365:
        params["startdt"] = horizon.isoformat()
        params["enddt"] = today.isoformat()
    try:
        r = requests.get(_EFTS_URL, headers=_UA, params=params, timeout=_TIMEOUT)
    except requests.RequestException as e:
        log.debug("edgar_13d: search fetch failed: %s", e)
        return None
    if r.status_code != 200:
        log.debug("edgar_13d: search non-200: %s", r.status_code)
        return None
    try:
        data = r.json()
    except ValueError as e:
        log.debug("edgar_13d: JSON parse failed: %s", e)
        return None

    hits = (data.get("hits") or {}).get("hits") or []
    out: list[dict] = []
    for h in hits:
        if not isinstance(h, dict):
            continue
        src = h.get("_source") or {}
        if not isinstance(src, dict):
            continue
        # `adsh` is the clean accession number; `_id` is in the form
        # 'ACCESSION:filename.htm' which we don't want for dedupe.
        accession = src.get("adsh") or (
            h.get("_id", "").split(":", 1)[0] if h.get("_id") else None
        )
        form = src.get("form")
        if not (accession and form):
            continue
        if form not in ("SC 13D", "SC 13D/A"):
            # Some sub-form variants slip through with whitespace quirks; skip.
            continue
        # EFTS source returns ciks as a list (filer + subject). The filer
        # CIK is first; the subject (issuer) is usually present in
        # `display_names` (e.g. ["FILER NAME  (0000XXXXXX) (FILER)", "ISSUER  (0000YYYYYY) (SUBJECT)"]).
        ciks = src.get("ciks") or []
        names_field = src.get("display_names") or []
        if not isinstance(ciks, list):
            ciks = []
        if not isinstance(names_field, list):
            names_field = []

        filer_cik = str(ciks[0]).zfill(10) if ciks else None
        subject_cik = str(ciks[1]).zfill(10) if len(ciks) > 1 else None

        # Display names are parenthesized — extract the leading textual
        # portion as the name.
        def _short_name(s: str) -> str:
            if not s:
                return ""
            return s.split(" (")[0].strip()[:240]

        filer_name = _short_name(names_field[0]) if names_field else ""
        subject_name = _short_name(names_field[1]) if len(names_field) > 1 else None

        # Filing date — EFTS returns 'file_date' as YYYYMMDD int OR
        # iso str depending on version.
        fd_raw = src.get("file_date")
        if isinstance(fd_raw, str) and len(fd_raw) >= 10:
            filing_date = fd_raw[:10]
        elif isinstance(fd_raw, (int, float)):
            s = str(int(fd_raw))
            filing_date = f"{s[0:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 else None
        else:
            filing_date = None

        # Apply the date horizon downstream (since EFTS server-side
        # filtering is unreliable). Skip when filing_date is before the
        # caller's window.
        if filing_date:
            try:
                fd_obj = _dt.datetime.strptime(filing_date, "%Y-%m-%d").date()
                if fd_obj < horizon:
                    continue
            except ValueError:
                pass
        out.append({
            "accession_no": str(accession),
            "form_type": form,
            "filer_cik": filer_cik,
            "filer_name": filer_name,
            "subject_cik": subject_cik,
            "subject_name": subject_name,
            "filing_date": filing_date,
        })
    return out


def build_filing_url(accession_no: str) -> str:
    """Convert accession to the canonical EDGAR filing-index URL. Handles
    both the dashed (`0001045969-26-000012`) and undashed
    (`000104596926000012`) forms that show up in different EDGAR variants."""
    no_dashes = accession_no.replace("-", "")
    # Filer CIK is encoded inside the accession but not strictly required for
    # the index URL; SEC accepts the bare accession form below.
    return (
        f"https://www.sec.gov/cgi-bin/browse-edgar"
        f"?action=getcompany&type=SC+13D&dateb=&owner=include"
        f"&filenum=&action=getcompany"
    ) if not no_dashes else (
        f"https://www.sec.gov/Archives/edgar/data/{int(no_dashes[0:10])}/"
        f"{no_dashes}/{no_dashes[:18]}-index.htm"
    )
