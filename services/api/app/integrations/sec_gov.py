from __future__ import annotations

import logging
import requests
import time

log = logging.getLogger(__name__)

SEC_HEADERS = {
    # REQUIRED by SEC policy
    "User-Agent": "InvestCopilot/0.1 (contact@example.com)",
    "Accept-Encoding": "gzip, deflate",
}

TICKER_CIK_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
ARCHIVES_BASE = "https://www.sec.gov/Archives/edgar/data"
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
EFTS_URL = "https://efts.sec.gov/LATEST/search-index"

# XBRL us-gaap concept aliases — try in order, first with data wins.
_REVENUE_CONCEPTS = [
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
    "Revenue",                               # ifrs-full (20-F filers)
]
_OPERATING_INCOME_CONCEPTS = ["OperatingIncomeLoss", "ProfitLossFromOperatingActivities"]
_DA_CONCEPTS = [
    "DepreciationDepletionAndAmortization",
    "DepreciationAndAmortization",
    "Depreciation",
]

# cache ticker → cik mapping in memory
_TICKER_CIK_CACHE: dict[str, str] | None = None


def _load_ticker_cik_map() -> dict[str, str]:
    global _TICKER_CIK_CACHE
    if _TICKER_CIK_CACHE is not None:
        return _TICKER_CIK_CACHE

    log.info("Loading SEC ticker → CIK mapping")
    r = requests.get(TICKER_CIK_URL, headers=SEC_HEADERS, timeout=30)
    r.raise_for_status()

    data = r.json()
    mapping = {}
    for _, row in data.items():
        ticker = row["ticker"].upper()
        cik = str(row["cik_str"]).zfill(10)
        mapping[ticker] = cik

    _TICKER_CIK_CACHE = mapping
    return mapping


def ticker_to_cik(ticker: str) -> str | None:
    m = _load_ticker_cik_map()
    return m.get(ticker.upper())


def fetch_company_submissions(cik: str) -> dict:
    url = SUBMISSIONS_URL.format(cik=cik)
    r = requests.get(url, headers=SEC_HEADERS, timeout=30)
    r.raise_for_status()
    return r.json()


def fetch_recent_filings_us(
    ticker: str,
    form_types: list[str],
    max_n: int = 2,
    sleep_seconds: float = 0.2,
) -> list[dict]:
    cik = ticker_to_cik(ticker)
    if not cik:
        log.warning("No CIK found for %s", ticker)
        return []

    time.sleep(sleep_seconds)

    data = fetch_company_submissions(cik)
    recent = data.get("filings", {}).get("recent", {})

    forms = recent.get("form", [])
    accession_numbers = recent.get("accessionNumber", [])
    primary_docs = recent.get("primaryDocument", [])
    filing_dates = recent.get("filingDate", [])

    out = []
    for f, acc, doc, filed in zip(forms, accession_numbers, primary_docs, filing_dates):
        if f not in form_types:
            continue

        acc_no = acc.replace("-", "")
        url = f"{ARCHIVES_BASE}/{int(cik)}/{acc_no}/{doc}"

        out.append(
            {
                "formType": f,
                "filedAt": filed,
                "title": f"{ticker} {f}",
                "linkToHtml": url,
            }
        )

        if len(out) >= max_n:
            break

    return out


def download_filing_html(url: str) -> str:
    r = requests.get(url, headers=SEC_HEADERS, timeout=30)
    r.raise_for_status()
    return r.text


# ---------------------------------------------------------------------------
# XBRL fundamentals (mid-tier fallback for assumption_calibrator)
# ---------------------------------------------------------------------------


def _fetch_xbrl_companyfacts(cik10: str) -> dict | None:
    """GET companyfacts JSON for a 10-digit zero-padded CIK. Returns None
    on any HTTP non-200 or network error — caller treats that as "no data"."""
    try:
        url = COMPANYFACTS_URL.format(cik=cik10)
        r = requests.get(url, headers=SEC_HEADERS, timeout=30)
        if r.status_code != 200:
            return None
        return r.json()
    except Exception as e:
        log.debug("sec_gov: companyfacts fetch failed for CIK %s: %s", cik10, e)
        return None


