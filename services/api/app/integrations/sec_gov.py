from __future__ import annotations

import logging
import requests
import time

log = logging.getLogger(__name__)

SEC_HEADERS = {
    # REQUIRED by SEC policy
    "User-Agent": "InvestCopilot/0.1 (goutam.ullas@gmail.com)",
    "Accept-Encoding": "gzip, deflate",
    "Host": "data.sec.gov",
}

TICKER_CIK_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
ARCHIVES_BASE = "https://www.sec.gov/Archives/edgar/data"

# cache ticker → cik mapping in memory
_TICKER_CIK_CACHE: dict[str, str] | None = None


def _load_ticker_cik_map() -> dict[str, str]:
    global _TICKER_CIK_CACHE
    if _TICKER_CIK_CACHE is not None:
        return _TICKER_CIK_CACHE

    log.info("Loading SEC ticker → CIK mapping")
    # TICKER_CIK_URL is on www.sec.gov — use headers without data.sec.gov Host
    www_headers = {k: v for k, v in SEC_HEADERS.items() if k != "Host"}
    r = requests.get(TICKER_CIK_URL, headers=www_headers, timeout=30)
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