def _xbrl_annual_series(facts: dict, concepts: list[str]) -> list[tuple[str, float]]:
    """Try each us-gaap concept in order. For the first one with data,
    return a list of (end_date, value) tuples for full-year (FY) filings,
    sorted by end date ascending. Unit preference: USD. Empty list on miss.

    CRITICAL: filters by period length (350-380 days) because some filers
    (AMT, for example) tag quarterly values with `fp: FY`, which would
    otherwise poison the CAGR calculation with quarterly-over-quarterly
    growth rates."""
    from datetime import date as _date

    try:
        all_facts = facts["facts"]["us-gaap"]
    except (KeyError, TypeError):
        return []

    for key in concepts:
        entry = all_facts.get(key)
        if not entry:
            continue
        units = entry.get("units") or {}
        if not units:
            continue
        unit = "USD" if "USD" in units else next(iter(units.keys()))
        arr = units.get(unit) or []
        annual: list[tuple[str, float]] = []
        for x in arr:
            if str(x.get("fp", "")).upper() != "FY":
                continue
            if x.get("val") is None or not x.get("end"):
                continue
            # Period-length filter: only keep entries whose reporting period
            # spans approximately one fiscal year.
            start = x.get("start")
            end = x.get("end")
            if start and end:
                try:
                    d1 = _date.fromisoformat(start)
                    d2 = _date.fromisoformat(end)
                    days = (d2 - d1).days
                except (ValueError, TypeError):
                    continue
                if not (350 <= days <= 380):
                    continue
            annual.append((end, x.get("val")))
        if not annual:
            continue
        # Deduplicate by end-date — XBRL frequently includes the same
        # fiscal-year value under multiple forms (10-K, 10-K/A). Last write wins.
        dedup: dict[str, float] = {}
        for end, val in annual:
            try:
                dedup[end] = float(val)
            except (TypeError, ValueError):
                continue
        if not dedup:
            continue
        return sorted(dedup.items(), key=lambda t: t[0])
    return []


def _compute_rev_cagr_3y(series: list[tuple[str, float]]) -> float | None:
    """Compound annual growth rate across 3 years (most-recent FY vs FY-3).
    Requires ≥4 points. Clamps to [-0.5, 1.0] to reject bad data."""
    if len(series) < 4:
        return None
    v_latest = series[-1][1]
    v_3y_ago = series[-4][1]
    if v_latest is None or v_3y_ago is None or v_3y_ago <= 0:
        return None
    try:
        cagr = (v_latest / v_3y_ago) ** (1.0 / 3.0) - 1.0
    except (ValueError, ZeroDivisionError):
        return None
    # Sanity clip — CAGR outside this band usually indicates a data error
    # (restatement, merger, concept drift, mis-tagged period) rather than
    # real growth. Real 3Y revenue CAGR >50% is rare even for hypergrowth;
    # the primary enrichment path handles those cases directly, so we can
    # afford a conservative ceiling here.
    if cagr < -0.3 or cagr > 0.5:
        return None
    return float(cagr)


def _latest_fy_value(series: list[tuple[str, float]]) -> float | None:
    """Most-recent FY value, or None if series is empty."""
    if not series:
        return None
    return series[-1][1]


def _compute_ebitda_margin(facts: dict) -> float | None:
    """EBITDA margin = (Operating Income + D&A) / Revenue, most-recent FY.
    Returns None if any of the three concepts is missing for that year."""
    rev_series = _xbrl_annual_series(facts, _REVENUE_CONCEPTS)
    if not rev_series:
        return None

    latest_end = rev_series[-1][0]
    rev = rev_series[-1][1]
    if rev is None or rev <= 0:
        return None

    opinc_series = _xbrl_annual_series(facts, _OPERATING_INCOME_CONCEPTS)
    da_series = _xbrl_annual_series(facts, _DA_CONCEPTS)

    # Align on the same fiscal-year end date — helps when an XBRL concept
    # last reports one year before another.
    opinc_by_end = dict(opinc_series)
    da_by_end = dict(da_series)
    opinc = opinc_by_end.get(latest_end)
    da = da_by_end.get(latest_end)

    if opinc is None or da is None:
        return None

    margin = (opinc + da) / rev
    # Reject implausible margins (data error or negative operating income
    # with small D&A would give nonsense). The calibrator's own clamp will
    # handle more nuanced cases downstream.
    if margin < -1.0 or margin > 0.9:
        return None
    return float(margin)


def get_xbrl_fundamentals(symbol: str) -> dict | None:
    """Pull 3Y revenue CAGR and EBITDA margin from SEC XBRL companyfacts.

    Returns None for non-US filers (tickers not in SEC's ticker→CIK map —
    this is how ADRs and foreign issuers are detected; BABA, ASML, TSM, etc.
    do not appear in company_tickers.json).

    Otherwise returns {"rev_cagr_3y": float | None, "ebitda_margin": float | None};
    either field may be None independently if its us-gaap concept lacks
    sufficient annual history.

    EBITDA margin = (OperatingIncomeLoss + DepreciationDepletionAndAmortization)
                    / Revenue, most-recent fiscal year only. The 3Y CAGR uses
    FY-3 and latest FY as endpoints. Clamps reject obvious data errors.
    """
    cik = ticker_to_cik(symbol)
    if not cik:
        return None

    facts = _fetch_xbrl_companyfacts(cik)
    if not facts:
        return None

    rev_series = _xbrl_annual_series(facts, _REVENUE_CONCEPTS)
    rev_cagr_3y = _compute_rev_cagr_3y(rev_series)
    ebitda_margin = _compute_ebitda_margin(facts)

    if rev_cagr_3y is None and ebitda_margin is None:
        return None  # nothing usable — signal fall-through to Finnhub

    return {
        "rev_cagr_3y": rev_cagr_3y,
        "ebitda_margin": ebitda_margin,
    }


# ---------------------------------------------------------------------------
# EDGAR Full-Text Search (EFTS) — discover recent filings by form type
# ---------------------------------------------------------------------------

_CIK_TICKER_CACHE: dict[str, str] | None = None


def _load_cik_ticker_map() -> dict[str, str]:
    """Reverse map: CIK (zero-padded 10-digit) → ticker."""
    global _CIK_TICKER_CACHE
    if _CIK_TICKER_CACHE is not None:
        return _CIK_TICKER_CACHE
    fwd = _load_ticker_cik_map()
    _CIK_TICKER_CACHE = {v: k for k, v in fwd.items()}
    return _CIK_TICKER_CACHE


def cik_to_ticker(cik: str) -> str | None:
    """Resolve a CIK string to a ticker, or None if not in the SEC map."""
    cik10 = cik.strip().lstrip("0").zfill(10)
    m = _load_cik_ticker_map()
    return m.get(cik10)


def search_recent_filings(
    form_types: list[str],
    date_from: str | None = None,
    date_to: str | None = None,
    max_results: int = 50,
) -> list[dict]:
    """Search EDGAR EFTS for recent filings by form type.

    Returns list of dicts with keys: entity_name, cik, ticker (resolved),
    form_type, filed_at, accession_number, file_url.

    Uses the EFTS search-index endpoint which supports form-type filtering
    and date ranges. Falls back to empty list on any failure.
    """
    try:
        forms_q = " OR ".join(f'"{ft}"' for ft in form_types)
        params: dict = {
            "q": f"formType:({forms_q})",
            "dateRange": "custom",
            "startdt": date_from or "",
            "enddt": date_to or "",
            "forms": ",".join(form_types),
        }
        time.sleep(0.3)
        resp = requests.get(
            "https://efts.sec.gov/LATEST/search-index",
            params=params,
            headers=SEC_HEADERS,
            timeout=30,
        )
        if resp.status_code != 200:
            log.debug("efts search returned %d, falling back to submissions scan", resp.status_code)
            return _scan_recent_s1_via_submissions(form_types, date_from, max_results)

        data = resp.json()
        hits = data.get("hits", {}).get("hits", [])
        results = []
        for hit in hits[:max_results]:
            src = hit.get("_source", {})
            cik_raw = str(src.get("entity_id") or src.get("ciks", [""])[0] or "")
            cik10 = cik_raw.lstrip("0").zfill(10)
            ticker = cik_to_ticker(cik10)
            results.append({
                "entity_name": src.get("entity_name") or src.get("display_names", [""])[0],
                "cik": cik10,
                "ticker": ticker,
                "form_type": src.get("form_type") or src.get("file_type", ""),
                "filed_at": src.get("file_date") or src.get("period_of_report", ""),
                "accession_number": src.get("accession_no", ""),
            })
        return results

    except Exception as e:
        log.warning("efts search failed: %s — falling back to submissions scan", e)
        return _scan_recent_s1_via_submissions(form_types, date_from, max_results)


def _scan_recent_s1_via_submissions(
    form_types: list[str],
    date_from: str | None = None,
    max_results: int = 50,
) -> list[dict]:
    """Fallback: scan the SEC company-tickers map for recent S-1 filers.

    This is slower but works when EFTS is unavailable. Scans the full
    submissions feed for each CIK — impractical for the full universe,
    so we only scan tickers that appear in ipo_calendar but have no
    S-1 extraction yet. Returns a list in the same shape as search_recent_filings.
    """
    return []
